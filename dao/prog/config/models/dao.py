"""Optimizer infrastructure settings for configuration v3."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .database import DatabaseConfig
from .graphics import GraphicsConfig
from .xgboost import XGBoostConfig


class DaoConfig(BaseModel):

    time_zone: str | None = Field(
        default=None,
        alias="time_zone",
        description="Timezone (auto-fetched from HA if not set)",
        json_schema_extra={"x-placeholder": "Fetched from HA"},
    )
    country: str | None = Field(
        default=None,
        description="Country code (auto-fetched from HA if not set)",
        json_schema_extra={"x-placeholder": "Fetched from HA"},
    )

    log_level: Literal["debug", "info", "warning", "error"] = Field(default="info", description="Verbosity level of the logging")
    dashboard_port: int = Field(default=5000, ge=1024, le=65535, description="Web UI port number")
    keep_history_days: int = Field(default=7, ge=1, description="Number of days to retain historical data", json_schema_extra={"x-unit": "days"})
    db: DatabaseConfig = Field(default_factory=DatabaseConfig, description="Day Ahead optimization database connection")
    graphics: GraphicsConfig = Field(default_factory=GraphicsConfig, description="Graphics and visualization settings")
    xgboost: XGBoostConfig = Field(default_factory=XGBoostConfig, description="XGBoost predictor settings")

    model_config = ConfigDict(extra="allow", populate_by_name=True, loc_by_alias=False, json_schema_extra={"x-ui-group": "DAO"})
