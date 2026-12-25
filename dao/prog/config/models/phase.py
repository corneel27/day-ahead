"""Optional nominal-current planning budgets and device wiring models."""

import math
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Phase = Literal["L1", "L2", "L3"]
PHASES = ("L1", "L2", "L3")
Current = Annotated[float, Field(ge=0, le=1000, allow_inf_nan=False)]
Fraction = Annotated[float, Field(gt=0, le=1, allow_inf_nan=False)]


class GridPhaseLimits(BaseModel):
    """Nominal per-phase import and export limits for modeled devices."""

    max_current_per_phase: tuple[Current, Current, Current] = Field(
        description='Maximum nominal import and export current on L1, L2, L3',
        json_schema_extra={
            'x-ui-section': 'Power Configuration',
            'x-help': 'Applies to the modeled phase current in both directions. Example: `[25, 25, 25]` for a 3 x 25 A connection; 0 indicates no available capacity on that phase. The existing total grid power limit remains in effect.',
            'x-unit': 'A',
            'x-validation-hint': 'Three finite values between 0 and 1000 A inclusive',
        },
    )
    auto_max_power: bool = Field(
        default=False,
        description="Derive the total grid power limit from nominal phase currents at 230 V",
        json_schema_extra={"x-help": "Optional. Overrides grid.max_power while enabled. "
                           "Reserves are applied separately per phase."},
    )
    reserve_current_per_phase: tuple[Current, Current, Current] = Field(
        default=(0.0, 0.0, 0.0),
        description='Current reserve on L1, L2, L3',
        json_schema_extra={
            'x-ui-section': 'Power Configuration',
            'x-help': 'Reserve headroom in both import and export directions for unmodeled flows and forecast deviations. Subtracted from the corresponding phase limit. Defaults to zero; choose values appropriate for the installation. This is not a real-time protection margin.',
            'x-unit': 'A',
            'x-validation-hint': 'Three nonnegative finite values, each no greater than its phase limit',
        },
    )
    model_config = ConfigDict(
        extra="forbid",
        populate_by_name=True,
        json_schema_extra={
            'x-ui-group': 'Energy',
            'x-icon': 'transmission-tower',
            'x-help': 'Optional per-phase nominal current limits for forecast and scheduled AC flows. Unmapped devices and general household consumption are not distributed over phases automatically.',
        },
    )

    @model_validator(mode="after")
    def reserve_within_limits(self):
        if self.auto_max_power and not any(self.max_current_per_phase):
            raise ValueError("Automatic grid power requires a positive phase current")
        if any(r > m for r, m in zip(self.reserve_current_per_phase,
                                    self.max_current_per_phase, strict=True)):
            raise ValueError("Phase reserve must not exceed the current limit")
        return self


class PhaseConnection(BaseModel):
    """Physical AC phases of a device; active power is in kW.

    Line-to-neutral: separate 230 V loads, equal shares unless specified.
    Line-to-line: a single 400 V load, same current magnitude in both lines.
    Balanced three-phase consumers can use three equal line-to-neutral shares.
    This is a conservative magnitude budget, not a phasor or neutral model.
    """

    phases: tuple[Phase, ...] = Field(
        min_length=1,
        max_length=3,
        description='Physical grid phases used by the device',
        json_schema_extra={
            'x-ui-section': 'Phase Connection',
            'x-help': 'List the actual grid phases used by the AC device. Examples: `["L2"]` for a single-phase device and `["L1", "L2", "L3"]` for a balanced three-phase device.',
            'x-validation-hint': 'One to three distinct entries, L1, L2 or L3',
        },
    )
    connection: Literal["line_to_neutral", "line_to_line"] = Field(
        default="line_to_neutral",
        description='AC connection type',
        json_schema_extra={
            'x-ui-section': 'Phase Connection',
            'x-help': 'Use `line_to_neutral` (default) for 230 V phase-to-neutral loads or balanced three-phase devices with equal power distribution. Use `line_to_line` for a single 400 V load connected between two phases. Nominal voltages are used for planning.',
            'x-validation-hint': 'line_to_neutral or line_to_line; the latter requires exactly two phases and no power_fractions',
        },
    )
    power_fractions: tuple[Fraction, ...] | None = Field(
        default=None,
        description='Fraction of total active power on each configured phase',
        json_schema_extra={
            'x-ui-section': 'Phase Connection',
            'x-help': 'Optional unequal power distribution for line-to-neutral devices, in the same order as `phases`. Equal shares are assumed when omitted. Example: `[0.6, 0.4]` for a two-phase device with separate phase-to-neutral loads. Not applicable to line-to-line connections.',
            'x-unit': 'ratio',
            'x-validation-hint': 'Each finite fraction greater than 0 and at most 1; match the number of phases and sum to 1',
        },
    )
    power_factor: Annotated[float, Field(gt=0, le=1, allow_inf_nan=False)] = Field(
        default=1.0,
        description='Nominal electrical power factor',
        json_schema_extra={
            'x-ui-section': 'Phase Connection',
            'x-help': 'Ratio of active power to apparent power. Defaults to 1. For non-unity power factor or a line-to-line connection, current compensation uses conservative magnitude bounds rather than assuming opposing currents cancel. Not a full AC phasor or neutral-current model.',
            'x-unit': 'ratio',
            'x-validation-hint': 'Finite; greater than 0 and at most 1',
        },
    )
    model_config = ConfigDict(
        extra="forbid",
        populate_by_name=True,
        json_schema_extra={
            'x-ui-group': 'Devices',
            'x-help': 'Shared AC wiring model for explicitly mapped devices. Uses nominal voltages and conservative current bounds for phase planning, not electrical protection.',
        },
    )

    @model_validator(mode="after")
    def validate_wiring(self):
        if len(set(self.phases)) != len(self.phases):
            raise ValueError("Device phases must be distinct")
        if self.connection == "line_to_line":
            if len(self.phases) != 2 or self.power_fractions is not None:
                raise ValueError("Line-to-line requires two phases and no power fractions")
        elif self.power_fractions is not None and (
            len(self.power_fractions) != len(self.phases)
            or not math.isclose(sum(self.power_fractions), 1.0, rel_tol=0.0, abs_tol=1e-9)
        ):
            raise ValueError("Power fractions must match phases and sum to 1")
        return self

    def amps_per_kw(self) -> dict[Phase, float]:
        """Nominal line-current magnitude per kW of total active power."""
        if self.connection == "line_to_line":
            return {phase: 1000 / (400 * self.power_factor) for phase in self.phases}
        fractions = self.power_fractions or (1 / len(self.phases),) * len(self.phases)
        return {phase: 1000 * share / (230 * self.power_factor)
                for phase, share in zip(self.phases, fractions, strict=True)}
