from unittest.mock import Mock

import pandas as pd
import pytest
from pydantic import BaseModel, ValidationError

from dao.prog.config.models.base import (
    EntityId,
    FlexBool,
    FlexFloat,
    FlexInt,
    FlexStr,
    SecretStr,
)
from dao.prog.config.models.report import ReportConfig
from dao.prog.da_report import Report, normalize_co2_sensors


class _Model(BaseModel):
    entity: EntityId


class _OptModel(BaseModel):
    entity: EntityId | None = None


class TestEntityId:
    # --- Valid formats ---
    def test_simple_domain_object(self):
        m = _Model(entity="sensor.battery_soc")
        assert m.entity == "sensor.battery_soc"

    def test_underscores_in_object_id(self):
        assert _Model(entity="binary_sensor.grid_connected").entity == "binary_sensor.grid_connected"

    def test_domain_starts_with_underscore(self):
        # leading underscore is valid per HA convention
        assert _Model(entity="_custom.entity").entity == "_custom.entity"

    def test_digits_in_object_id(self):
        assert _Model(entity="sensor.battery_soc_1").entity == "sensor.battery_soc_1"

    def test_optional_none(self):
        assert _OptModel(entity=None).entity is None

    # --- Invalid formats ---
    def test_plain_string_raises(self):
        with pytest.raises(ValidationError):
            _Model(entity="not_an_entity_id")

    def test_domain_starts_with_digit_raises(self):
        with pytest.raises(ValidationError):
            _Model(entity="1sensor.value")

    def test_dot_only_raises(self):
        with pytest.raises(ValidationError):
            _Model(entity=".")

    def test_missing_object_id_raises(self):
        with pytest.raises(ValidationError):
            _Model(entity="sensor.")

    def test_missing_domain_raises(self):
        with pytest.raises(ValidationError):
            _Model(entity=".object_id")

    def test_numeric_string_raises(self):
        # "0.45" must not be misidentified as an entity ID
        with pytest.raises(ValidationError):
            _Model(entity="0.45")

    def test_empty_string_raises(self):
        with pytest.raises(ValidationError):
            _Model(entity="")

    def test_spaces_raise(self):
        with pytest.raises(ValidationError):
            _Model(entity="sensor.some value")

    # --- JSON schema ---
    def test_schema_uses_ref(self):
        schema = _Model.model_json_schema()
        entity_prop = schema["properties"]["entity"]
        assert entity_prop == {"$ref": "#/$defs/EntityId"}

    def test_schema_defs_has_entity_id(self):
        schema = _Model.model_json_schema()
        entity_def = schema["$defs"]["EntityId"]
        assert entity_def["type"] == "string"
        assert "x-help" in entity_def
        # x-ui-widget is intentionally absent — renderer detects type via $ref
        assert "x-ui-widget" not in entity_def


class TestFlexValue:
    def test_serialization_literal(self):
        fv = FlexFloat(value=95)
        assert fv.model_dump() == 95

    def test_serialization_entity_id(self):
        fv = FlexFloat(value="sensor.battery_soc")
        assert fv.model_dump() == "sensor.battery_soc"

    def test_deserialization_from_literal(self):
        assert FlexFloat(value=95).value == 95
        assert FlexFloat(value="sensor.test").value == "sensor.test"
        assert FlexBool(value=True).value is True

    def test_roundtrip(self):
        fv = FlexFloat(value=95)
        assert FlexFloat(value=fv.model_dump()).value == 95

    def test_resolve_literal_float(self):
        assert FlexFloat(value=95).resolve(lambda x: "dummy") == 95.0

    def test_resolve_entity_id_float(self):
        assert FlexFloat(value="sensor.test").resolve(lambda x: "42.5") == 42.5


class TestFlexInt:
    def test_resolve_literal(self):
        assert FlexInt(value=95).resolve(lambda x: "dummy") == 95

    def test_resolve_float_literal_coerces(self):
        assert FlexInt(value=1.9).resolve(lambda x: "dummy") == 1

    def test_resolve_entity_id(self):
        # HA states often come as "95.0"
        assert FlexInt(value="sensor.soc").resolve(lambda x: "95.0") == 95


class TestFlexBool:
    def test_resolve_literal_true(self):
        assert FlexBool(value=True).resolve(lambda x: "dummy") is True

    def test_resolve_literal_false(self):
        assert FlexBool(value=False).resolve(lambda x: "dummy") is False

    def test_resolve_entity_id_on(self):
        assert FlexBool(value="binary_sensor.x").resolve(lambda x: "on") is True

    def test_resolve_entity_id_off(self):
        assert FlexBool(value="binary_sensor.x").resolve(lambda x: "off") is False

    def test_resolve_entity_id_true_string(self):
        assert FlexBool(value="binary_sensor.x").resolve(lambda x: "true") is True


class TestFlexStr:
    def test_resolve_literal(self):
        assert FlexStr(value="minimize cost").resolve(lambda x: "dummy") == "minimize cost"

    def test_resolve_entity_id(self):
        assert FlexStr(value="input_select.mode").resolve(lambda x: "minimize consumption") == "minimize consumption"

    def test_resolve_numeric_literal_coerces(self):
        assert FlexStr(value=42).resolve(lambda x: "dummy") == "42"


