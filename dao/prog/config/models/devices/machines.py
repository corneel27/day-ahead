"""
Appliance/machine configuration models (washing machine, dishwasher, etc.).
"""

from typing import Annotated

import math

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..base import EntityId
from ..phase import PhaseConnection
from ..historical_measurement import HistoricalMeasurement


class MachineProgram(BaseModel):
    """Single machine program with power profile."""

    name: str = Field(
        description="Program name (e.g., 'eco', 'quick wash', 'off')",
        json_schema_extra={
            "x-help": "Descriptive name for this program. Examples: 'eco', 'quick wash', 'intensive', 'off'. Must include an 'off' program with zero power.",
        },
    )
    power: list[Annotated[float, Field(json_schema_extra={"x-ui-step": 100})]] = Field(
        description="Power consumption in watts for each 15-minute program step",
        json_schema_extra={
            "x-help": "Power profile as watts per 15-minute step. Length defines duration. Example: [2000, 2000, 500, 500, 100] for a 75-minute program.",
            "x-unit": "W",
            "x-ui-section": "Machine Specifications",
            "x-validation-hint": "List of power values, one per 15-minute step",
        },
    )

    peak_power_w: float | None = Field(
        default=None,
        ge=0,
        allow_inf_nan=False,
        description='Optional active peak power for the entire program',
        json_schema_extra={
            'x-unit': 'W',
            'x-help': 'Use only when the existing 15-minute power profile does not adequately describe the active peak power. If configured, the optimizer reserves this power for phase import planning throughout the program. The original profile remains the basis for energy and cost calculations. Omit for normal profile-based planning.',
            'x-ui-section': 'Power Configuration',
            'x-validation-hint': 'Finite and nonnegative; not below the maximum profile value; a positive peak requires a nonempty profile',
        },
    )

    @model_validator(mode="after")
    def validate_peak_power(self):
        if self.peak_power_w is not None:
            if any(not math.isfinite(w) or w < 0 for w in self.power):
                raise ValueError("Power profile must be finite and nonnegative")
            if self.peak_power_w < max(self.power, default=0):
                raise ValueError("Peak power must cover every profile value")
            if not self.power and self.peak_power_w != 0:
                raise ValueError("An empty program cannot have positive peak power")
        return self

    model_config = ConfigDict(
        extra="allow",
        json_schema_extra={
            "x-help": "Define power profile for a machine program. Each program has a name and power consumption pattern over time.",
        },
    )


class MachineConfig(BaseModel):
    """Appliance/machine configuration (washing machine, dishwasher, etc.)."""

    name: str = Field(
        description="Machine name/identifier",
        json_schema_extra={
            "x-help": "Unique name for this appliance. Use descriptive names like 'Washing Machine', 'Dishwasher', or 'Dryer' for multiple machines.",
        },
    )
    programs: list[MachineProgram] = Field(
        min_length=1,
        description="Available programs with power profiles",
        json_schema_extra={
            "x-help": "List of available programs with their power profiles. Must include at least one program. Always include an 'off' program with zero power consumption.",
            "x-validation-hint": "At least 1 program required, include 'off' program",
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
            'x-help': 'Configure the physical AC connection of the appliance. The existing 15-minute program profile is used for phase planning, including the highest overlapping power within longer intervals. See optional program peak_power_w for an unknown or underestimated active peak. Without a mapping, the device is not individually included in the grid phase balance.',
        },
    )

    @model_validator(mode="after")
    def validate_phase_profiles(self):
        if self.phase_connection is not None:
            for program in self.programs:
                if any(not math.isfinite(w) or w < 0 for w in program.power):
                    raise ValueError("Phase-mapped machine profiles must be finite and nonnegative")
        return self

    entity_start_window: EntityId = Field(
        alias="entity start window",
        description="HA entity for start window datetime",
        json_schema_extra={
            "x-help": "Home Assistant datetime entity for earliest allowed start time. Machine can start any time after this. Example: 'Now' or '18:00 today'.",
            "x-ui-widget-filter": "input_datetime,datetime",
        },
    )
    entity_end_window: EntityId = Field(
        alias="entity end window",
        description="HA entity for end window datetime",
        json_schema_extra={
            "x-help": "Home Assistant datetime entity for latest allowed completion time. Machine must finish before this deadline. Example: '08:00 tomorrow'.",
            "x-ui-widget-filter": "input_datetime,datetime",
        },
    )
    entity_selected_program: EntityId = Field(
        alias="entity selected program",
        description="HA entity for selected program",
        json_schema_extra={
            "x-help": "Used to select which program to run. Must match program names defined in 'programs' list.",
            "x-ui-widget-filter": "input_select,select",
        },
    )
    entity_calculated_start: EntityId = Field(
        alias="entity calculated start",
        description="HA entity for calculated optimal start time",
        json_schema_extra={
            "x-help": "Receives the calculated optimal start time. User/automation can use this to trigger machine.",
            "x-ui-widget-filter": "input_datetime,datetime",
        },
    )
    entity_calculated_end: EntityId = Field(
        alias="entity calculated end",
        description="HA entity for calculated end time",
        json_schema_extra={
            "x-help": "Receives the calculated program end time. Useful for notifications and planning.",
            "x-ui-widget-filter": "input_datetime,datetime",
        },
    )
    entity_instant_start: EntityId | None = Field(
        default=None,
        alias="entity instant start",
        description="HA entity for instant start",
        json_schema_extra={
            "x-help": "Used to force immediate start, bypassing optimization. Useful for urgent wash cycles.",
            "x-ui-widget-filter": "input_boolean,switch,button",
        },
    )

    model_config = ConfigDict(
        extra="allow",
        populate_by_name=True,
        loc_by_alias=False,
        json_schema_extra={
            "x-ui-group": "Devices",
            "x-icon": "washing-machine",
            "x-order": 6,
            "x-help": """# Appliance / Machine Configuration

Optimize operation of flexible load appliances (washing machines, dishwashers, dryers, etc.) based on electricity prices and constraints.

## How It Works

The system optimizes when to start appliances within time windows:
1. User sets start window (earliest start) and end window (must finish by)
2. User selects program (each program has a power profile)
3. System calculates optimal start time to minimize cost
4. System writes calculated start time to HA entity
5. User/automation triggers machine at optimal time

## Programs

Each program defines power consumption over time:
- **Power profile**: List of watts per time interval
- **Duration**: Length of power list (e.g., 5 values = 75 minutes)
- **'off' program**: Required, with zero power consumption

Examples:
- Eco wash: `[1800, 1800, 400, 400, 100]` (75 minutes)
- Quick wash: `[2200, 500, 100]` (45 minutes)
- Off: `[]` or `[0]`

## Time Windows

- **Start window**: Earliest allowed start (e.g., "now" or "20:00")
- **End window**: Latest allowed finish (e.g., "08:00 next day")
- System finds cheapest start time within window
- Machine must complete before end window

## Tips

- Define accurate power profiles for each program
- Set realistic time windows (at least program duration)
- Wider time windows = better optimization opportunities
- Combine with solar production forecasts
- Use instant start for urgent loads
- Multiple machines can be optimized together
""",
            "x-docs-url": "https://github.com/corneel27/day-ahead/wiki/Machine-Configuration",
        },
    )
