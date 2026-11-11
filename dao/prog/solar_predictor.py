"""
Solar Production Prediction Module

This module provides functionality to train XGBoost models for predicting
hourly solar production based on weather data and historical solar output.
"""

import copy
import datetime as dt
import json
import logging
import math
import os
import sys
import warnings
from pathlib import Path
from typing import Any

import joblib
import knmi
import numpy as np
import pandas as pd
from scipy import stats
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
from sklearn.model_selection import GridSearchCV

# ML imports
from xgboost import XGBRegressor

from dao.prog.config.models.devices.solar import SolarConfig
from dao.prog.da_base import DaBase

# import pvlib

warnings.filterwarnings("ignore")


class SolarPredictor(DaBase):
    """
    A comprehensive solar production prediction system using XGBoost.

    This class handles data preprocessing, outlier detection, feature engineering,
    model training, and prediction for hourly solar production forecasting.
    """

    def __init__(
        self,
        solar_name: str = "",
        solar_capacity: float = 5,
        random_state: int = 42,
        # max_hourly_production: Optional[Dict[int, float]] = None,
    ):
        """
        Initialize the SolarPredictor.

        Args:
            random_state: Random state for reproducible results
            max_hourly_production: Optional dictionary mapping hour (0-23) to maximum
                                 expected kWh production for physics-based outlier detection.
                                 If None, uses physics-based constraints for a typical 5kW system at 52°N.
                                 For better accuracy, use create_physics_based_constraints()
                                 with your actual system capacity and location.
        """
        super().__init__()
        if self.config is None:
            return
        self.solar_name = solar_name
        self.solar_capacity = solar_capacity
        self.latitude = self.ha_context.latitude
        self.longitude = self.ha_context.longitude
        self.tilt = 45
        self.azimut = 180
        self.random_state = random_state
        self.model = None
        self.feature_columns = [
            "temperature",
            "irradiance",
            "windvelocity",
            "day_of_week",
            "hour",
            "quarter",
            "month",
            "season",
            "week_nr",
            # "cos_angle_of_inc"
        ]
        self.is_trained = False
        self.training_stats = {}
        self.ml_training_start_date = dt.date(2000, 1, 1)
        self.solar_entities = []
        self.meteo_history_source = self.config.meteo_history_source
        self.meteosource_filename = Path("../data/prediction/") / "meteo_history_source.json"
        """
        # Set default physics-based constraints for typical residential system
        # Uses 5kW system at 45°N latitude (mid-latitude) as reasonable default
        self.max_hourly_production =(
            self.create_physics_based_constraints(
                solar_capacity,
                system_efficiency=0.8,
                conservative_factor=1.2
            )
        )
        """

    """
    def calc_cos_sun_angle(self, time):
        # time = pd.to_datetime(time)

        solpos = pvlib.solarposition.get_solarposition(
            time, self.latitude, self.longitude
        )

        aoi = pvlib.irradiance.aoi(
            self.tilt,
            self.azimut,
            solar_zenith=90 - solpos['apparent_elevation'],
            solar_azimuth=solpos['azimuth']
        )

        result = 0
        elevation = solpos['apparent_elevation'].iloc[0]

        angle = min(aoi.iloc[0], 90)
        if elevation > 0:
            result = math.cos(min(math.radians(angle),90.0))

        return result
        """

    def create_features(self, df: pd.DataFrame) -> pd.DataFrame:
        """
        Perform feature engineering on a time-indexed DataFrame for energy modeling.

        This function generates time-based and weather-related features from
        the input DataFrame, which is assumed to have a DatetimeIndex and
        columns for 'temperature' and 'irradiance'. It also computes derived
        performance metrics for solar energy.

        Parameters
        ----------
        df : pandas.DataFrame
            Input DataFrame with at least the following columns:
            - 'temperature' : float, ambient temperature in °C
            - 'irradiance' : float, solar irradiance in J/cm²/h
            - 'windvelocity': float in m/s
            The DataFrame index must be a pandas.DatetimeIndex.

        Returns
        -------
        pandas.DataFrame
            A new DataFrame with the following additional columns:
            - 'day_of_week' : int, day of the week (0=Monday, 6=Sunday)
            - 'hour' : int, hour of the day (0–23)
            - 'quarter' : int, quarter of the year (1–4)
            - 'month' : int, month of the year (1–12)
            - 'season' : int, mapped season (0=winter, 1=spring, 2=summer, 3=autumn)
            - weeknr: int

        """
        df = copy.deepcopy(df)
        df["day_of_week"] = df.index.dayofweek
        df["hour"] = df.index.hour
        df["quarter"] = df.index.quarter
        df["month"] = df.index.month
        df["season"] = df.index.month.map(
            {
                12: 0,
                1: 0,
                2: 0,  # winter
                3: 1,
                4: 1,
                5: 1,  # spring
                6: 2,
                7: 2,
                8: 2,  # summer
                9: 3,
                10: 3,
                11: 3,  # autumn
            }
        )
        df["week_nr"] = df.index.isocalendar().week
        df["time"] = pd.to_datetime(df.index)
        # df["cos_angle_of_inc"] = df.apply(lambda x: self.calc_cos_sun_angle(x["time"]), axis=1)
        df.drop("time", axis=1, inplace=True)
        return df

    def create_physics_based_constraints(
        self,
        system_capacity_kw: float,
        system_efficiency: float = 0.8,
        conservative_factor: float = 1.2,
    ) -> dict[int, float]:
        """
        Create physics-based maximum hourly production constraints based on solar system capacity.

        This calculates theoretical maximum production for each hour based on:
        - System peak capacity (kWp)
        - Solar elevation angles throughout the day
        - System efficiency (inverter losses, temperature derating, etc.)
        - Conservative safety factor for outlier detection

        Args:
            system_capacity_kw: Solar system peak capacity in kW (e.g., 6.5 for 6.5kWp system)
            self.latitude: Installation latitude in degrees (affects sun angles)
                     Examples: 52.0 (Netherlands), 40.7 (New York), 34.0 (Los Angeles)
            self.longitude : deviation from meridian
            system_efficiency: Overall system efficiency (0.0-1.0)
                              Typical: 0.75-0.85 (accounts for inverter losses, temperature, dust, etc.)
            conservative_factor: Safety multiplier for outlier detection (>1.0)
                               Higher = more lenient outlier detection
                               1.2 = 20% above theoretical maximum

        Returns:
            Dictionary mapping hour (0-23) to maximum expected production (kWh)

        Example:
            # For a 8kWp system in Netherlands (52°N latitude)
            constraints = SolarPredictor.create_physics_based_constraints(
                system_capacity_kw=8.0,
                system_efficiency=0.8,
                conservative_factor=1.2
            )
            predictor = SolarPredictor(max_hourly_production=constraints)
        """

        # Solar declination angle (simplified for summer solstice - maximum sun elevation)
        # This gives us the most conservative (highest possible) estimates
        declination = 23.45  # degrees, summer solstice

        constraints = {}

        for hour in range(24):
            # uren zijn in utc
            # noon = noon_utc - longitude/15
            # Solar hour angle (longitude = solar noon, ±15° per hour)
            hour_angle = 15.0 * (hour - 12 - self.longitude / 15)

            # Calculate solar elevation angle
            lat_rad = math.radians(self.latitude)
            dec_rad = math.radians(declination)
            hour_rad = math.radians(hour_angle)

            elevation_rad = math.asin(
                math.sin(lat_rad) * math.sin(dec_rad)
                + math.cos(lat_rad) * math.cos(dec_rad) * math.cos(hour_rad)
            )
            elevation_deg = math.degrees(elevation_rad)

            if elevation_deg <= 0:
                # Sun is below horizon
                max_production = 0.05  # Small threshold for measurement noise
            else:
                # Calculate relative irradiance based on sun elevation
                # At 90° (zenith), max irradiance ≈ 1000 W/m²
                # Use sine function to approximate atmospheric losses at low angles
                relative_irradiance = math.sin(elevation_rad)

                # Apply additional atmospheric losses for low sun angles
                if elevation_deg < 15:
                    # Significant atmospheric losses near horizon
                    relative_irradiance *= (elevation_deg / 15.0) ** 0.5

                # Calculate theoretical maximum production for this hour
                # Max kWh = System_kW × Relative_Irradiance × Efficiency × 1_hour
                theoretical_max = (
                    system_capacity_kw * relative_irradiance * system_efficiency
                )

                # Apply conservative factor for outlier detection
                max_production = theoretical_max * conservative_factor

            constraints[hour] = max(0.05, max_production)  # Minimum threshold for noise
        self.max_hourly_production = constraints
        return

    def _load_and_process_weather_data(
        self, weather_data: str | pd.DataFrame
    ) -> pd.DataFrame:
        """
        Load and process weather data.

        Args:
            weather_data: Path to CSV file or pandas DataFrame

        Returns:
            Processed weather DataFrame with features
        """
        if isinstance(weather_data, str):
            if not os.path.exists(weather_data):
                raise FileNotFoundError(f"Weather data file not found: {weather_data}")
            weather_df = pd.read_csv(weather_data)
        else:
            weather_df = weather_data.copy()

        # Ensure datetime column exists
        if "datetime" in weather_df.columns:
            weather_df["datetime"] = pd.to_datetime(weather_df["datetime"])
            weather_df = weather_df.set_index("datetime")
        elif not isinstance(weather_df.index, pd.DatetimeIndex):
            raise ValueError(
                "Weather data must have a 'datetime' column or DatetimeIndex"
            )

        # Validate required columns
        # required_cols = ['temperature', 'irradiance', 'windvelocity']
        # missing_cols = [col for col in required_cols if col not in weather_df.columns]
        # if missing_cols:
        #     raise ValueError(f"Weather data missing required columns: {missing_cols}")

        # Create features
        return self.create_features(weather_df)

    def _load_and_process_solar_data(
        self, solar_data: str | pd.DataFrame
    ) -> pd.DataFrame:
        """
        Load and process solar production data.

        Args:
            solar_data: Path to CSV file or pandas DataFrame

        Returns:
            Processed solar DataFrame
        """
        if isinstance(solar_data, str):
            if not os.path.exists(solar_data):
                raise FileNotFoundError(f"Solar data file not found: {solar_data}")
            solar_df = pd.read_csv(solar_data)
        else:
            solar_df = solar_data.copy()

        # Process datetime index
        if "datetime" in solar_df.columns:
            solar_df["datetime"] = pd.to_datetime(solar_df["datetime"])
            solar_df = solar_df.set_index("datetime")
        elif not isinstance(solar_df.index, pd.DatetimeIndex):
            raise ValueError(
                "Solar data must have a 'datetime' column or DatetimeIndex"
            )

        # Ensure solar_kwh column exists
        if "solar_kwh" not in solar_df.columns:
            raise ValueError("Solar data must contain 'solar_kwh' column")

        # Remove negative values
        solar_df = solar_df[solar_df["solar_kwh"] >= 0]

        # Resample to hourly if needed
        if len(solar_df) > 0:
            solar_df = solar_df[["solar_kwh"]].resample("h").sum()

        return solar_df

    def _detect_outliers(self, merged_data: pd.DataFrame) -> pd.DataFrame:
        """
        Comprehensive outlier detection for solar production data.

        Uses a three-method approach to identify and remove outliers:

        1. **Statistical outliers**: Z-score > 3 (values more than 3 standard deviations from mean)
        2. **IQR outliers**: Values outside Q1 - 1.5*IQR or Q3 + 1.5*IQR range
        3. **Physics-based outliers**: Values exceeding theoretical maximum production by hour

        A data point is flagged as an outlier only if detected by 2+ methods,
        reducing false positives while catching genuine anomalies.

        Additionally applies seasonal context outlier detection based on the
        correlation between solar production and irradiance within season-hour groups.

        Args:
            merged_data: Merged weather and solar data

        Returns:
            Clean data with outliers removed
        """
        logging.info("Detecting outliers...")
        original_size = len(merged_data)

        # 1. Context-aware outlier detection by hour
        outlier_mask = pd.Series(False, index=merged_data.index)

        for hour in range(24):
            hour_data = merged_data[merged_data["hour"] == hour]
            if len(hour_data) < 10:
                continue

            solar_values = hour_data["solar_kwh"]

            # Statistical outliers (Z-score > 3)
            z_scores = np.abs(stats.zscore(solar_values))
            statistical_outliers = z_scores > 3

            # IQR method
            Q1 = solar_values.quantile(0.25)
            Q3 = solar_values.quantile(0.75)
            IQR = Q3 - Q1
            iqr_outliers = (solar_values < (Q1 - 1.5 * IQR)) | (
                solar_values > (Q3 + 1.5 * IQR)
            )

            # Physics-based constraints: Maximum reasonable solar production by hour
            # These values represent theoretical upper bounds for a typical residential
            # solar installation (4-6kW system) under ideal conditions.
            #
            # Logic:
            # - Night hours (20-05): Virtually no production (0.1 kWh max for measurement noise)
            # - Dawn/Dusk (6, 19): Low production as sun is at low angles
            # - Morning ramp (7-9): Increasing production as sun rises
            # - Peak hours (10-14): Maximum production when sun is highest
            # - Afternoon decline (15-18): Decreasing as sun sets
            #
            # Note: These are conservative estimates and may need adjustment for:
            # - Larger installations (scale proportionally)
            # - Different latitudes (seasonal variation)
            # - Local climate conditions

            # Use configurable physics-based constraints
            physics_outliers = solar_values > self.max_hourly_production.get(hour, 5.5)

            # Combine methods (outlier if flagged by 2+ methods)
            combined_outliers = (
                statistical_outliers.astype(int)
                + iqr_outliers.astype(int)
                + physics_outliers.astype(int)
            ) >= 2

            outlier_mask.loc[hour_data.index] = combined_outliers

        # 2. Seasonal context outlier detection
        seasonal_outlier_mask = pd.Series(False, index=merged_data.index)
        clean_data = merged_data[~outlier_mask]

        for season in clean_data["season"].unique():
            for hour in range(6, 20):  # Daylight hours only
                mask = (clean_data["season"] == season) & (clean_data["hour"] == hour)
                season_hour_data = clean_data[mask]

                if len(season_hour_data) < 20:
                    continue

                if season_hour_data["irradiance"].std() > 0:
                    irradiance_corr = season_hour_data["solar_kwh"].corr(
                        season_hour_data["irradiance"]
                    )

                    if irradiance_corr > 0.5:
                        # Use direct irradiance vs solar production ratio for outlier detection
                        irradiance_ratio = season_hour_data["solar_kwh"] / (
                            season_hour_data["irradiance"] + 1e-6
                        )
                        Q1 = irradiance_ratio.quantile(0.25)
                        Q3 = irradiance_ratio.quantile(0.75)
                        IQR = Q3 - Q1
                        ratio_outliers = (irradiance_ratio < (Q1 - 2.0 * IQR)) | (
                            irradiance_ratio > (Q3 + 2.0 * IQR)
                        )
                        seasonal_outlier_mask.loc[season_hour_data.index] = (
                            ratio_outliers
                        )

        # Identify suspicious zero-production values
        missing_values_outliers = (clean_data["solar_kwh"] == 0) & (clean_data["irradiance"] > 5)

        # count them
        logging.info(f"Missing values {missing_values_outliers.sum()} suspicious records")

        # Remove them
        clean_data = clean_data.loc[~missing_values_outliers].copy()

        # Apply season outlier removal
        final_clean_data = clean_data[~seasonal_outlier_mask]

        outliers_removed = original_size - len(final_clean_data)
        if outliers_removed > 0:
            logging.info(
                f"Outliers removed: {outliers_removed} "
                f"({outliers_removed / original_size * 100:.1f}%)"
            )
            if self.log_level >= logging.DEBUG:
                outliers = merged_data[~merged_data.isin(final_clean_data).all(axis=1)]
                logging.debug(f"Detected outliers:\n{outliers.to_string()}")
        return final_clean_data

    def train(
        self,
        weather_data: str | pd.DataFrame,
        solar_data: str | pd.DataFrame,
        model_save_path: str,
        test_size: float = 0.2,
        remove_outliers: bool = True,
        tune_hyperparameters: bool = True,
    ) -> dict[str, Any]:
        """
        Train the solar prediction model.

        Args:
            weather_data: Path to weather CSV or DataFrame with columns:
                         ['datetime', 'temperature', 'irradiance','windvelocity']
            solar_data: Path to solar CSV or DataFrame with columns:
                       ['datetime', 'solar_kwh']
            model_save_path: Path where to save the trained model
            test_size: Fraction of data to use for testing
            remove_outliers: Whether to apply outlier detection
            tune_hyperparameters: Whether to perform hyperparameter tuning

        Returns:
            Dictionary with training statistics
        """
        logging.info(
            f"Starting solar prediction model for {self.solar_name} training..."
        )

        # Load and process data
        logging.info("Loading and processing data...")
        weather_features = self._load_and_process_weather_data(weather_data)
        solar_df = self._load_and_process_solar_data(solar_data)

        # Merge datasets
        logging.info("Merging weather and solar data...")
        # Align timezone information
        if weather_features.index.tz is None:
            weather_features.index = weather_features.index.tz_localize(
                "UTC", ambiguous="NaT"
            )
        if solar_df.index.tz is None:
            solar_df.index = solar_df.index.tz_localize("UTC", ambiguous="NaT")

        weather_features = weather_features.dropna()
        solar_df = solar_df.dropna()

        merged_data = weather_features.join(solar_df, how="inner")
        merged_data = merged_data.dropna()

        # drop when irradiance=0 and solar_kwh=0
        # merged_data.query('irradiance > 0 or solar_kwh > 0', inplace=True)

        logging.info(f"Merged dataset: {len(merged_data)} records")
        logging.info(
            f"Date range: {merged_data.index.min()} to {merged_data.index.max()}"
        )
        logging.debug(f"Merged dataset all records:\n {merged_data.to_string()}")

        # Outlier detection
        if remove_outliers:
            merged_data = self._detect_outliers(merged_data)
            logging.info(f"Clean dataset: {len(merged_data)} records")

        # Prepare features and target
        X = merged_data[self.feature_columns].copy()
        y = merged_data["solar_kwh"].copy()

        # Remove any remaining NaN values
        mask = ~(X.isnull().any(axis=1) | y.isnull())
        X = X[mask]
        y = y[mask]

        # Chronological split (important for time series)
        split_idx = int((1 - test_size) * len(X))
        X_train, X_test = X.iloc[:split_idx], X.iloc[split_idx:]
        y_train, y_test = y.iloc[:split_idx], y.iloc[split_idx:]

        logging.info(f"Training samples: {len(X_train)}")
        logging.info(f"Testing samples: {len(X_test)}")

        _xgboost_cfg = self.config.dao.xgboost
        tune_hyperparameters = _xgboost_cfg.tune_hyperparameters
        logging.info(f"Tune hyperparameters: {tune_hyperparameters}")
        # Model training
        if tune_hyperparameters:
            logging.info("Tuning hyperparameters...")
            param_grid = {
                "n_estimators": [100, 200, 300],
                "max_depth": [3, 4, 6],
                "learning_rate": [0.05, 0.1, 0.15],
                "subsample": [0.8, 0.9],
            }
            param_grid = _xgboost_cfg.param_grid or param_grid
            logging.info(f"Parameter grid: {param_grid}")

            # Use subset for faster grid search
            subset_size = min(5000, len(X_train))
            X_train_subset = X_train.iloc[:subset_size]
            y_train_subset = y_train.iloc[:subset_size]

            grid_search = GridSearchCV(
                estimator=XGBRegressor(
                    random_state=self.random_state,
                    objective="reg:squarederror",
                    n_jobs=min(2, os.cpu_count() or 1),
                ),
                param_grid=param_grid,
                cv=3,
                scoring="neg_mean_absolute_error",
                n_jobs=1,
            )

            grid_search.fit(X_train_subset, y_train_subset)
            best_params = grid_search.best_params_
            logging.info(f"Best parameters: {best_params}")
        else:
            # Use default parameters
            best_params = {
                "n_estimators": 200,
                "max_depth": 6,
                "learning_rate": 0.1,
                "subsample": 0.8,
            }
            best_params = _xgboost_cfg.parameters or best_params

        # Train final model
        logging.info("Training final model...")
        logging.info(f"Parameters: {best_params}")
        self.model = XGBRegressor(
            **best_params, random_state=self.random_state, objective="reg:squarederror"
        )
        self.model.fit(X_train, y_train)

        # Evaluate model
        y_train_pred = self.model.predict(X_train)
        y_test_pred = self.model.predict(X_test)

        # Calculate metrics
        train_mae = mean_absolute_error(y_train, y_train_pred)
        test_mae = mean_absolute_error(y_test, y_test_pred)
        train_r2 = r2_score(y_train, y_train_pred)
        test_r2 = r2_score(y_test, y_test_pred)
        train_rmse = np.sqrt(mean_squared_error(y_train, y_train_pred))
        test_rmse = np.sqrt(mean_squared_error(y_test, y_test_pred))

        # Store training statistics
        self.training_stats = {
            "train_mae": train_mae,
            "test_mae": test_mae,
            "train_r2": train_r2,
            "test_r2": test_r2,
            "train_rmse": train_rmse,
            "test_rmse": test_rmse,
            "training_samples": len(X_train),
            "testing_samples": len(X_test),
            "feature_importance": dict(
                zip(self.feature_columns, self.model.feature_importances_, strict=False)
            ),
            "mean_target": y.mean(),
            "std_target": y.std(),
            "best_params": best_params if tune_hyperparameters else "default",
        }

        # Save model
        os.makedirs(
            os.path.dirname(model_save_path)
            if os.path.dirname(model_save_path)
            else ".",
            exist_ok=True,
        )
        joblib.dump(self.model, model_save_path)
        self.is_trained = True

        logging.info(f"Model training van {self.solar_name} complete")
        logging.info(f"Model saved to: {model_save_path}")
        logging.info(f"Training MAE: {train_mae:.4f} kWh")
        logging.info(f"Testing MAE: {test_mae:.4f} kWh")
        logging.info(f"Training R²: {train_r2:.4f}")
        logging.info(f"Testing R²: {test_r2:.4f}")
        logging.info("Sorted features:")
        importance = self.training_stats["feature_importance"]
        sorted_features = sorted(importance.items(), key=lambda x: x[1], reverse=True)
        for i, (feature, score) in enumerate(sorted_features):
            logging.info(f"  {i + 1}. {feature}: {score:.3f}")
        return self.training_stats

    def predict(
        self, weather_data: dict[str, float] | pd.DataFrame
    ) -> float | np.ndarray:
        """
        Make predictions using the trained model.

        Args:
            weather_data: Either a dictionary with single prediction data or DataFrame with multiple predictions
                        For single prediction (dict), required keys: temperature, irradiance, windvelocity, datetime
                        For batch prediction (DataFrame), required columns: temperature, irradiance, windvelocity, datetime

        Returns:
            Predicted solar production in kWh
        """
        if not self.is_trained or self.model is None:
            raise ValueError(
                "Model must be trained before making predictions. Call train() first."
            )

        if isinstance(weather_data, dict):
            # Single prediction - convert to DataFrame and process
            if "datetime" not in weather_data:
                raise ValueError("Single prediction requires 'datetime' key")

            # Create single-row DataFrame
            single_df = pd.DataFrame([weather_data])
            single_df["datetime"] = pd.to_datetime(single_df["datetime"])
            single_df = single_df.set_index("datetime")

            # Process through feature engineering
            processed_df = self.create_features(single_df)

            # Extract features and make prediction
            features = processed_df[self.feature_columns].iloc[0:1]
            prediction = self.model.predict(features)[0]
            return max(0, prediction)  # Ensure non-negative

        else:
            # Multiple predictions
            if not isinstance(weather_data, pd.DataFrame):
                raise ValueError("ned_nl_data must be a dictionary or pandas DataFrame")

            # Process weather data using the standard method
            weather_data = self._load_and_process_weather_data(weather_data)

            # Select required features
            featured_df = weather_data[self.feature_columns]
            if len(featured_df) == 0:
                prediction = []
            else:
                prediction = self.model.predict(featured_df)
            prediction = np.maximum(0, prediction)  # Ensure non-negative
            result = pd.DataFrame(
                {"date_time": featured_df.index, "prediction": prediction}
            )
            result["date_time"] = result["date_time"].dt.tz_convert(self.time_zone)
            return result

    def load_model(self, model_path: str):  # -> 'SolarPredictor':
        """
        Load a trained model from disk.

        Args:
            model_path: Path to the saved model file

        Returns:
            None # SolarPredictor instance with loaded model
        """
        if not os.path.exists(model_path):
            raise FileNotFoundError(f"Model file not found: {model_path}")

        # predictor = cls()
        self.model = joblib.load(model_path)
        self.is_trained = True


    def get_feature_importance(self) -> dict[str, float]:
        """
        Get feature importance from the trained model.

        Returns:
            Dictionary mapping feature names to importance scores
        """
        if not self.is_trained or self.model is None:
            raise ValueError("Model must be trained before getting feature importance")

        return dict(zip(self.feature_columns, self.model.feature_importances_, strict=False))

    def import_weatherdata(self, filename: str):
        """
        get the weatherdata from a local file.
        You get this file from KNMI site: https://www.daggegevens.knmi.nl/klimatologie/uurgegevens
        Place the file in addon_config/prediction/meteo
        When you call "train models", the files in thismap are imported and deleted

        :param filename: the path and the filename
        :return:
        """
        count = 0
        with open(filename) as file:
            while line := file.readline():
                if "# STN," in line:
                    break
                count += 1
        df = pd.read_csv(filename, skiprows=count)
        """
        STN,YYYYMMDD,HH,   FH,    T,    Q 
        275,20220101,    1,   50,  119,    0
        275,20220101,    2,   50,  117,    0
        
        YYYYMMDD,HH:dag einde uur in utc -> HH-1 begin uur utc
        T         : Temperatuur (in 0.1 graden Celsius) -> temp /10
        Q         : Globale straling (in J/cm2) -> gr -
        """
        df = df.rename(columns={"    T": "temp", "    Q": "gr", "   FH": "winds"})
        save_df = pd.DataFrame(columns=["time", "code", "value"])
        for row in df.itertuples():
            year = int(str(row.YYYYMMDD)[0:4])
            month = int(str(row.YYYYMMDD)[4:6])
            day = int(str(row.YYYYMMDD)[6:8])
            hour = row.HH - 1
            dati = dt.datetime(year, month, day, hour, tzinfo=dt.UTC)
            utc = int(dati.timestamp())
            save_df.loc[save_df.shape[0]] = [utc, "temp", row.temp / 10]
            save_df.loc[save_df.shape[0]] = [utc, "gr", row.gr]
            save_df.loc[save_df.shape[0]] = [utc, "winds", row.winds / 10]
        self.db_da.savedata(save_df, tablename="values")
        os.remove(filename)

    def get_and_save_openmeteo_data(
        self, start: dt.datetime, end: dt.datetime, variables: list[str] | None = None
    ):
        """
        haalt data op en bewaart ze in dao-db
        :param start: datetime
        :param end: datetime
        :return: None
        """
        if variables is None:
            variables = ["temp", "gr", "winds"]
        meteo_df = self.meteo.get_from_openmeteo(history=True, start=start, end=end)

        if len(meteo_df) == 0:
            logging.info(
                f"Er zijn geen aanvullende historische data van Openmeteo beschikbaar vanaf {start}-{end}"
            )
            return

        meteo_df["utc"] = meteo_df.index
        eerste = pd.to_datetime(meteo_df["time"].iloc[0]).tz_convert(self.time_zone)
        laatste = pd.to_datetime(meteo_df["time"].iloc[-1]).tz_convert(self.time_zone)

        logging.info(
            f"Er zijn data van Openmeteo binnengekomen vanaf {eerste} tot en met {laatste}"
        )

        columns = ["temp", "gr", "winds"]
        save_df = (
            meteo_df[["utc"] + columns]
            .rename(columns={"utc": "time"})
            .melt(
                id_vars="time",
                var_name="code",
                value_name="value"
            )
        )
        self.db_da.savedata(save_df, tablename="values")
        return

    def get_and_save_knmi_data(
        self, start: dt.datetime, end: dt.datetime, variables: list[str] | None = None
    ):
        """
        haalt data op en bewaart ze in dao-db
        :param start: datetime
        :param end: datetime
        :return: None
        """
        if variables is None:
            variables = ["FH", "T", "Q"]
        knmi_df = knmi.get_hour_data_dataframe(
            [self.knmi_station],
            start=start - dt.timedelta(days=1),
            end=end,
            variables=variables,
        )
        if len(knmi_df) == 0:
            logging.info(
                f"Er zijn geen aanvullende knmi-data beschikbaar vanaf {start}-{end}"
            )
            return

        knmi_df["utc"] = knmi_df.index
        knmi_eerste = pd.to_datetime(knmi_df["utc"].iloc[0]).tz_localize(self.time_zone)
        knmi_laatste = pd.to_datetime(knmi_df["utc"].iloc[-1]).tz_localize(
            self.time_zone
        )
        logging.info(
            f"Er zijn data van het KNMI binnengekomen vanaf {knmi_eerste} tot en met "
            f"{knmi_laatste}"
        )
        knmi_df = knmi_df.rename(columns={"T": "temp", "Q": "gr", "FH": "winds"})
        knmi_df["time"] = pd.to_datetime(knmi_df["utc"], utc=True, unit="s")
        knmi_df["time"] = knmi_df["time"].astype(int)
        knmi_df["time"] = knmi_df["time"] / 1000000
        knmi_df["time"] = knmi_df["time"].astype(int)
        for column in ("temp", "winds"):
            if column in knmi_df.columns:
                knmi_df[column] = knmi_df[column] / 10

        columns = [column for column in ("temp", "gr", "winds") if column in knmi_df.columns]
        if not columns:
            return
        save_df = (
            knmi_df[["time"] + columns]
            .melt(
                id_vars="time",
                var_name="code",
                value_name="value"
            )
        )
        self.db_da.savedata(save_df, tablename="values")
        return

    def get_and_save_meteo_data(self, start, end, variables=None):
        if self.meteo_history_source == "knmi":
            self.get_and_save_knmi_data(start, end, variables)
        else:
            self.get_and_save_openmeteo_data(start, end, variables)

    def check_changed_meteosource(self):
        """
        :return: booelan true: meteosource is changed
        """
        current_source = self.config.meteo_history_source
        if self.meteosource_filename.exists():
            with open(self.meteosource_filename) as f:
                previous_source = json.load(f).get("source")
        else:
            previous_source = "knmi"
        changed = previous_source != current_source
        if changed:
            logging.info(
                "Meteo histpry source changed from %s to %s. "
                "Reimporting historical meteodata.",
                previous_source,
                current_source
            )
        return changed

    def save_meteo_history_source(self):
        with open(self.meteosource_filename, "w") as f:
            json.dump({"source": self.config.meteo_history_source}, f, indent=2)

    def import_meteo(self, start: dt.datetime, end: dt.datetime):
        """
        haalt data op bij knmi/openmeteo en slaat deze op in dao-database
        :param start: begin-datum waarvan data aanwezig moeten zijn
        :param end: datum tot data aanwezig meten zijn
        :return:
        """
        """
        # import and delete meteo-files
        meteo_files = []
        map = "../data/prediction/meteo/"
        for f in os.listdir(map):
            if not f ==".keep" and os.path.isfile(map+f):
                meteo_files.append(map+f)
        for meteo_file in meteo_files:
            self.import_weatherdata(meteo_file)
        """
        # get dataframe with knmi-py
        # datetime of latest data-reord

        latest_wind_dt = self.db_da.get_time_border_record("winds", latest=True)
        latest_dt = self.db_da.get_time_border_record("gr", latest=True)
        if latest_wind_dt is None and latest_dt is not None:
            logging.info("Er zijn nog geen winddata van aanwezig")
            self.get_and_save_meteo_data(start, latest_dt, ["FH"])
        else:
            if (
                latest_dt is not None
                and latest_wind_dt is not None
                and latest_wind_dt < latest_dt
            ):
                self.get_and_save_meteo_data(latest_wind_dt, latest_dt, ["FH"])

        first_dt = self.db_da.get_time_border_record("gr", latest=False)
        latest_dt = self.db_da.get_time_border_record("gr", latest=True)
        if (latest_dt is None) or self.check_changed_meteosource():
            # er zijn nog geen data of source is gewijzigd
            logging.info("Er zijn nog geen meteo-data aanwezig of source is gewijzigd")
            self.get_and_save_meteo_data(start, end)
            first_dt = self.db_da.get_time_border_record("gr", latest=False)
            latest_dt = self.db_da.get_time_border_record("gr", latest=True)
            if first_dt is None or latest_dt is None:
                logging.warning("Geen historische meteodata beschikbaar na ophalen")
                return
            self.save_meteo_history_source()
        else:
            latest_dt = latest_dt - dt.timedelta(days=4)
            logging.info(f"Er zijn meteo-data aanwezig vanaf {first_dt} tot {latest_dt}")
        if first_dt <= start and latest_dt >= end:
            logging.info("Er worden verder geen meteo-data opgehaald")
            return
        logging.info(
            f"KNMI-weerstation: {self.knmi_station} {knmi.stations[int(self.knmi_station)].name}"
        )
        if first_dt > start:
            self.get_and_save_meteo_data(start, first_dt)
        if latest_dt < end:
            self.get_and_save_meteo_data(latest_dt, end)
        return

    def get_weatherdata(
        self,
        start: dt.datetime,
        _end: dt.datetime | None = None,
        prognose: bool = False,
    ) -> pd.DataFrame:
        """
        vult database aan met ontbrekende data
        load ned_nl_data from dao-database
        :param start: begindatum laden vanaf
        :param end: einddatum if None: tot gisteren 00:00
        :param prognose: boolean, False: meetdata ophalen
            True: prognoses ophalen
        :return: dataframe with weatherdata
        """
        # haal ontbrekende data op bij knmi

        if _end is None:
            end = dt.datetime.now()
        else:
            end = _end
        if not prognose:
            # gemeten meteo data evt aanvullen
            self.import_meteo(start, end)

        start = dt.datetime(start.year, start.month, start.day, start.hour)
        # get weather-dataframe from database
        weather_data = pd.DataFrame(columns=["utc", "gr", "temp", "winds"])
        for weather_item in weather_data.columns[1:]:
            if prognose:
                table_name = "prognoses"
            else:
                latest_dt = self.db_da.get_time_border_record(weather_item, latest=True)
                if latest_dt < end and _end is not None:
                    table_name = "prognoses"
                    logging.warning(
                        f"Er zijn geen meetdata van {weather_item} op "
                        f"{start.strftime('%Y-%m_%d')}"
                    )
                else:
                    table_name = "values"
            df_item = self.db_da.get_column_data(
                table_name, weather_item, start=start, end=end
            )
            if len(weather_data) == 0:
                weather_data["utc"] = df_item["utc"]
            weather_data[weather_item] = df_item["value"]
        weather_data["utc"] = pd.to_datetime(weather_data["utc"], unit="s", utc=True)
        weather_data = weather_data.set_index(weather_data["utc"])
        weather_data = weather_data.rename(
            columns={
                "utc": "datetime",
                "gr": "irradiance",
                "temp": "temperature",
                "winds": "windvelocity",
            }
        )
        return weather_data

    def get_solar_data(self, start: dt.datetime, entities: list) -> pd.DataFrame:
        """
        haalt solardata op uit HA database
        :param start: begindatum
        :param entities: list van sensoren van ha
        :return:
        """
        from dao.prog.da_report import Report

        report = Report()
        tot = dt.datetime.now()
        count = 0
        df_solar = pd.DataFrame()
        for sensor in entities:
            df_sensor = report.get_sensor_data(
                sensor, col_name="solar_kwh", vanaf=start, tot=tot, agg="uur"
            )
            if count == 0:
                df_solar = df_sensor
            else:
                df_sensor["overlap"] = df_sensor["tijd"].isin(df_solar["tijd"])
                df_sensor_overlap = df_sensor[df_sensor["overlap"]]
                report.add_col_df(df_sensor_overlap, df_solar, "solar_kwh")
                df_sensor_new = df_sensor[~df_sensor["overlap"]]
                df_solar = pd.concat([df_solar, df_sensor_new])
            count += 1
        df_solar["utc"] = pd.to_datetime(df_solar["utc"], unit="s", utc=True)
        df_solar = df_solar.set_index(df_solar["utc"])
        df_solar = df_solar.rename(columns={"utc": "datetime"})
        return df_solar

    def train_solar_option(
        self, weather_data: pd.DataFrame, solar_option: SolarConfig, start: dt.datetime
    ):
        self.solar_name = solar_option.name.replace(" ", "_").replace("-", "_")
        self.tilt = solar_option.effective_tilt
        self.azimut = solar_option.effective_orientation + 180
        self.solar_capacity = solar_option.total_capacity
        self.solar_entities = solar_option.entities_sensors
        start_date = solar_option.ml_training_start_date
        start_dt = dt.datetime(start_date.year, start_date.month, start_date.day)
        start = max(start, start_dt)
        if not self.solar_entities:
            raise ValueError(
                f"No entities configured in your solar-option of {self.solar_name}"
            )
        self.create_physics_based_constraints(self.solar_capacity)
        solar_data = self.get_solar_data(start=start, entities=self.solar_entities)
        self.train(
            weather_data,
            solar_data,
            "../data/prediction/models/" + self.solar_name + ".pkl",
            tune_hyperparameters=True,
        )

    def run_train(self, start: dt.datetime = None):
        """
        traint alle gedefinieerde ml-objecten
        :param start: optionele begindatum om te trainen, anders een jaar geleden
        :return:
        """
        if start is None:
            now = dt.datetime.now()
            start = dt.datetime(year=now.year - 3, month=now.month, day=now.day)
        weather_data = self.get_weatherdata(start=start)
        solar_options = self.config.solar
        for solar_option in solar_options:
            if solar_option.ml_prediction:
                self.train_solar_option(weather_data, solar_option, start)
        batteries = self.config.battery
        for battery in batteries:
            for solar_option in battery.solar:
                if solar_option.ml_prediction:
                    self.train_solar_option(weather_data, solar_option, start)

    def predict_solar_device(
        self, solar_option: SolarConfig, start: dt.datetime, end: dt.datetime
    ) -> pd.DataFrame:
        """
        berekent de voorspelling voor een pv-installatie
        :param solar_option: de configuratie van de installatie
        :param start: start-tijdstip voorspelling
        :param end: eind-tijdstip voorspelling
        :return: dataframe met berekende voorspellingen per uur
        """

        def check_prediction(prediction, irradiance):
            if irradiance <= 0.0:
                result = 0
            else:
                result = prediction
            if result < 0.0:
                result = 0
            return result

        self.solar_name = solar_option.name.replace(" ", "_").replace("-", "_")
        self.tilt = solar_option.effective_tilt
        self.azimut = solar_option.effective_orientation + 180
        self.solar_capacity = solar_option.total_capacity
        file_name = "../data/prediction/models/" + self.solar_name + ".pkl"
        if os.path.isfile(file_name):
            self.load_model(file_name)
        else:
            raise FileNotFoundError(
                f"Er is geen model aanwezig voor {self.solar_name},svp eerst trainen."
            )
        self.db_da.get_time_border_record(
            "gr", latest=True, table_name="prognoses"
        )
        prognose = True  # latest_dt < end
        weather_data = self.get_weatherdata(start, end, prognose=prognose)
        prediction = self.predict(weather_data)
        weather_data.reset_index(inplace=True)
        """
        this check is excluded for using this method for windmils
        prediction["irradiance"] = weather_data["irradiance"]
        prediction["prediction"] = prediction.apply(
            lambda x: check_prediction(x["prediction"], x["irradiance"]), axis=1
        )
        prediction.drop("irradiance", axis=1, inplace=True)
        """
        prediction["prediction"][prediction["prediction"] < 0] = 0
        prediction["prediction"].round(3)
        logging.info(f"ML prediction {self.solar_name}\n{prediction}")
        return prediction

    def test_solar_predictor(self, start, end):
        solar_options = self.config.solar
        for solar_option in solar_options:
            if solar_option.ml_prediction:
                self.predict_solar_device(solar_option, start, end)
        batteries = self.config.battery
        for battery in batteries:
            for solar_option in battery.solar:
                if solar_option.ml_prediction:
                    self.predict_solar_device(solar_option, start, end)


def main():
    arg = sys.argv[1]
    if len(sys.argv) > 2:
        arg2 = sys.argv[2]
        start_dt = dt.datetime.strptime(arg2, "%Y-%m-%d")
    else:
        start_dt = None
    if len(sys.argv) > 3:
        arg3 = sys.argv[3]
        end_dt = dt.datetime.strptime(arg3, "%Y-%m-%d")
    else:
        end_dt = None
    solar_predictor = SolarPredictor("")
    if arg.lower() == "train":
        solar_predictor.run_train(start=start_dt)
    if arg.lower() == "predict":
        solar_predictor.test_solar_predictor(
            start=start_dt,
            end=end_dt,
        )


if __name__ == "__main__":
    main()
