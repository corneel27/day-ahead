"""Full DAO scenarios for phase-aware EV target feasibility."""

import os
from dataclasses import replace
from unittest.mock import patch

import pytest

from dao.prog.scenarios import load, runner

pytestmark = pytest.mark.skipif(
    os.environ.get("DAO_RUN_SCENARIOS", "").strip() in ("", "0", "false"),
    reason="set DAO_RUN_SCENARIOS=1 to run the full solver scenarios",
)


@pytest.mark.parametrize(
    "limit,flexible,golf_limit,tesla_limit,strategy,expected_total",
    [
        (32, False, 16, 16, "minimize cost", 19.65),
        (25, True, 16, 16, "minimize cost", 19.65),
        (25, False, 16, 16, "minimize cost", 17.4248),
        (25, False, 5, 16, "minimize cost", 16.5),
        (25, False, 5, 5, "minimize cost", 0.0),
        (25, False, 16, 16, "minimize consumption", 17.4248),
    ],
)
def test_phase_aware_scheduled_targets(
    limit, flexible, golf_limit, tesla_limit, strategy, expected_total
):
    base = load(["6.7"])[0]
    stages = [{"ampere": 0, "efficiency": 1.0}]
    if flexible:
        stages.append({"ampere": 8, "efficiency": 1.0})
    stages.append({"ampere": 16, "efficiency": 0.92})
    config = {
        **base.config_patch,
        "chargers": [
            {"id": "charger_1", "max_current": golf_limit, "group": "test_group"},
            {"id": "charger_2", "max_current": tesla_limit, "group": "test_group"},
        ],
        "charger_groups": [{"name": "test_group", "max_current_per_phase": [limit] * 3}],
        "electric_vehicle[0].charger": "charger_1",
        "electric_vehicle[1].charger": "charger_2",
        "electric_vehicle[0].charge_stages": stages,
        "optimize.strategy.value": strategy,
    }
    ev = {
        **base.ev,
        "wished_level": 80.0,
        "ready": "+2h",
        "other": {**base.ev["other"], "wished_level": 65.0, "ready": "+2h"},
    }
    scenario = replace(
        base, id="phase-targets", description="Phase-aware scheduled targets",
        config_patch=config, ev=ev, expect={"solved": True},
    )
    measured = {}
    original_checks = runner.run_tier_a

    def observe(rc):
        if rc.num_solutions > 0:
            mv = rc.mv
            power = dict(mv.items("p_ev"))
            energy = dict(mv.items("ev_accu_in"))
            intervals = sorted({u for e, u in power})
            measured["peak"] = max(
                power[0, u] / 0.230 + power[1, u] / 0.690 for u in intervals
            )
            measured["energy"] = [
                sum(v for (e, u), v in energy.items() if e == car)
                for car in range(2)
            ]
            measured["stops"] = [mv.value("ev_start_stops_sum", e) for e in range(2)]
            measured["log"] = rc.log_text
        return original_checks(rc)

    with patch.object(runner, "run_tier_a", side_effect=observe):
        result = runner.run_scenario(scenario, threads=1)
    assert result.status == runner.STATUS_PASS, result.failures
    assert measured["peak"] <= limit + 1e-5
    golf, tesla = measured["energy"]
    assert golf <= 3.15 + 1e-5
    assert tesla <= 16.5 + 1e-5
    assert golf + tesla == pytest.approx(expected_total, abs=0.003)
    if golf_limit < 6:
        assert golf == pytest.approx(0, abs=1e-6)
        assert measured["stops"][0] == 0
    if tesla_limit < 6:
        assert tesla == pytest.approx(0, abs=1e-6)
        assert measured["stops"][1] == 0
    assert "laadtekort" in measured["log"]


