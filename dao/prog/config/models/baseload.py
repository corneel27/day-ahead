"""Baseload configuration for v3."""

from pydantic import BaseModel, ConfigDict, Field


class BaseloadConfig(BaseModel):
    calc: bool = Field(default=False, description="Calculate baseload automatically", json_schema_extra={"x-order": 101})
    calc_period_days: int = Field(
        default=56, ge=1, description="Period in days for baseload calculation",
        json_schema_extra={"x-order": 102, "x-ui-rules": {"effect": "SHOW", "condition": {"scope": "#/properties/calc", "schema": {"enum": [True]}}}},
    )
    fixed: list[float] | None = Field(
        default=None, min_length=24, max_length=24,
        description="Baseload power consumption (kWh) - 24 hourly values",
        json_schema_extra={
            "x-order": 103,
            "x-ui-step": 0.01,
            "x-ui-rules": {"effect": "HIDE", "condition": {"scope": "#/properties/calc", "schema": {"enum": [True]}}},
        },
    )
    model_config = ConfigDict(
        extra="allow",
        populate_by_name=True,
        loc_by_alias=False,
        json_schema_extra={
            "x-ui-group": "DAO",
            "x-help": """# Baseload

The baseload represents the average power consumption of devices that are not steerable, or you don't want to steer. Like an oven, fridge and media devices. All these devices do use energy and DAO can optimize better if there is an (accurate) expectation about this load.

The baseload can be statically configured (fixed) where you configure the expected energy use per hour of the day. This is the simple setup and useful for starting with DAO and debugging.

The second option is to let DAO calculate the baseload based on historical data in Home Assistant (must be present!). DAO will then use the values from the report-section to calculate the baseload per hour per day of the week.
        """,
    })
