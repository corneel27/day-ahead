"""Read HA long-term statistics as hourly energy, without inventing data.

Each output row represents [start, start + 1h) in UTC. Power means are
signed; cumulative energy sensors must have a non-decreasing HA sum.
This reader does not alter the legacy reporting or baseload contracts.
"""

import logging
import math
from datetime import datetime

import pandas as pd
from sqlalchemy import Table, func, inspect, literal, select

_POWER_FACTORS = {"W": 0.001, "kW": 1.0}
_ENERGY_FACTORS = {"Wh": 0.001, "kWh": 1.0, "MWh": 1000.0}


def _utc_hour(value: datetime) -> pd.Timestamp:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Historical range requires timezone-aware timestamps")
    stamp = pd.Timestamp(value).tz_convert("UTC")
    if stamp != stamp.floor("h"):
        raise ValueError("Historical range must align to UTC hours")
    return stamp


def _incomplete_power_hours(connection, metadata, power_ids, start, end):
    """Check recorder means only inside the retained short-term window.

    Return metadata-ID -> set of UTC hour starts without twelve unique,
    finite five-minute means. Outside that window coverage is unknown.
    External statistics may legitimately have no five-minute rows.
    """
    if not power_ids:
        return {}
    if not inspect(connection).has_table("statistics_short_term"):
        logging.info("Historical power coverage: short-term statistics unavailable")
        return {}
    short = Table("statistics_short_term", metadata, autoload_with=connection)
    if not {"metadata_id", "start_ts", "mean"}.issubset(short.c.keys()):
        logging.info("Historical power coverage: short-term schema unsupported")
        return {}

    # Separate aggregates allow each to use the timestamp index, if present.
    first = connection.execute(select(func.min(short.c.start_ts))).scalar()
    last = connection.execute(select(func.max(short.c.start_ts))).scalar()
    if first is None or last is None:
        return {}
    # The first/last retained hour can be truncated by purging or collection.
    # Do not infer missing data outside the globally retained complete hours.
    lo = max(int(start.timestamp()), math.ceil(first / 3600) * 3600)
    hi = min(int(end.timestamp()), math.floor((last + 300) / 3600) * 3600)
    if lo >= hi:
        return {}

    query = select(short.c.metadata_id, short.c.start_ts, short.c.mean).where(
        short.c.metadata_id.in_(power_ids),
        short.c.start_ts >= lo,
        short.c.start_ts < hi,
    )
    slots = {}
    bad = set()
    for metadata_id, ts, mean in connection.execute(query):
        hour = int(ts // 3600) * 3600
        key = (metadata_id, hour)
        seen = slots.setdefault(key, set())
        if (ts % 300 != 0 or ts in seen or mean is None
                or not math.isfinite(mean)):
            bad.add(key)
        seen.add(ts)
    return {
        mid: {hour for hour in range(lo, hi, 3600)
              if (mid, hour) in bad or len(slots.get((mid, hour), ())) != 12}
        for mid in power_ids
    }


def read_hourly_energy(db_ha, sensors, start: datetime, end: datetime) -> pd.DataFrame:
    """Return float kWh columns (statistic IDs), indexed by UTC hour start.

    ``db_ha`` is DAO's existing database manager (engine and metadata).
    The range is start-inclusive, end-exclusive, and must contain only
    completed hours (chosen by the caller). Unknown sensors, unsupported
    units, gaps, ambiguous rows and invalid values remain NaN. Energy
    sensors require two adjacent finite sum values; state is not a fallback.
    HA sum survives ordinary meter resets. A decreasing sum is not treated
    as zero or as signed net energy. Signed power means retain their sign.
    For native recorder power statistics, reject hours with incomplete
    five-minute means inside the retained short-term window. Older hours,
    external statistics and databases without short-term data retain the
    long-term behaviour. Even twelve means do not prove continuous coverage.
    """
    start, end = _utc_hour(start), _utc_hour(end)
    if end <= start:
        raise ValueError("Historical end must be after start")
    if isinstance(sensors, str):
        raise TypeError("sensors must be a collection of statistic IDs")
    sensors = list(dict.fromkeys(sensors))
    index = pd.date_range(start, end, freq="h", inclusive="left", name="utc")
    result = pd.DataFrame(float("nan"), index=index, columns=sensors, dtype=float)
    if not sensors:
        return result

    with db_ha.engine.connect() as connection:
        meta = Table("statistics_meta", db_ha.metadata, autoload_with=connection)
        stats = Table("statistics", db_ha.metadata, autoload_with=connection)
        records = connection.execute(
            select(meta.c.id, meta.c.statistic_id, meta.c.unit_of_measurement,
                   (meta.c.source if "source" in meta.c else literal(None)).label("source"))
            .where(meta.c.statistic_id.in_(sensors))
        ).all()
        by_name = {}
        for metadata_id, name, unit, source in records:
            if name in by_name:
                raise ValueError(f"Ambiguous HA statistic ID: {name}")
            by_name[name] = (metadata_id, unit, source)
        supported = {}
        power_ids = []
        for name in sensors:
            if name not in by_name:
                logging.warning("Historical statistic not found: %s", name)
                continue
            metadata_id, unit, source = by_name[name]
            if unit not in _POWER_FACTORS and unit not in _ENERGY_FACTORS:
                logging.warning("Unsupported historical unit for %s: %s", name, unit)
                continue
            supported[name] = (metadata_id, unit)
            if unit in _POWER_FACTORS and source == "recorder":
                power_ids.append(metadata_id)
        if not supported:
            return result

        # Resolve IDs first to use HA's (metadata_id, start_ts) index.
        # Read one preceding hour for cumulative differences, never later
        # than the requested end. No local-time SQL or unbounded gap loop.
        query = (
            select(stats.c.metadata_id, stats.c.start_ts,
                   (stats.c.mean if "mean" in stats.c else literal(None)).label("mean"),
                   (stats.c.sum if "sum" in stats.c else literal(None)).label("sum"))
            .where(stats.c.metadata_id.in_([v[0] for v in supported.values()]),
                   stats.c.start_ts >= start.timestamp() - 3600,
                   stats.c.start_ts < end.timestamp())
            .order_by(stats.c.metadata_id, stats.c.start_ts)
        )
        raw = pd.read_sql(query, connection)
        incomplete = _incomplete_power_hours(
            connection, db_ha.metadata, power_ids, start, end
        )

    full_index = pd.date_range(start - pd.Timedelta(hours=1), end,
                               freq="h", inclusive="left", name="utc")
    for name, (metadata_id, unit) in supported.items():
        rows = raw.loc[raw["metadata_id"] == metadata_id].copy()
        if rows.empty:
            continue
        # Reject off-grid timestamps and ambiguous duplicate hours. Missing
        # rows then remain NaN, including either side of a counter gap.
        rows = rows.loc[rows["start_ts"].map(
            lambda x: pd.notna(x) and math.isfinite(x) and x % 3600 == 0
        )]
        rows = rows.loc[~rows["start_ts"].duplicated(keep=False)]
        rows.index = pd.to_datetime(rows["start_ts"], unit="s", utc=True)
        column = "mean" if unit in _POWER_FACTORS else "sum"
        values = pd.to_numeric(rows[column], errors="coerce").astype(float)
        values = values.where(values.map(math.isfinite)).reindex(full_index)
        if unit in _POWER_FACTORS:
            energy = values * _POWER_FACTORS[unit]
        else:
            energy = values.diff() * _ENERGY_FACTORS[unit]
            energy = energy.where(energy >= 0)
        result[name] = energy.where(energy.map(math.isfinite)).reindex(index)
        if incomplete.get(metadata_id):
            missing = pd.to_datetime(sorted(incomplete[metadata_id]), unit="s", utc=True)
            rejected = int(result.loc[missing, name].notna().sum())
            result.loc[missing, name] = float("nan")
            if rejected:
                logging.warning("Historical power coverage: rejected %d hour(s) for %s",
                                rejected, name)
    return result
