"""Isolated tests for the historical energy reader (no HA connection)."""
import datetime as dt
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pandas as pd
import pytest
from sqlalchemy import (
    Column,
    Double,
    Index,
    Integer,
    MetaData,
    String,
    Table,
    create_engine,
    event,
)

from dao.prog.historical_energy import read_hourly_energy

START = dt.datetime(2026, 12, 9, 3, tzinfo=dt.UTC)
HOUR = dt.timedelta(hours=1)


@pytest.fixture
def db(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'ha.db'}")
    md = MetaData()
    meta = Table("statistics_meta", md, Column("id", Integer, primary_key=True),
                 Column("statistic_id", String), Column("unit_of_measurement", String))
    stats = Table("statistics", md, Column("id", Integer, primary_key=True),
                  Column("metadata_id", Integer), Column("start_ts", Double),
                  Column("mean", Double), Column("sum", Double), Column("state", Double))
    Index("meter_time", stats.c.metadata_id, stats.c.start_ts)
    md.create_all(engine)
    yield SimpleNamespace(engine=engine, metadata=md, meta=meta, stats=stats)
    engine.dispose()


def add(db, name, unit, points):
    with db.engine.begin() as conn:
        key = conn.execute(db.meta.insert().values(statistic_id=name, unit_of_measurement=unit)).inserted_primary_key[0]
        if points:
            conn.execute(db.stats.insert(), [{"metadata_id": key, "start_ts": START.timestamp()+offset*3600,
                                                  "mean": mean, "sum": total, "state": state}
                                             for offset, mean, total, state in points])
    return key


@pytest.mark.parametrize("unit,factor", [("W", .001), ("kW", 1)])
def test_power_units_signed(db, unit, factor):
    add(db, "sensor.power", unit, [(0, 100, None, None), (1, -50, None, None), (2, 0, None, None)])
    out = read_hourly_energy(db, ["sensor.power"], START, START+3*HOUR)
    assert list(out["sensor.power"]) == pytest.approx([100*factor, -50*factor, 0])
    assert str(out.index.tz) == "UTC"


@pytest.mark.parametrize("unit,factor", [("Wh", .001), ("kWh", 1), ("MWh", 1000)])
def test_energy_units_and_reset(db, unit, factor):
    add(db, "sensor.energy", unit, [(-1, None, 10, 100), (0, None, 12, 102),
                                    (1, None, 15, 1), (2, None, 15, 1)])
    out = read_hourly_energy(db, ["sensor.energy"], START, START+3*HOUR)
    assert list(out["sensor.energy"]) == pytest.approx([2*factor, 3*factor, 0])


def test_alignment_real_p1_sample(db):
    add(db, "sensor.import", "kWh", [(0, None, 1974.172, None), (1, None, 1984.972, None), (2, None, 1987.958, None)])
    add(db, "sensor.power", "W", [(0, 8104.429, None, None), (1, 10798.613, None, None), (2, 2973.663, None, None)])
    out = read_hourly_energy(db, ["sensor.import", "sensor.power"], START+HOUR, START+3*HOUR)
    assert list(out["sensor.import"]) == pytest.approx([10.8, 2.986])
    assert list(out["sensor.power"]) == pytest.approx([10.798613, 2.973663])
    assert out.index[0] == START+HOUR


def test_gaps_and_missing_sums_never_zero(db):
    add(db, "sensor.energy", "kWh", [(-1, None, 1, 1), (0, None, 2, 2),
                                     (2, None, 5, 5), (3, None, None, 6),
                                     (4, None, 7, 7), (5, None, 8, 8)])
    out = read_hourly_energy(db, ["sensor.energy"], START, START+6*HOUR)["sensor.energy"]
    assert out.iloc[0] == out.iloc[5] == 1
    assert out.iloc[1:5].isna().all()


def test_decreasing_sum_invalid(db):
    add(db, "sensor.energy", "kWh", [(-1, None, 5, 5), (0, None, 4, 4), (1, None, 6, 6)])
    out = read_hourly_energy(db, ["sensor.energy"], START, START+2*HOUR)["sensor.energy"]
    assert pd.isna(out.iloc[0])
    assert out.iloc[1] == 2


