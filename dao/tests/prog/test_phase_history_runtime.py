"""Runtime selection, caching, horizon conversion and optional fallback."""
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace as NS

import pytest
from sqlalchemy.exc import SQLAlchemyError

from dao.prog import phase_history_runtime as runtime
from dao.prog.config.models.historical_measurement import GridPhaseHistory
from dao.prog.phase_history_plan import select_phase_history
from dao.prog.phase_profile_store import (
    PhaseProfileSnapshot,
    plan_signature,
    save_phase_profile,
)

NOW = datetime(2026, 12, 9, 12, tzinfo=UTC)
FLAGS = {"charger_ids": [], "machine_indices": [], "hp_enabled": False, "boiler_enabled": False}


def config():
    return NS(grid=NS(phase_history=GridPhaseHistory(per_phase={"L1": "sensor.grid"}),
                      phase_limits=object()),
              chargers=[], electric_vehicle=[], solar=[], battery=[], machines=[],
              heating=None, boiler=None, baseload=NS(calc_period_days=28))


def snapshot(cfg, *, now=NOW, value=0.46, missing=None, count=4):
    start, end = runtime.profile_window(now, "UTC", cfg.baseload.calc_period_days)
    plan = select_phase_history(cfg, **FLAGS)
    return PhaseProfileSnapshot(version=1, signature=plan_signature(plan),
        time_zone="UTC", start=start, end=end, min_days=2, phases=("L1",),
        energy_kwh=tuple((None if i == missing else value,) for i in range(168)),
        sample_days=tuple(0 if i == missing else count for i in range(168)),
        possible_days=(4,) * 168)


class Balance:
    def __init__(self, intervals=2):
        self.intervals = intervals
        self.calls = []

    def add_current(self, phase, u, current, minimum):
        self.calls.append((phase, u, current, minimum))


def apply(balance, cfg, path, *, stamps=None, **kwargs):
    return runtime.apply_historical_profile(balance, cfg, None, "UTC",
        stamps if stamps is not None else [NOW, NOW + timedelta(minutes=15)],
        path=path, now=NOW, **(FLAGS | kwargs))


@pytest.mark.parametrize("value,expected", [(0.46, (2, 2)), (-0.46, (0, -2)), (0., (0, 0))])
def test_quarter_and_hour_same_current(tmp_path, value, expected):
    cfg = config()
    path = tmp_path / "profile.json"
    save_phase_profile(path, snapshot(cfg, value=value))
    b = Balance()
    assert apply(b, cfg, path, stamps=[NOW, NOW + timedelta(hours=1)])
    assert len(b.calls) == 2
    for i, row in enumerate(b.calls):
        assert row[:2] == ("L1", i)
        assert row[2:] == pytest.approx(expected)


@pytest.mark.parametrize("mode", ["missing", "corrupt", "stale", "future", "changed", "gap", "length"])
def test_fallback_is_atomic(tmp_path, mode):
    cfg = config()
    path = tmp_path / "profile.json"
    if mode == "corrupt":
        path.write_text("bad json")
    elif mode != "missing":
        now = NOW + timedelta(days={"stale": -3, "future": 1}.get(mode, 0))
        save_phase_profile(path, snapshot(cfg, now=now,
             missing=NOW.weekday()*24 + NOW.hour + 1 if mode == "gap" else None))
    if mode == "changed":
        cfg.grid.phase_history.per_phase["L1"] = "sensor.new"
    b = Balance(3 if mode == "length" else 2)
    assert not apply(b, cfg, path, stamps=[NOW, NOW + timedelta(hours=1)])
    assert not b.calls


def test_disabled_no_file_or_database(tmp_path, monkeypatch):
    cfg = config()
    cfg.grid.phase_history = None
    def fail(*args, **kwargs):
        pytest.fail("Unexpected profile access")
    monkeypatch.setattr(runtime, "load_phase_profile", fail)
    monkeypatch.setattr(runtime, "calculate_profile_snapshot", fail)
    assert runtime.refresh_scheduled_profile(cfg, None, "UTC") is None
    assert not apply(Balance(), cfg, tmp_path / "unused", allow_refresh=True)


