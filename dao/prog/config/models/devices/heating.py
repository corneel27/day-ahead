"""
Heating system / heat pump configuration models.
"""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..base import CopTemperaturePoint, EntityId, FlexFloat
from ..historical_measurement import HistoricalMeasurement
from ..phase import PhaseConnection


class HeatingStage(BaseModel):
    """Single heating stage with power and COP."""

    max_power: float = Field(
        alias="max_power",
        ge=0,
        description="Maximum power in watts for this stage",
        json_schema_extra={
            "x-help": "Maximum electrical power consumption for this heating stage in watts. Heat pumps often have multiple stages (e.g., compressor speeds).",
            "x-unit": "W",
            "x-ui-step": 100,
            "x-validation-hint": "Must be >= 0, stages must be sorted ascending",
        },
    )
    cop: float = Field(
        gt=0,
        description="Coefficient of Performance at this power level",
        json_schema_extra={
            "x-help": "Coefficient of Performance (COP) at this power level. COP = heat_output / electrical_input. Typical values: 3.0-5.0 (3-5x more heat than electricity used).",
            "x-unit": "ratio",
            "x-ui-step": 0.1,
            "x-validation-hint": "Must be > 0, typically 2.5-5.5",
        },
    )

    model_config = ConfigDict(
        extra="allow",
        populate_by_name=True,
        loc_by_alias=False,
        json_schema_extra={
            "x-help": "Define heat pump performance curve by power stages and corresponding COP values. Multiple stages allow accurate modeling of variable-speed compressors.",
        },
    )


class HeatingDisabled(BaseModel):
    """Heating system disabled — only heater_present is required."""

    heater_present: Literal[False] = Field(
        default=False,
        alias="heater present",
        description="Whether heating system is present/enabled",
        json_schema_extra={
            "x-help": "Set to false to disable heating system optimization entirely. No other fields are required.",
        },
    )

    model_config = ConfigDict(
        extra="allow",
        populate_by_name=True,
        loc_by_alias=False,
        json_schema_extra={
            "x-ui-group": "Heating",
            "x-icon": "heat-pump",
            "x-order": 4,
        },
    )


