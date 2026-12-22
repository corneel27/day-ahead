"""
Hot water boiler configuration models.
"""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..base import CopTemperaturePoint, EntityId, FlexFloat
from ..historical_measurement import HistoricalMeasurement
from ..phase import PhaseConnection


class BoilerDisabled(BaseModel):
    """Hot water boiler disabled — only boiler_present is required."""

    boiler_present: Literal[False] = Field(
        default=False,
        alias="boiler present",
        description="Whether boiler is present/enabled",
        json_schema_extra={
            "x-help": "Set to false to disable boiler optimization entirely. No other fields are required.",
        },
    )

    model_config = ConfigDict(
        extra="allow",
        populate_by_name=True,
        loc_by_alias=False,
        json_schema_extra={
            "x-ui-group": "Heating",
            "x-icon": "water-boiler",
            "x-order": 5,
        },
    )


class BoilerEnabled(BaseModel):
    """Hot water boiler enabled — all operational fields required."""

    boiler_present: Literal[True] = Field(
        default=True,
        alias="boiler present",
        description="Whether boiler is present/enabled",
        json_schema_extra={
            "x-help": "Enable hot water boiler optimization. Set to true to include boiler in optimization, false to disable.",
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
            'x-help': 'Configure the electrical connection of the boiler. For a heat pump shared with space heating, configure its connection under heating. The boiler inherits that connection for DHW when its own mapping is omitted. If both mappings are supplied, they must agree. Without an explicit or inherited mapping, the boiler is not included in the grid phase balance.',
        },
    )

    entity_actual_temp: EntityId = Field(
        alias="entity actual temp.",
        description="HA entity for actual water temperature",
        json_schema_extra={
            "x-help": "Home Assistant sensor showing current hot water temperature in °C. Required for thermal state tracking and heating decisions.",
            "x-unit": "°C",
            "x-ui-widget-filter": "sensor",
        },
    )
    entity_setpoint: EntityId = Field(
        alias="entity setpoint",
        description="HA entity for temperature setpoint",
        json_schema_extra={
            "x-help": "Specifies target water temperature. System will heat water to this temperature. Typical: 55-65°C for domestic hot water.",
            "x-unit": "°C",
            "x-ui-widget-filter": "input_number,number,sensor",
        },
    )
    entity_hysterese: EntityId = Field(
        alias="entity hysterese",
        description="HA entity for temperature hysteresis",
        json_schema_extra={
            "x-help": "Specifies temperature hysteresis in °C. The lower temperature limit is setpoint minus hysteresis. For example, a 60°C setpoint and 5°C hysteresis give a 55°C lower limit; heating may be scheduled earlier when allowed.",
            "x-unit": "°C",
            "x-ui-widget-filter": "input_number,number,sensor",
        },
    )
    entity_enabled: EntityId | None = Field(
        default=None,
        alias="entity boiler enabled",
        description="HA entity for boiler enabled status",
        json_schema_extra={
            "x-help": "Home Assistant binary sensor indicating if boiler is enabled. System will only optimize when boiler is enabled.",
            "x-ui-widget-filter": "binary_sensor",
        },
    )
    entity_instant_start: EntityId | None = Field(
        default=None,
        alias="entity instant start",
        description="HA entity for instant start",
        json_schema_extra={
            "x-help": "Used to trigger immediate boiler heating. Overrides optimized schedule for on-demand hot water.",
            "x-ui-widget-filter": "switch,input_boolean,button",
        },
    )
    cop: FlexFloat = Field(
        default=3.0,
        validate_default=True,
        description="Coefficient of Performance",
        json_schema_extra={
            "x-help": "Coefficient of Performance if using heat pump water heater. For resistive heating element, use 1.0. For heat pump water heater, typically 2.5-4.0.",
            "x-unit": "ratio",
            "x-ui-step": 0.1,
            "x-validation-hint": "Must be > 0, use 1.0 for resistive, 2.5-4.0 for heat pump",
        },
    )
    cop_temperature_curve: list[CopTemperaturePoint] = Field(
        default=[],
        description="COP factor per outdoor temperature",
        json_schema_extra={
            "x-help": "Optional: how the COP changes with the outdoor temperature. "
            "Each point gives a factor on all stage COPs at an outdoor temperature; "
            "between points the factor is interpolated linearly, outside them the nearest point's factor is used. "
            "The stage COPs are then the COPs at the temperature where the factor is 1.0 (e.g. 7 °C). "
            "For every interval the factor at the forecast temperature (meteo) is used, "
            "so the heat pump is planned in the warmer hours when the higher COP outweighs the price. "
            "Empty: the stage COPs are used for every temperature.",
            "x-validation-hint": "Sorted by temperature (ascending), factors > 0",
        },
    )
    cooling_rate: FlexFloat = Field(
        alias="cooling rate",
        description="Cooling rate in degrees per hour",
        json_schema_extra={
            "x-help": "Rate at which water temperature drops when not heating, in °C per hour. Depends on insulation quality. Typical: 0.5-2.0°C/h for well-insulated boilers.",
            "x-unit": "°C/h",
            "x-ui-step": 0.1,
            "x-validation-hint": "Must be >= 0, typically 0.5-2.0°C/h",
        },
    )
    volume: float = Field(
        default=200.0,
        gt=0,
        description="Water volume in liters",
        json_schema_extra={
            "x-help": "Hot water tank volume in liters. Affects thermal inertia and heating time. Typical residential: 100-300 liters.",
            "x-unit": "L",
            "x-ui-step": 10,
            "x-validation-hint": "Must be > 0, typically 100-300L",
        },
    )
    heating_allowed_below: FlexFloat = Field(
        alias="heating allowed below",
        description="Temperature below which heating is allowed",
        json_schema_extra={
            "x-help": "Temperature below which heating may be scheduled. Set it above the lower limit (setpoint minus hysteresis) and at or below the setpoint. The optimizer caps it at the setpoint; if it is at or below the lower limit, it uses the lower limit plus 1°C instead.",
            "x-unit": "°C",
            "x-ui-step": 0.1,
            "x-validation-hint": "Above setpoint minus hysteresis and at or below setpoint",
        },
    )
    elec_power: float = Field(
        default=1000.0,
        alias="elec. power",
        gt=0,
        description="Electrical power in watts",
        json_schema_extra={
            "x-help": "Electrical power consumption of heating element or heat pump compressor in watts. Typical: 1000-3000W for resistive, 400-800W for heat pump water heater.",
            "x-unit": "W",
            "x-ui-step": 100,
            "x-validation-hint": "Must be > 0, typically 1000-3000W",
        },
    )
    activate_service: str | None = Field(
        default=None,
        alias="activate service",
        description="Service type to activate boiler (e.g., 'press', 'switch')",
        json_schema_extra={
            "x-help": "Home Assistant service type to trigger boiler heating. Use 'press' for button entities, 'switch' for switch entities, or custom service names.",
        },
    )
    activate_entity: EntityId | None = Field(
        default=None,
        alias="activate entity",
        description="HA entity to activate boiler",
        json_schema_extra={
            "x-help": "Triggered using activate_service when heating is needed.",
            "x-ui-widget-filter": "button,switch,input_boolean",
        },
    )
    boiler_heated_by_heatpump: bool = Field(
        default=True,
        alias="boiler heated by heatpump",
        description="Whether the boiler is heated by a heat pump",
        json_schema_extra={
            "x-help": "Set to true if the boiler is heated by a heat pump (COP > 1). Set to false for direct electric resistive heating. Affects optimization calculations.",
        },
    )
    switch_entity: EntityId | None = Field(
        default=None,
        alias="switch entity",
        description="HA entity to switch boiler on/off",
        json_schema_extra={
            "x-help": "Home Assistant switch entity to directly control boiler power. Alternative to activate_entity for simple on/off control.",
            "x-ui-widget-filter": "switch,input_boolean",
        },
    )

    @model_validator(mode="after")
    def validate_activate_config(self) -> "BoilerEnabled":
        """
        Ensure that if activate_entity is provided, activate_service must also be provided.
        Ensure that activate_entity or switch_entity is provided
        """
        if self.activate_entity is not None and self.activate_service is None:
            raise ValueError(
                'Boiler must have "activate service" when "activate entity" is configured'
            )
        if self.activate_entity is None and self.switch_entity is None:
            raise ValueError(
                'Boiler must have "activate entity" or "switch entity" to be configured'
            )
        """
        Validate cop-temperature
        The COP temperature curve must be sorted by temperature.
        """
        temperatures = [point.temperature for point in self.cop_temperature_curve]
        if len(set(temperatures)) != len(temperatures) or temperatures != sorted(
                temperatures
        ):
            raise ValueError(
                "cop_temperature_curve must be sorted by temperature (ascending), without duplicates"
            )
        return self

    model_config = ConfigDict(
        extra="allow",
        populate_by_name=True,
        loc_by_alias=False,
        json_schema_extra={
            "title": "BoilerConfig",
            "x-ui-group": "Heating",
            "x-icon": "water-boiler",
            "x-order": 5,
            "x-help": """# Hot Water Boiler Configuration

Optimize hot water heating based on electricity prices, usage patterns, and thermal characteristics.

## How It Works

The system models boiler as a thermal battery:
- Water stores heat energy based on volume and temperature
- Heat is lost over time based on cooling_rate
- System schedules heating during cheap electricity periods
- Ensures hot water availability when needed

## Key Parameters

### Temperature Control
- **setpoint**: Target temperature (typically 55-65°C)
- **hysterese**: Dead band to prevent cycling (typically 3-5°C)
- **heating_allowed_below**: Max temp to start heating

### Physical Properties
- **volume**: Tank size affects how much heat can be stored
- **cooling_rate**: Heat loss rate (better insulation = lower rate)
- **elec_power**: Heating power affects heating duration
- **cop**: Efficiency (1.0 for resistive, 2.5-4.0 for heat pump)

### Activation
- **activate_entity**: Button/switch to trigger heating
- **activate_service**: Service type ('press' or 'switch')

## Tips
- Larger volume = more thermal storage capacity
- Better insulation = lower cooling_rate = more flexibility
- Heat pump water heaters (COP > 1.0) much more efficient than resistive
- Schedule heating during solar production or cheap grid periods
- Instant start available for emergency hot water needs
""",
            "x-docs-url": "https://github.com/corneel27/day-ahead/wiki/Boiler-Configuration",
        },
    )


# Discriminated union: routes on boiler_present (Literal[True] → BoilerEnabled,
# Literal[False] → BoilerDisabled). Pydantic generates oneOf + const in JSON Schema.
BoilerConfig = Annotated[
    BoilerEnabled | BoilerDisabled,
    Field(discriminator="boiler_present"),
]
