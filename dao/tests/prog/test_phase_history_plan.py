"""Selection of physical correction boundaries, independent of solver variables."""

from types import SimpleNamespace as NS

import pandas as pd
import pytest

from dao.prog import phase_history_plan as ph
from dao.prog.config.models.historical_measurement import (
    GridPhaseHistory,
    HistoricalMeasurement,
)
from dao.prog.config.models.phase import PhaseConnection


def meter(name):
    return HistoricalMeasurement(total=f"sensor.{name}")


def device(name, phase="L1", **kwargs):
    return NS(phase_connection=PhaseConnection(phases=[phase]) if phase else None,
              historical_measurement=meter(name), **kwargs)


def config():
    return NS(grid=NS(phase_history=GridPhaseHistory(per_phase={
                  "L1": "sensor.grid1", "L2": "sensor.grid2", "L3": "sensor.grid3"}),
                      phase_limits=object()),
              chargers=[], electric_vehicle=[], solar=[], battery=[], machines=[],
              heating=NS(heater_present=False), boiler=NS(boiler_present=False))


def select(cfg, **kwargs):
    return ph.select_phase_history(cfg, **({"charger_ids": [], "machine_indices": [],
                                          "hp_enabled": False, "boiler_enabled": False} | kwargs))


def charger():
    return NS(id="a", phase_mapping=("L2", "L3", "L1"), historical_measurement=
              HistoricalMeasurement(per_phase={p: f"sensor.ev{i}" for i, p in enumerate(ph.PHASES)}))


@pytest.mark.parametrize("field", ["phase_history", "phase_limits"])
def test_opt_in(field):
    cfg = config()
    setattr(cfg.grid, field, None)
    assert select(cfg) is None


def test_select_only_modeled_flows():
    cfg = config()
    cfg.chargers = [charger(), NS(id="guest", historical_measurement=None)]
    cfg.electric_vehicle = [NS(charger="a")]
    cfg.solar = [device("pv"), device("unmapped", None)]
    cfg.battery = [device("battery", solar=[NS(phase_connection=None, historical_measurement=None)])]
    cfg.machines = [device("washer"), device("other")]
    plan = select(cfg, charger_ids=["a"], machine_indices=[0])
    assert set(plan.corrections) == {"charger:a", "solar:0", "battery:0", "machine:0"}
    assert plan.corrections["battery:0"].flow == "net"
    assert plan.corrections["solar:0"].flow == "generation"


def test_missing_meter_is_not_silently_ignored():
    cfg = config()
    cfg.solar = [device("pv")]
    cfg.solar[0].historical_measurement = None
    with pytest.raises(ValueError, match="solar:0"):
        select(cfg)
    cfg.grid.phase_history = GridPhaseHistory(per_phase={"L2": "sensor.grid2"})
    assert not select(cfg).corrections


def test_charger_requires_phase_history():
    cfg = config()
    cfg.chargers = [charger()]
    cfg.electric_vehicle = [NS(charger="a")]
    cfg.chargers[0].historical_measurement = meter("ev")
    with pytest.raises(ValueError, match="Per-phase"):
        select(cfg, charger_ids=["a"])


def test_invalid_runtime_selection():
    cfg = config()
    with pytest.raises(ValueError, match="charger"):
        select(cfg, charger_ids=["a"])
    with pytest.raises(ValueError, match="machine"):
        select(cfg, machine_indices=[0])


def test_dc_meter_rejected():
    cfg = config()
    cfg.battery = [device("battery", solar=[device("dc", None)])]
    with pytest.raises(ValueError, match="DC PV"):
        select(cfg)


def shared_config():
    cfg = config()
    cfg.heating = device("hp", heater_present=True)
    cfg.boiler = device("dhw", boiler_present=True, boiler_heated_by_heatpump=True)
    cfg.boiler.historical_measurement = None
    return cfg


def test_shared_meter_only_once():
    cfg = shared_config()
    plan = select(cfg, hp_enabled=True, boiler_enabled=True)
    assert list(plan.corrections) == ["heating:shared"]
    cfg.boiler.historical_measurement = meter("dhw")
    with pytest.raises(ValueError, match="exactly one"):
        select(cfg, hp_enabled=True, boiler_enabled=True)


@pytest.mark.parametrize("flags", [{"hp_enabled": True}, {"boiler_enabled": True}])
def test_partial_shared_mode_rejected(flags):
    with pytest.raises(ValueError, match="both configured modes"):
        select(shared_config(), **flags)


def test_separate_heating():
    cfg = shared_config()
    cfg.boiler.boiler_heated_by_heatpump = False
    cfg.boiler.historical_measurement = meter("dhw")
    assert set(select(cfg, hp_enabled=True, boiler_enabled=True).corrections) == {"heating", "boiler"}
    assert set(select(cfg, hp_enabled=True).corrections) == {"heating"}


def test_end_to_end_signed_corrections(monkeypatch):
    cfg = config()
    cfg.chargers = [charger()]
    cfg.electric_vehicle = [NS(charger="a")]
    cfg.solar = [device("pv")]
    plan = select(cfg, charger_ids=["a"])
    index = pd.date_range("2026-12-01", periods=2, freq="h", tz="UTC")
    calls = []

    def read(db, measurements, start, end):
        calls.append(measurements)
        return {"grid": pd.DataFrame([[2, 1, 3], [2, 1, 3]], index=index, columns=ph.PHASES),
                "charger:a": pd.DataFrame([[1, 2, 3], [1, None, 3]], index=index, columns=ph.PHASES),
                "solar:0": pd.DataFrame({"total": [1, 1]}, index=index)}

    monkeypatch.setattr(ph, "read_measurements", read)
    result = ph.read_phase_residual(None, plan, index[0], index[-1] + pd.Timedelta(hours=1))
    assert len(calls) == 1
    assert result.iloc[0].tolist() == [0, 0, 1]
    assert result.iloc[1].isna().all()


def test_optional_heating_absent():
    cfg = config()
    cfg.heating = cfg.boiler = None
    assert select(cfg).corrections == {}


def test_real_configuration_loader(tmp_path):
    from pathlib import Path

    import yaml

    from dao.prog.config.loader import ConfigurationLoader

    root = Path(__file__).resolve().parents[3]
    options = yaml.safe_load((root / "dao/data/options_example.yaml").read_text())
    options.setdefault("grid", {}).update({
        "phase_history": {"per_phase": {"L1": "sensor.grid"}},
        "phase_limits": {"max_current_per_phase": [25, 0, 0]},
    })
    options["solar"][0].update({
        "phase_connection": {"phases": ["L1"]},
        "historical_measurement": {"total": "sensor.pv"},
    })
    path = tmp_path / "options.yaml"
    path.write_text(yaml.safe_dump(options))
    (tmp_path / "secrets.yaml").write_text("{}\n")
    cfg = ConfigurationLoader(path).load_and_validate()
    plan = select(cfg)
    assert plan.phases == ("L1",)
    assert plan.corrections["solar:0"].measurement.total == "sensor.pv"


def test_single_terminal_accepts_total_on_monitored_phase():
    cfg = config()
    cfg.chargers = [NS(id="a", phase_mapping=("L2",), historical_measurement=meter("ev"))]
    cfg.electric_vehicle = [NS(charger="a")]
    assert "charger:a" in select(cfg, charger_ids=["a"]).corrections
    cfg.grid.phase_history = GridPhaseHistory(per_phase={"L1": "sensor.grid1"})
    assert not select(cfg, charger_ids=["a"]).corrections
