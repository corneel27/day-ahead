"""
Battery configuration models.
"""


from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, field_validator

from ..base import EntityId, FlexFloat, FlexInt
from .solar import LegacySolarConfig, SolarConfig


class BatteryStage(BaseModel):
    """Single charge/discharge stage with power and efficiency."""

    power: float = Field(
        ge=0,
        description="Power level in Watts",
        json_schema_extra={
            "x-help": "Power level for this charge/discharge stage. Stages define how battery efficiency changes at different power levels.",
            "x-unit": "W",
            "x-ui-section": "Power Configuration",
            "x-validation-hint": "Must be 0 or greater, stages should be sorted by power",
        },
    )
    efficiency: float = Field(
        ge=0,
        le=1,
        description="Efficiency at this power level (0-1)",
        json_schema_extra={
            "x-help": "Energy conversion efficiency at this power level. Value between 0 and 1, where 1 = 100% efficient.",
            "x-unit": "ratio (0-1)",
            "x-ui-section": "Power Configuration",
            "x-validation-hint": "Must be between 0 and 1",
        },
    )

    model_config = ConfigDict(
        extra="allow",
        loc_by_alias=False,
        json_schema_extra={
            "x-help": "Defines power and efficiency at a specific operating point. Multiple stages create a power/efficiency curve.",
            "x-ui-section": "Power Configuration",
        },
    )


class SocPowerLimit(BaseModel):
    """A SOC threshold with a corresponding maximum power limit.

    Used in ``reduce_power_low_soc`` / ``reduce_power_high_soc`` to protect the
    battery by reducing charge/discharge power as SOC approaches its limits.
    Multiple stages define a piecewise-linear power derating curve.
    """

    soc: int = Field(
        ge=0,
        le=100,
        description="SOC threshold in %",
        json_schema_extra={
            "x-help": "State of Charge threshold at which this power limit applies.",
            "x-unit": "%",
            "x-ui-section": "Power Configuration",
            "x-validation-hint": "0–100 %, stages should be sorted by soc",
        },
    )
    power: int = Field(
        ge=0,
        description="Maximum power at this SOC threshold in watts",
        json_schema_extra={
            "x-help": "Maximum charge or discharge power allowed when SOC is at this threshold.",
            "x-unit": "W",
            "x-ui-section": "Power Configuration",
            "x-validation-hint": "Must be >= 0",
        },
    )

    # Runtime-only computed attribute (slope between adjacent stages); not persisted.
    _helling: float = PrivateAttr(default=0.0)

    model_config = ConfigDict(extra="forbid")