@pytest.mark.parametrize(
    "mode,group_limit,tesla_limit,golf_direct,stop_entity,tesla_target",
    [
        ("lower-current", 10, 16, False, True, 45.0),
        ("priority", 25, 16, False, True, 65.0),
        ("two-instant", 25, 16, True, True, 45.0),
        ("blocked", 25, 5, False, True, 45.0),
        ("small-no-stop", 25, 16, False, False, 36.0),
    ],
)
def test_phase_aware_instant_charge(
    mode, group_limit, tesla_limit, golf_direct, stop_entity, tesla_target
):
    base = load(["6.7"])[0]
    stages = [
        {"ampere": 0, "efficiency": 1.0},
        {"ampere": 8, "efficiency": 0.95},
        {"ampere": 16, "efficiency": 0.95},
    ]
    config = {
        **base.config_patch,
        "chargers": [
            {"id": "charger_1", "max_current": 16, "group": "test_group"},
            {"id": "charger_2", "max_current": tesla_limit, "group": "test_group"},
        ],
        "charger_groups": [{"name": "test_group", "max_current_per_phase": [group_limit] * 3}],
        "electric_vehicle[0].charger": "charger_1",
        "electric_vehicle[1].charger": "charger_2",
        "electric_vehicle[0].charge_stages": (
            [stages[0], stages[2]] if mode == "priority" else stages
        ),
        "electric_vehicle[1].charge_stages": (
            [stages[0], stages[2]] if mode == "priority" else stages
        ),
        "optimize.strategy.value": "minimize cost",
    }
    if golf_direct:
        config["electric_vehicle[0].entity_instant_start"] = "input_boolean.golf_direct"
        config["electric_vehicle[0].entity_instant_level"] = "input_number.golf_direct_level"
    if not stop_entity:
        config["electric_vehicle[1].entity_stop_charging"] = None
    ev = {
        **base.ev,
        "instant_charge": golf_direct,
        "wished_level": 80.0,
        "ready": "+2h",
        "other": {
            **base.ev["other"], "instant_charge": True,
            "wished_level": tesla_target, "ready": "+15m",
        },
    }
    scenario = replace(
        base, id=f"phase-instant-{mode}", description=mode,
        config_patch=config, ev=ev, expect={"solved": True},
        prices_cons=[0.80] + [0.05] * (len(base.prices_cons) - 1),
    )
    measured = {}
    original_checks = runner.run_tier_a

    def observe(rc):
        if rc.num_solutions > 0:
            mv = rc.mv
            power = dict(mv.items("p_ev"))
            energy = dict(mv.items("ev_accu_in"))
            intervals = sorted({u for e, u in power})
            measured["peak"] = max(
                power[0, u] / 0.230 + power[1, u] / 0.690 for u in intervals
            )
            measured["first"] = [energy[e, 0] for e in range(2)]
            measured["first_amps"] = [power[0, 0] / 0.230, power[1, 0] / 0.690]
            measured["energy"] = [
                sum(v for (e, u), v in energy.items() if e == car)
                for car in range(2)
            ]
            measured["log"] = rc.log_text
        return original_checks(rc)

    with patch.object(runner, "run_tier_a", side_effect=observe):
        result = runner.run_scenario(scenario, threads=1)
    assert result.status == runner.STATUS_PASS, result.failures
    assert measured["peak"] <= group_limit + 1e-5
    golf, tesla = measured["energy"]
    target = 55 * (tesla_target - 35) / 100
    if mode == "blocked":
        assert tesla == pytest.approx(0, abs=1e-6)
        assert golf == pytest.approx(3.15, abs=0.003)
    else:
        assert tesla == pytest.approx(target, abs=0.003)
        assert measured["first"][1] > 0.01
        assert measured["first_amps"][1] <= tesla_limit + 1e-5
    if mode == "lower-current":
        assert measured["first_amps"][1] == pytest.approx(8, abs=1e-5)
    if mode == "priority":
        assert measured["first_amps"][1] == pytest.approx(16, abs=1e-5)
        assert golf < 3.15 - 0.01
    if mode == "two-instant":
        assert golf == pytest.approx(3.15, abs=0.003)
    if mode == "small-no-stop":
        assert measured["first"][1] == pytest.approx(target, abs=0.003)
        assert "geen stop-entiteit geconfigureerd" in measured["log"]


@pytest.mark.parametrize("instant", [False, True])
def test_three_phase_car_on_single_phase_charger(instant):
    base = load(["6.7"])[0]
    config = {
        **base.config_patch,
        "chargers": [{"id": "shed", "max_current": 16, "group": "shared", "phase_mapping": ["L2"]}],
        "charger_groups": [{"name": "shared", "max_current_per_phase": [5, 16, 5]}],
        "electric_vehicle[1].charger": "shed",
        "electric_vehicle[1].charge_stages": [
            {"ampere": 0, "efficiency": 1.0}, {"ampere": 16, "efficiency": 0.95},
        ],
    }
    ev = {
        **base.ev,
        "other": {**base.ev["other"], "instant_charge": instant,
                  "wished_level": 65.0, "ready": "+2h"},
    }
    scenario = replace(base, id=f"single-terminal-{instant}", description="Single-phase charger",
                       config_patch=config, ev=ev, expect={"solved": True})
    original_checks = runner.run_tier_a
    powers = []

    def observe(rc):
        if rc.num_solutions > 0:
            powers.extend(p for (e, u), p in dict(rc.mv.items("p_ev")).items() if e == 1)
        return original_checks(rc)

    with patch.object(runner, "run_tier_a", side_effect=observe):
        result = runner.run_scenario(scenario, threads=1)
    assert result.status == runner.STATUS_PASS, result.failures
    assert max(powers) == pytest.approx(3.68, abs=1e-5)

@pytest.mark.parametrize("scope", ["group", "grid"])
@pytest.mark.parametrize("position,plugged", [("away", True), ("home", False)])
def test_absent_ev_leaves_capacity_for_connected_ev(scope, position, plugged):
    base = load(["6.7"])[0]
    chargers = [{"id": name, "max_current": 16} for name in ("one", "two")]
    cfg = {
        **base.config_patch,
        "chargers": chargers,
        "battery": [], "machines": [], "solar": [],
        "heating.heater_present": False, "boiler.boiler_present": False,
        "electric_vehicle[0].charger": "one",
        "electric_vehicle[1].charger": "two",
    }
    limits = {"max_current_per_phase": [16] * 3}
    if scope == "group":
        for charger in chargers:
            charger["group"] = "shared"
        cfg["charger_groups"] = [{"name": "shared", **limits}]
    else:
        cfg["grid.phase_limits"] = limits
    ev = {
        **base.ev, "wished_level": 80.0, "ready": "+2h",
        "other": {
            **base.ev["other"], "position": position, "plugged_in": plugged,
            "wished_level": 65.0, "ready": "+2h",
        },
    }
    case = replace(base, config_patch=cfg, ev=ev, expect={"solved": True})
    delivered = []
    checks = runner.run_tier_a

    def observe(rc):
        if rc.num_solutions:
            energy = dict(rc.mv.items("ev_accu_in"))
            for car in range(2):
                delivered.append(sum(v for (e, _), v in energy.items() if e == car))
        return checks(rc)

    with patch.object(runner, "run_tier_a", side_effect=observe):
        result = runner.run_scenario(case, threads=1)
    assert result.status == runner.STATUS_PASS, result.failures
    assert delivered == pytest.approx([3.15, 0], abs=0.003)
