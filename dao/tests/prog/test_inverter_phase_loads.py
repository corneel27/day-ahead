"""Per-phase import/export bounds and end-to-end AC inverter planning."""
import os
from dataclasses import replace
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from mip import BINARY, CONTINUOUS, HIGHS, Model, OptimizationStatus, maximize

from dao.prog.config.models.phase import GridPhaseLimits, PhaseConnection
from dao.prog.inverter_phase_loads import (
    inverter_power_range,
    register_ac_pv,
    register_battery,
)
from dao.prog.machine_phase_loads import interval_min_w
from dao.prog.phase_limits import PhaseCurrentBalance
from dao.prog.scenarios import load, runner


def connection(phase="L1", **kwargs):
    return PhaseConnection(phases=[phase], **kwargs)


def limits(amps=20, **kwargs):
    return GridPhaseLimits(max_current_per_phase=[amps, 25, 25], **kwargs)


def model():
    m = Model(solver_name=HIGHS)
    m.verbose = 0
    m.threads = 1
    return m


def solve(m, objective):
    m.objective = maximize(objective)
    assert m.optimize() == OptimizationStatus.OPTIMAL


@pytest.mark.parametrize("phase,expected", [("L1", 1), ("L2", 0)])
def test_pv_offsets_only_same_phase(phase, expected):
    m = model()
    ev = m.add_var(var_type=BINARY)
    balance = PhaseCurrentBalance(1)
    balance.add_current("L1", 0, 16 * ev)
    # 0.5 kWh over 15 minutes = 2 kW; no new PV peak rating needed.
    register_ac_pv(balance, connection(phase), [0.5], [0.25])
    balance.apply(m, limits(12))
    solve(m, ev)
    assert ev.x == pytest.approx(expected)


@pytest.mark.parametrize("minimum,expected", [(0, 0), (6, 1)])
def test_export_requires_continuous_load(minimum, expected):
    m = model()
    pv = m.add_var(var_type=BINARY)
    balance = PhaseCurrentBalance(1)
    balance.add_current("L1", 0, 6, minimum)
    register_ac_pv(balance, connection(), [3 * 0.25 * pv], [0.25])
    balance.apply(m, limits(10))
    solve(m, pv)
    assert pv.x == pytest.approx(expected)


def test_zero_forecast_does_not_reserve_output():
    m = model()
    ev = m.add_var(var_type=BINARY)
    balance = PhaseCurrentBalance(1)
    balance.add_current("L1", 0, 16 * ev)
    register_ac_pv(balance, connection(), [0], [0.1])
    balance.apply(m, limits(16))
    solve(m, ev)
    assert ev.x == pytest.approx(1)


def test_partial_pv_interval():
    m = model()
    ev = m.add_var(var_type=BINARY)
    balance = PhaseCurrentBalance(1)
    balance.add_current("L1", 0, 16 * ev)
    register_ac_pv(balance, connection(), [0.2], [0.1])
    balance.apply(m, limits(10))
    solve(m, ev)
    assert ev.x == pytest.approx(1)


@pytest.mark.parametrize("wiring", [
    {"phases": ["L1"], "power_factor": 0.8},
    {"phases": ["L1", "L2"], "connection": "line_to_line"},
])
def test_noncollinear_not_cancelled(wiring):
    m = model()
    load = m.add_var(var_type=BINARY)
    balance = PhaseCurrentBalance(1)
    con = PhaseConnection(**wiring)
    balance.add_power(con, 0, 12 / con.amps_per_kw()["L1"] * load)
    balance.add_generation(connection(), 0, 8 * 0.230, 8 * 0.230)
    balance.apply(m, limits(15))
    solve(m, load)
    assert load.x == pytest.approx(0)


@pytest.mark.parametrize("power,minimum,expected_lower,expected_upper", [
    (0.5, 0, 0.5, 0.5), (0.5, 1, 0, 1), (1.5, 1, 1.5, 1.5),
])
def test_inverter_power_range(power, minimum, expected_lower, expected_upper):
    m = model()
    p = m.add_var(var_type=CONTINUOUS, lb=power, ub=power)
    lower, upper = inverter_power_range(m, p, 1, minimum)
    solve(m, p)
    assert lower.x == pytest.approx(expected_lower)
    assert upper.x == pytest.approx(expected_upper)


