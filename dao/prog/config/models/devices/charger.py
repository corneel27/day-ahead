"""Optional physical EV chargers and per-phase shared charger groups.

phase_mapping lists the physical grid phases at terminal L1 alone or terminals L1, L2, L3.
For example, STR rotation is ["L2", "L3", "L1"].
"""

import math

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from ..historical_measurement import HistoricalMeasurement
from ..phase import PHASES, Phase


class ChargerConfig(BaseModel):
    """Physical wiring and current limit: independent of the connected EV."""

    id: str = Field(
        min_length=1,
        description='Unique physical charger identifier',
        json_schema_extra={
            'x-ui-section': 'General',
            'x-help': 'Choose a unique identifier for this physical charger. Use the same identifier in the EV configuration field `charger`.',
            'x-validation-hint': 'Non-empty and unique among chargers',
        },
    )
    max_current: float = Field(
        gt=0,
        description='Maximum charging current per active phase',
        json_schema_extra={
            'x-ui-section': 'Power Configuration',
            'x-help': 'Maximum configured current on each active charger terminal, not the sum over three phases. Use the installed charger and circuit rating. Example: 16 A per phase.',
            'x-unit': 'A',
            'x-validation-hint': 'Finite; greater than 0 and at most 1000 A',
        },
    )
    group: str | None = Field(
        default=None,
        description='Optional charger group name',
        json_schema_extra={
            'x-ui-section': 'General',
            'x-help': 'Reference a group in `charger_groups` to limit the combined charging current of chargers sharing an electrical constraint. Omit for an independent charger.',
            'x-validation-hint': 'Must reference an existing charger group if set',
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

    phase_mapping: tuple[Phase] | tuple[Phase, Phase, Phase] = Field(
        default=("L1", "L2", "L3"),
        description='Physical charger connection',
        json_schema_extra={
            'x-ui-section': 'Phase Connection',
            'x-help': 'A single entry such as `["L2"]` connects the only terminal (L1) to grid L2. This limits even a three-phase EV to single-phase charging. For three-phase wiring the list is ordered by charger input terminal. For example, `["L2", "L3", "L1"]` maps charger terminal L1 to grid L2, terminal L2 to grid L3, and terminal L3 to grid L1. Default is `["L1", "L2", "L3"]`.',
            'x-validation-hint': 'One grid phase or all three in terminal order',
        },
    )
    single_phase_terminal: Phase = Field(
        default="L1",
        description='Input terminal used for single-phase charging',
        json_schema_extra={
            'x-ui-section': 'Phase Connection',
            'x-help': 'Defaults to charger terminal L1, i.e. the first entry of `phase_mapping`. Specify L2 or L3 only when the charger uses that input terminal for single-phase charging. This is a fixed mapping; automatic phase selection and dynamic phase switching are not modeled.',
            'x-validation-hint': 'L1, L2 or L3',
        },
    )

    def grid_phases(self, phase_count: int) -> tuple[Phase, ...]:
        """Physical grid phases used by a one- or three-phase EV."""
        if phase_count not in (1, 3):
            raise ValueError(f"Invalid phase count: {phase_count}")
        if len(self.phase_mapping) == 1:
            return self.phase_mapping
        if phase_count == 1:
            terminals = (self.single_phase_terminal,)
        else:
            terminals = PHASES
        return tuple(self.phase_mapping[PHASES.index(terminal)] for terminal in terminals)

    @field_validator("max_current")
    @classmethod
    def limit_must_be_finite(cls, value: float) -> float:
        if not math.isfinite(value) or value > 1000:
            raise ValueError("max_current must be finite and at most 1000 A")
        return value

    @field_validator("phase_mapping")
    @classmethod
    def mapping_is_permutation(cls, mapping: tuple[Phase, ...]) -> tuple[Phase, ...]:
        if len(mapping) == 3 and set(mapping) != set(PHASES):
            raise ValueError("phase_mapping must contain L1, L2, L3 exactly once")
        return mapping

    @model_validator(mode="after")
    def validate_single_terminal(self):
        if len(self.phase_mapping) == 1:
            if self.single_phase_terminal != "L1":
                raise ValueError("A single-phase charger has only terminal L1")
            meter = self.historical_measurement
            if meter and meter.per_phase and set(meter.per_phase) != {"L1"}:
                raise ValueError("Use total or terminal L1 for a single-phase charger")
        return self

    model_config = ConfigDict(
        extra="forbid",
        populate_by_name=True,
        json_schema_extra={
            'x-ui-group': 'Devices',
            'x-icon': 'ev-plug',
            'x-help': 'Physical charger wiring and current limits. EV configurations reference its unique ID.',
        },
    )


class ChargerGroupConfig(BaseModel):
    """Aggregate simultaneous EV charging current cap for each physical phase."""

    name: str = Field(
        min_length=1,
        description='Unique charger group name',
        json_schema_extra={
            'x-ui-section': 'General',
            'x-help': 'Identify a shared electrical limit for a set of chargers. Reference this name in each participating charger using `group`.',
            'x-validation-hint': 'Non-empty and unique among charger groups',
        },
    )
    max_current_per_phase: tuple[float, float, float] = Field(
        description='Combined charging current limit on grid phases L1, L2, L3',
        json_schema_extra={
            'x-ui-section': 'Power Configuration',
            'x-help': 'Limit the simultaneous charging current of the chargers in this group. Entries are in physical grid phase order, not charger terminal order. Example: `[25, 25, 25]`. These are charging-only limits, independent of the optional grid import/export limits.',
            'x-unit': 'A',
            'x-validation-hint': 'Three finite values; each greater than 0 and at most 1000 A',
        },
    )

    @field_validator("max_current_per_phase")
    @classmethod
    def limits_must_be_finite(cls, limits: tuple[float, float, float]):
        if any(not math.isfinite(v) or v <= 0 or v > 1000 for v in limits):
            raise ValueError("All per-phase limits must be finite and 0 < A <= 1000")
        return limits

    model_config = ConfigDict(
        extra="forbid",
        populate_by_name=True,
        json_schema_extra={
            'x-ui-group': 'Devices',
            'x-icon': 'ev-plug',
            'x-help': 'Shared current limits for chargers on the same electrical group. Does not limit other devices or provide real-time protection.',
        },
    )


def validate_charger_references(chargers, charger_groups, electric_vehicle):
    """Reject references that would silently disable phase limits."""
    charger_ids = [charger.id for charger in chargers]
    group_names = [group.name for group in charger_groups]
    if len(charger_ids) != len(set(charger_ids)):
        raise ValueError("Duplicate charger id")
    if len(group_names) != len(set(group_names)):
        raise ValueError("Duplicate charger group name")
    for charger in chargers:
        if charger.group is not None and charger.group not in group_names:
            raise ValueError(
                f"Charger {charger.id!r} refers to unknown charger group {charger.group!r}"
            )
    for vehicle in electric_vehicle:
        if vehicle.charger is not None and vehicle.charger not in charger_ids:
            raise ValueError(f"EV refers to unknown charger {vehicle.charger!r}")
    # One physical charger must not be assigned to multiple optimized EVs.
    assigned = [ev.charger for ev in electric_vehicle if ev.charger is not None]
    if len(assigned) != len(set(assigned)):
        raise ValueError(
            "A charger is assigned to multiple EVs; shared usage is not supported"
        )
