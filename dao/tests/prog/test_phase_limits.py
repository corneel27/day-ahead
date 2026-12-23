"""Tests for optional phase current limits, wiring conversions and full EV scheduling."""

import os
from dataclasses import replace
from unittest.mock import patch

import pytest
from mip import BINARY, HIGHS, Model, maximize
from pydantic import ValidationError

from dao.prog.config.models.grid import GridConfig
from dao.prog.config.models.phase import GridPhaseLimits, PhaseConnection
from dao.prog.phase_limits import PhaseCurrentBalance
from dao.prog.scenarios import load, runner


def test_auto_grid_power_preserves_manual_cap_and_applies_reserve_separately():
    limits = {"max_current_per_phase": [25]*3, "reserve_current_per_phase": [1]*3}
    assert GridConfig(max_power=12, phase_limits=limits).effective_max_power == 12
    limits["auto_max_power"] = True
    grid = GridConfig(max_power=12, phase_limits=limits)
    assert grid.effective_max_power == pytest.approx(17.25)
    assert grid.max_power == 12
    assert GridConfig.model_validate(grid.model_dump()).effective_max_power == pytest.approx(17.25)
    with pytest.raises(ValidationError):
        GridPhaseLimits(max_current_per_phase=[0]*3, auto_max_power=True)


def test_legacy_grid_config():
    assert GridConfig().phase_limits is None


@pytest.mark.parametrize("data", [
    {"max_current_per_phase": [25, 25]},
    {"max_current_per_phase": [25, -1, 25]},
    {"max_current_per_phase": [25, float("nan"), 25]},
    {"max_current_per_phase": [25, 25, 25], "reserve_current_per_phase": [26, 0, 0]},
])
def test_invalid_grid_limits(data):
    with pytest.raises(ValidationError):
        GridPhaseLimits.model_validate(data)


@pytest.mark.parametrize("data", [
    {"phases": ["L1", "L1"]},
    {"phases": ["L4"]},
    {"phases": ["L1"], "connection": "line_to_line"},
    {"phases": ["L1", "L2"], "connection": "line_to_line", "power_fractions": [0.5, 0.5]},
    {"phases": ["L1", "L2"], "power_fractions": [0.7, 0.4]},
    {"phases": ["L1"], "power_factor": 0},
])
def test_invalid_wiring(data):
    with pytest.raises(ValidationError):
        PhaseConnection.model_validate(data)


@pytest.mark.parametrize("data,expected", [
    ({"phases": ["L2"]}, {"L2": 1000 / 230}),
    ({"phases": ["L1", "L3"]}, {"L1": 500 / 230, "L3": 500 / 230}),
    ({"phases": ["L1", "L3"], "power_fractions": [0.75, 0.25]},
     {"L1": 750 / 230, "L3": 250 / 230}),
    ({"phases": ["L1", "L2", "L3"]}, {p: 1000 / 690 for p in ("L1", "L2", "L3")}),
    ({"phases": ["L1", "L3"], "connection": "line_to_line"}, {"L1": 2.5, "L3": 2.5}),
    ({"phases": ["L2"], "power_factor": 0.8}, {"L2": 1000 / (230 * 0.8)}),
])
def test_nominal_current_conversion(data, expected):
    assert PhaseConnection.model_validate(data).amps_per_kw() == pytest.approx(expected)


def test_generic_loads_share_a_phase_balance():
    model = Model(solver_name=HIGHS)
    model.threads = 1
    model.verbose = 0
    ev = model.add_var(var_type=BINARY)
    machine = model.add_var(var_type=BINARY)
    other_phase = model.add_var(var_type=BINARY)
    balance = PhaseCurrentBalance(2)
    balance.add_current("L1", 0, 16 * ev)
    balance.add_power(PhaseConnection(phases=("L1",)), 0, 2.3 * machine)
    balance.add_current("L2", 0, 16 * other_phase)
    balance.add_current("L1", 1, 16 * ev)
    count = balance.apply(model, GridPhaseLimits(
        max_current_per_phase=(25, 25, 25), reserve_current_per_phase=(2, 0, 0)
    ))
    assert count == 6
    model.objective = maximize(2 * ev + machine + other_phase)
    model.optimize()
    assert model.num_solutions > 0
    assert ev.x == pytest.approx(1)
    assert machine.x == pytest.approx(0)
    assert other_phase.x == pytest.approx(1)


@pytest.mark.skipif(
    os.environ.get("DAO_RUN_SCENARIOS", "").strip() in ("", "0", "false"),
    reason="set DAO_RUN_SCENARIOS=1 to run full solver scenarios",
)
@pytest.mark.parametrize("mode,limits,reserve,rotated,shared,expected", [
    ("control", [32, 32, 32], [0, 0, 0], False, False, 19.65),
    ("grid-reserve", [32, 32, 32], [7, 0, 0], False, False, 17.4248),
    ("rotated", [32, 32, 32], [7, 0, 0], True, False, 19.65),
    ("group-and-grid", [32, 32, 32], [0, 0, 0], False, True, 17.4248),
    ("missing-phase", [32, 32, 0], [0, 0, 0], False, False, 3.15),
])
def test_full_grid_phase_balance(mode, limits, reserve, rotated, shared, expected):
    base = load(["6.7"])[0]
    mapping = ["L2", "L3", "L1"] if rotated else ["L1", "L2", "L3"]
    config = {
        **base.config_patch,
        "grid.phase_limits": {
            "max_current_per_phase": limits,
            "reserve_current_per_phase": reserve,
        },
        "chargers": [
            {"id": "a", "max_current": 16, "group": "a", "phase_mapping": mapping},
            {"id": "b", "max_current": 16, "group": "a" if shared else "b"},
        ],
        "charger_groups": [
            {"name": "a", "max_current_per_phase": [25 if shared else 32] * 3},
            {"name": "b", "max_current_per_phase": [32] * 3},
        ],
        "electric_vehicle[0].charger": "a",
        "electric_vehicle[1].charger": "b",
        "electric_vehicle[0].charge_stages": [
            {"ampere": 0, "efficiency": 1}, {"ampere": 16, "efficiency": 0.92}
        ],
    }
    ev = {
        **base.ev, "wished_level": 80.0, "ready": "+2h",
        "other": {**base.ev["other"], "wished_level": 65.0, "ready": "+2h"},
    }
    scenario = replace(base, id=f"grid-phase-{mode}", description=mode,
                       config_patch=config, ev=ev, expect={"solved": True})
    measured = {}
    original_checks = runner.run_tier_a

    def observe(rc):
        if rc.num_solutions > 0:
            power = dict(rc.mv.items("p_ev"))
            energy = dict(rc.mv.items("ev_accu_in"))
            measured["total"] = sum(energy.values())
            measured["peak"] = [max(
                power[1, u] / 0.690 + (
                    power[0, u] / 0.230 if phase == mapping[0] else 0
                ) for e, u in power if e == 0
            ) for phase in ("L1", "L2", "L3")]
        return original_checks(rc)

    with patch.object(runner, "run_tier_a", side_effect=observe):
        result = runner.run_scenario(scenario, threads=1)
    assert result.status == runner.STATUS_PASS, result.failures
    assert measured["total"] == pytest.approx(expected, abs=0.003)
    for i, peak in enumerate(measured["peak"]):
        assert peak + reserve[i] <= limits[i] + 1e-5
    if shared:
        assert measured["peak"][0] <= 25 + 1e-5
    if mode == "control":
        assert measured["peak"][0] == pytest.approx(32)
    if mode == "rotated":
        assert measured["peak"][1] == pytest.approx(32)