class BatteryPowerWindow(BaseModel):
    """A daily limit for AC battery charging and discharging."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True, serialize_by_alias=True)

    from_time: int = Field(
        alias="from", title="From", ge=0, le=2359,
        description="Inclusive start time in 24-hour HHMM format (e.g. 2200)",
    )
    till: int = Field(
        ge=0, le=2400,
        description="Exclusive end time in 24-hour HHMM format (2400 is end of day)",
    )
    power: int = Field(
        ge=0, description="Maximum charge or discharge power in watts",
        json_schema_extra={"x-unit": "W"},
    )

    @field_validator("from_time", "till")
    @classmethod
    def validate_minutes(cls, value: int) -> int:
        if value % 100 > 59:
            raise ValueError("Time must be in HHMM format with minutes from 00 to 59")
        return value

    @classmethod
    def __get_pydantic_json_schema__(cls, core_schema, handler):
        schema = handler.resolve_ref_schema(handler(core_schema))
        if "from_time" in schema["properties"]:
            schema["properties"] = {
                "from" if key == "from_time" else key: prop
                for key, prop in schema["properties"].items()
            }
            schema["required"] = ["from" if key == "from_time" else key for key in schema["required"]]
        return schema

    def overlaps(self, start: int, end: int) -> bool:
        """Check a half-open interval within a day, in minutes since midnight."""
        first = self.from_time // 100 * 60 + self.from_time % 100
        last = self.till // 100 * 60 + self.till % 100
        if first > last:
            return max(first, start) < end or start < min(last, end)
        return max(first, start) < min(last, end)


class BatteryConfig(BaseModel):
    """Battery configuration for optimization."""

    name: str = Field(
        description="Battery name/identifier",
        json_schema_extra={
            "x-help": "Unique name to identify this battery in logs and reports. Use a descriptive name like 'Home Battery' or 'Garage Battery'.",
            "x-ui-section": "Power Configuration",
        },
    )
    entity_actual_level: EntityId = Field(
        alias="entity actual level",
        description="HA entity for current battery SOC",
        json_schema_extra={
            "x-help": "Current state of charge, usually measured by the battery inverter.",
            "x-unit": "%",
            "x-ui-section": "Power Configuration",
            "x-ui-widget-filter": "sensor",
        },
    )
    capacity: float = Field(
        gt=0,
        description="Battery capacity in kWh",
        json_schema_extra={
            "x-help": "Total usable energy storage capacity of your battery. Check your battery specifications. For multiple batteries, sum their capacities.",
            "x-unit": "kWh",
            "x-ui-step": 0.1,
            "x-ui-section": "Power Configuration",
            "x-validation-hint": "Must be greater than 0",
        },
    )
    upper_limit: FlexInt = Field(
        default=FlexInt(value=100),
        alias="upper limit",
        description="Maximum SOC %",
        json_schema_extra={
            "x-help": "The battery will not charge above this state of charge.",
            "x-unit": "%",
            "x-ui-section": "Power Configuration",
            "x-validation-hint": "0-100%, protects battery from overcharge",
        },
    )
    lower_limit: FlexInt = Field(
        default=FlexInt(value=20),
        alias="lower limit",
        description="Minimum SOC %",
        json_schema_extra={
            "x-help": "The battery will not discharge below this state of charge.",
            "x-unit": "%",
            "x-ui-section": "Power Configuration",
            "x-validation-hint": "0-100%, protects battery from deep discharge",
        },
    )
    optimal_lower_level: FlexInt | None = Field(
        default=None,
        alias="optimal lower level",
        description="Optimal lower SOC % for cost optimization",
        json_schema_extra={
            "x-help": "The optimizer prefers this state of charge over the minimum when balancing cost and battery reserve.",
            "x-unit": "%",
            "x-ui-section": "Power Configuration",
            "x-validation-hint": "Should be >= lower_limit",
        },
    )
    penalty_low_soc: float = Field(
        default=0.0025,
        alias="penalty low soc",
        description="Penalty cost per % per hour below optimal lower SOC",
        json_schema_extra={
            "x-help": "Cost in euro per %·hour when SOC stays below optimal lower level. Higher values make the optimizer prioritize keeping SOC above the optimal level. Default 0.0025 euro/%·h.",
            "x-unit": "euro/%·h",
            "x-ui-section": "Power Configuration",
        },
    )
    entity_min_soc_end_opt: EntityId | None = Field(
        default=None,
        alias="entity min soc end opt",
        description="HA entity for minimum SOC at end of optimization period",
        json_schema_extra={
            "x-help": "Minimum battery level at the end of the optimization window; useful for reserving charge overnight.",
            "x-ui-section": "Power Configuration",
            "x-ui-widget-filter": "sensor,input_number",
        },
    )
    entity_max_soc_end_opt: EntityId | None = Field(
        default=None,
        alias="entity max soc end opt",
        description="HA entity for maximum SOC at end of optimization period",
        json_schema_extra={
            "x-help": "Maximum battery level at the end of the optimization window.",
            "x-ui-section": "Power Configuration",
            "x-ui-widget-filter": "sensor,input_number",
        },
    )
    charge_stages: list[BatteryStage] = Field(
        alias="charge stages",
        min_length=1,
        description="Charge power/efficiency curve",
        json_schema_extra={
            "x-help": "Power stages for charging with corresponding efficiencies. "
            "Defines charge curve from AC grid to battery. "
            "At least one stage required. "
            "When a 0 W stage is missed this is supplied by the program.",
            "x-ui-section": "Power Configuration",
            "x-validation-hint": "At least 1 stage required, ordered by power",
        },
    )
    discharge_stages: list[BatteryStage] = Field(
        alias="discharge stages",
        min_length=1,
        description="Discharge power/efficiency curve",
        json_schema_extra={
            "x-help": "Power stages for discharging with corresponding efficiencies. "
            "Defines discharge curve from battery to AC grid. "
            "At least one stage required. "
            "When a 0 W stage is missed this is supplied by the program.",
            "x-ui-section": "Power Configuration",
            "x-validation-hint": "At least 1 stage required, ordered by power",
        },
    )

    # Power reduction
    reduced_hours: dict[str, int] | None = Field(
        default=None,
        alias="reduced hours",
        description="Hour -> max power mapping for reduced power hours",
        json_schema_extra={
            "x-help": "Restrict battery power during specific hours. Example: {'22': 1000, '23': 1000} limits to 1000W from 22:00-23:59. Useful for noise reduction at night.",
            "x-ui-section": "Power Configuration",
            "x-validation-hint": "Keys are hour strings (0-23), values are watts",
        },
    )
    reduce_power_low_soc: list[SocPowerLimit] = Field(
        default_factory=list,
        description="SOC thresholds and power limits for low SOC power reduction",
        json_schema_extra={
            "x-help": "List of SOC/power pairs to reduce battery power at low state of charge. Protects battery by limiting power when nearly empty.",
            "x-ui-section": "Power Configuration",
        },
    )
    reduce_power_high_soc: list[SocPowerLimit] = Field(
        default_factory=list,
        description="SOC thresholds and power limits for high SOC power reduction",
        json_schema_extra={
            "x-help": "List of SOC/power pairs to reduce battery power at high state of charge. Protects battery by limiting power when nearly full.",
            "x-ui-section": "Power Configuration",
        },
    )
    minimum_power: int | None = Field(
        default=0,
        alias="minimum power",
        ge=0,
        description="Minimum power in watts",
        json_schema_extra={
            "x-help": "Minimum power threshold in watts. Operations below this power level will be rounded to zero. Prevents inefficient micro-charging/discharging.",
            "x-unit": "W",
            "x-ui-section": "Power Configuration",
            "x-validation-hint": "Must be >= 0, typically 50-200W",
        },
    )

    # DC/Battery conversion
    dc_to_bat_efficiency: float = Field(
        alias="dc_to_bat efficiency",
        ge=0,
        le=1,
        description="DC to battery efficiency",
        json_schema_extra={
            "x-help": "Efficiency of DC-coupled solar to battery conversion. Typically 0.95-0.98 for modern DC-coupled systems. Only relevant if DC-coupled solar is configured.",
            "x-unit": "ratio",
            "x-ui-section": "Power Configuration",
            "x-validation-hint": "0.0-1.0, typically 0.95-0.98",
        },
    )
    dc_to_bat_max_power: FlexFloat | None = Field(
        default=None,
        alias="dc_to_bat max power",
        description="DC to battery max power in watts",
        json_schema_extra={
            "x-help": "Maximum power for DC-coupled solar charging in watts. Determines how much DC solar power can flow directly to battery.",
            "x-unit": "W",
            "x-ui-section": "Power Configuration",
            "x-validation-hint": "Must be > 0",
        },
    )
    bat_to_dc_efficiency: float = Field(
        alias="bat_to_dc efficiency",
        ge=0,
        le=1,
        description="Battery to DC efficiency",
        json_schema_extra={
            "x-help": "Efficiency of battery to DC bus conversion. Typically 0.95-0.98. Only relevant for DC-coupled loads or reverse DC flow scenarios.",
            "x-unit": "ratio",
            "x-ui-section": "Power Configuration",
            "x-validation-hint": "0.0-1.0, typically 0.95-0.98",
        },
    )
    bat_to_dc_max_power: FlexFloat | None = Field(
        default=None,
        alias="bat_to_dc max power",
        description="Battery to DC max power in watts",
        json_schema_extra={
            "x-help": "Maximum power for battery to DC bus conversion in watts. Rarely used in typical residential setups.",
            "x-unit": "W",
            "x-ui-section": "Power Configuration",
            "x-validation-hint": "Must be > 0",
        },
    )

    # Cost
    cycle_cost: float = Field(
        alias="cycle cost",
        ge=0,
        description="Battery wear cost per kWh moved, charged on charging and on discharging",
        json_schema_extra={
            "x-help": (
                "Degradation cost in euros per kWh moved in or out of the battery, "
                "measured on the DC side. It is charged twice per cycle: once on the "
                "charge leg and once on the discharge leg (half cycles). One full "
                "charge-discharge of E kWh therefore costs about 2 × cycle cost × E. "
                "Convert a per-cycle figure with: "
                "cycle cost = battery_cost / (warranted_cycles × capacity × 2). "
                "Example: a €5000, 10 kWh battery warranted for 6000 cycles is "
                "€0.83 per full cycle, so enter 5000 / (6000 × 10 × 2) = 0.042 €/kWh."
            ),
            "x-unit": "€/kWh",
            "x-ui-section": "Power Configuration",
            "x-validation-hint": "Must be >= 0, typically €0.01-€0.05 per kWh",
        },
    )

    # Control entities
    entity_set_power_feedin: EntityId | None = Field(
        default=None,
        alias="entity set power feedin",
        description="HA entity to set power feed-in to grid",
        json_schema_extra={
            "x-help": "Controls grid feed-in power to execute optimized battery operations.",
            "x-ui-section": "Power Configuration",
            "x-ui-widget-filter": "number,input_number",
        },
    )
    entity_set_operating_mode: EntityId | None = Field(
        default=None,
        alias="entity set operating mode",
        description="HA entity to set battery operating mode",
        json_schema_extra={
            "x-help": "Used to control battery operating mode (e.g., auto/manual/off). System will switch modes as needed for optimization.",
            "x-ui-section": "Power Configuration",
            "x-ui-widget-filter": "select,input_select,switch,input_boolean",
        },
    )
    entity_set_operating_mode_on: str | None = Field(
        default="Aan",
        alias="entity set operating mode on",
        description="Value for operating mode ON",
        json_schema_extra={
            "x-help": "Value to send to operating mode entity for 'ON' state. Example: 'auto', 'enabled', 'on'. Must match actual entity values.",
            "x-ui-section": "Power Configuration",
        },
    )
    entity_set_operating_mode_off: str | None = Field(
        default="Uit",
        alias="entity set operating mode off",
        description="Value for operating mode OFF",
        json_schema_extra={
            "x-help": "Value to send to operating mode entity for 'OFF' state. Example: 'manual', 'disabled', 'off'. Must match actual entity values.",
            "x-ui-section": "Power Configuration",
        },
    )
    entity_stop_inverter: EntityId | None = Field(
        default=None,
        alias="entity stop inverter",
        description="HA entity to stop inverter",
        json_schema_extra={
            "x-help": "Stops the battery inverter to reduce idle consumption.",
            "x-ui-section": "Power Configuration",
            "x-ui-widget-filter": "switch,input_boolean,button",
        },
    )

    # Monitoring entities
    entity_from_battery: EntityId | None = Field(
        default=None,
        alias="entity from battery",
        description="HA entity for power from battery",
        json_schema_extra={
            "x-help": "Receives the average power flow to or from the battery in watts for external control.",
            "x-unit": "W",
            "x-ui-section": "Power Configuration",
            "x-ui-widget-filter": "sensor",
        },
    )
    entity_from_pv: EntityId | None = Field(
        default=None,
        alias="entity from pv",
        description="HA entity for power from PV",
        json_schema_extra={
            "x-help": "Used to save the average calculated DC-coupled solar power in watts. Only relevant for DC-coupled solar installations.",
            "x-unit": "W",
            "x-ui-section": "Power Configuration",
            "x-ui-widget-filter": "sensor",
        },
    )
    entity_from_ac: EntityId | None = Field(
        default=None,
        alias="entity from ac",
        description="HA entity for power from AC",
        json_schema_extra={
            "x-help": "Receives calculated average grid power in watts for external control.",
            "x-unit": "W",
            "x-ui-section": "Power Configuration",
            "x-ui-widget-filter": "sensor",
        },
    )
    entity_calculated_soc: EntityId | None = Field(
        default=None,
        alias="entity calculated soc",
        description="HA entity for saving calculated SOC",
        json_schema_extra={
            "x-help": "Receives the calculated state of charge at the end of the first interval for external control.",
            "x-unit": "%",
            "x-ui-section": "Power Configuration",
            "x-order": 1,
            "x-ui-widget-filter": "sensor",
        },
    )
    entity_battery_next_action: EntityId | None = Field(
        default=None,
        alias="entity battery next action",
        description="HA entity for the timestamp of this battery's next planned action",
        json_schema_extra={
            "x-help": "Home Assistant input_datetime entity to save the timestamp of "
            "the next interval in which this battery is planned to do something. Used by "
            "automations that put the inverter into standby during confirmed-idle stretches.",
            "x-ui-section": "Power Configuration",
            "x-ui-widget-filter": "input_datetime,datetime",
        },
    )

    # DC-coupled solar (nested!)
    solar: list[LegacySolarConfig] = Field(
        default_factory=list,
        description="DC-coupled solar panels attached to this battery",
        json_schema_extra={
            "x-help": "Configure DC-coupled solar panels directly connected to this battery inverter. DC coupling is more efficient than AC coupling. Leave empty for AC-coupled or grid-only batteries.",
            "x-ui-section": "Battery Connected Solar",
            "x-order": 1000,
        },
    )

    model_config = ConfigDict(
        extra="allow",
        populate_by_name=True,
        loc_by_alias=False,
        json_schema_extra={
            "x-ui-group": "Energy",
            "x-icon": "battery-charging",
            "x-order": 1,
            "x-help": """# Battery Configuration

