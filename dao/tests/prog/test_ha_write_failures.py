import logging
import os
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from hassapi import Hass
from hassapi.exceptions import BadRequest
from hassapi.models import StateList
from requests.exceptions import ConnectTimeout

from dao.prog.config.models.devices.battery import BatteryConfig
from dao.prog.da_base import DaBase, HAStateMismatch, NotificationHandler, try_ha_write
from dao.prog.day_ahead import DaCalc


def test_set_value_checks_the_state_after_the_service_returns(monkeypatch):
    calc = DaBase.__new__(DaBase)
    result = StateList()
    monkeypatch.setattr(Hass, "set_value", Mock(return_value=result))
    calc.get_state = Mock(return_value=SimpleNamespace(state="1.20000"))

    assert calc.set_value("input_number.power", 1.2) is result

    calc.get_state.return_value.state = "unavailable"
    with pytest.raises(HAStateMismatch, match="geen getal"):
        calc.set_value("input_number.power", 1.2)


def test_write_does_not_hide_programming_errors():
    write = Mock(side_effect=TypeError("unexpected argument"))

    with pytest.raises(TypeError, match="unexpected argument"):
        try_ha_write(write, "input_number.power", value=1)


@pytest.mark.parametrize(
    ("timed", "rejected_service", "expected_services", "expected_mode"),
    [
        (False, "set_value", ["set_value", "select_option"], "Uit"),
        (True, "set_datetime", ["set_datetime", "select_option"], "Uit"),
        (True, None, ["set_datetime", "set_value", "select_option"], "Aan"),
        (False, None, ["set_value", "select_option", "set_datetime"], "Aan"),
    ],
    ids=["rejected-power", "rejected-timer", "timed-success", "untimed-success"],
)
def test_battery_dispatch_orders_writes_and_falls_back_to_off(
    timed, rejected_service, expected_services, expected_mode, caplog,
):
    battery = BatteryConfig.model_construct(
        name="Battery",
        entity_set_power_feedin="number.feedin_grid",
        entity_set_operating_mode="select.ess_operating_mode",
        entity_stop_inverter="input_datetime.stop_inverter",
    )
    calc = DaCalc.__new__(DaCalc)
    power = 12_000
    stop_time = "2026-01-14 08:15" if timed else None
    writes = []

    def call_service(service, entity_id, **data):
        writes.append((service, entity_id, data))
        if service == rejected_service:
            raise BadRequest("write rejected")
        return StateList()

    calc.call_service = call_service
    calc.get_state = Mock(return_value=SimpleNamespace(state=str(power)))

    calc._dispatch_battery(battery, power, "Aan", stop_time)

    expected_writes = {
        "set_value": ("number.feedin_grid", {"value": power}),
        "select_option": ("select.ess_operating_mode", {"option": expected_mode}),
        "set_datetime": (
            "input_datetime.stop_inverter", {"datetime": stop_time or "2000-01-01 00:00:00"}
        ),
    }
    assert writes == [(service, *expected_writes[service]) for service in expected_services]
    if rejected_service is not None:
        assert "write rejected" in caplog.text


@pytest.mark.parametrize(
    ("switch_state", "ampere", "turn_off_expected"),
    [("off", 16, False), ("on", 0, True)],
)
def test_ev_actuation_after_ampere_write_fails(switch_state, ampere, turn_off_expected):
    calc = DaCalc.__new__(DaCalc)
    calc.debug = False
    calc.set_value = Mock(side_effect=ConnectTimeout("timed out"))
    calc.turn_on = Mock()
    calc.turn_off = Mock()
    calc.call_service = Mock()

    calc._dispatch_ev(
        "EV", "switch.charger", "number.ampere", switch_state, ampere, None, None
    )

    calc.turn_on.assert_not_called()
    calc.call_service.assert_not_called()
    calc.set_value.assert_called_once_with(entity_id="number.ampere", value=ampere)
    if turn_off_expected:
        calc.turn_off.assert_called_once_with(entity_id="switch.charger")
    else:
        calc.turn_off.assert_not_called()


def test_ev_does_not_start_if_its_stop_time_write_fails():
    calc = DaCalc.__new__(DaCalc)
    calc.debug = False
    calc.set_value = Mock()
    calc.turn_on = Mock()
    calc.call_service = Mock(side_effect=BadRequest("invalid stop time"))

    calc._dispatch_ev(
        "EV", "switch.charger", "number.ampere", "off", 16,
        "input_datetime.stop", "2026-01-14 08:15",
    )

    calc.set_value.assert_called_once()
    calc.call_service.assert_called_once_with(
        entity_id="input_datetime.stop", service="set_datetime", datetime="2026-01-14 08:15"
    )
    calc.turn_on.assert_not_called()


