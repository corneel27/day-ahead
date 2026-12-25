"""Map hourly AC energy to physical grid phases, without estimating unknowns.

All output is signed kWh: consumption positive, generation negative. This
module does not select which devices should be removed from the baseload.
"""

from typing import Literal

import numpy as np
import pandas as pd

from dao.prog.config.models.historical_measurement import (
    DirectionalEnergy,
    HistoricalMeasurement,
)
from dao.prog.config.models.phase import PHASES, PhaseConnection

Flow = Literal["load", "generation", "net"]


def _phase_frame(values: pd.DataFrame) -> pd.DataFrame:
    if not values.columns.is_unique or not set(values.columns) <= set(PHASES):
        raise ValueError("Expected distinct physical phase columns")
    result = values.reindex(columns=PHASES).astype(float)
    return result.where(np.isfinite(result))


def grid_phase_energy(values: pd.DataFrame) -> pd.DataFrame:
    """Retain signed grid measurements; unmeasured phases remain unknown."""
    return _phase_frame(values)


def _signed(values, signal, flow: Flow) -> pd.Series:
    result = values.astype(float).where(np.isfinite(values))
    if flow == "load":
        # Unidirectional load: negative values cannot describe its modeled flow.
        return result.where(result >= 0)
    if flow == "generation" and not isinstance(signal, DirectionalEnergy):
        # Standalone PV production meters report positive magnitudes.
        return -result.where(result >= 0)
    # Directional pairs have already been converted to import minus export.
    return result


def _check_channels(values, signals):
    if not values.columns.is_unique or set(values.columns) != set(signals):
        raise ValueError("Historical measurement channels do not match configuration")


def charger_phase_energy(values: pd.DataFrame, charger) -> pd.DataFrame:
    """Translate measured charger terminals using its physical phase mapping.

    On a three-phase charger, total energy does not identify which terminals were used in
    history, even if the currently assigned EV has a fixed phase count.
    """
    measurement = charger.historical_measurement
    if measurement is not None and len(charger.phase_mapping) == 1:
        # The sole local terminal is L1, regardless of its physical grid phase.
        signals = measurement.per_phase or {"total": measurement.total}
        _check_channels(values, signals)
        channel = "L1" if measurement.per_phase else "total"
        result = pd.DataFrame(0.0, index=values.index, columns=PHASES)
        result[charger.phase_mapping[0]] = _signed(values[channel], signals[channel], "load")
        return result
    if measurement is None or measurement.per_phase is None:
        raise ValueError("Charger phase history requires per-phase measurements")
    signals = measurement.per_phase
    _check_channels(values, signals)
    mapping = dict(zip(PHASES, charger.phase_mapping, strict=True))
    local = pd.DataFrame({phase: _signed(values[phase], signal, "load")
                          for phase, signal in signals.items()}, index=values.index)
    return _phase_frame(local.rename(columns=mapping))


def device_phase_energy(
    values: pd.DataFrame,
    measurement: HistoricalMeasurement,
    connection: PhaseConnection,
    *,
    flow: Flow,
) -> pd.DataFrame:
    """Allocate a device's measured active energy to known physical phases.

    Only explicitly disconnected phases are zero. Missing channels on a
    connected phase stay unknown. A multi-phase total needs explicit fixed
    power fractions; a line-to-line total cannot establish per-phase active
    energy. Current and power factor are not used in this energy conversion.
    """
    if flow not in ("load", "generation", "net"):
        raise ValueError("Unknown historical flow kind")
    if connection is None:
        raise ValueError("Device phase history requires a known phase connection")
    phases = connection.phases
    result = pd.DataFrame(0.0, index=values.index, columns=PHASES)
    if measurement.per_phase is not None:
        signals = measurement.per_phase
        _check_channels(values, signals)
        if not set(signals) <= set(phases):
            raise ValueError("Measured phases conflict with device phase connection")
        for phase in phases:
            result[phase] = (_signed(values[phase], signals[phase], flow)
                             if phase in signals else np.nan)
    else:
        _check_channels(values, {"total": measurement.total})
        if connection.connection == "line_to_line":
            raise ValueError("Line-to-line total requires explicit phase measurements")
        fractions = connection.power_fractions
        if len(phases) > 1 and fractions is None:
            raise ValueError("Multi-phase total requires explicit fixed power fractions")
        total = _signed(values["total"], measurement.total, flow)
        for phase, fraction in zip(phases, fractions or (1.0,), strict=True):
            result[phase] = total * fraction
    return result.where(np.isfinite(result))
