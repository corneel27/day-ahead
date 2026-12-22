"""Exercise the new call site in the full replay optimizer."""
import os
from dataclasses import replace

import pytest

from dao.prog import day_ahead as da
from dao.prog import phase_history_runtime as runtime
from dao.prog.phase_history_plan import select_phase_history
from dao.prog.phase_profile_store import (
    PhaseProfileSnapshot,
    plan_signature,
    save_phase_profile,
)
from dao.prog.scenarios import load, runner


@pytest.mark.skipif(
    os.environ.get("DAO_RUN_SCENARIOS", "").strip().lower() in ("", "0", "false"),
    reason="set DAO_RUN_SCENARIOS=1 to run full solver scenarios",
)
@pytest.mark.parametrize(
    "valid,expected,amps",
    [
        (True, 17.4248, 7),
        (False, 19.65, 0),
        (True, None, 33),
        (True, None, -33),
    ],
)
def test_phase_baseload_changes_actual_ev_capacity(tmp_path, monkeypatch, valid, expected, amps):
    base = load(["6.7"])[0]
    cfg = {
        **base.config_patch,
        "baseload.calc_period_days": 28,
        "grid.phase_limits": {"max_current_per_phase": [32, 32, 32]},
        "grid.phase_history": {"per_phase": {"L1": "sensor.grid1"}},
        "chargers": [
            {"id": key, "max_current": 16, "group": key,
             "historical_measurement": {"per_phase": {
                 phase: f"sensor.{key}_{phase.lower()}" for phase in ("L1", "L2", "L3")}}}
            for key in ("a", "b")
        ],
        "charger_groups": [{"name": key, "max_current_per_phase": [32]*3} for key in ("a", "b")],
        "electric_vehicle[0].charger": "a",
        "electric_vehicle[1].charger": "b",
        "electric_vehicle[0].charge_stages": [
            {"ampere": 0, "efficiency": 1}, {"ampere": 16, "efficiency": 0.92}],
    }
    ev = {**base.ev, "wished_level": 80.0, "ready": "+2h",
          "other": {**base.ev["other"], "wished_level": 65.0, "ready": "+2h"}}
    scenario = replace(base, id=f"historical-phase-{valid}-{amps}", description="Historical phase base load",
                       config_patch=cfg, ev=ev, expect={"solved": True})
    observed = {}
    path = tmp_path / "phase_baseload.json"

    def apply(balance, config, db_ha, zone, interval_starts, **kwargs):
        selection = {k: kwargs[k] for k in ("charger_ids", "machine_indices", "hp_enabled", "boiler_enabled")}
        plan = select_phase_history(config, **selection)
        assert set(plan.corrections) == {"charger:a", "charger:b"}
        start, end = runtime.profile_window(kwargs["now"], zone, 28)
        snapshot = PhaseProfileSnapshot(version=1, signature=plan_signature(plan),
            time_zone=zone, start=start, end=end, min_days=2, phases=("L1",),
            energy_kwh=((amps * 0.230 if valid else None,),) * 168,
            sample_days=(4 if valid else 0,) * 168, possible_days=(4,) * 168)
        save_phase_profile(path, snapshot)
        kwargs["allow_refresh"] = False
        observed["applied"] = runtime.apply_historical_profile(
            balance, config, db_ha, zone, interval_starts, path=path, **kwargs)
        return observed["applied"]

    original = runner.run_tier_a
    def observe(rc):
        observed["solutions"] = rc.num_solutions
        observed["log"] = rc.log_text
        if rc.num_solutions > 0:
            observed["energy"] = sum(v for _, v in rc.mv.items("ev_accu_in"))
            powers = dict(rc.mv.items("p_ev"))
            observed["peak"] = max(powers[0, u] / 0.230 + powers[1, u] / 0.690
                                   for e, u in powers if e == 0)
        return original(rc)

    monkeypatch.setattr(da, "apply_historical_profile", apply)
    monkeypatch.setattr(runner, "run_tier_a", observe)
    result = runner.run_scenario(scenario, threads=1)
    assert observed["applied"] is valid
    assert "Phase diagnostics unavailable" not in observed["log"]

    if expected is None:
        assert result.status == runner.STATUS_INFEASIBLE
        assert observed["solutions"] == 0
        direction = "import" if amps > 0 else "export"
        assert f"Phase L1 {direction} conflict" in observed["log"]
        assert "minimum 33.000 A, available 32.000 A" in observed["log"]
        return

    assert result.status == runner.STATUS_PASS, result.failures
    assert observed["energy"] == pytest.approx(expected, abs=0.003)
    assert observed["peak"] <= (25 if valid else 32) + 1e-5


def test_legacy_baseload_task_also_refreshes_phase_profile(monkeypatch):
    import sys
    from types import SimpleNamespace

    from dao.prog.da_base import DaBase
    calls = []
    report = SimpleNamespace(config=object(), db_ha=object(), time_zone="Europe/Amsterdam",
                             calc_save_baseloads=lambda: calls.append("legacy"))
    monkeypatch.setitem(sys.modules, "da_report", SimpleNamespace(Report=lambda: report))
    def refresh(config, db, zone):
        assert (config, db, zone) == (report.config, report.db_ha, report.time_zone)
        calls.append("phase")
    monkeypatch.setattr(runtime, "refresh_scheduled_profile", refresh)
    DaBase.calc_baseloads()
    assert calls == ["legacy", "phase"]
