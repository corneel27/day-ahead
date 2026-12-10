"""Protect persisted configuration and UI schema contracts during Pydantic upgrades."""

import json
from pathlib import Path

import pytest

from dao.prog.config.loader import (
    CURRENT_VERSION,
    VERSION_MODELS,
    ConfigurationLoader,
    ConfigValidationError,
    read_configuration,
    write_configuration,
)
from dao.prog.config.models.devices.boiler import BoilerDisabled, BoilerEnabled

EXAMPLE = Path(__file__).resolve().parents[2] / "data/options_example.yaml"


@pytest.mark.parametrize(("filename", "homeassistant"), [
    ("options.json", {"host": "supervisor", "ip port": 8123}),
    ("options.yaml", {"ip_port": "8123", "hasstoken": " "}),
    ("options.json", {"host": "Supervisor", "ip port": 8443, "protocol api": "https", "token": None}),
])
def test_migration_rejects_supervisor_port_without_token_before_writing_yaml(
    tmp_path, prices, filename, homeassistant,
):
    source = tmp_path / filename
    data = {"config_version": 2, "prices": prices, "homeassistant": homeassistant}
    original = json.dumps(data)
    source.write_text(original, encoding="utf-8")
    target = tmp_path / "options.yaml"

    with pytest.raises(ValueError, match="non-default ip port .* and no access token") as error:
        ConfigurationLoader(source).load_and_validate()

    assert "Remove 'ip port'" in str(error.value)
    assert "configure an explicit Home Assistant token" in str(error.value)
    assert source.read_text(encoding="utf-8") == original
    assert target.exists() == (target == source)


@pytest.mark.parametrize(("port", "token", "expected_address"), [
    (80, None, "http://supervisor"),
    (8123, "sample-token", "http://supervisor:8123"),
    (8123, "!secret ha_token", "http://supervisor:8123"),
])
def test_migration_preserves_supervisor_connection_settings(tmp_path, prices, port, token, expected_address):
    source = tmp_path / "options.json"
    data = {
        "config_version": 2,
        "prices": prices,
        "homeassistant": {"host": "supervisor", "ip port": port, "token": token},
    }
    source.write_text(json.dumps(data), encoding="utf-8")

    config = ConfigurationLoader(source).load_and_validate()

    assert config.homeassistant.address == expected_address
    assert config.homeassistant.hasstoken == token
    target = tmp_path / "options.yaml"
    with target.open(encoding="utf-8") as file:
        assert read_configuration(file, target)["homeassistant"]["address"] == expected_address


@pytest.mark.parametrize("boiler_enabled", [False, True])
def test_full_configuration_file_roundtrip_preserves_private_and_unknown_values(tmp_path, boiler_enabled):
    with EXAMPLE.open(encoding="utf-8") as f:
        data = read_configuration(f, EXAMPLE)
    data["boiler"]["boiler_present"] = boiler_enabled
    data["future_extension"] = {"label": "onbekend", "enabled": False, "limit": 0}
    data["homeassistant"]["hasstoken"] = "!secret ha_token"
    data["homeassistant"]["future_nested_field"] = {"keep": [0, False, None]}
    options = tmp_path / "options2.yaml"
    secrets = tmp_path / "secrets.json"
    with options.open("w", encoding="utf-8") as f:
        write_configuration(data, f, options)
    secrets.write_text(json.dumps({"ha_token": "synthetic-private-token"}))
    loader = ConfigurationLoader(options, secrets)
    first = loader.load_and_validate()
    dumped = first.model_dump(mode="json", exclude_none=True)
    loader.save(dumped)
    with options.open(encoding="utf-8") as f:
        persisted = read_configuration(f, options)
    second = ConfigurationLoader(options, secrets).load_and_validate()

    assert second.model_dump(mode="json", exclude_none=True) == dumped
    assert persisted["future_extension"] == data["future_extension"]
    assert persisted["homeassistant"]["future_nested_field"] == {"keep": [0, False, None]}
    assert persisted["homeassistant"]["hasstoken"] == "!secret ha_token"
    assert "synthetic-private-token" not in options.read_text(encoding="utf-8")
    assert second.homeassistant.hasstoken.resolve(loader.secrets) == "synthetic-private-token"
    assert persisted["config_version"] == CURRENT_VERSION
    assert isinstance(second.boiler, BoilerEnabled if boiler_enabled else BoilerDisabled)
    if boiler_enabled:
        assert persisted["boiler"]["entity_actual_temp"] == data["boiler"]["entity_actual_temp"]