def test_notification_write_failure_does_not_trigger_another_notification(caplog):
    hass = Mock()
    hass.set_value.side_effect = BadRequest("message too long")
    handler = NotificationHandler(hass, "input_text.notification")
    root = logging.getLogger()
    root.addHandler(handler)
    try:
        logging.warning("A warning to send to Home Assistant")
    finally:
        root.removeHandler(handler)
        handler.close()

    hass.set_value.assert_called_once()
    assert "message too long" in caplog.text


@pytest.mark.skipif(
    os.environ.get("DAO_RUN_SCENARIOS", "").strip().lower() in ("", "0", "false"),
    reason="requires the scenario solver",
)
@pytest.mark.parametrize("reject_write", [True, False], ids=["api-error", "stale-readback"])
def test_heat_pump_starts_before_power_write_failure(monkeypatch, caplog, reject_write):
    from dao.prog.da_debug import ReplayIO
    from dao.prog.scenarios import load
    from dao.prog.scenarios.build_snapshot import build_config, build_snapshot
    from dao.prog.scenarios.runner import _solar_patch

    (scenario,) = load(["heatpump-cold-day-runs"])
    config = build_config(scenario)
    hp_switch = "switch.heat_pump"
    hp_power = "number.heat_pump_power"
    hp_demand = "input_select.heat_pump_demand"
    config["heating"].update(
        adjustment="power",
        entity_hp_switch=hp_switch,
        entity_hp_power=hp_power,
        entity_hp_heat_demand=hp_demand,
    )
    snapshot = build_snapshot(scenario, config=config)
    states = snapshot["ha_states"]
    states.update({hp_switch: "off", hp_power: "0", hp_demand: "max"})
    writes = []
    set_value = DaBase.set_value

    def call_service(service, entity_id, **data):
        if entity_id == hp_switch:
            writes.append((service, entity_id))
            states[hp_switch] = service.removeprefix("turn_")
        elif entity_id == hp_power:
            writes.append((service, entity_id))
            assert data["value"] > 0
            if reject_write:
                raise BadRequest("power rejected")
        elif service == "set_value":
            states[entity_id] = str(data["value"])
        return StateList()

    monkeypatch.setattr("requests.post", Mock(side_effect=AssertionError("unexpected HA request")))
    with ReplayIO(snapshot, solver_threads=1) as replay, monkeypatch.context() as patch:
        patch.setattr(DaBase, "calc_solar_predictions", _solar_patch(scenario))
        calc = DaCalc()
        calc.debug = False
        patch.setattr(calc, "set_value", set_value.__get__(calc))
        patch.setattr(calc, "call_service", call_service)
        patch.setattr(calc, "set_state", Mock())
        patch.setattr(calc, "save_df", Mock())

        assert calc.run_task_function("calc_optimum", logfile=False) == 0
        assert replay._model.num_solutions > 0
        calc.save_df.assert_called()

    assert writes == [("turn_on", hp_switch), ("set_value", hp_power)]
    assert states[hp_switch] == "on"
    expected_error = "power rejected" if reject_write else "teruggelezen '0'"
    assert any(
        f"Home Assistant set_value mislukt voor {hp_power}" in record.getMessage()
        and expected_error in record.getMessage()
        for record in caplog.records
        if record.levelno == logging.ERROR
    )


