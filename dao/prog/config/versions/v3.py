"""
Configuration schema version 3.

Version 3 enforces underscore (_) in configuration keys instead of spaces,
does not inherit older version classes (clean start), and moves time_zone and country to dao config.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_serializer, model_validator

from ..migrations.v2_to_v3 import normalize_config_keys, normalize_v3_config
from ..models.base import DAOConfigBaseModel, FlexEnum, FlexFloat
from ..models.baseload import BaseloadConfig
from ..models.dao import DaoConfig
from ..models.devices.battery import BatteryConfigV3
from ..models.devices.boiler import BoilerConfig
from ..models.devices.ev import EVConfig
from ..models.devices.heating import HeatingConfig
from ..models.devices.machines import MachineConfig
from ..models.devices.solar import SolarConfig
from ..models.grid import GridConfig
from ..models.homeassistant import HomeAssistantConfigV3
from ..models.meteo import MeteoConfig, WeatherConfig
from ..models.notifications import NotificationsConfig
from ..models.pricing import PricingConfig
from ..models.report import ReportConfig
from ..models.scheduler import SchedulerConfig
from ..models.tibber import TibberConfig


class OptimizeConfig(BaseModel):
    model_config = ConfigDict(
        extra="allow",
        populate_by_name=True,
        loc_by_alias=False,
        json_schema_extra={"x-ui-group": "Optimization", "x-ui-section": "Optimization"},
    )

    interval: Literal["1hour", "15min"] = Field(
        default="1hour",
        description="Optimization interval in minutes",
        json_schema_extra={
            "x-ui-group": "Optimization",
            "x-ui-section": "Optimization",
            "x-help": "Time interval for optimization calculations. '1hour' for hourly optimization, '15min' for quarter-hourly optimization (more detailed, higher computation).",
            "x-docs-url": "https://github.com/corneel72/day-ahead/wiki/Optimization",
            "x-order": 1,
        },
    )
    strategy: FlexEnum = Field(
        default=FlexEnum(
            value="minimize cost", enum_values=["minimize cost", "minimize consumption"]
        ),
        description="Optimization strategy (or HA entity ID returning the strategy string)",
        json_schema_extra={
            "x-ui-group": "Optimization",
            "x-ui-section": "Optimization",
            "x-order": 2,
            "x-validation-hint": "'minimize cost' or 'minimize consumption', or HA entity ID",
            "x-ui-widget-filter": "input_select,select,sensor",
        },
    )
    max_gap: FlexFloat = Field(
        default=FlexFloat(value=0.005),
        alias="max gap",
        description="Maximum MIP gap (absolute) for the optimizer",
        json_schema_extra={
            "x-help": "Maximum acceptable absolute gap for the MIP solver. Smaller values give more accurate results but take longer. Valid range: 0.00001–1.0. Default 0.005 euro.",
            "x-unit": "euro",
            "x-validation-hint": "Must be > 0",
            "x-gt": 0,
            "x-ui-group": "Optimization",
            "x-ui-section": "Optimization",
            "x-order": 3,
        },
    )
    consumption_weight: FlexFloat = Field(
        default=FlexFloat(value=10.0),
        description="Weight per kWh of grid import for the 'minimize consumption' strategy",
        json_schema_extra={
            "x-help": "Higher values favor reducing grid import. Zero minimizes cost. The weight affects only the optimization objective.",
            "x-unit": "euro/kWh",
            "x-validation-hint": "0-100, or HA entity ID",
            "x-ui-group": "Optimization",
            "x-ui-section": "Optimization",
            "x-order": 4,
            "x-ui-widget-filter": "input_number,number,sensor",
        },
    )


class ConfigurationV3(DAOConfigBaseModel):
    """
    Configuration schema version 3.

    Changes from v2:
    - Clean start: does not inherit older version classes.
    - Timezone and country moved to DAO config.
    - Force underscore in config keys: all keys use underscores instead of spaces.
    - Daily battery power limits use time windows.
    """

    model_config = ConfigDict(
        extra="allow",
        populate_by_name=True,
        loc_by_alias=False,
    )

    # Version
    config_version: Literal[3] = 3

    # Core settings
    dao: DaoConfig = Field(default_factory=DaoConfig, description="Day Ahead Optimizer settings")
    homeassistant: HomeAssistantConfigV3 = Field(
        default_factory=HomeAssistantConfigV3, description="Home Assistant connection settings"
    )
    baseload: BaseloadConfig = Field(
        default_factory=BaseloadConfig, description="Baseload settings"
    )
    meteo: MeteoConfig = Field(
        default_factory=MeteoConfig, description="Meteo forecast settings"
    )
    optimize: OptimizeConfig = Field(
        default_factory=OptimizeConfig, description="Optimization settings"
    )

    # Pricing
    prices: PricingConfig = Field(
        description="Day-ahead pricing and tariff configuration"
    )

    # User Interface / Notifications
    notifications: NotificationsConfig = Field(
        default_factory=NotificationsConfig, description="Notification settings"
    )

    # Infrastructure
    grid: GridConfig = Field(
        default_factory=GridConfig,
        description="Grid connection settings",
        json_schema_extra={"x-ui-section": "Grid"},
    )

    # Devices (required arrays)
    battery: list[BatteryConfigV3] = Field(
        default_factory=list,
        description="Battery configurations",
        json_schema_extra={"x-ui-section": "Batteries"},
    )
    solar: list[SolarConfig] = Field(
        default_factory=list,
        description="Solar panel configurations",
        json_schema_extra={"x-ui-section": "Solar Panels"},
    )
    electric_vehicle: list[EVConfig] = Field(
        default_factory=list,
        alias="electric vehicle",
        description="Electric vehicle configurations",
        json_schema_extra={"x-ui-section": "Vehicles"},
    )
    machines: list[MachineConfig] = Field(
        default_factory=list,
        description="Appliance/machine configurations",
        json_schema_extra={"x-ui-section": "Machines"},
    )

    # Optional devices
    boiler: BoilerConfig | None = Field(
        default=None, description="Hot water boiler configuration"
    )
    heating: HeatingConfig | None = Field(
        default=None, description="Heating system / heat pump configuration"
    )

    # Optional integrations
    tibber: TibberConfig | None = Field(
        default=None, description="Tibber API integration"
    )

    # Reporting & Scheduling
    report: ReportConfig = Field(
        default_factory=ReportConfig, description="Reporting entity configuration"
    )
    scheduler: SchedulerConfig = Field(
        default_factory=SchedulerConfig, description="Task scheduler configuration"
    )

    @property
    def meteo_history_source(self) -> str:
        return self.meteo.history_source or "knmi"

    @property
    def weather(self) -> MeteoConfig:
        return self.meteo

    @weather.setter
    def weather(self, value: MeteoConfig) -> None:
        self.meteo = value

    @property
    def time_zone(self) -> str | None:
        return self.dao.time_zone

    @time_zone.setter
    def time_zone(self, value: str | None) -> None:
        self.dao.time_zone = value

    @property
    def country(self) -> str | None:
        return self.dao.country

    @country.setter
    def country(self, value: str | None) -> None:
        self.dao.country = value

    @model_validator(mode="before")
    @classmethod
    def normalize_keys(cls, value):
        return normalize_v3_config(value) if isinstance(value, dict) else value

    @model_serializer(mode="wrap")
    def serialize_keys(self, handler):
        return normalize_config_keys(handler(self), ConfigurationV3)

    @classmethod
    def model_json_schema(cls, *args, **kwargs):
        kwargs["by_alias"] = False
        schema = super().model_json_schema(*args, **kwargs)

        def fix_keywords(s):
            if isinstance(s, dict):
                if "properties" in s and "from_date" in s["properties"]:
                    s["properties"]["from"] = s["properties"].pop("from_date")
                if "required" in s and "from_date" in s["required"]:
                    s["required"] = [k if k != "from_date" else "from" for k in s["required"]]
                for v in s.values():
                    fix_keywords(v)
            elif isinstance(s, list):
                for item in s:
                    fix_keywords(item)

        fix_keywords(schema)
        return schema


__all__ = [
    "ConfigurationV3",
    "MeteoConfig",
    "OptimizeConfig",
    "WeatherConfig",
]
