"""Regression tests for EV charging in partial planning intervals."""

import pytest

from dao.prog.scenarios import runner
from dao.prog.scenarios.loader import parse_scenario


def _charger_mapping(mapped):
    if not mapped:
        return {}
    return {
        "chargers": [{"id": "test", "max_current": 16}],
        "electric_vehicle[0].charger": "test",
    }


@pytest.mark.parametrize("mapped", [False, True], ids=["unmapped", "mapped"])
@pytest.mark.parametrize("minutes", [3, 7, 12])
def test_ev_start_and_deadline_in_same_interval(monkeypatch, mapped, minutes):
    scenario = parse_scenario({
        "id": "ev-partial-first-interval",
        "description": "EV calculation starts at 16:07, deadline in first interval",
        "start": "2026-01-14 16:00",
        "start_offset_seconds": 420,
        "prices": {"cons": [0.30] * 24},
        "solar": [0] * 24,
        "baseload": [0] * 24,
        "config_patch": {
            "battery": [],
            "solar": [],
            "machines": [],
            "boiler.boiler_present": False,
            "heating.heater_present": False,
            **_charger_mapping(mapped),
            "electric_vehicle[0].capacity": 40.0,
            "electric_vehicle[0].charge_three_phase": True,
            "electric_vehicle[0].charge_stages": [
                {"ampere": 0, "efficiency": 1.0},
                {"ampere": 16, "efficiency": 0.94},
            ],
            "electric_vehicle[0].switch_cost": 0.0,
            "electric_vehicle[0].low_soc_cost": 0.0,
            "electric_vehicle[0].charge_scheduler.level_margin": 0,
        },
        "ev": {
            "target": "Golf",
            "plugged_in": True,
            "position": "home",
            "actual_soc": 30.0,
            "wished_level": 32.5,
            "ready": f"+{minutes}m",
        },
        "expect": {"solved": True},
    })

    captured = {}
    original_checks = runner.run_case_checks

    def capture_checks(expect, ctx):
        captured["energy"] = ctx.mv.value("ev_accu_in", 0, 0)
        captured["duty"] = ctx.mv.value("stage_factor", 0, 1, 0)
        return original_checks(expect, ctx)

    monkeypatch.setattr(runner, "run_case_checks", capture_checks)

    from dao.prog import da_debug

    da_debug._ensure_day_ahead_importable()
    from dao.prog.day_ahead import DaCalc

    original_dispatch = DaCalc._dispatch_ev

    def capture_dispatch(self, *args, **kwargs):
        import inspect

        bound = inspect.signature(original_dispatch).bind(
            self, *args, **kwargs
        )
        captured["dispatch"] = dict(bound.arguments)
        return original_dispatch(self, *args, **kwargs)

    monkeypatch.setattr(DaCalc, "_dispatch_ev", capture_dispatch)

    result = runner.run_scenario(scenario)

    assert result.status == "PASS", result.failures

    if minutes <= 7:
        assert captured["energy"] == pytest.approx(0, abs=1e-6)
        assert captured["dispatch"]["ampere"] == 0
        assert captured["dispatch"]["stop_time"] is None
        return

    assert captured["energy"] == pytest.approx(
        11.04 * 0.94 * 5 / 60, abs=0.0011
    )
    assert captured["duty"] == pytest.approx(1.0, abs=0.002)

    assert "dispatch" in captured
    expected_stop = "2026-01-14 16:12:00" if mapped else "2026-01-14 16:12"
    assert captured["dispatch"]["stop_time"] == expected_stop