@pytest.mark.parametrize("direction", ["charge", "discharge"])
def test_battery_direction_and_reserve(direction):
    m = model()
    c = m.add_var(var_type=CONTINUOUS, ub=3 if direction == "charge" else 0)
    d = m.add_var(var_type=CONTINUOUS, ub=3 if direction == "discharge" else 0)
    balance = PhaseCurrentBalance(1)
    battery = SimpleNamespace(minimum_power=0, phase_connection=connection())
    register_battery(m, balance, battery, [c], [d], [1], [1])
    balance.apply(m, limits(10, reserve_current_per_phase=[2, 0, 0]))
    solve(m, c + d)
    assert c.x + d.x == pytest.approx(1.84, abs=1e-6)


@pytest.mark.parametrize("minimum,discharge,expected", [(0, 1.5, 1), (1000, 1.5, 1), (1000, 0.5, 0)])
def test_battery_discharge_compensates_ev_only_if_continuous(minimum, discharge, expected):
    m = model()
    ev = m.add_var(var_type=BINARY)
    c = m.add_var(var_type=CONTINUOUS, ub=0)
    d = m.add_var(var_type=CONTINUOUS, lb=discharge, ub=discharge)
    balance = PhaseCurrentBalance(1)
    balance.add_current("L1", 0, 16 * ev)
    battery = SimpleNamespace(minimum_power=minimum, phase_connection=connection())
    register_battery(m, balance, battery, [c], [d], [0], [1])
    balance.apply(m, limits(14))
    solve(m, ev)
    assert ev.x == pytest.approx(expected)


def test_battery_pulse_peak_can_block_average():
    m = model()
    c = m.add_var(var_type=CONTINUOUS, ub=0.5)
    d = m.add_var(var_type=CONTINUOUS, ub=0)
    active = m.add_var(var_type=BINARY)
    balance = PhaseCurrentBalance(1)
    battery = SimpleNamespace(minimum_power=1000, phase_connection=connection())
    register_battery(m, balance, battery, [c], [d], [active], [0])
    balance.apply(m, limits(4))
    solve(m, c)
    assert c.x == pytest.approx(0)


@pytest.mark.parametrize("begin,end,expected", [(0, 15, 2000), (0, 30, 500), (-5, 15, 0), (15, 35, 0)])
def test_machine_minimum_profile(begin, end, expected):
    t = datetime(2026, 1, 14, 7)
    assert interval_min_w([2000, 500], t, t + timedelta(minutes=begin),
                          t + timedelta(minutes=end)) == expected


run_scenarios = pytest.mark.skipif(os.environ.get("DAO_RUN_SCENARIOS") != "1",
                                   reason="set DAO_RUN_SCENARIOS=1")


