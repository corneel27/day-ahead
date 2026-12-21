"""Batch historical measurements without double-counting or filling gaps."""

from datetime import UTC, datetime, timedelta

import pandas as pd
import pytest
from sqlalchemy import create_engine, MetaData, Table, Column, Integer, String, Float
from types import SimpleNamespace

from dao.prog.config.models.historical_measurement import (
    GridPhaseHistory,
    HistoricalMeasurement,
)
from dao.prog import historical_measurements as hm

START = datetime(2026, 12, 9, tzinfo=UTC)
END = START + timedelta(hours=4)
INDEX = pd.date_range(START, END, freq="h", inclusive="left", name="utc")


def mock_reader(monkeypatch, data):
    calls = []

    def read(db, sensors, start, end):
        calls.append((sensors, start, end))
        return pd.DataFrame(data, index=INDEX, dtype=float)[sensors]

    monkeypatch.setattr(hm, "read_hourly_energy", read)
    return calls


def test_single_batch_and_local_labels(monkeypatch):
    calls = mock_reader(monkeypatch, {
        "sensor.grid": [1, -1, 0, None],
        "sensor.ev1": [2, 0, 3, 0],
        "sensor.ev2": [0, 1, 2, 0],
        "sensor.pv": [0, 0.3, 0.5, 0],
    })
    result = hm.read_measurements(None, {
        "grid": GridPhaseHistory(per_phase={"L1": "sensor.grid"}),
        "charger": HistoricalMeasurement(per_phase={"L1": "sensor.ev1", "L3": "sensor.ev2"}),
        "pv": HistoricalMeasurement(total="sensor.pv"),
        "unconfigured": None,
    }, START, END)
    assert calls == [(["sensor.grid", "sensor.ev1", "sensor.ev2", "sensor.pv"], START, END)]
    assert list(result) == ["grid", "charger", "pv"]
    assert list(result["charger"].columns) == ["L1", "L3"]
    assert result["charger"]["L3"].tolist() == [0, 1, 2, 0]
    assert list(result["pv"].columns) == ["total"]
    assert result["grid"]["L1"].iloc[:3].tolist() == [1, -1, 0]
    assert pd.isna(result["grid"]["L1"].iloc[3])
    assert result["pv"].index.equals(INDEX)


def test_directional_pair_signed_and_missing(monkeypatch):
    mock_reader(monkeypatch, {"sensor.in": [3, 0, None, 1], "sensor.out": [1, 2, 0, None]})
    result = hm.read_measurements(None, {"battery": HistoricalMeasurement(total={
        "entity_import": "sensor.in", "entity_export": "sensor.out"})}, START, END)["battery"]["total"]
    assert result.iloc[:2].tolist() == [2, -2]
    assert result.iloc[2:].isna().all()


def test_negative_directional_magnitudes_invalid(monkeypatch):
    mock_reader(monkeypatch, {"sensor.in": [-1, 1, 0, 0], "sensor.out": [0, -2, 0, 2]})
    values = hm.read_measurements(None, {"grid": GridPhaseHistory(per_phase={"L2": {
        "entity_import": "sensor.in", "entity_export": "sensor.out"}})}, START, END)["grid"]["L2"]
    assert values.iloc[:2].isna().all()
    assert values.iloc[2:].tolist() == [0, -2]


def test_nonfinite_values_invalid(monkeypatch):
    mock_reader(monkeypatch, {"sensor.a": [float("inf"), -float("inf"), 0, -1]})
    values = hm.read_measurements(None, {"pv": HistoricalMeasurement(total="sensor.a")}, START, END)["pv"]["total"]
    assert values.iloc[:2].isna().all()
    assert values.iloc[2:].tolist() == [0, -1]


@pytest.mark.parametrize("other", [
    {"total": "sensor.a"},
    {"per_phase": {"L3": "sensor.a"}},
    {"total": {"entity_import": "sensor.b", "entity_export": "sensor.a"}},
])
def test_duplicate_physical_assignment_rejected(monkeypatch, other):
    calls = mock_reader(monkeypatch, {})
    with pytest.raises(ValueError, match=r"sensor.a.*grid.L1.*device"):
        hm.read_measurements(None, {
            "grid": GridPhaseHistory(per_phase={"L1": "sensor.a"}),
            "device": HistoricalMeasurement.model_validate(other),
        }, START, END)
    assert calls == []


def test_no_configured_measurements_does_not_query(monkeypatch):
    calls = mock_reader(monkeypatch, {})
    assert hm.read_measurements(None, {}, START, END) == {}
    assert hm.read_measurements(None, {"optional": None}, START, END) == {}
    assert calls == []


def test_real_sqlite_reader(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'ha.db'}")
    md = MetaData()
    meta = Table("statistics_meta", md, Column("id", Integer, primary_key=True),
                 Column("statistic_id", String), Column("unit_of_measurement", String))
    stats = Table("statistics", md, Column("id", Integer, primary_key=True),
                  Column("metadata_id", Integer), Column("start_ts", Float),
                  Column("mean", Float), Column("sum", Float))
    try:
        md.create_all(engine)
        with engine.begin() as conn:
            conn.execute(meta.insert(), [
                {"id": 1, "statistic_id": "sensor.grid", "unit_of_measurement": "W"},
                {"id": 2, "statistic_id": "sensor.ev", "unit_of_measurement": "kWh"},
            ])
            conn.execute(stats.insert(), [
                {"metadata_id": 1, "start_ts": START.timestamp(), "mean": -400, "sum": None},
                {"metadata_id": 2, "start_ts": START.timestamp()-3600, "mean": None, "sum": 100},
                {"metadata_id": 2, "start_ts": START.timestamp(), "mean": None, "sum": 102},
            ])
        result = hm.read_measurements(SimpleNamespace(engine=engine, metadata=md), {
            "grid": GridPhaseHistory(per_phase={"L1": "sensor.grid"}),
            "ev": HistoricalMeasurement(total="sensor.ev"),
            "pv": HistoricalMeasurement(total="sensor.missing"),
        }, START, END)
        assert result["grid"]["L1"].iloc[0] == -0.4
        assert result["ev"]["total"].iloc[0] == 2
        assert result["ev"]["total"].iloc[1:].isna().all()
        assert result["pv"]["total"].isna().all()
    finally:
        engine.dispose()
