"""Test fixed heating, modulation and shared DHW phase current limits."""

import os
from dataclasses import replace
from unittest.mock import patch

import pytest
from mip import BINARY, CONTINUOUS, HIGHS, Model, OptimizationStatus, maximize

from dao.prog.config.models.phase import GridPhaseLimits, PhaseConnection
from dao.prog.heating_phase_loads import (
    boiler_connection,
    register_fixed_heating,
    register_modulating_heating,
)
from dao.prog.phase_limits import PhaseCurrentBalance
from dao.prog.scenarios import load, runner

L1 = PhaseConnection(phases=("L1",))
L2 = PhaseConnection(phases=("L2",))


@pytest.mark.parametrize("shared,own,hp,expected", [
    (False, L1, L2, L1), (False, None, L2, None),
    (True, None, L2, L2), (True, L1, None, L1),
    (True, L1, L1, L1),
])
def test_boiler_connection(shared, own, hp, expected):
    assert boiler_connection(own, hp, shared) == expected


def test_conflicting_shared_connection():
    with pytest.raises(ValueError, match="connections differ"):
        boiler_connection(L1, L2, True)


@pytest.mark.parametrize("nominal", [-1.0, float("inf"), float("nan")])
def test_invalid_fixed_heating_power(nominal):
    with pytest.raises(ValueError, match="finite and nonnegative"):
        register_fixed_heating(PhaseCurrentBalance(1), L1, [1], nominal)


@pytest.mark.parametrize("nominal_kw,expected", [(1.5, 1), (3.0, 0)])
def test_fixed_heating_ev_budget(nominal_kw, expected):
    model = Model(solver_name=HIGHS)
    model.threads = 1
    model.verbose = 0
    ev = model.add_var(var_type=BINARY)
    heat = model.add_var(var_type=BINARY)
    model += heat == 1
    balance = PhaseCurrentBalance(1)
    balance.add_current("L1", 0, 16 * ev)
    register_fixed_heating(balance, L1, [heat], nominal_kw)
    balance.apply(model, GridPhaseLimits(max_current_per_phase=(25, 25, 25)))
    model.objective = maximize(ev)
    model.optimize()
    assert model.num_solutions > 0
    assert ev.x == pytest.approx(expected)


@pytest.mark.parametrize("ev_current,expected", [(16, 2.07), (25, 0)])
def test_modulation(ev_current, expected):
    model = Model(solver_name=HIGHS)
    model.threads = 1
    model.verbose = 0
    on = model.add_var(var_type=BINARY)
    power = model.add_var(var_type=CONTINUOUS, lb=0, ub=2.5)
    model += power <= 2.5 * on
    model += power >= 0.5 * on
    balance = PhaseCurrentBalance(1)
    balance.add_current("L1", 0, ev_current)
    register_modulating_heating(balance, L1, [power])
    balance.apply(model, GridPhaseLimits(max_current_per_phase=(25, 25, 25)))
    model.objective = maximize(power)
    model.optimize()
    assert model.num_solutions > 0
    assert power.x == pytest.approx(expected, abs=1e-6)


run_scenarios = pytest.mark.skipif(
    os.environ.get("DAO_RUN_SCENARIOS", "").strip() in ("", "0", "false"),
    reason="set DAO_RUN_SCENARIOS=1 to run full solver scenarios",
)


@run_scenarios
@pytest.mark.parametrize("case,limit,shared,boiler_power_w,feasible", [
    ("boiler-instant-start-at-setpoint", 7, False, None, True),
    ("boiler-instant-start-at-setpoint", 6, False, None, False),
    ("boiler-instant-start-at-setpoint", 7, False, 2000, False),
    ("boiler-instant-start-at-setpoint", 7, True, None, True),
    ("boiler-heatpump-power-exclusive", 7, True, None, True),
    ("boiler-heatpump-onoff-exclusive", 7, True, None, True),
    ("heatpump-mild-day-idle", 0, False, None, True),
    ("heatpump-cold-day-runs", 0, False, None, False),
])
def test_heating_scenario(case, limit, shared, boiler_power_w, feasible):
    base = load([case])[0]
    shared_connection = {"phases": ["L1"]}
    config = {
        **base.config_patch,
        "grid.phase_limits": {"max_current_per_phase": [limit, 25, 25]},
        "boiler.boiler_heated_by_heatpump": shared,
        "boiler.phase_connection": None if shared or case.startswith("heatpump-") else shared_connection,
        "heating.phase_connection": shared_connection,
    }
    if boiler_power_w is not None:
        config["boiler.elec_power"] = boiler_power_w
    expect = {k: v for k, v in base.expect.items() if k != "objective_within_baseline"}
    scenario = replace(base, id=f"phase-{case}-{limit}-{shared}-{boiler_power_w}",
                       config_patch=config, expect=expect)
    observed = {}
    original_checks = runner.run_tier_a

    def observe(rc):
        observed["log"] = rc.log_text
        observed["status"] = rc.model.status if rc.model is not None else None
        if rc.num_solutions > 0:
            observed["boiler"] = {u: v for (u,), v in rc.mv.items("boiler_heat")} if rc.mv.has("boiler_heat") else {}
            observed["boiler_energy"] = {u: v for (u,), v in rc.mv.items("c_b")}
            observed["hp"] = {u: v for (u,), v in rc.mv.items("hp_on")}
            observed["hp_energy"] = {u: v for (u,), v in rc.mv.items("c_hp")}
        return original_checks(rc)

    with patch.object(runner, "run_tier_a", side_effect=observe):
        result = runner.run_scenario(scenario, threads=1)
    if not feasible:
        assert result.status == runner.STATUS_INFEASIBLE, result.failures
        assert observed["status"] == OptimizationStatus.INFEASIBLE
        assert "No phase-constrained plan found" in observed["log"]
        return
    assert result.status == runner.STATUS_PASS, result.failures
    assert "Grid phase planning constraints" in observed["log"]
    if case.startswith("heatpump-"):
        assert sum(observed["hp"].values()) == pytest.approx(0)
        assert sum(observed["hp_energy"].values()) == pytest.approx(0)
        return
    assert "Boiler: phase planning on L1" in observed["log"]
    if shared:
        assert "(heat pump DHW mode)" in observed["log"]
    if "exclusive" in case:
        assert "Heat pump: phase planning on L1" in observed["log"]
        assert sum(observed["hp_energy"].values()) > 0
    for u, heat in observed["boiler"].items():
        boiler_kw = 1.5 * heat
        hp_kw = observed["hp_energy"][u] / 0.25
        assert (boiler_kw + hp_kw) / 0.230 <= limit + 1e-5
        if shared:
            assert heat + observed["hp"][u] <= 1 + 1e-5
    if case == "boiler-instant-start-at-setpoint":
        assert observed["boiler"][0] > 0.5
        assert 0 < observed["boiler_energy"][0] < 1.5 * 0.25