@pytest.mark.skipif(
    os.environ.get("DAO_RUN_SCENARIOS", "").strip().lower() in ("", "0", "false"),
    reason="requires the scenario solver",
)
@pytest.mark.parametrize("reject_write", [True, False], ids=["api-error", "unchanged-state"])
def test_optimization_finishes_after_home_assistant_write_failures(
    monkeypatch, caplog, reject_write,
):
    from matplotlib.figure import Figure

    from dao.prog.da_debug import ReplayIO
    from dao.prog.scenarios import load
    from dao.prog.scenarios.build_snapshot import (
        build_config,
        build_snapshot,
        resolve_ev,
    )
    from dao.prog.scenarios.runner import _solar_patch

    (scenario,) = load(["5.1"])
    scenario.temp = [-5.0] * scenario.fixed_hours
    scenario.states["binary_sensor.heatpump_heating"] = "on"
    config = build_config(scenario)
    config["heating"]["adjustment"] = "on/off"
    temperature = config["heating"]["entity_avg_outside_temp"] = "input_number.outside"
    later_update = config["battery"][0]["entity_battery_next_action"] = "input_datetime.next_action"
    config["notifications"]["berekening"] = True
    notification = config["notifications"]["notification_entity"]
    last_activity = config["notifications"]["last_activity_entity"]
    ev = config["electric_vehicle"][1]
    schedule = ev["entity_charging_schedule"] = "input_text.charging_schedule"
    charge_switch = ev["charge_switch"]
    charging_ampere = ev["entity_set_charging_ampere"]
    expanded_ev = resolve_ev(scenario, config)
    snapshot = build_snapshot(scenario, config=config, ev_states=expanded_ev.states)
    states = snapshot["ha_states"]
    states[schedule] = "previous schedule"
    writes = []
    set_value = DaBase.set_value

    def call_service(service, entity_id, **data):
        writes.append((service, entity_id, data))
        if entity_id in (temperature, notification, last_activity):
            raise BadRequest("value rejected")
        if entity_id == schedule:
            if reject_write:
                raise BadRequest("text too long")
        elif service == "set_value":
            states[entity_id] = str(data["value"])
        elif service in ("turn_on", "turn_off"):
            states[entity_id] = service.removeprefix("turn_")
        return StateList()

    monkeypatch.setattr("requests.post", Mock(side_effect=AssertionError("unexpected HA request")))
    with ReplayIO(snapshot, solver_threads=1) as replay, monkeypatch.context() as patch:
        patch.setattr(DaBase, "calc_solar_predictions", _solar_patch(scenario))
        calc = DaCalc()
        calc.debug = False
        patch.setattr(calc, "set_value", set_value.__get__(calc))
        patch.setattr(calc, "call_service", call_service)
        patch.setattr(calc, "set_state", Mock())
        patch.setattr(calc, "save_df", Mock())
        chart = Mock()
        patch.setattr(Figure, "savefig", chart)

        assert calc.run_task_function("calc_optimum", logfile=False) == 0
        assert replay._model.num_solutions > 0
        calc.save_df.assert_called()
        chart.assert_called_once()

    entities = [entity_id for _, entity_id, _ in writes]
    assert entities.index(temperature) < entities.index(schedule)
    assert entities.index(schedule) < entities.index(charging_ampere) < entities.index(charge_switch)
    assert entities.index(charge_switch) < entities.index(later_update)
    assert entities[-1] == last_activity
    assert states[charge_switch] == "on"
    assert states[schedule] == "previous schedule"
    assert any(
        data.get("value", "").startswith("DAO calc afgerond")
        for _, entity_id, data in writes
        if entity_id == notification
    )
    assert f"Home Assistant set_value mislukt voor {schedule}" in caplog.text
    expected_error = "text too long" if reject_write else "teruggelezen tekst wijkt af"
    assert expected_error in caplog.text


@pytest.mark.skipif(
    os.environ.get("DAO_RUN_SCENARIOS", "").strip().lower() in ("", "0", "false"),
    reason="requires the scenario solver",
)
@pytest.mark.parametrize(
    ("initial_state", "final_state"),
    [("off", "off"), ("off", "on"), ("off", "unavailable"), ("off", ConnectTimeout()), ("on", "off")],
)
def test_machine_plan_lock_before_writing_times(initial_state, final_state):
    from dao.prog.da_debug import ReplayIO
    from dao.prog.scenarios import load
    from dao.prog.scenarios.build_snapshot import build_snapshot

    (scenario,) = load(["machine-lock-off-quarter"])
    scenario.states["input_boolean.lock"] = initial_state
    scenario.config_patch["solar"] = []
    with ReplayIO(build_snapshot(scenario), solver_threads=1) as replay:
        calc = DaCalc()
        get_state = calc.get_state

        def read_state(entity_id):
            if entity_id == "input_boolean.lock" and replay._model is not None:
                if isinstance(final_state, Exception):
                    raise final_state
                return SimpleNamespace(state=final_state)
            return get_state(entity_id)

        calc.get_state = read_state
        calc.debug = False
        calc.call_service = Mock(return_value=StateList())
        calc.save_df = Mock()
        calc.set_state = Mock()
        assert calc.calc_optimum()
        assert replay._model.num_solutions > 0

    times = ["input_datetime.start", "input_datetime.end"]
    writes = [
        call.kwargs["entity_id"] for call in calc.call_service.call_args_list
        if call.kwargs.get("entity_id") in times
    ]
    assert writes == (times if initial_state == final_state == "off" else [])