class TestSecretStr:
    def test_serialization_secret(self):
        """Round-trip MUST store the raw !secret reference, not the resolved value."""
        ss = SecretStr("!secret db_password")
        # As a str subclass it serializes as the raw string — the secret is NOT revealed
        assert str(ss) == "!secret db_password"

    def test_serialization_secret_json(self):
        """Pydantic model round-trip serializes as the raw !secret reference."""
        from pydantic import BaseModel as _BM
        class _M(_BM):
            password: SecretStr
        m = _M(password="!secret db_password")
        assert m.model_dump() == {"password": "!secret db_password"}
        assert m.model_dump_json() == '{"password":"!secret db_password"}'

    def test_deserialization_secret(self):
        ss = SecretStr("!secret db_password")
        assert ss.is_secret_reference() is True
        assert ss.get_secret_key() == "db_password"

    def test_resolve_secret(self):
        ss = SecretStr("!secret db_password")
        secrets = {"db_password": "secret123"}
        result = ss.resolve(secrets)
        assert result == "secret123"

    def test_resolve_literal(self):
        ss = SecretStr("plain_password")
        secrets = {}
        result = ss.resolve(secrets)
        assert result == "plain_password"

    def test_literal_is_not_secret_reference(self):
        ss = SecretStr("plain_password")
        assert ss.is_secret_reference() is False

    def test_resolve_missing_key_falls_back_to_key_name(self):
        """Missing key in secrets dict falls back to the key name itself."""
        ss = SecretStr("!secret missing_key")
        result = ss.resolve({})
        assert result == "missing_key"


class TestSocPowerLimit:
    """Tests for SocPowerLimit — the model used in reduce_power_low/high_soc."""

    def test_helling_assignment_allowed(self):
        """day_ahead.py computes a slope and writes it back as ._helling.
        Stored as a Pydantic PrivateAttr so it is invisible to schema/serialization."""
        from dao.prog.config.models.devices.battery import SocPowerLimit
        s = SocPowerLimit(soc=95, power=2500)
        s._helling = -125.0  # slope computed by day_ahead.py
        assert s._helling == -125.0

    def test_helling_excluded_from_serialization(self):
        """helling is a runtime-only scratch value; it must never be persisted to config."""
        from dao.prog.config.models.devices.battery import SocPowerLimit
        s = SocPowerLimit(soc=95, power=2500)
        s._helling = -125.0
        dumped = s.model_dump()
        assert dumped == {"soc": 95, "power": 2500}
        assert "helling" not in dumped


@pytest.mark.parametrize("key,value,expected", [
    ("co2_intensity_sensor", "sensor.co2", "sensor.co2"),
    ("co2_intensity_sensor", ["sensor.co2"], ["sensor.co2"]),
    ("entity co2-intensity", ["sensor.co2"], ["sensor.co2"]),
    ("co2_intensity_sensor", "", None),
    ("co2_intensity_sensor", None, None),
    ("co2_intensity_sensor", ["sensor.one", "sensor.two"], ["sensor.one", "sensor.two"]),
])
def test_co2_sensor_config_compatibility(key, value, expected):
    parsed = ReportConfig.model_validate({key: value}).co2_intensity_sensor
    assert parsed == expected
    assert normalize_co2_sensors(parsed) == ([expected] if isinstance(expected, str) else expected or [])


def test_co2_emission_and_savings_calculations():
    report = Report.__new__(Report)
    report.periodes = {"vandaag": {"interval": "uur"}}
    report.calc_co2_emission_dict = {}
    report.saving_co2_dict = {}
    report.get_columns = Mock(side_effect=lambda *args: pd.DataFrame({
        "cons": [3.0], "prod": [1.0], "bat_in": [0.5],
        "bat_out": [1.0], "co2_intensity": [400.0],
    }))
    report.clean_df = lambda config, df, *args: df
    emission = report.calc_co2_emission("vandaag")
    saving = report.calc_saving_co2("vandaag")
    assert emission["emissie"].iloc[0] == pytest.approx(0.8)
    assert saving["emissie_zonder"].iloc[0] == pytest.approx(1.0)
    assert saving["saving"].iloc[0] == pytest.approx(0.2)


def test_invalid_meteo_forecast_source_is_validation_error():
    from dao.prog.config.versions.v0 import ConfigurationV0

    with pytest.raises(ValidationError) as excinfo:
        ConfigurationV0.model_validate({"meteo_forecast_source": "bogus"})
    assert [e["loc"] for e in excinfo.value.errors()] == [("meteo_forecast_source",)]


def test_meteoserver_without_key_is_validation_error():
    from dao.prog.config.versions.v0 import ConfigurationV0

    with pytest.raises(ValidationError) as excinfo:
        ConfigurationV0.model_validate({"meteo_forecast_source": "meteoserver"})
    assert "meteoserver_key" in str(excinfo.value)