Configure your home battery storage system for optimal energy management and cost savings.

## Key Settings
- **Capacity**: Total storage capacity in kWh
- **SOC Limits**: Upper and lower charge limits to protect battery health
- **Power Stages**: Define charging/discharging efficiency curves
- **Control Entities**: Home Assistant entities to control the battery

## Tips
- Set upper_limit to 80-90% for longer battery life
- Configure charge/discharge stages for accurate optimization
- Monitor battery degradation with cycle_cost setting
""",
            "x-docs-url": "https://github.com/corneel27/day-ahead/wiki/Battery-Configuration",
        },
    )

    @field_validator("charge_stages", "discharge_stages", mode="after")
    @classmethod
    def validate_stages_sorted(cls, v: list[BatteryStage], info) -> list[BatteryStage]:
        """Ensure stages are sorted by power and always start with a zero-power sentinel."""
        powers = [stage.power for stage in v]
        if powers != sorted(powers):
            raise ValueError(f"{info.field_name} must be sorted by power (ascending)")

        if v[0].power != 0.0:
            v = [BatteryStage(power=0.0, efficiency=1.0)] + v

        return v


class BatteryConfigV3(BatteryConfig):
    """Battery configuration for optimization."""

    solar: list[SolarConfig] = BatteryConfig.model_fields["solar"]

    reduced_hours: list[BatteryPowerWindow] = Field(
        default_factory=list,
        description="Daily time windows for limiting AC battery charge and discharge power",
        json_schema_extra={
            "default": [],
            "x-help": "Set From (inclusive) and Till (exclusive) in 24-hour HHMM format and Power in watts. "
            "Use 2400 for the end of the day. A window can cross midnight. "
            "The lowest limit applies to any optimization interval that overlaps a window.",
            "x-ui-section": "Power Configuration",
        },
    )
