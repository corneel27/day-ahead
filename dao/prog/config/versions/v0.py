"""
Version 0 configuration model (root).

This is the main configuration model that ties all sub-models together.
Version 0 represents the initial Pydantic migration - unversioned configs
get migrated to this version with no format changes.
"""

from typing import Literal

from pydantic import ConfigDict, Field, ValidationInfo, field_validator, model_validator

from ..models.base import DAOConfigBaseModel, FlexEnum, FlexFloat, SecretStr
from ..models.dashboard import DashboardConfig
from ..models.database import DatabaseConfig, HADatabaseConfig
from ..models.devices.battery import BatteryConfig
from ..models.devices.boiler import BoilerConfig
from ..models.devices.charger import (
    ChargerConfig,
    ChargerGroupConfig,
    validate_charger_references,
)
from ..models.devices.ev import EVConfig
from ..models.devices.heating import HeatingConfig
from ..models.devices.machines import MachineConfig
from ..models.devices.solar import LegacySolarConfig
from ..models.graphics import GraphicsConfig
from ..models.grid import GridConfig
from ..models.history import HistoryConfig
from ..models.homeassistant import HomeAssistantConfig
from ..models.notifications import NotificationsConfig
from ..models.pricing import PricingConfigV0
from ..models.report import ReportConfig
from ..models.scheduler import SchedulerConfig
from ..models.tibber import TibberConfig
from ..models.xgboost import XGBoostConfig


