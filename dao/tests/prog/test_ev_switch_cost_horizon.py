"""Regression test for EV switching costs at the planning horizon."""

from unittest.mock import patch

import pytest

from dao.prog.scenarios import runner
from dao.prog.scenarios.loader import parse_scenario


@pytest.mark.parametrize(
    "already_charging,price_now,penalty,target,expected_on,expected_switches",
    [
        (False, 0.31, 0.10, 56.8, False, 0),
        (True,  0.31, 0.10, 56.8, True,  0),
        (True,  0.40, 0.10, 56.8, False, 2),
        (True,  0.31, 0.00, 56.8, False, 2),
        (True,  0.31, 0.10, 20.0, False, 0),
    ],
    ids=[
        "idle-wait",
        "active-continue",
        "active-profitable-interruption",
        "active-zero-penalty",
        "target-reached",
    ],
)
def test_ev_switch_cost_horizon(
    already_charging, price_now, penalty,
    target, expected_on, expected_switches,
):
    scenario = parse_scenario({
        "id": "ev-switch-cost-horizon",
        "description": "Respect the current charging state",
        "start": "2026-01-14 07:00",
        "prices": {"cons": [price_now, 0.30] + [0.30] * 22},
        "solar": [0] * 24,
        "baseload": [0] * 24,
        "config_patch": {
            "battery": [],
            "solar": [],
            "machines": [],
            "boiler.boiler_present": False,
            "heating.heater_present": False,
            "electric_vehicle[0].capacity": 10.0,
            "electric_vehicle[0].charge_three_phase": False,
            "electric_vehicle[0].charge_stages": [
                {"ampere": 0, "efficiency": 1.0},
                {"ampere": 16, "efficiency": 1.0},
            ],
            "electric_vehicle[0].switch_cost": penalty,
            "electric_vehicle[0].low_soc_cost": 0.0,
            "electric_vehicle[0].charge_scheduler.level_margin": 0,
        },
        "ev": {
            "target": "Golf",
            "plugged_in": True,
            "position": "home",
            "actual_soc": 20.0,
            "wished_level": target,
            "ready": "+2h",
            "remove_stop_entity": True,
        },
        "expect": {"solved": True},
    })

    original_resolve = runner.resolve_ev
    original_checks = runner.run_case_checks
    measured = {}

    def resolve_ev(scenario, config):
        expanded = original_resolve(scenario, config)
        ev = config["electric_vehicle"][0]
        expanded.states[ev["charge_switch"]] = (
            "on" if already_charging else "off"
        )
        expanded.states[ev["entity_set_charging_ampere"]] = (
            "16" if already_charging else "0"
        )
        return expanded

    def capture_checks(expect, ctx):
        measured["power"] = [
            ctx.mv.value("p_ev", 0, u)
            for u in range(8)
        ]
        measured["energy"] = sum(
            ctx.mv.value("ev_accu_in", 0, u)
            for u in range(8)
        )
        measured["switches"] = ctx.mv.value(
            "ev_start_stops_sum", 0
        )
        return original_checks(expect, ctx)

    with patch.object(runner, "resolve_ev", resolve_ev), \
         patch.object(runner, "run_case_checks", capture_checks):
        result = runner.run_scenario(scenario)

    assert result.status == "PASS", result.failures

    print("\nAlready charging:", already_charging)
    print("Power per interval:", measured["power"])
    print("Battery energy:", measured["energy"])
    print("Switches:", measured["switches"])
    print("Objective:", result.objective)

    assert measured["energy"] == pytest.approx(
        (target - 20.0) / 10.0, abs=0.002
    )
    assert (measured["power"][0] > 0.001) == expected_on
    if penalty > 0 or target == 20.0:
        assert measured["switches"] == pytest.approx(expected_switches)


@pytest.mark.parametrize("active_index", [0, 1])
@pytest.mark.parametrize("price_now", [0.31, 0.40])
def test_ev_switch_cost_independent(active_index, price_now):
    config_patch = {
        "battery": [],
        "solar": [],
        "machines": [],
        "boiler.boiler_present": False,
        "heating.heater_present": False,
        "grid.max_power": 17,
    }

    for e in range(2):
        prefix = f"electric_vehicle[{e}]"
        config_patch.update({
            f"{prefix}.capacity": 10.0,
            f"{prefix}.charge_three_phase": False,
            f"{prefix}.charge_stages": [
                {"ampere": 0, "efficiency": 1.0},
                {"ampere": 16, "efficiency": 1.0},
            ],
            f"{prefix}.switch_cost": 0.10,
            f"{prefix}.low_soc_cost": 0.0,
            f"{prefix}.charge_scheduler.level_margin": 0,
            f"{prefix}.entity_stop_charging": None,
        })

    car = {
        "plugged_in": True,
        "position": "home",
        "actual_soc": 20.0,
        "wished_level": 56.8,
        "instant_charge": False,
        "ready": "+2h",
    }

    scenario = parse_scenario({
        "id": "ev-switch-cost-independent",
        "description": "Independent EV horizon switching costs",
        "options": "options_2ev",
        "start": "2026-01-14 07:00",
        "prices": {"cons": [price_now] + [0.30] * 23},
        "solar": [0] * 24,
        "baseload": [0] * 24,
        "config_patch": config_patch,
        "ev": {
            "target": "Golf",
            **car,
            "other": dict(car),
        },
        "expect": {"solved": True},
    })

    original_resolve = runner.resolve_ev
    original_checks = runner.run_case_checks
    measured = {}

    def resolve_ev(scenario, config):
        expanded = original_resolve(scenario, config)
        for e, ev in enumerate(config["electric_vehicle"]):
            expanded.states[ev["charge_switch"]] = (
                "on" if e == active_index else "off"
            )
            expanded.states[ev["entity_set_charging_ampere"]] = (
                "16" if e == active_index else "0"
            )
        return expanded

    def capture_checks(expect, ctx):
        for e in range(2):
            measured[e] = {
                "power": [
                    ctx.mv.value("p_ev", e, u)
                    for u in range(8)
                ],
                "energy": sum(
                    ctx.mv.value("ev_accu_in", e, u)
                    for u in range(8)
                ),
                "switches": ctx.mv.value(
                    "ev_start_stops_sum", e
                ),
            }
        return original_checks(expect, ctx)

    with patch.object(runner, "resolve_ev", resolve_ev), \
         patch.object(runner, "run_case_checks", capture_checks):
        result = runner.run_scenario(scenario)

    assert result.status == "PASS", result.failures

    for e in range(2):
        print(f"\nEV {e}, initially active: {e == active_index}")
        print(measured[e])

        expected_on = e == active_index and price_now == 0.31
        expected_switches = (
            2 if e == active_index and price_now == 0.40 else 0
        )

        assert measured[e]["energy"] == pytest.approx(
            3.68, abs=0.002
        )
        assert (measured[e]["power"][0] > 0.001) == expected_on
        assert measured[e]["switches"] == pytest.approx(
            expected_switches
        )
