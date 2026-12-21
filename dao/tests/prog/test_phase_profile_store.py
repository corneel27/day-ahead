"""Versioned profile storage and rejection of incompatible historical data."""

import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pandas as pd
import pytest

from dao.prog import phase_profile_store as store
from dao.prog.config.models.historical_measurement import GridPhaseHistory, HistoricalMeasurement
from dao.prog.config.models.phase import PhaseConnection
from dao.prog.phase_history_plan import HistoricalCorrection, PhaseHistoryPlan

UTC = timezone.utc
START = datetime(2026, 12, 7, tzinfo=UTC)
END = START + timedelta(days=14)


def plan():
    return PhaseHistoryPlan(
        GridPhaseHistory(per_phase={"L1": "sensor.grid1", "L2": "sensor.grid2"}),
        {"solar:0": HistoricalCorrection(HistoricalMeasurement(total="sensor.pv"),
                                          "generation", PhaseConnection(phases=["L1"]))},
    )


@pytest.fixture
def snapshot(monkeypatch):
    index = pd.date_range(START, END, freq="h", inclusive="left")
    residual = pd.DataFrame({"L1": 0.3, "L2": -0.1}, index=index)
    residual.iloc[0] = float("nan")
    calls = []

    def read(db, selected, start, end):
        calls.append((start, end))
        return residual

    monkeypatch.setattr(store, "read_phase_residual", read)
    result = store.calculate_profile_snapshot(None, plan(), START, END, "UTC", min_days=2)
    assert calls == [(START, END)]
    return result


def test_roundtrip_and_missing_values(tmp_path, snapshot):
    path = tmp_path / "baseload" / "phase_baseload.json"
    store.save_phase_profile(path, snapshot)
    actual = store.load_phase_profile(path, plan(), "UTC", min_days=2)
    assert actual == snapshot
    assert actual.energy_kwh[0] == (None, None)
    assert actual.sample_days[0] == 1
    assert actual.possible_days[0] == 2
    assert actual.energy_kwh[1] == pytest.approx((0.3, -0.1))
    assert json.loads(path.read_text())["energy_kwh"][0] == [None, None]


def test_signature_stable_and_sensitive_to_selection():
    a = plan()
    b = plan()
    b.grid.per_phase = dict(reversed(list(b.grid.per_phase.items())))
    assert store.plan_signature(a) == store.plan_signature(b)
    b.corrections.clear()
    assert store.plan_signature(a) != store.plan_signature(b)


def test_signature_sensitive_to_wiring_and_cutoff():
    a, b = plan(), plan()
    b.corrections["solar:0"].connection.phases = ("L2",)
    assert store.plan_signature(a) != store.plan_signature(b)
    b = plan()
    b.grid.history_start = START
    assert store.plan_signature(a) != store.plan_signature(b)


def test_signature_sensitive_to_charger_mapping():
    a, b = plan(), plan()
    for selected, mapping in ((a, ("L1", "L2", "L3")), (b, ("L2", "L3", "L1"))):
        selected.corrections["charger:a"] = HistoricalCorrection(
            HistoricalMeasurement(per_phase={"L1": "sensor.ev1"}), "load",
            charger=SimpleNamespace(phase_mapping=mapping),
        )
    assert store.plan_signature(a) != store.plan_signature(b)


@pytest.mark.parametrize("change", ["sensor", "zone", "min_days"])
def test_incompatible_profile_rejected(tmp_path, snapshot, change):
    path = tmp_path / "profile.json"
    store.save_phase_profile(path, snapshot)
    selected, zone, minimum = plan(), "UTC", 2
    if change == "sensor":
        selected.grid.per_phase["L1"] = "sensor.other"
    elif change == "zone":
        zone = "Europe/Amsterdam"
    else:
        minimum = 1
    with pytest.raises(ValueError, match="does not match"):
        store.load_phase_profile(path, selected, zone, min_days=minimum)


@pytest.mark.parametrize("field,value", [
    ("version", 2), ("time_zone", "Not/AZone"), ("phases", ["L1", "L1"]), ("energy_kwh", []),
    ("sample_days", [3] * 168), ("possible_days", [999] * 168),
    ("start", "2026-12-07T00:15:00Z"),
])
def test_invalid_metadata(tmp_path, snapshot, field, value):
    path = tmp_path / "profile.json"
    data = snapshot.model_dump(mode="json")
    data[field] = value
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError):
        store.load_phase_profile(path, plan(), "UTC", min_days=2)


@pytest.mark.parametrize("row,value", [(0, 0), (1, None), (1, float("inf"))])
def test_invalid_energy(tmp_path, snapshot, row, value):
    path = tmp_path / "profile.json"
    data = snapshot.model_dump(mode="json")
    data["energy_kwh"][row][0] = value
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError):
        store.load_phase_profile(path, plan(), "UTC", min_days=2)


def test_missing_or_corrupt_file(tmp_path):
    path = tmp_path / "profile.json"
    with pytest.raises(FileNotFoundError):
        store.load_phase_profile(path, plan(), "UTC", min_days=2)
    path.write_text("{broken")
    with pytest.raises(ValueError):
        store.load_phase_profile(path, plan(), "UTC", min_days=2)


def test_atomic_replace_failure_preserves_previous_file(tmp_path, snapshot, monkeypatch):
    path = tmp_path / "profile.json"
    path.write_text("old profile")

    def fail(*args):
        raise OSError("simulated replace failure")

    monkeypatch.setattr(store.os, "replace", fail)
    with pytest.raises(OSError):
        store.save_phase_profile(path, snapshot)
    assert path.read_text() == "old profile"
    assert list(tmp_path.iterdir()) == [path]


def test_version_is_required(tmp_path, snapshot):
    path = tmp_path / "profile.json"
    data = snapshot.model_dump(mode="json")
    del data["version"]
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError):
        store.load_phase_profile(path, plan(), "UTC", min_days=2)
