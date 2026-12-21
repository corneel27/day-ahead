"""Machine peak envelopes and joint phase-aware EV/machine scheduling."""

import os
from dataclasses import replace
from datetime import datetime, timedelta
from unittest.mock import patch

import pytest
from mip import BINARY, HIGHS, Model, OptimizationStatus, maximize
from pydantic import ValidationError

from dao.prog.config.models.devices.machines import MachineProgram
from dao.prog.config.models.phase import GridPhaseLimits, PhaseConnection
from dao.prog.machine_phase_loads import interval_peak_w, register_machine_load
from dao.prog.phase_limits import PhaseCurrentBalance
from dao.prog.scenarios import load, runner


T = datetime(2026, 1, 14, 7)


def at(minutes):
    return T + timedelta(minutes=minutes)


@pytest.mark.parametrize("begin,end,expected", [
    (-15, 0, 0), (0, 15, 2000), (15, 30, 500), (10, 20, 2000),
    (0, 60, 2000), (30, 60, 0),
])
def test_peak_overlap(begin, end, expected):
    assert interval_peak_w([2000, 500], T, at(begin), at(end)) == expected


def test_partial_first_start_envelope():
    # A 10-minute later start can push the previous high-power step into
    # the next quarter. Reserve that peak instead of averaging it away.
    assert interval_peak_w([2000, 500], T, at(15), at(30), at(10)) == 2000


@pytest.mark.parametrize("power,peak", [([2000], 1000), ([1000], -1),
                                       ([1000], float("nan")), ([], 1000)])
def test_invalid_peak(power, peak):
    with pytest.raises(ValidationError):
        MachineProgram(name="test", power=power, peak_power_w=peak)


def test_optional_peak():
    assert MachineProgram(name="test", power=[1000]).peak_power_w is None
    assert MachineProgram(name="test", power=[1000], peak_power_w=2000).peak_power_w == 2000


@pytest.mark.parametrize("peak,expected", [(None, 1), (3000, 0)])
def test_hourly_peak_with_running_program(peak, expected):
    model = Model(solver_name=HIGHS)
    model.threads = 1
    model.verbose = 0
    ev = model.add_var(var_type=BINARY)
    balance = PhaseCurrentBalance(1)
    balance.add_current("L1", 0, 16 * ev)
    register_machine_load(balance, PhaseConnection(phases=("L1",)),
                          [2000, 100, 100, 100], peak, [(at(5), at(60))],
                          [], at(5), T, at(60))
    balance.apply(model, GridPhaseLimits(max_current_per_phase=(25, 25, 25)))
    model.objective = maximize(ev)
    model.optimize()
    assert model.num_solutions > 0
    assert ev.x == pytest.approx(expected)


def test_hourly_peak_not_mean():
    model = Model(solver_name=HIGHS)
    model.threads = 1
    model.verbose = 0
    ev = model.add_var(var_type=BINARY)
    start = model.add_var(var_type=BINARY)
    model += start == 1
    balance = PhaseCurrentBalance(1)
    balance.add_current("L1", 0, 16 * ev)
    register_machine_load(balance, PhaseConnection(phases=("L1",)),
                          [3000, 0, 0, 0], None, [(T, at(60))], [(T, start)], T)
    balance.apply(model, GridPhaseLimits(max_current_per_phase=(25, 25, 25)))
    model.objective = maximize(ev)
    model.optimize()
    assert model.num_solutions > 0
    assert ev.x == pytest.approx(0)