class ConfigurationV0(DAOConfigBaseModel):
    """
    Day Ahead Optimizer Configuration - Version 0.

    This is the root configuration model that encompasses all settings.
    """

    # Version
    config_version: Literal[0] = 0

    # Connection
    homeassistant: HomeAssistantConfig = Field(
        default_factory=lambda: HomeAssistantConfig(),
        description="Home Assistant connection settings",
    )

    # Databases
    database_ha: HADatabaseConfig = Field(
        default_factory=HADatabaseConfig,
        alias="database ha",
        description="Home Assistant database connection",
    )
    database_da: DatabaseConfig = Field(
        default_factory=DatabaseConfig,
        alias="database da",
        description="Day Ahead optimization database connection",
    )

    time_zone: str | None = Field(
        default=None,
        alias="time_zone",
        description="Timezone (auto-fetched from HA if not set)",
        json_schema_extra={"x-ui-group": "DAO", "x-placeholder": "Fetched from HA"},
    )
    country: str | None = Field(
        default=None,
        description="Country code (auto-fetched from HA if not set)",
        json_schema_extra={"x-ui-group": "DAO", "x-placeholder": "Fetched from HA"},
    )

    # Meteoserver
    meteo_forecast_source: Literal["meteoserver", "openmeteo"] = Field(
        default="meteoserver",
        description="where do you get the forecast meteodata from: 'meteoserver' (default) or 'openmeteo'",
        json_schema_extra={
            "x-ui-group": "DAO",
            "x-help": "For Meteoserver you need an API access key (fill in at 'meteoserver_key'), "
                      "you have max 500 requests free each month"
                      "Openmeteo is total free (non commercial) with practical no limitations",
            "x-validation-hint": "Use !secret for API keys",
        },
    )

    meteo_history_source: Literal["knmi", "openmeteo"] = Field(
        default="knmi",
        description="where do you get the history meteodata from: 'knmi' (default) or 'openmeteo'",
        json_schema_extra={
            "x-ui-group": "DAO",
            "x-help": "Both source are free (non commercial) , with no practical limits",
            "x-validation-hint": "Use !secret for API keys",
        },
    )

    meteoserver_key: SecretStr | None = Field(
        default=None,
        validate_default=True,
        alias="meteoserver-key",
        description="Meteoserver API key (can use !secret)",
        json_schema_extra={
            "x-ui-group": "DAO",
            "x-help": "Meteoserver API access key. Get from Meteoserver.nl account. "
                      "Use !secret for security. Required for weather forecasts.",
        },
    )

    meteoserver_model: Literal["harmonie", "gfs"] = Field(
        default="harmonie",
        alias="meteoserver-model",
        description="Meteoserver model",
        json_schema_extra={"x-ui-group": "DAO"},
    )

    meteoserver_attemps: int | None = Field(
        default=2,
        alias="meteoserver-attemps",
        ge=1,
        description="Number of meteoserver fetch attempts",
        json_schema_extra={"x-ui-group": "DAO"},
    )

    # Pricing
    prices: PricingConfigV0 | None = Field(
        default=None, description="Day-ahead pricing and tariff configuration"
    )

    # General settings
    logging_level: Literal["debug", "info", "warning", "error"] = Field(
        default="info",
        alias="logging level",
        description="Logging level",
        json_schema_extra={"x-ui-group": "DAO"},
    )
    protocol_api: Literal["http", "https"] | None = Field(
        default=None,
        alias="protocol api",
        description="API protocol",
        json_schema_extra={"x-ui-group": "Integration"},
    )

    # Baseload
    use_calc_baseload: bool = Field(
        default=False,
        alias="use_calc_baseload",
        description="Whether to calculate baseload automatically",
        json_schema_extra={
            "x-ui-group": "DAO",
            "x-order": 101,
        },
    )
    baseload_calc_periode: int = Field(
        default=56,
        alias="baseload calc periode",
        ge=1,
        description="Period in days for baseload calculation",
        json_schema_extra={
            "x-ui-group": "DAO",
            "x-order": 102,
            "x-ui-rules": {
                "effect": "SHOW",
                "condition": {
                    "scope": "#/properties/use_calc_baseload",
                    "schema": {"enum": [True]},
                },
            },
        },
    )
    baseload: list[float] | None = Field(
        default=None,
        min_length=24,
        max_length=24,
        description="Baseload power consumption (kWh) - 24 hourly values",
        json_schema_extra={
            "x-ui-group": "DAO",
            "x-order": 103,
            "x-help": "Baseload power consumption in kWh for each hour of the day (24 values). Leave empty to use calculated baseload.",
            "x-ui-rules": {
                "effect": "HIDE",
                "condition": {
                    "scope": "#/properties/use_calc_baseload",
                    "schema": {"enum": [True]},
                },
            },
        },
    )

    # Graphics
    graphical_backend: str = Field(
        default="",
        alias="graphical backend",
        description="Matplotlib graphical backend",
        json_schema_extra={
            "x-ui-group": "Reporting",
            "x-validation-hint": "Leave empty for auto-detect, use 'Agg' for headless",
        },
    )
    graphics: GraphicsConfig = Field(
        default_factory=GraphicsConfig,
        description="Graphics and visualization settings",
    )

    # Optimization
    interval: Literal["1hour", "15min"] = Field(
        default="1hour",
        description="Optimization interval in minutes",
        json_schema_extra={
            "x-ui-group": "DAO",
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
            "x-ui-group": "DAO",
            "x-order": 2,
            "x-validation-hint": "'minimize cost' or 'minimize consumption'",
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
            "x-gt": 0,
            "x-ui-group": "DAO",
            "x-order": 3,
        },
    )
    consumption_weight: FlexFloat = Field(
        default=FlexFloat(value=10.0),
        alias="consumption weight",
        description=(
            "Weight per kWh of grid consumption for strategy 'minimize consumption' "
            "(or HA entity ID returning the weight)"
        ),
        json_schema_extra={
            "x-help": (
                "Only used with strategy 'minimize consumption'. The amount in euro per kWh "
                "you are willing to give up to avoid consumption from the grid: the "
                "optimizer only takes extra energy from the grid when that gains more than "
                "this per kWh. The weight is for the optimizer only; it is not a cost and "
                "does not appear in costs, profit or reports. 10 (default): first as little "
                "grid consumption as possible, then the lowest cost. 1: takes a little more "
                "from the grid to avoid the penalty for a low battery or EV level. "
                "0.05-0.5: partial, still trades when it pays well. 0: the same as "
                "'minimize cost'. Valid range: 0-100."
            ),
            "x-unit": "euro/kWh",
            "x-validation-hint": "0-100",
            "x-ui-group": "DAO",
            "x-order": 4,
            "x-ui-widget-filter": "input_number,number,sensor",
        },
    )

    # User Interface
    notifications: NotificationsConfig = Field(
        default_factory=NotificationsConfig, description="Notification settings"
    )

    # Infrastructure
    grid: GridConfig = Field(
        default_factory=GridConfig,
        description="Grid connection settings",
    )
    history: HistoryConfig = Field(
        default_factory=HistoryConfig, description="History retention settings"
    )
    dashboard: DashboardConfig = Field(
        default_factory=DashboardConfig, description="Dashboard web UI settings"
    )

    # Devices (required arrays)
    battery: list[BatteryConfig] = Field(
        default_factory=list,
        description="Battery configurations",
    )
    solar: list[LegacySolarConfig] = Field(
        default_factory=list,
        description="Solar panel configurations",
    )
    electric_vehicle: list[EVConfig] = Field(
        default_factory=list,
        alias="electric vehicle",
        description="Electric vehicle configurations",
    )
    chargers: list[ChargerConfig] = Field(
        default_factory=list,
        description='Optional physical EV chargers',
        json_schema_extra={
            'x-ui-section': 'Chargers',
            'x-help': 'Configure each physical charger independently of the EV, including its current limit, fixed phase mapping and optional shared group. Link an EV by setting its charger field.',
        },
    )
    charger_groups: list[ChargerGroupConfig] = Field(
        default_factory=list,
        description='Optional shared EV charging current limits',
        json_schema_extra={
            'x-ui-section': 'Charger Groups',
            'x-help': 'Define independent groups of chargers with a shared current limit per physical grid phase. Group constraints and individual charger limits are applied even when grid.phase_limits is omitted.',
        },
    )
    machines: list[MachineConfig] = Field(
        default_factory=list,
        description="Appliance/machine configurations",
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
    xgboost: XGBoostConfig = Field(
        default_factory=XGBoostConfig,
        description="XGBoost solar-production predictor settings",
    )

    # Reporting & Scheduling
    report: ReportConfig = Field(
        default_factory=ReportConfig, description="Reporting entity configuration"
    )
    scheduler: SchedulerConfig = Field(
        default_factory=SchedulerConfig, description="Task scheduler configuration"
    )

    model_config = ConfigDict(
        extra="allow",  # Preserve unknown keys
        populate_by_name=True,  # Allow both snake_case and aliases
        loc_by_alias=False,
    )

    @field_validator("meteoserver_key", mode="after")
    @classmethod
    def validate_meteoserver_key(cls, v:str, info: ValidationInfo)-> str:
        # Ensure meteoserver_key is present when source is meteoserver
        if info.data.get("meteo_forecast_source") == "meteoserver" and v is None:
            raise ValueError("When using meteoserver, you need to specify meteoserver_key")
        else:
            return v

    @model_validator(mode="after")
    def validate_charger_and_group_references(self):
        validate_charger_references(self.chargers, self.charger_groups, self.electric_vehicle)
        return self
