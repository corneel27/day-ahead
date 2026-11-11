"""Baseload configuration for v3."""

from pydantic import BaseModel, ConfigDict, Field


class BaseloadConfig(BaseModel):
    calc: bool = Field(default=False, description="Calculate baseload automatically", json_schema_extra={"x-ui-section": "Baseload", "x-order": 101})
    calc_period_days: int = Field(
        default=56, ge=1, description="Period in days for baseload calculation",
        json_schema_extra={"x-ui-section": "Baseload", "x-order": 102, "x-ui-rules": {"effect": "SHOW", "condition": {"scope": "#/properties/calc", "schema": {"enum": [True]}}}},
    )
    fixed: list[float] | None = Field(
        default=None, min_length=24, max_length=24,
        description="Baseload power consumption (kWh) - 24 hourly values",
        json_schema_extra={"x-ui-section": "Baseload", "x-order": 103, "x-ui-rules": {"effect": "HIDE", "condition": {"scope": "#/properties/calc", "schema": {"enum": [True]}}}},
    )
    model_config = ConfigDict(extra="allow", populate_by_name=True, loc_by_alias=False, json_schema_extra={"x-ui-group": "DAO"})