def test_instant_charge_with_partial_first_interval(monkeypatch):
    scenario = parse_scenario({
        "id": "ev-instant-partial-first-interval",
        "description": "Instant charging requires two partial intervals",
        "start": "2026-01-14 16:00",
        "start_offset_seconds": 420,
        "options": "options_2ev",
        "prices": {"cons": [0.30] * 24},
        "solar": [0] * 24,
        "baseload": [0] * 24,
        "config_patch": {
            "battery": [],
            "solar": [],
            "machines": [],
            "boiler.boiler_present": False,
            "heating.heater_present": False,
            "electric_vehicle[1].capacity": 40.0,
            "electric_vehicle[1].charge_three_phase": True,
            "electric_vehicle[1].charge_stages": [
                {"ampere": 0, "efficiency": 1.0},
                {"ampere": 16, "efficiency": 0.94},
            ],
            "electric_vehicle[1].switch_cost": 0.0,
            "electric_vehicle[1].low_soc_cost": 0.0,
            "electric_vehicle[1].charge_scheduler.level_margin": 0,
        },
        "ev": {
            "target": "tesla",
            "plugged_in": True,
            "position": "home",
            "actual_soc": 30.0,
            "wished_level": 36.0,
            "instant_charge": True,
            "ready": "+8h",
        },
        "expect": {"solved": True, "scheduled": True},
    })

    captured = {}
    original_checks = runner.run_case_checks

    def capture_checks(expect, ctx):
        captured["energy_first"] = ctx.mv.value("ev_accu_in", 1, 0)
        captured["energy_second"] = ctx.mv.value("ev_accu_in", 1, 1)
        return original_checks(expect, ctx)

    monkeypatch.setattr(runner, "run_case_checks", capture_checks)

    result = runner.run_scenario(scenario)

    assert result.status == "PASS", result.failures
    assert captured["energy_first"] > 0
    assert captured["energy_second"] > 0
    assert (
        captured["energy_first"] + captured["energy_second"]
    ) == pytest.approx(2.4, abs=0.0011)


@pytest.mark.parametrize("mapped", [False, True], ids=["unmapped", "mapped"])
def test_ev_deadline_inside_predicted_hour(monkeypatch, mapped):
    scenario = parse_scenario({
        "id": "ev-deadline-predicted-hour",
        "description": "EV deadline inside an hourly prediction interval",
        "start": "2026-01-14 16:00",
        "prices": {
            "cons": [0.40] * 24,
            "predicted": {"cons": [0.10, 0.10]},
        },
        "solar": [0] * 26,
        "baseload": [0] * 26,
        "config_patch": {
            "battery": [],
            "solar": [],
            "machines": [],
            "boiler.boiler_present": False,
            "heating.heater_present": False,
            **_charger_mapping(mapped),
            "electric_vehicle[0].capacity": 40.0,
            "electric_vehicle[0].charge_three_phase": True,
            "electric_vehicle[0].charge_stages": [
                {"ampere": 0, "efficiency": 1.0},
                {"ampere": 16, "efficiency": 0.94},
            ],
            "electric_vehicle[0].switch_cost": 0.0,
            "electric_vehicle[0].low_soc_cost": 0.0,
            "electric_vehicle[0].charge_scheduler.level_margin": 0,
        },
        "ev": {
            "target": "Golf",
            "plugged_in": True,
            "position": "home",
            "actual_soc": 30.0,
            "wished_level": 45.0,
            "ready": "+1480m",
        },
        "expect": {"solved": True, "scheduled": True},
    })

    captured = {}
    original_checks = runner.run_case_checks

    def capture_checks(expect, ctx):
        captured["energy"] = [
            ctx.mv.value("ev_accu_in", 0, u)
            for u in range(98)
        ]
        captured["duty"] = ctx.mv.value("stage_factor", 0, 1, 96)
        return original_checks(expect, ctx)

    monkeypatch.setattr(runner, "run_case_checks", capture_checks)

    result = runner.run_scenario(scenario)

    assert result.status == "PASS", result.failures

    assert sum(captured["energy"][:96]) == pytest.approx(0, abs=0.0011)
    assert captured["energy"][96] == pytest.approx(6.0, abs=0.0011)
    assert captured["energy"][97] == pytest.approx(0, abs=0.0011)

    assert captured["duty"] == pytest.approx(
        6.0 / (11.04 * 0.94 * 40 / 60),
        abs=0.001,
    )