def test_live_refresh_and_reuse(tmp_path, monkeypatch):
    cfg = config()
    path = tmp_path / "profile.json"
    calls = []
    def calc(db, plan, start, end, zone, *, min_days):
        calls.append(plan)
        return snapshot(cfg)
    monkeypatch.setattr(runtime, "calculate_profile_snapshot", calc)
    assert apply(Balance(), cfg, path, allow_refresh=True)
    assert path.is_file()
    assert apply(Balance(), cfg, path, allow_refresh=True)
    assert len(calls) == 1


def test_scheduled_refresh_and_database_error(tmp_path, monkeypatch):
    cfg = config()
    path = tmp_path / "profile.json"
    monkeypatch.setattr(runtime, "calculate_profile_snapshot", lambda *a, **k: snapshot(cfg))
    assert runtime.refresh_scheduled_profile(cfg, None, "UTC", path=path, now=NOW)
    original = path.read_bytes()
    def fail(*a, **k):
        raise SQLAlchemyError("offline")
    monkeypatch.setattr(runtime, "calculate_profile_snapshot", fail)
    assert runtime.refresh_scheduled_profile(cfg, None, "UTC", path=path, now=NOW) is None
    assert path.read_bytes() == original
    assert not apply(Balance(), cfg, tmp_path / "missing", allow_refresh=True)


@pytest.mark.parametrize("date,hours", [("2026-03-30", 23), ("2026-10-26", 25)])
def test_window_dst(date, hours):
    start, end = runtime.profile_window(datetime.fromisoformat(date), "Europe/Amsterdam", 1)
    assert (end - start).total_seconds() == hours * 3600


def test_minimum_and_period_change(tmp_path):
    assert runtime.min_sample_days(7) == 1
    assert runtime.min_sample_days(14) == 2
    cfg = config()
    path = tmp_path / "profile.json"
    save_phase_profile(path, snapshot(cfg))
    cfg.baseload.calc_period_days = 21
    assert not apply(Balance(), cfg, path)


def test_changed_runtime_selection_refreshes_matching_profile(tmp_path, monkeypatch):
    from dao.prog.config.models.historical_measurement import HistoricalMeasurement
    from dao.prog.config.models.phase import PhaseConnection
    cfg = config()
    cfg.machines = [NS(phase_connection=PhaseConnection(phases=["L1"]),
                       historical_measurement=HistoricalMeasurement(total="sensor.machine"))]
    path = tmp_path / "profile.json"
    save_phase_profile(path, snapshot(cfg))
    plans = []
    def calc(db, plan, start, end, zone, *, min_days):
        plans.append(plan)
        return snapshot(cfg).model_copy(update={"signature": plan_signature(plan)})
    monkeypatch.setattr(runtime, "calculate_profile_snapshot", calc)
    assert apply(Balance(), cfg, path, machine_indices=[0], allow_refresh=True)
    assert list(plans[0].corrections) == ["machine:0"]
    assert apply(Balance(), cfg, path, machine_indices=[0], allow_refresh=True)
    assert len(plans) == 1


def test_low_relative_coverage_rejected(tmp_path):
    cfg = config()
    cfg.baseload.calc_period_days = 35
    path = tmp_path / "profile.json"
    save_phase_profile(path, snapshot(cfg, count=2).model_copy(
        update={"possible_days": (5,) * 168}))
    b = Balance()
    assert not apply(b, cfg, path)
    assert not b.calls


def test_aware_dst_labels_use_local_weekday_hour():
    cfg = config()
    snap = snapshot(cfg).model_copy(update={
        "time_zone": "Europe/Amsterdam",
        "energy_kwh": tuple((i * 0.23,) for i in range(168)),
    })
    # Both UTC timestamps denote the repeated local 02:00 on Sunday.
    rows = runtime.horizon_currents(snap, [datetime(2026, 10, 25, h, tzinfo=UTC) for h in (0, 1)])
    assert rows[0] == rows[1]
    assert rows[0][0][1] == pytest.approx(146)