@run_scenarios
@pytest.mark.parametrize("phase,expected", [("L1", 2.5392), ("L2", 3.15)])
def test_boiler_partial_interval_with_ev(phase, expected):
    base = load(["6.7"])[0]
    config = {
        **base.config_patch,
        "grid.phase_limits": {"max_current_per_phase": [20, 25, 25]},
        "chargers": [{"id": "a", "max_current": 16}, {"id": "b", "max_current": 16}],
        "electric_vehicle[0].charger": "a",
        "electric_vehicle[1].charger": "b",
        "electric_vehicle[0].charge_stages": [
            {"ampere": 0, "efficiency": 1}, {"ampere": 16, "efficiency": 0.92}
        ],
        "boiler.phase_connection": {"phases": [phase]},
        "boiler.boiler_heated_by_heatpump": False,
        "boiler.entity_instant_start": "input_boolean.boiler_direct_opwarmen",
    }
    ev = {**base.ev, "wished_level": 80.0, "ready": "+1h",
          "other": {**base.ev["other"], "plugged_in": False, "wished_level": 35.0}}
    states = {**base.states, "sensor.boiler_gemeten": "50",
              "input_boolean.boiler_direct_opwarmen": "on"}
    scenario = replace(base, id=f"phase-boiler-ev-{phase}", config_patch=config,
                       ev=ev, states=states, expect={"solved": True})
    observed = {}
    original_checks = runner.run_tier_a

    def observe(rc):
        if rc.num_solutions > 0:
            observed["energy"] = sum(v for (e, u), v in rc.mv.items("ev_accu_in") if e == 0)
            observed["other"] = sum(v for (e, u), v in rc.mv.items("ev_accu_in") if e == 1)
            observed["amps"] = {u: v / 0.230 for (e, u), v in rc.mv.items("p_ev") if e == 0}
            observed["heat"] = {u: v for (u,), v in rc.mv.items("boiler_heat")}
            observed["first_boiler_energy"] = rc.mv.value("c_b", 0)
        return original_checks(rc)

    with patch.object(runner, "run_tier_a", side_effect=observe):
        result = runner.run_scenario(scenario, threads=1)
    assert result.status == runner.STATUS_PASS, result.failures
    assert observed["other"] == pytest.approx(0, abs=1e-6)
    assert observed["energy"] == pytest.approx(expected, abs=0.003)
    assert 0 < observed["first_boiler_energy"] < 0.375
    for u, amps in observed["amps"].items():
        assert amps + (1.5 / 0.230 * observed["heat"][u] if phase == "L1" else 0) <= 20 + 1e-5


@pytest.mark.parametrize("full,feasible", [(0, False), (1, True)])
def test_fixed_heating_export_offset(full, feasible):
    model = Model(solver_name=HIGHS)
    model.threads = 1
    model.verbose = 0
    on = model.add_var(var_type=BINARY)
    model += on == 1
    balance = PhaseCurrentBalance(1)
    register_fixed_heating(balance, L1, [on], 1.5, full=[on if full else 0])
    balance.add_generation(L1, 0, 3.0, 3.0)
    balance.apply(model, GridPhaseLimits(max_current_per_phase=(10, 25, 25)))
    model.optimize()
    assert (model.num_solutions > 0) == feasible


def test_heating_uses_existing_power_fields():
    from dao.prog.config.models.devices.boiler import BoilerEnabled
    from dao.prog.config.models.devices.heating import HeatingEnabled

    for cls in (BoilerEnabled, HeatingEnabled):
        assert "phase_connection" in cls.model_fields
        assert "peak_power_w" not in cls.model_fields
