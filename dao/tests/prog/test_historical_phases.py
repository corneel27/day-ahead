"""Historical signed energy and physical phase allocation."""

import pandas as pd
import pytest

from dao.prog.config.models.devices.charger import ChargerConfig
from dao.prog.config.models.historical_measurement import HistoricalMeasurement
from dao.prog.config.models.phase import PhaseConnection
from dao.prog.historical_phases import (
    charger_phase_energy,
    device_phase_energy,
    grid_phase_energy,
)

INDEX = pd.date_range("2026-12-09", periods=3, freq="h", tz="UTC", name="utc")


def frame(**values):
    return pd.DataFrame(values, index=INDEX, dtype=float)


def test_grid_signed_and_unmeasured():
    result = grid_phase_energy(frame(L3=[-1, 0, None], L1=[2, 0, 3]))
    assert list(result.columns) == ["L1", "L2", "L3"]
    assert result.index.equals(INDEX)
    assert result.L3.iloc[:2].tolist() == [-1, 0]
    assert result.L2.isna().all()
    assert pd.isna(result.L3.iloc[2])


@pytest.mark.parametrize("mapping,expected", [
    (("L1", "L2", "L3"), [1, 2, 3]),
    (("L2", "L3", "L1"), [3, 1, 2]),
])
def test_charger_rotation(mapping, expected):
    charger = ChargerConfig(id="test", max_current=16, phase_mapping=mapping,
                            historical_measurement={"per_phase": {
                                "L1": "sensor.a", "L2": "sensor.b", "L3": "sensor.c"}})
    result = charger_phase_energy(frame(L1=[1, 0, None], L2=[2, 0, 0], L3=[3, 2, 0]), charger)
    assert result.iloc[0].tolist() == expected
    assert result[mapping[2]].iloc[1] == 2
    assert pd.isna(result[mapping[0]].iloc[2])


def test_partial_charger_measurement_not_zero():
    charger = ChargerConfig(id="test", max_current=16, phase_mapping=["L2", "L3", "L1"],
                            historical_measurement={"per_phase": {"L1": "sensor.a"}})
    result = charger_phase_energy(frame(L1=[1, 0, -1]), charger)
    assert result.L2.iloc[:2].tolist() == [1, 0]
    assert result.L1.isna().all() and result.L3.isna().all()
    assert pd.isna(result.L2.iloc[2])


def test_charger_total_not_distributed():
    charger = ChargerConfig(id="test", max_current=16,
                            historical_measurement={"total": "sensor.a"})
    with pytest.raises(ValueError, match="requires per-phase"):
        charger_phase_energy(frame(total=[1, 2, 3]), charger)


@pytest.mark.parametrize("flow,expected", [("load", 2), ("generation", -2), ("net", 2)])
def test_single_phase_total(flow, expected):
    result = device_phase_energy(frame(total=[2, 0, None]),
                                 HistoricalMeasurement(total="sensor.a"),
                                 PhaseConnection(phases=["L3"]), flow=flow)
    assert result.iloc[0].tolist() == [0, 0, expected]
    assert result.iloc[1].tolist() == [0, 0, 0]
    assert pd.isna(result.L3.iloc[2])
    assert result.L1.iloc[2] == result.L2.iloc[2] == 0


def test_explicit_unequal_power_shares_not_current():
    result = device_phase_energy(frame(total=[4, -2, None]),
                                 HistoricalMeasurement(total="sensor.a"),
                                 PhaseConnection(phases=["L3", "L1"], power_fractions=[0.75, 0.25],
                                                 power_factor=0.8), flow="net")
    assert result.iloc[0].tolist() == [1, 0, 3]
    assert result.iloc[1].tolist() == [-0.5, 0, -1.5]
    assert pd.isna(result.L1.iloc[2]) and pd.isna(result.L3.iloc[2])


@pytest.mark.parametrize("connection,message", [
    (PhaseConnection(phases=["L1", "L2", "L3"]), "explicit fixed power fractions"),
    (PhaseConnection(phases=["L1", "L2"], connection="line_to_line"), "Line-to-line total"),
    (None, "known phase connection"),
])
def test_unknown_total_allocation(connection, message):
    with pytest.raises(ValueError, match=message):
        device_phase_energy(frame(total=[1, 2, 3]), HistoricalMeasurement(total="sensor.a"),
                            connection, flow="load")


def test_explicit_phase_measurements_and_missing_connected_phase():
    result = device_phase_energy(frame(L2=[1, None, 2]),
                                 HistoricalMeasurement(per_phase={"L2": "sensor.a"}),
                                 PhaseConnection(phases=["L2", "L3"]), flow="load")
    assert result.L1.tolist() == [0, 0, 0]
    assert result.L3.isna().all()
    assert pd.isna(result.L2.iloc[1])


def test_phase_conflict_rejected():
    with pytest.raises(ValueError, match="conflict"):
        device_phase_energy(frame(L2=[1, 2, 3]), HistoricalMeasurement(per_phase={"L2": "sensor.a"}),
                            PhaseConnection(phases=["L1"]), flow="load")


def test_directional_pv_pair_not_inverted_twice():
    result = device_phase_energy(frame(total=[-2, 0.1, None]),
                                 HistoricalMeasurement(total={"entity_import": "sensor.in", "entity_export": "sensor.out"}),
                                 PhaseConnection(phases=["L1"]), flow="generation")
    assert result.L1.iloc[:2].tolist() == [-2, 0.1]
    assert pd.isna(result.L1.iloc[2])


@pytest.mark.parametrize("flow", ["load", "generation"])
def test_invalid_magnitude_not_zero(flow):
    result = device_phase_energy(frame(total=[-1, float("inf"), 0]),
                                 HistoricalMeasurement(total="sensor.a"),
                                 PhaseConnection(phases=["L1"]), flow=flow)
    assert result.L1.iloc[:2].isna().all()
    assert result.L1.iloc[2] == 0


def test_channel_mismatch_rejected():
    with pytest.raises(ValueError, match="channels"):
        device_phase_energy(frame(L2=[1, 2, 3]), HistoricalMeasurement(per_phase={"L1": "sensor.a"}),
                            PhaseConnection(phases=["L1", "L2"]), flow="load")


@pytest.mark.parametrize("phase", ["L1", "L2", "L3"])
@pytest.mark.parametrize("channel", ["total", "L1"])
def test_single_terminal_charger(phase, channel):
    meter = {"total": "sensor.ev"} if channel == "total" else {"per_phase": {"L1": "sensor.ev"}}
    charger = ChargerConfig(id="test", max_current=16, phase_mapping=[phase],
                            historical_measurement=meter)
    assert charger.grid_phases(1) == charger.grid_phases(3) == (phase,)
    assert ChargerConfig.model_validate_json(charger.model_dump_json()) == charger
    result = charger_phase_energy(frame(**{channel: [1, None, -1]}), charger)
    assert result[phase].iloc[0] == 1
    assert result[phase].iloc[1:].isna().all()
    assert (result.drop(columns=phase) == 0).all().all()


def test_single_terminal_rejects_disconnected_channels():
    with pytest.raises(ValueError, match="terminal L1"):
        ChargerConfig(id="test", max_current=16, phase_mapping=["L2"], single_phase_terminal="L2")
    with pytest.raises(ValueError, match="terminal L1"):
        ChargerConfig(id="test", max_current=16, phase_mapping=["L2"],
                      historical_measurement={"per_phase": {"L2": "sensor.ev"}})
