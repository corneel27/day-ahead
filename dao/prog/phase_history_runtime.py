"""Refresh and apply optional historical phase profiles to the DAO model."""

import logging
import math
from datetime import UTC, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from sqlalchemy.exc import SQLAlchemyError

from dao.prog.phase_history_plan import select_phase_history
from dao.prog.phase_profile_store import (
    calculate_profile_snapshot,
    load_phase_profile,
    save_phase_profile,
)

PROFILE_PATH = Path("../data/baseload/phase_baseload.json")


def history_enabled(config):
    return config.grid.phase_history is not None and config.grid.phase_limits is not None


def profile_window(now, time_zone, days):
    """Use completed local calendar days, with exact UTC hour boundaries."""
    zone = ZoneInfo(time_zone)
    if not isinstance(days, int) or isinstance(days, bool) or days < 1:
        raise ValueError("Invalid historical calculation period")
    local = now.replace(tzinfo=zone) if now.tzinfo is None else now.astimezone(zone)
    end = datetime.combine(local.date(), time.min, tzinfo=zone).astimezone(UTC)
    start = datetime.combine(local.date() - timedelta(days=days), time.min,
                             tzinfo=zone).astimezone(UTC)
    if any(t.minute or t.second or t.microsecond for t in (start, end)):
        raise ValueError("Historical phase profiles require whole-hour UTC boundaries")
    return start, end


def min_sample_days(days):
    # Preserve the existing one-week option; require two dates when available.
    return 2 if days >= 14 else 1


def configured_selection(config):
    """Precompute the usual configured-device profile, without HA state reads."""
    return {
        "charger_ids": [ev.charger for ev in config.electric_vehicle
                     if ev.charger is not None and any(s.ampere > 0 for s in ev.charge_stages)],
        "machine_indices": [i for i, machine in enumerate(config.machines)
                         if machine.phase_connection is not None
                         and any(program.power for program in machine.programs)],
        "hp_enabled": bool(getattr(config.heating, "heater_present", False)),
        "boiler_enabled": bool(getattr(config.boiler, "boiler_present", False)),
    }


def _refresh(db_ha, plan, start, end, time_zone, minimum, path):
    snapshot = calculate_profile_snapshot(db_ha, plan, start, end, time_zone,
                                          min_days=minimum)
    save_phase_profile(path, snapshot)
    logging.info("Historical phase profile saved: %d/168 populated hours",
                 sum(row[0] is not None for row in snapshot.energy_kwh))
    return snapshot


def refresh_scheduled_profile(config, db_ha, time_zone, *, path=None, now=None):
    """Run after legacy baseload calculation. Optional failures are isolated."""
    if not history_enabled(config):
        return None
    path = PROFILE_PATH if path is None else path
    try:
        days = config.baseload.calc_period_days
        start, end = profile_window(now or datetime.now(UTC), time_zone, days)
        plan = select_phase_history(config, **configured_selection(config))
        return _refresh(db_ha, plan, start, end, time_zone, min_sample_days(days), path)
    except (ValueError, OSError, SQLAlchemyError, KeyError) as exc:
        logging.warning("Historical phase profile refresh unavailable: %s", exc)
        return None


def _validate_window(snapshot, now, time_zone, days):
    _, expected_end = profile_window(now, time_zone, days)
    start, end = profile_window(snapshot.end, time_zone, days)
    if snapshot.start != start or snapshot.end != end:
        raise ValueError("Historical phase profile calculation period changed")
    if snapshot.end > expected_end or expected_end - snapshot.end > timedelta(days=2):
        raise ValueError("Historical phase profile is stale or from the future")


def horizon_currents(snapshot, interval_starts):
    """Validate the entire horizon before returning any nominal current bounds.

    DAO's naive interval labels are local wall-clock labels. Aware labels are
    converted to the configured zone. A repeated DST hour uses the same bin.
    kWh per complete hour is numerically average kW, also for partial intervals.
    Negative residuals are not credited against future import, but do count
    against the export limit. This is a forecast, not measured current.
    """
    zone = ZoneInfo(snapshot.time_zone)
    rows = []
    for stamp in interval_starts:
        if stamp.tzinfo is not None:
            stamp = stamp.astimezone(zone)
        index = 24 * stamp.weekday() + stamp.hour
        row = snapshot.energy_kwh[index]
        if (any(value is None for value in row)
                or 2 * snapshot.sample_days[index] < snapshot.possible_days[index]):
            raise ValueError(f"Insufficient historical phase data for {stamp}")
        amps = tuple(value * 1000 / 230 for value in row)
        if not all(math.isfinite(value) for value in amps):
            raise ValueError("Nonfinite historical phase current")
        rows.append(tuple((phase, max(0.0, value), value)
                          for phase, value in zip(snapshot.phases, amps, strict=True)))
    return rows


def apply_historical_profile(balance, config, db_ha, time_zone, interval_starts,
                             *, charger_ids, machine_indices, hp_enabled,
                             boiler_enabled, now, allow_refresh=False, path=None):
    """Add fixed phase forecast only after a fully validated matching profile.

    If the scheduled selection differs, a live calculation may refresh using
    the actual modeled flows. Debug/replay runs never refresh/write profiles.
    Optional data failure leaves the existing phase constraints intact.
    """
    if not history_enabled(config):
        return False
    path = PROFILE_PATH if path is None else path
    try:
        days = config.baseload.calc_period_days
        minimum = min_sample_days(days)
        start, end = profile_window(now, time_zone, days)
        plan = select_phase_history(config, charger_ids=charger_ids,
                                    machine_indices=machine_indices,
                                    hp_enabled=hp_enabled, boiler_enabled=boiler_enabled)
        try:
            snapshot = load_phase_profile(path, plan, time_zone, min_days=minimum)
            _validate_window(snapshot, now, time_zone, days)
        except (ValueError, OSError):
            if not allow_refresh:
                raise
            snapshot = _refresh(db_ha, plan, start, end, time_zone, minimum, path)
        try:
            rows = horizon_currents(snapshot, interval_starts)
        except ValueError:
            # A prior day's sparse profile may now have enough observations.
            if not allow_refresh or snapshot.end >= end:
                raise
            snapshot = _refresh(db_ha, plan, start, end, time_zone, minimum, path)
            rows = horizon_currents(snapshot, interval_starts)
        if len(rows) != balance.intervals:
            raise ValueError("Historical phase horizon length mismatch")
    except (ValueError, OSError, SQLAlchemyError, KeyError) as exc:
        logging.warning("Historical phase baseload unavailable; using existing phase planning: %s", exc)
        return False
    for u, row in enumerate(rows):
        for phase, upper, lower in row:
            balance.add_current(phase, u, upper, minimum=lower)
            logging.debug(
                "Historical phase %s interval %d: min %.3f A, max %.3f A",
                phase, u, lower, upper,
            )
    logging.info(
        "Historical phase profile: %s to %s, %d corrected devices",
        snapshot.start, snapshot.end, len(plan.corrections),
    )
    logging.info("Historical phase baseload applied: %d intervals on %s", len(rows),
                 ",".join(snapshot.phases))
    return True
