"""
Reporting configuration models.
"""


from pydantic import BaseModel, ConfigDict, Field, field_validator

from .base import EntityId


class ReportConfig(BaseModel):
    """Reporting and sensor entity configuration."""

    entities_grid_consumption: list[EntityId] = Field(
        default_factory=list,
        alias="entities grid consumption",
        description="HA entities for grid consumption",
        json_schema_extra={
            "x-help": "Measures grid import for comparison with the optimized schedule.",
            "x-unit": "kWh",
            "x-ui-section": "General",
            "x-ui-widget-filter": "sensor",
        },
    )
    entities_grid_production: list[EntityId] = Field(
        default_factory=list,
        alias="entities grid production",
        description="HA entities for grid production",
        json_schema_extra={
            "x-help": "Measures grid export for reporting and solar surplus calculations.",
            "x-unit": "kWh",
            "x-ui-section": "General",
            "x-ui-widget-filter": "sensor",
        },
    )
    entities_solar_production_ac: list[EntityId] = Field(
        default_factory=list,
        alias="entities solar production ac",
        description="HA entities for AC solar production",
        json_schema_extra={
            "x-help": "Measures solar production on the AC side of the inverter, separately from DC-coupled solar.",
            "x-unit": "kWh",
            "x-ui-section": "General",
            "x-ui-widget-filter": "sensor",
        },
    )
    entities_solar_production_dc: list[EntityId] = Field(
        default_factory=list,
        alias="entities solar production dc",
        description="HA entities for DC solar production",
        json_schema_extra={
            "x-help": "Measures solar production on the battery's DC bus, before the inverter.",
            "x-unit": "kWh",
            "x-ui-section": "General",
            "x-ui-widget-filter": "sensor",
        },
    )
    entities_ev_consumption: list[EntityId] = Field(
        default_factory=list,
        alias="entities ev consumption",
        description="HA entities for EV consumption",
        json_schema_extra={
            "x-help": "Measures EV charging energy for reporting and cost allocation.",
            "x-unit": "kWh",
            "x-ui-section": "General",
            "x-ui-widget-filter": "sensor",
        },
    )
    entities_wp_consumption: list[EntityId] = Field(
        default_factory=list,
        alias="entities wp consumption",
        description="HA entities for heat pump (warmtepomp) consumption",
        json_schema_extra={
            "x-help": "Measures heat pump energy for reporting and COP calculations.",
            "x-unit": "kWh",
            "x-ui-section": "General",
            "x-ui-widget-filter": "sensor",
        },
    )
    entities_boiler_consumption: list[EntityId] = Field(
        default_factory=list,
        alias="entities boiler consumption",
        description="HA entities for boiler consumption",
        json_schema_extra={
            "x-help": "Measures energy used to heat water.",
            "x-unit": "kWh",
            "x-ui-section": "General",
            "x-ui-widget-filter": "sensor",
        },
    )
    entities_battery_consumption: list[EntityId] = Field(
        default_factory=list,
        alias="entities battery consumption",
        description="HA entities for battery consumption",
        json_schema_extra={
            "x-help": "Measures battery charging energy for efficiency and cycling cost calculations.",
            "x-unit": "kWh",
            "x-ui-section": "General",
            "x-ui-widget-filter": "sensor",
        },
    )
    entities_battery_production: list[EntityId] = Field(
        default_factory=list,
        alias="entities battery production",
        description="HA entities for battery production",
        json_schema_extra={
            "x-help": "Measures battery discharge energy for efficiency and round-trip calculations.",
            "x-unit": "kWh",
            "x-ui-section": "General",
            "x-ui-widget-filter": "sensor",
        },
    )
    entities_machine_consumption: list[EntityId] = Field(
        default_factory=list,
        alias="entities machine consumption",
        description="HA entities for machine consumption",
        json_schema_extra={
            "x-help": "Measures appliance energy, such as washing machine or dishwasher consumption.",
            "x-unit": "kWh",
            "x-ui-section": "General",
            "x-ui-widget-filter": "sensor",
        },
    )
    co2_intensity_sensor: list[EntityId] | EntityId | None = Field(
        default=[],
        alias="entity co2-intensity",
        description="HA entity for CO2 intensity",
        json_schema_extra={
            "x-help": "Used to calculate the carbon footprint of electricity consumption in gCO2/kWh.",
            "x-unit": "gCO2/kWh",
            "x-ui-section": "General",
            "x-ui-widget-filter": "sensor",
        },
    )

    @field_validator("co2_intensity_sensor", mode="before")
    @classmethod
    def empty_co2_sensor_is_unset(cls, value):
        return None if value == "" else value

    sensors: dict | None = Field(
        default=None,
        description="Additional sensors configuration",
        json_schema_extra={
            "x-help": "Additional custom sensor configurations. Advanced use for extending reporting capabilities beyond standard entities.",
            "x-ui-section": "General",
        },
    )

    model_config = ConfigDict(
        extra="allow",
        populate_by_name=True,
        loc_by_alias=False,
        json_schema_extra={
            "x-ui-group": "Reporting",
            "x-icon": "chart-bar",
            "x-order": 17,
            "x-help": """# Reporting & Sensors Configuration

Configure Home Assistant sensors for comprehensive energy reporting.

## Purpose

Connect actual energy measurements to Day Ahead Optimizer:
- Compare actual vs optimized usage
- Track device-specific consumption
- Calculate efficiency metrics
- Generate cost reports
- Monitor carbon footprint

## Entity Lists

All entity fields accept lists of HA sensors:
```json
"entities_grid_consumption": [
  "sensor.grid_import_meter",
  "sensor.backup_meter"
]
```

## Key Measurements

### Grid
- **Consumption**: Total import from grid
- **Production**: Total export/feed-in to grid

### Solar
- **AC**: After inverter, to AC distribution
- **DC**: Before inverter, directly to battery

### Devices
- **EV**: Charging consumption
- **Heat Pump**: Heating/cooling consumption
- **Boiler**: Hot water heating consumption
- **Battery**: Charge/discharge tracking
- **Machines**: Appliance consumption

## Tips

- Use energy sensors (kWh cumulative)
- Multiple sensors per category are summed
- Essential for accurate cost reporting
- CO2 tracking optional but insightful
- Update when adding new monitoring devices
""",
            "x-docs-url": "https://github.com/corneel27/day-ahead/wiki/Reports",
        },
    )