def test_power_invalid_missing_and_duplicate(db):
    add(db, "sensor.power", "W", [(0, 0, None, None), (1, None, None, None),
                                (2, float("inf"), None, None), (3, 10, None, None),
                                (3, 20, None, None), (4.5, 1000, None, None)])
    out = read_hourly_energy(db, ["sensor.power"], START, START+6*HOUR)["sensor.power"]
    assert out.iloc[0] == 0
    assert out.iloc[1:].isna().all()


def test_unknown_unsupported_and_empty(db):
    add(db, "sensor.volts", "V", [(0, 230, None, None)])
    add(db, "sensor.empty", "W", [])
    names = ["sensor.unknown", "sensor.volts", "sensor.empty"]
    out = read_hourly_energy(db, names, START, START+HOUR)
    assert list(out.columns) == names
    assert out.isna().all().all()
    assert read_hourly_energy(db, [], START, START+HOUR).shape == (1, 0)


def test_multiple_sensors_sorted_deduplicated_and_bounded(db):
    add(db, "sensor.b", "W", [(2, 900, None, None), (1, 200, None, None), (0, 100, None, None), (-1, 999, None, None)])
    add(db, "sensor.a", "kW", [(0, 2, None, None), (1, 3, None, None)])
    add(db, "sensor.unrelated", "W", [(0, 100000, None, None)])
    out = read_hourly_energy(db, ["sensor.a", "sensor.b", "sensor.a"], START, START+2*HOUR)
    assert list(out.columns) == ["sensor.a", "sensor.b"]
    assert out.to_numpy().tolist() == [[2, .1], [3, .2]]


@pytest.mark.parametrize("day,hours", [("2026-03-29", 23), ("2026-10-25", 25)])
def test_dst_utc_grid(db, day, hours):
    local = ZoneInfo("Europe/Amsterdam")
    start = dt.datetime.fromisoformat(day).replace(tzinfo=local)
    end = start+dt.timedelta(days=1)
    out = read_hourly_energy(db, ["sensor.none"], start, end)
    assert len(out) == hours
    assert out.index.is_unique
    assert (out.index[1:]-out.index[:-1] == pd.Timedelta(hours=1)).all()
    local_hours = out.index.tz_convert(local).hour.tolist()
    assert local_hours.count(2) == (0 if hours == 23 else 2)


@pytest.mark.parametrize("start,end", [(START.replace(tzinfo=None), START+HOUR),
                                       (START, START), (START+HOUR, START),
                                       (START+dt.timedelta(minutes=1), START+HOUR)])
def test_invalid_ranges(db, start, end):
    with pytest.raises(ValueError):
        read_hourly_energy(db, [], start, end)


def test_ambiguous_metadata_rejected(db):
    add(db, "sensor.duplicate", "W", [])
    add(db, "sensor.duplicate", "W", [])
    with pytest.raises(ValueError, match="Ambiguous"):
        read_hourly_energy(db, ["sensor.duplicate"], START, START+HOUR)


def test_statistics_query_uses_range_index(db):
    add(db, "sensor.power", "W", [(i, i, None, None) for i in range(-500, 500)])
    captured = []
    def capture(conn, cursor, statement, params, context, executemany):
        if statement.startswith("SELECT statistics.metadata_id"):
            captured.append((statement, params))
    event.listen(db.engine, "before_cursor_execute", capture)
    try:
        read_hourly_energy(db, ["sensor.power"], START, START+2*HOUR)
    finally:
        event.remove(db.engine, "before_cursor_execute", capture)
    assert len(captured) == 1
    with db.engine.connect() as conn:
        plan = conn.exec_driver_sql("EXPLAIN QUERY PLAN " + captured[0][0], captured[0][1]).all()
    assert any("meter_time" in row[3] and "metadata_id=?" in row[3] and "start_ts>?" in row[3] and "start_ts<?" in row[3] for row in plan)


@pytest.fixture
def short_db(db):
    with db.engine.begin() as conn:
        conn.exec_driver_sql("ALTER TABLE statistics_meta ADD COLUMN source VARCHAR")
    db.meta.append_column(Column("source", String))
    short = Table("statistics_short_term", db.metadata,
                  Column("id", Integer, primary_key=True),
                  Column("metadata_id", Integer), Column("start_ts", Double),
                  Column("mean", Double))
    Index("short_meter_time", short.c.metadata_id, short.c.start_ts)
    short.create(db.engine)
    db.short = short
    return db


def short_meter(db, name, points, *, source="recorder", unit="W"):
    mid = add(db, name, unit, points)
    with db.engine.begin() as conn:
        conn.execute(db.meta.update().where(db.meta.c.id == mid).values(source=source))
    return mid