@run_scenarios
@pytest.mark.parametrize("phase,amps,can_switch,ev_target,expected", [
    ("L1", 12, True, 80, 3.15),
    ("L2", 12, True, 80, 0),
    ("L1", 7, True, 30, 0),
    ("L1", 7, False, 30, None),
    ("L1", 8, False, 90, 3.3856),  # full EV intervals allow forecast export offset
    ("L1", 8, False, 80, None),  # target cap forces a partial interval, no curtailment
])
def test_pv_ev_integration(phase, amps, can_switch, ev_target, expected):
    base = load(["6.7"])[0]
    cfg = {
        **base.config_patch,
        "grid.phase_limits": {"max_current_per_phase": [amps, 25, 25]},
        "chargers": [{"id": "a", "max_current": 16}, {"id": "b", "max_current": 16}],
        "electric_vehicle[0].charger": "a", "electric_vehicle[1].charger": "b",
        "electric_vehicle[0].charge_stages": [
            {"ampere": 0, "efficiency": 1}, {"ampere": 16, "efficiency": 0.92}],
        "boiler.boiler_present": False,
        "solar": [{"name": "roof", "tilt": 35, "orientation": 0,
                   "capacity": 2.0, "yield_factor": 0.9, "ml_prediction": False,
                   "entity_pv_switch": "input_boolean.pv_woning_aan_uit" if can_switch else None,
                   "phase_connection": {"phases": [phase]}}],
        "battery[0].solar": [],
    }
    ev = {**base.ev, "wished_level": float(ev_target), "ready": "+1h",
          "other": {**base.ev["other"], "plugged_in": False, "wished_level": 35.0}}
    scenario = replace(base, id=f"phase-pv-ev-{phase}-{amps}-{can_switch}-{ev_target}",
                       solar=[2.0] + [0.0] * 23, config_patch=cfg, ev=ev,
                       expect={"solved": True})
    observed = {}
    original = runner.run_tier_a

    def observe(rc):
        observed["status"] = rc.model.status if rc.model is not None else None
        observed["log"] = rc.log_text
        if rc.num_solutions > 0:
            observed["energy"] = sum(v for (e, u), v in rc.mv.items("ev_accu_in") if e == 0)
            observed["other"] = sum(v for (e, u), v in rc.mv.items("ev_accu_in") if e == 1)
            observed["pv"] = dict(rc.mv.items("pv_ac"))
            observed["power"] = {u: v for (e, u), v in rc.mv.items("p_ev") if e == 0}
        return original(rc)

    with patch.object(runner, "run_tier_a", side_effect=observe):
        result = runner.run_scenario(scenario, threads=1)
    if expected is None:
        assert result.status == runner.STATUS_INFEASIBLE, result.failures
        assert observed["status"] == OptimizationStatus.INFEASIBLE
        assert "No phase-constrained plan found" in observed["log"]
        return
    assert result.status == runner.STATUS_PASS, result.failures
    assert observed["other"] == pytest.approx(0, abs=1e-6)
    assert observed["energy"] == pytest.approx(expected, abs=0.003)
    assert "AC PV roof: phase planning" in observed["log"]
    for u in range(4):
        solar_kw = observed["pv"][(0, u)] / 0.25 if phase == "L1" else 0
        assert (observed["power"][u] - solar_kw) / 0.230 <= amps + 1e-5
    if amps == 7:
        assert sum(observed["pv"].values()) == pytest.approx(0, abs=1e-6)
    if expected > 0:
        assert sum(observed["pv"].values()) > 0


@run_scenarios
@pytest.mark.parametrize("case,direction", [
    ("battery-small-capacity-charges", "charge"),
    ("price-evening-spike", "discharge"),
    ("solar-bell-evening-spike", "hybrid"),
])
def test_battery_ac_flow_integration(case, direction):
    base = load([case])[0]
    cfg = {**base.config_patch,
           "grid.phase_limits": {"max_current_per_phase": [8, 25, 25]},
           "battery[0].phase_connection": {"phases": ["L1"]}}
    scenario = replace(base, id=f"phase-inverter-{case}", config_patch=cfg, expect={"solved": True})
    observed = {}
    original = runner.run_tier_a

    def observe(rc):
        if rc.num_solutions > 0:
            observed["charge"] = dict(rc.mv.items("ac_to_dc"))
            observed["discharge"] = dict(rc.mv.items("ac_from_dc"))
            observed["dc_pv"] = dict(rc.mv.items("pv_prod_dc_sum"))
            observed["log"] = rc.log_text
        return original(rc)

    with patch.object(runner, "run_tier_a", side_effect=observe):
        result = runner.run_scenario(scenario, threads=1)
    assert result.status == runner.STATUS_PASS, result.failures
    assert "Battery Accu1: AC phase planning on L1" in observed["log"]
    # Boiler is unmapped in these fixtures, as is standalone AC PV. Only the
    # battery inverter can affect the L1 balance, even with DC-coupled solar.
    assert max(observed["charge"].values()) <= 8 * 0.230 + 1e-5
    assert max(observed["discharge"].values()) <= 8 * 0.230 + 1e-5
    if direction == "charge":
        assert sum(observed["charge"].values()) > 0.1
    elif direction == "discharge":
        assert sum(observed["discharge"].values()) > 0.1
    else:
        assert sum(observed["dc_pv"].values()) > 0.1
        assert sum(observed["discharge"].values()) > 0.1
