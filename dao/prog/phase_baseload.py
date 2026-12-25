"""Correct signed phase history and learn local weekday/hour profiles.

The caller must select exactly the physical flows modeled separately in the
phase optimizer. This module does not infer that selection or fill gaps.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from dao.prog.config.models.phase import PHASES


def _check_index(index):
    if (not isinstance(index, pd.DatetimeIndex) or str(index.tz) != "UTC"
            or index.hasnans or not index.is_unique
            or not index.is_monotonic_increasing):
        raise ValueError("Expected a unique increasing UTC hourly index")
    if not index.equals(index.floor("h")):
        raise ValueError("History must start on complete UTC hours")
    if len(index) > 1 and not ((index[1:] - index[:-1]) == pd.Timedelta(hours=1)).all():
        raise ValueError("History must include missing hours explicitly")


def _check_phases(phases):
    if not phases or len(set(phases)) != len(phases) or not set(phases) <= set(PHASES):
        raise ValueError("Expected distinct physical phases")


def _checked_values(frame, phases):
    if not frame.columns.is_unique or not set(phases) <= set(frame.columns):
        raise ValueError("Missing or duplicate physical phase columns")
    values = frame.loc[:, list(phases)].astype(float)
    return values.where(np.isfinite(values))


def calculate_phase_residual(
    grid: pd.DataFrame,
    modeled_flows: Mapping[str, pd.DataFrame],
    *,
    phases: Sequence[str],
    history_start: datetime | None = None,
) -> pd.DataFrame:
    """Subtract already signed AC flows from the signed grid measurement.

    Use common valid hours across the requested phases, with all selected
    corrections present. Missing device measurements must not be omitted by
    the caller. Excluded (not separately phase-modeled) flows stay in grid.
    Negative residuals are retained, not treated as verified generation.
    """
    _check_phases(phases)
    _check_index(grid.index)
    result = _checked_values(grid, phases)
    for owner, flow in modeled_flows.items():
        if not flow.index.equals(grid.index):
            raise ValueError(f"Historical hours do not match for {owner}")
        result = result - _checked_values(flow, phases)
    result = result.where(np.isfinite(result))
    result.loc[result.isna().any(axis=1), :] = np.nan
    if history_start is not None:
        start = pd.Timestamp(history_start)
        if pd.isna(start) or start.tzinfo is None:
            raise ValueError("history_start must include a timezone")
        result = result.loc[start.tz_convert("UTC").ceil("h"):]
    return result


@dataclass(frozen=True)
class WeeklyPhaseProfile:
    energy_kwh: pd.DataFrame
    sample_days: pd.Series
    possible_days: pd.Series


def build_weekly_phase_profile(
    residual: pd.DataFrame,
    time_zone: str,
    *,
    min_days: int,
) -> WeeklyPhaseProfile:
    """Average complete hours by local weekday/hour, equally weighting dates.

    A repeated autumn hour is averaged within its local date first; an
    absent spring hour is not a missing reading. Counts are distinct local
    dates, not rows. Insufficient samples stay NaN, including empty history.
    No extrapolation or fallback is performed here.
    """
    _check_index(residual.index)
    _check_phases(tuple(residual.columns))
    if isinstance(min_days, bool) or not isinstance(min_days, int) or min_days < 1:
        raise ValueError("min_days must be a positive integer")
    local = residual.index.tz_convert(ZoneInfo(time_zone))
    values = residual.astype(float).where(np.isfinite(residual))
    values.loc[values.isna().any(axis=1), :] = np.nan
    dates = local.date
    hours = local.hour
    daily = values.groupby([dates, hours]).mean()
    weekdays = [date.weekday() for date in daily.index.get_level_values(0)]
    daily_hours = daily.index.get_level_values(1)
    bins = pd.MultiIndex.from_product([range(7), range(24)], names=["weekday", "hour"])
    groups = daily.groupby([weekdays, daily_hours])
    energy = groups.mean().reindex(bins)
    valid = daily.notna().all(axis=1).astype(int)
    counts = valid.groupby([weekdays, daily_hours]).sum().reindex(bins, fill_value=0)
    possible = groups.size().reindex(bins, fill_value=0)
    counts = counts.astype(int).rename("sample_days")
    possible = possible.astype(int).rename("possible_days")
    energy.loc[counts < min_days, :] = np.nan
    return WeeklyPhaseProfile(energy, counts, possible)