@pytest.mark.parametrize(
    ("setting", "state", "expected"),
    [
        (None, None, 10.0),
        (0.0, None, 0.0),
        (2.5, None, 2.5),
        ("input_number.dao_consumption_weight", "0.5", 0.5),
    ],
)
def test_consumption_weight_default_literal_and_entity(tmp_path, setting, state, expected, prices):
    data = {"config_version": 2, "strategy": "minimize consumption", "prices": prices}
    if setting is not None:
        data["consumption weight"] = setting
    options = tmp_path / "options.yaml"
    secrets = tmp_path / "secrets.yaml"
    options.write_text(json.dumps(data))
    secrets.write_text(json.dumps({}))
    loader = ConfigurationLoader(options, secrets)
    loader.load_and_validate()
    config = ConfigurationLoader(loader.config_path, secrets).load_and_validate()

    states = {setting: state} if state is not None else {}
    assert config.optimize.consumption_weight.resolve(states.__getitem__) == expected


def test_full_ui_schema_retains_aliases_discriminators_defaults_and_references():
    schema = VERSION_MODELS[2].model_json_schema(by_alias=True)
    definitions = schema["$defs"]
    assert "homeassistant" in schema["properties"]
    assert definitions["EntityId"]["type"] == "string"
    for model in (BoilerDisabled, BoilerEnabled):
        branch = definitions[model.__name__]
        assert "boiler present" in branch["properties"]
        assert "boiler_present" not in branch["properties"]
        assert branch["properties"]["boiler present"]["default"] is (model is BoilerEnabled)
    enabled = definitions["BoilerEnabled"]
    assert "entity actual temp." in enabled["required"]
    assert enabled["properties"]["entity actual temp."]["$ref"].endswith("/EntityId")
    assert enabled["properties"]["cop"]["default"] == 3.0
    assert definitions["BoilerDisabled"]["additionalProperties"] is True
    boiler = next(branch for branch in schema["properties"]["boiler"]["anyOf"] if "discriminator" in branch)
    assert boiler["discriminator"]["propertyName"] == "boiler present"
    assert len(boiler["oneOf"]) == 2


def test_v3_schema_and_serialization_use_field_names():
    from dao.prog.config.versions.v3 import ConfigurationV3

    with EXAMPLE.open(encoding="utf-8") as f:
        migrated = read_configuration(f, EXAMPLE)
    model = ConfigurationV3.model_validate(migrated)
    dumped = model.model_dump(mode="json", by_alias=True)
    assert "address" in dumped["homeassistant"]
    assert "host" not in dumped["homeassistant"]
    assert "database_ha" not in dumped
    assert "db" in dumped["homeassistant"]
    assert "database_da" not in dumped
    assert {"db", "log_level", "graphics", "keep_history_days", "dashboard_port", "xgboost", "time_zone", "country"} <= dumped["dao"].keys()
    assert dumped["dao"]["graphics"]["backend"] == ""
    assert "graphical_backend" not in dumped["dao"]
    migrated["dao"]["graphical_backend"] = "QtAgg"
    del migrated["dao"]["graphics"]["backend"]
    converted = ConfigurationV3.model_validate(migrated).model_dump(mode="json")
    assert converted["dao"]["graphics"]["backend"] == "QtAgg"
    assert "graphical_backend" not in converted["dao"]
    schema = ConfigurationV3.model_json_schema(by_alias=True)
    assert "database_ha" not in schema["properties"]
    assert "db" in schema["$defs"]["HomeAssistantConfigV3"]["properties"]
    assert "dao" in schema["properties"]
    assert "database_da" not in schema["properties"]
    assert {"fixed", "calc", "calc_period_days"} <= dumped["baseload"].keys()
    assert "use_calc_baseload" not in dumped
    assert "baseload_calc_periode" not in dumped
    assert "address" in schema["$defs"]["HomeAssistantConfigV3"]["properties"]
    assert ConfigurationV3.model_validate(dumped) == model


def test_invalid_migration_leaves_source_unchanged(tmp_path):
    with EXAMPLE.open(encoding="utf-8") as f:
        data = read_configuration(f, EXAMPLE)
    data["config_version"] = 2
    data["homeassistant"]["protocol api"] = "invalid"
    options = tmp_path / "options2.yaml"
    with options.open("w", encoding="utf-8") as f:
        write_configuration(data, f, options)
    original = options.read_text(encoding="utf-8")
    with pytest.raises((ValueError, ConfigValidationError)):
        ConfigurationLoader(options).load_and_validate()
    assert options.read_text(encoding="utf-8") == original
