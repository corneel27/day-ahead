"""Read configured historical AC measurements in one batch.

Owners identify distinct physical metering boundaries. Columns are still
local measurement labels, not necessarily grid phases. A standalone sensor
retains its sign; a directional pair is always import minus export.
"""

from collections.abc import Mapping
from datetime import datetime

import numpy as np
import pandas as pd

from dao.prog.config.models.historical_measurement import (
    DirectionalEnergy,
    GridPhaseHistory,
    HistoricalMeasurement,
    HistoricalSignal,
    signal_entities,
)
from dao.prog.historical_energy import read_hourly_energy


def _signals(measurement: HistoricalMeasurement | GridPhaseHistory):
    if isinstance(measurement, HistoricalMeasurement) and measurement.total is not None:
        return {"total": measurement.total}
    return dict(measurement.per_phase)


def _signal_values(raw: pd.DataFrame, signal: HistoricalSignal) -> pd.Series:
    if isinstance(signal, DirectionalEnergy):
        imported = raw[signal.entity_import]
        exported = raw[signal.entity_export]
        values = (imported - exported).where((imported >= 0) & (exported >= 0))
    else:
        values = raw[signal]
    return values.where(np.isfinite(values))


def read_measurements(
    db_ha,
    measurements: Mapping[str, HistoricalMeasurement | GridPhaseHistory | None],
    start: datetime,
    end: datetime,
) -> dict[str, pd.DataFrame]:
    """Return one UTC hourly kWh frame per configured physical owner.

    Reject repeated statistic IDs across owners or channels before querying.
    Different IDs measuring the same physical flow cannot be detected here.
    Missing readings stay missing, including either half of a directional pair.
    The caller selects the common valid history range (including history_start),
    maps local terminals to grid phases and decides which flows to subtract.
    Unconfigured owners are omitted. No measurements means no database access.
    """
    owners = {}
    registered = {}
    for owner, measurement in measurements.items():
        if measurement is None:
            continue
        signals = _signals(measurement)
        for channel, signal in signals.items():
            for entity in signal_entities(signal):
                if entity in registered:
                    previous = registered[entity]
                    raise ValueError(
                        f"Historical sensor {entity} assigned to both {previous} "
                        f"and {owner}.{channel}"
                    )
                registered[entity] = f"{owner}.{channel}"
        owners[owner] = signals

    if not owners:
        return {}

    raw = read_hourly_energy(db_ha, list(registered), start, end)
    return {
        owner: pd.DataFrame(
            {channel: _signal_values(raw, signal) for channel, signal in signals.items()},
            index=raw.index,
        )
        for owner, signals in owners.items()
    }