def short_rows(db, mid, slots):
    with db.engine.begin() as conn:
        conn.execute(db.short.insert(), [
            {"metadata_id": mid, "start_ts": START.timestamp()+offset*300, "mean": value}
            for offset, value in slots
        ])


def retained_window(db, first=0, last=35):
    # An unrelated sensor establishes the globally retained time window.
    short_rows(db, 999, [(first, 1), (last, 1)])


def test_short_term_complete_signed_and_zero(short_db):
    db = short_db
    mid = short_meter(db, "sensor.power", [(0, -50, None, None), (1, 0, None, None)])
    short_rows(db, mid, [(i, -50 if i < 12 else 0) for i in range(24)])
    out = read_hourly_energy(db, ["sensor.power"], START, START+2*HOUR)
    assert list(out["sensor.power"]) == pytest.approx([-.05, 0])


@pytest.mark.parametrize("bad_slots", [
    [(i, 282.678) for i in range(8, 12)],  # Actual ECU pattern: 4/12
    [(i, 0) for i in range(12) if i != 5],
    [(i, None if i == 5 else 0) for i in range(12)],
    [(i, float("inf") if i == 5 else 0) for i in range(12)],
    [(i, 0) for i in range(12)] + [(5, 0)],
    [(i, 0) for i in range(12) if i != 5] + [(5.5, 0)],
    [],
])
def test_short_term_incomplete_invalidates_mean(short_db, bad_slots):
    db = short_db
    retained_window(db)
    mid = short_meter(db, "sensor.power", [(0, 282.678, None, None), (1, 20, None, None)])
    short_rows(db, mid, bad_slots + [(i, 20) for i in range(12, 24)])
    out = read_hourly_energy(db, ["sensor.power"], START, START+2*HOUR)["sensor.power"]
    assert pd.isna(out.iloc[0])
    assert out.iloc[1] == pytest.approx(.02)


def test_short_term_retention_preserves_boundary_and_older_hours(short_db):
    db = short_db
    retained_window(db, first=15, last=50)
    short_meter(db, "sensor.power", [(i, 100, None, None) for i in range(5)])
    out = read_hourly_energy(db, ["sensor.power"], START, START+5*HOUR)["sensor.power"]
    # Retention starts in hour 1 and ends in hour 4. Only 2 and 3
    # can be checked; they lack the requested sensor's short-term rows.
    assert out.iloc[[0, 1, 4]].tolist() == pytest.approx([.1, .1, .1])
    assert out.iloc[2:4].isna().all()


def test_short_term_does_not_change_external_or_counters(short_db):
    db = short_db
    retained_window(db)
    short_meter(db, "sensor.external", [(0, 100, None, None)], source="external")
    short_meter(db, "sensor.energy", [(-1, None, 2, None), (0, None, 3, None)], unit="kWh")
    out = read_hourly_energy(db, ["sensor.external", "sensor.energy"], START, START+HOUR)
    assert out.iloc[0].tolist() == pytest.approx([.1, 1])


def test_short_term_empty_table_retains_long_term(short_db):
    db = short_db
    short_meter(db, "sensor.power", [(0, 100, None, None)])
    assert read_hourly_energy(db, ["sensor.power"], START, START+HOUR).iloc[0, 0] == pytest.approx(.1)


def test_short_term_native_without_table(db):
    with db.engine.begin() as conn:
        conn.exec_driver_sql("ALTER TABLE statistics_meta ADD COLUMN source VARCHAR")
    db.meta.append_column(Column("source", String))
    short_meter(db, "sensor.power", [(0, 100, None, None)])
    assert read_hourly_energy(db, ["sensor.power"], START, START+HOUR).iloc[0, 0] == pytest.approx(.1)


def test_short_term_independent_sensors(short_db):
    db = short_db
    retained_window(db)
    a = short_meter(db, "sensor.a", [(0, 100, None, None)])
    b = short_meter(db, "sensor.b", [(0, 200, None, None)])
    short_rows(db, a, [(i, 100) for i in range(12)])
    short_rows(db, b, [(i, 200) for i in range(4)])
    out = read_hourly_energy(db, ["sensor.a", "sensor.b"], START, START+HOUR)
    assert out.iloc[0, 0] == pytest.approx(.1)
    assert pd.isna(out.iloc[0, 1])