class HeatingEnabled(BaseModel):
    """Heating system enabled — all operational fields required."""

    heater_present: Literal[True] = Field(
        default=True,
        alias="heater present",
        description="Whether heating system is present/enabled",
        json_schema_extra={
            "x-help": "Enable heating system optimization. Set to true to include heat pump in optimization, false to disable.",
        },
    )
    historical_measurement: HistoricalMeasurement | None = Field(
        default=None,
        description="Optional historical AC measurement",
        json_schema_extra={
            "x-ui-section": "Phase Connection",
            "x-help": "Historical device measurements for calculated phase baseload. "
                      "Use either a total sensor with known phase allocation or "
                      "individual phase sensors. Configure only physical AC flows; "
                      "do not include internal DC flows or overlapping meters.",
        },
    )

    phase_connection: PhaseConnection | None = Field(
        default=None,
        description='Optional physical AC connection for phase planning',
        json_schema_extra={
            'x-ui-section': 'Phase Connection',
            'x-help': 'Configure the electrical connection of the heat pump. Existing electrical power settings determine modeled current. Configure the connection here to include space heating in phase planning. A shared DHW boiler can inherit this connection; both mappings must agree if supplied. Without a mapping, the device is not individually included in the grid phase balance.',
        },
    )

    entity_hp_enabled: EntityId | None = Field(
        default=None,
        alias="entity hp enabled",
        description="HA binary sensor for heat pump enabled status",
        json_schema_extra={
            "x-help": "Home Assistant binary sensor indicating if heat pump is enabled and operational. System will only optimize when enabled.",
            "x-ui-widget-filter": "binary_sensor",
        },
    )
    degree_days_factor: FlexFloat = Field(
        default=FlexFloat(value=1.0),
        alias="degree days factor",
        description="Degree days factor for heat demand calculation",
        json_schema_extra={
            "x-help": "Multiplier for degree-day heat demand calculation. Adjust based on building insulation and heat loss. Higher = more heat needed. Typical: 0.5-2.0.",
            "x-unit": "factor",
            "x-ui-step": 0.01,
            "x-validation-hint": "Must be > 0, typically 0.5-10.0",
        },
    )
    degree_days_base_temperature: float = Field(
        default=16.0,
        ge=0.0,
        le=30.0,
        description="Base temperature (heating limit) for degree days",
        json_schema_extra={
            "x-help": "Average daily outdoor temperature in °C at and above which no heating is needed (the heating limit). "
            "Heat demand is calculated from the degree days below this temperature: "
            "(base temperature - average outdoor temperature) per day. "
            "Raise it if your heating starts at a higher outdoor temperature, lower it for a well-insulated house. "
            "Default: 16 °C.",
            "x-unit": "°C",
            "x-ui-step": 0.1,
            "x-validation-hint": "Between 0 and 30, typically 15-18",
        },
    )
    adjustment: Literal["on/off", "power", "heating curve"] = Field(
        default="power",
        description="Adjustment mode",
        json_schema_extra={
            "x-help": "Heat pump control mode: 'on/off' = simple binary control, 'power' = variable power control, 'heating curve' = adjust heating curve based on weather.",
        },
    )
    stages: list[HeatingStage] = Field(
        default=[],
        description="Heating power/COP stages",
        json_schema_extra={
            "x-help": "Power and efficiency stages for heat pump. "
            "Required (at least 1) when adjustment is 'power' or 'heating curve'. "
            "Multiple stages model variable-speed compressors. "
            "Must be sorted by power ascending. "
            "When a 0 W stage is missed this is supplied by the program.",
            "x-validation-hint": "Required for 'power' and 'heating curve' adjustment; must be sorted by max_power",
        },
    )
    cop_temperature_curve: list[CopTemperaturePoint] = Field(
        default=[],
        description="COP factor per outdoor temperature",
        json_schema_extra={
            "x-help": "How the COP changes with the outdoor temperature. "
            "Each point gives a factor on all stage COPs at an outdoor temperature; "
            "between points the factor is interpolated linearly, outside them the nearest point's factor is used. "
            "The stage COPs are then the COPs at the temperature where the factor is 1.0 (e.g. 7 °C). "
            "For every interval the factor at the forecast temperature (meteo) is used, "
            "so the heat pump is planned in the warmer hours when the higher COP outweighs the price. "
            "Empty: the stage COPs are used for every temperature.",
            "x-validation-hint": "Sorted by temperature (ascending), factors > 0",
        },
    )
    entity_adjust_heating_curve: EntityId | None = Field(
        default=None,
        alias="entity adjust heating curve",
        description="HA entity to adjust heating curve",
        json_schema_extra={
            "x-help": "Used to adjust heating curve. Used when adjustment mode is 'heating curve'. Controls water temperature based on outdoor temperature.",
            "x-ui-widget-filter": "number,input_number",
        },
    )
    adjustment_factor: float | None = Field(
        default=None,
        alias="adjustment factor",
        description="Factor for heating curve adjustment",
        json_schema_extra={
            "x-help": "Multiplier for heating curve adjustments. Higher values = more aggressive adjustments. Typical: 0.5-2.0.",
            "x-unit": "factor",
            "x-ui-step": 0.01,
            "x-validation-hint": "Typically 0.5-2.0 if specified",
        },
    )
    min_run_length: int = Field(
        default=1,
        alias="min run length",
        ge=1,
        description="Minimum run length in time intervals",
        json_schema_extra={
            "x-help": "Minimum number of consecutive time intervals heat pump must run once started. Prevents excessive on/off cycling which reduces efficiency and equipment life. Typical: 2-4 intervals (2-4 hours).",
            "x-unit": "intervals",
            "x-validation-hint": "Must be >= 1, typically 2-4 for 1h intervals",
        },
    )
    entity_heat_produced: EntityId | None = Field(
        default=None,
        alias="entity hp heat produced",
        description="HA entity for heat produced",
        json_schema_extra={
            "x-help": "Home Assistant sensor showing total heat energy produced. Used for monitoring and validation.",
            "x-unit": "kWh",
            "x-ui-widget-filter": "sensor",
        },
    )
    entity_hp_heat_demand: EntityId | None = Field(
        default=None,
        alias="entity hp heat demand",
        description="HA entity for heat demand",
        json_schema_extra={
            "x-help": "Home Assistant sensor showing current heat demand. Can be used instead of degree-day calculation for more accurate demand forecasting.",
            "x-unit": "W",
            "x-ui-widget-filter": "sensor",
        },
    )
    entity_avg_outside_temp: EntityId | None = Field(
        default=None,
        alias="entity avg outside temp",
        description="HA entity for average temperature",
        json_schema_extra={
            "x-help": "Home Assistant sensor for outdoor average temperature. Used when working with adjustment = on/off.",
            "x-unit": "°C",
            "x-ui-widget-filter": "sensor",
        },
    )
    entity_hp_cop: EntityId | None = Field(
        default=None,
        alias="entity hp cop",
        description="HA entity for heat pump COP",
        json_schema_extra={
            "x-help": "Current COP, used for monitoring or to override stage-based COP calculations.",
            "x-unit": "ratio",
            "x-ui-widget-filter": "sensor",
        },
    )
    entity_hp_power: EntityId | None = Field(
        default=None,
        alias="entity hp power",
        description="HA entity for heat pump power",
        json_schema_extra={
            "x-help": "Home Assistant sensor showing current electrical power consumption. Used for monitoring and validation.",
            "x-unit": "kW",
            "x-ui-widget-filter": "sensor",
        },
    )
    entity_hp_switch: EntityId | None = Field(
        default=None,
        alias="entity hp switch",
        description="HA entity to control heat pump on/off",
        json_schema_extra={
            "x-help": "Home Assistant switch to control heat pump on/off. Used by scheduler to execute optimized heating schedule.",
            "x-ui-widget-filter": "switch,input_boolean",
        },
    )

    model_config = ConfigDict(
        extra="allow",
        populate_by_name=True,
        loc_by_alias=False,
        json_schema_extra={
            "title": "HeatingConfig",
            "x-ui-group": "Heating",
            "x-icon": "heat-pump",
            "x-order": 4,
            "x-help": """# Heat Pump Configuration

Optimize heat pump operation based on electricity prices, heat demand, and weather conditions.

## Key Concepts

### COP (Coefficient of Performance)
Ratio of heat output to electrical input. Higher is better:
- COP 3.0 = 3 kW heat from 1 kW electricity (300% efficient)
- COP 4.0 = 4 kW heat from 1 kW electricity (400% efficient)
- Varies with outdoor temperature and power level

### Adjustment Modes
- **on/off**: Simple binary control (least flexible)
- **power**: Variable power control (recommended for variable-speed pumps)
- **heating curve**: Adjust water temperature based on outdoor temp (most advanced)

### Stages
Define power levels and corresponding COP values:
- Single stage: Fixed power heat pump
- Multiple stages: Variable-speed compressor with better efficiency
- Must be sorted by power (ascending)

## Tips
- Use degree_days_factor to calibrate heat demand for your building
- Set min_run_length to prevent excessive cycling (2-4h typical)
- Higher COP = cheaper heating, maximize runtime during high-COP conditions
- Consider solar production when scheduling heating loads
""",
            "x-docs-url": "https://github.com/corneel27/day-ahead/wiki/Heating-Configuration",
        },
    )

    @model_validator(mode="after")
    def validate_stages(self) -> "HeatingEnabled":
        """Validate stages: required for 'power' adjustment, must be sorted, and get a zero-power sentinel.
        The COP temperature curve must be sorted by temperature."""
        temperatures = [point.temperature for point in self.cop_temperature_curve]
        if len(set(temperatures)) != len(temperatures) or temperatures != sorted(
            temperatures
        ):
            raise ValueError(
                "cop_temperature_curve must be sorted by temperature (ascending), without duplicates"
            )
        if len(self.stages) == 0:
            if self.adjustment in ("power", "heating curve"):
                raise ValueError(
                    f"At least one stage is required when adjustment is '{self.adjustment}'"
                )
            return self
        powers = [stage.max_power for stage in self.stages]
        if powers != sorted(powers):
            raise ValueError("Heating stages must be sorted by max_power (ascending)")
        if self.stages[0].max_power != 0.0:
            # Prepend a zero-power sentinel so interpolation always has a lower
            # bound of 0 W — the heat pump is fully off at power=0, cop=8 (unused).
            self.stages = [HeatingStage(max_power=0.0, cop=8.0)] + self.stages
        return self


# Discriminated union: routes on heater_present (Literal[True] → HeatingEnabled,
# Literal[False] → HeatingDisabled). Pydantic generates oneOf + const in JSON Schema.
HeatingConfig = Annotated[
    HeatingEnabled | HeatingDisabled,
    Field(discriminator="heater_present"),
]