@pytest.mark.skipif(
    os.environ.get("DAO_RUN_SCENARIOS", "").strip() in ("", "0", "false"),
    reason="set DAO_RUN_SCENARIOS=1 to run full solver scenarios",
)
@pytest.mark.parametrize("mode,phase,limit,peak,expected", [
    ("same-phase", "L1", 20, None, 1.6928),
    ("other-phase", "L2", 20, None, 3.15),
    ("running", "L1", 20, None, 2.5392),
    ("peak-override", "L1", 25, 3000, 1.6928),
    ("impossible", "L1", 8, None, None),
    ("flexible-window", "L1", 20, None, 3.15),
])
def test_joint_machine_ev_plan(mode, phase, limit, peak, expected):
    base = load(["6.7"])[0]
    profile_w = 1000 if peak else 2000
    config = {
        **base.config_patch,
        "grid.phase_limits": {"max_current_per_phase": [limit, 25, 25]},
        "chargers": [{"id": "a", "max_current": 16}, {"id": "b", "max_current": 16}],
        "electric_vehicle[0].charger": "a",
        "electric_vehicle[1].charger": "b",
        "electric_vehicle[0].charge_stages": [
            {"ampere": 0, "efficiency": 1}, {"ampere": 16, "efficiency": 0.92}
        ],
        "machines[0].phase_connection": {"phases": [phase]},
        "machines[0].programs[1].power": [profile_w] * 6,
        "machines[0].programs[1].peak_power_w": peak,
    }
    ev = {
        **base.ev, "wished_level": 80.0, "ready": "+2h",
        "other": {**base.ev["other"], "plugged_in": False, "wished_level": 35.0},
    }
    states = {
        **base.states,
        "input_datetime.start_window_wasmachine": "07:00:00",
        "input_datetime.end_window_wasmachine": "10:00:00" if mode == "flexible-window" else "08:30:00",
        "input_select.program_vaatwasser": "off",
    }
    if mode == "running":
        states.update({
            "input_datetime.calculated_start_wasmachine": "2026-01-14 06:45:00",
            "input_datetime.calculated_stop_wasmachine": "2026-01-14 08:15:00",
        })
    scenario = replace(base, id=f"machine-phase-{mode}", description=mode,
                       config_patch=config, ev=ev, states=states, expect={"solved": True})
    observed = {}
    original_checks = runner.run_tier_a

    def observe(rc):
        observed["log"] = rc.log_text
        observed["status"] = rc.model.status if rc.model is not None else None
        if rc.num_solutions > 0:
            observed["energy"] = sum(v for (e, u), v in rc.mv.items("ev_accu_in") if e == 0)
            observed["other_energy"] = sum(v for (e, u), v in rc.mv.items("ev_accu_in") if e == 1)
            observed["starts"] = [r for (m, r), v in rc.mv.items("ma_start") if m == 0 and v > 0.5]
            observed["amps"] = {u: v / 0.230 for (e, u), v in rc.mv.items("p_ev") if e == 0}
            observed["machine_energy"] = sum(v for (m, u), v in rc.mv.items("c_ma_u") if m == 0)
        return original_checks(rc)

    with patch.object(runner, "run_tier_a", side_effect=observe):
        result = runner.run_scenario(scenario, threads=1)
    if expected is None:
        assert result.status == runner.STATUS_INFEASIBLE, result.failures
        assert observed["status"] == OptimizationStatus.INFEASIBLE
        assert "No phase-constrained plan found" in observed["log"]
        return
    assert result.status == runner.STATUS_PASS, result.failures
    assert observed["other_energy"] == pytest.approx(0, abs=1e-6)
    assert observed["energy"] == pytest.approx(expected, abs=0.003)
    if mode == "running":
        assert observed["starts"] == []
        active = range(5)
        assert observed["machine_energy"] == pytest.approx(2.5)
    else:
        assert len(observed["starts"]) == 1
        start = observed["starts"][0]
        if mode != "flexible-window":
            assert start == 0
        active = range(start, start + 6)
        assert observed["machine_energy"] == pytest.approx(profile_w * 6 / 4000)
    # Independently verify the full selected stage power, not duty-averaged energy.
    for u, amps in observed["amps"].items():
        machine_amps = (peak or profile_w) / 230 if u in active else 0
        assert amps + (machine_amps if phase == "L1" else 0) <= limit + 1e-5
        if phase == "L2":
            assert machine_amps <= 25 + 1e-5
