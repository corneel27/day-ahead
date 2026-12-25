"""Configuration tests for optional historical measurements."""

from datetime import datetime

import pytest
from pydantic import ValidationError

from dao.prog.config.models.devices.battery import BatteryConfig
from dao.prog.config.models.devices.boiler import BoilerEnabled
from dao.prog.config.models.devices.charger import ChargerConfig
from dao.prog.config.models.devices.heating import HeatingEnabled
from dao.prog.config.models.devices.machines import MachineConfig
from dao.prog.config.models.devices.solar import SolarConfig
from dao.prog.config.models.grid import GridConfig
from dao.prog.config.models.historical_measurement import (
    DirectionalEnergy,
    GridPhaseHistory,
    HistoricalMeasurement,
    signal_entities,
)


def test_total_sensor():
    model = HistoricalMeasurement(total="sensor.pv_ac")
    assert model.total == "sensor.pv_ac"
    assert model.per_phase is None
    assert signal_entities(model.total) == ("sensor.pv_ac",)
    assert HistoricalMeasurement.model_validate_json(model.model_dump_json()) == model


def test_directional_pair():
    model = HistoricalMeasurement(total={"entity_import": "sensor.in", "entity_export": "sensor.out"})
    assert isinstance(model.total, DirectionalEnergy)
    assert signal_entities(model.total) == ("sensor.in", "sensor.out")


@pytest.mark.parametrize("data", [
    {},
    {"total": "sensor.a", "per_phase": {"L1": "sensor.b"}},
    {"per_phase": {}},
    {"per_phase": {"L4": "sensor.a"}},
    {"total": "invalid"},
    {"total": {"entity_import": "sensor.a"}},
    {"total": {"entity_import": "sensor.a", "entity_export": "sensor.a"}},
    {"per_phase": {"L1": "sensor.a", "L2": "sensor.a"}},
    {"per_phase": {"L1": "sensor.a", "L2": {"entity_import": "sensor.b", "entity_export": "sensor.a"}}},
    {"total": "sensor.a", "unexpected": 1},
])
def test_invalid_measurement(data):
    with pytest.raises(ValidationError):
        HistoricalMeasurement.model_validate(data)


def test_grid_history_optional():
    assert GridConfig().phase_history is None
    grid = GridConfig(phase_history={"per_phase": {"L1": "sensor.grid"},
                                    "history_start": "2026-12-10T12:15:00+01:00"})
    assert grid.phase_history.history_start == datetime.fromisoformat("2026-12-10T12:15:00+01:00")
    assert GridConfig.model_validate_json(grid.model_dump_json(by_alias=True)) == grid


@pytest.mark.parametrize("data", [
    {"per_phase": {}},
    {"per_phase": {"L1": "sensor.a", "L3": "sensor.a"}},
    {"per_phase": {"L1": "sensor.a"}, "history_start": "2026-12-10T12:15:00"},
])
def test_invalid_grid_history(data):
    with pytest.raises(ValidationError):
        GridPhaseHistory.model_validate(data)


def test_rotated_charger_history_roundtrip():
    charger = ChargerConfig(id="test", max_current=16, phase_mapping=["L2", "L3", "L1"],
                            historical_measurement={"per_phase": {"L1": "sensor.a", "L2": "sensor.b", "L3": "sensor.c"}})
    assert charger.phase_mapping == ("L2", "L3", "L1")
    assert charger.historical_measurement.per_phase["L1"] == "sensor.a"
    assert ChargerConfig.model_validate_json(charger.model_dump_json()) == charger
    assert ChargerConfig(id="legacy", max_current=16).historical_measurement is None


@pytest.mark.parametrize("cls", [ChargerConfig, SolarConfig, BatteryConfig, BoilerEnabled, HeatingEnabled, MachineConfig])
def test_device_history_is_optional(cls):
    assert cls.model_fields["historical_measurement"].default is None
    assert not cls.model_fields["historical_measurement"].is_required()
    assert "historical_measurement" in cls.model_json_schema()["properties"]


def test_configuration_loader_preserves_history(tmp_path):
    from pathlib import Path

    import yaml

    from dao.prog.config.loader import ConfigurationLoader

    root = Path(__file__).resolve().parents[3]
    options = yaml.safe_load((root / "dao/data/options_example.yaml").read_text())
    options.setdefault("grid", {})["phase_history"] = {
        "per_phase": {"L1": "sensor.grid"},
        "history_start": "2026-12-10T12:15:00+01:00",
    }
    options["chargers"] = [{"id": "test", "max_current": 16,
                             "historical_measurement": {"total": "sensor.charger"}}]
    options["solar"][0]["historical_measurement"] = {"total": "sensor.pv"}
    path = tmp_path / "options.yaml"
    path.write_text(yaml.safe_dump(options))
    (tmp_path / "secrets.yaml").write_text("{}\n")
    config = ConfigurationLoader(path).load_and_validate()
    assert config.grid.phase_history.per_phase["L1"] == "sensor.grid"
    assert config.chargers[0].historical_measurement.total == "sensor.charger"
    assert config.solar[0].historical_measurement.total == "sensor.pv"
    result = config.model_dump(mode="json", by_alias=True)
    assert result["grid"]["phase_history"]["per_phase"] == {"L1": "sensor.grid"}
    assert result["chargers"][0]["historical_measurement"]["total"] == "sensor.charger"
    assert result["solar"][0]["historical_measurement"]["total"] == "sensor.pv"
