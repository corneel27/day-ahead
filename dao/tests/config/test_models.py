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
from dao.prog.config.models.devices.battery import BatteryPowerWindow
from dao.prog.config.models.pricing import PricePrediction
from dao.prog.config.models.report import ReportConfig
from dao.prog.da_report import Report, normalize_co2_sensors


class _Model(BaseModel):
    entity: EntityId


class _OptModel(BaseModel):
    entity: EntityId | None = None


@pytest.mark.parametrize(
    ("start", "end", "overlaps"),
    [(1335, 1350, False), (1350, 1365, True), (1425, 1440, True),
     (0, 15, True), (45, 60, True), (60, 75, False), (1320, 1380, True), (1260, 1320, False)],
)
def test_battery_power_window_overlaps_midnight(start, end, overlaps):
    window = BatteryPowerWindow.model_validate({"from": 2230, "till": "0100", "power": 1000})
    assert window.overlaps(start, end) is overlaps


@pytest.mark.parametrize(
    ("from_time", "till", "start", "end", "overlaps"),
    [
        (1200, 1300, 705, 720, False),
        (1200, 1300, 720, 735, True),
        (1200, 1300, 765, 780, True),
        (1200, 1300, 780, 795, False),
        (1200, 1200, 705, 735, False),
        (2200, 2400, 1425, 1440, True),
        (2200, 2400, 0, 15, False),
        (2200, 0, 0, 15, False),
    ],
)
def test_battery_power_window_has_exclusive_end(from_time, till, start, end, overlaps):
    window = BatteryPowerWindow.model_validate({"from": from_time, "till": till, "power": 1000})
    assert window.overlaps(start, end) is overlaps


@pytest.mark.parametrize(
    ("key", "value"), [("from", 2260), ("from", 2400), ("till", 2401), ("till", -1), ("power", -1)]
)
def test_battery_power_window_rejects_bad_times_and_limits(key, value):
    data = {"from": 2200, "till": 2400, "power": 1000}
    data[key] = value
    with pytest.raises(ValidationError):
        BatteryPowerWindow.model_validate(data)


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


class TestMeteoConfig:
    def test_default_values(self):
        from dao.prog.config.models.meteo import MeteoConfig
        m = MeteoConfig()
        assert m.source == "meteoserver"
        assert m.api_key is None
        assert m.model == "harmonie"
        assert m.attempts == 2
        assert m.attemps == 2
        assert m.meteoserver_key is None
        assert m.meteoserver_model == "harmonie"
        assert m.meteoserver_attempts == 2

    def test_unimplemented_source_is_rejected(self):
        from dao.prog.config.models.meteo import MeteoConfig
        with pytest.raises(ValueError, match="meteoserver"):
            MeteoConfig(source="unknown")

    def test_explicit_values_and_aliases(self):
        from dao.prog.config.models.meteo import MeteoConfig
        data = {
            "source": "meteoserver",
            "api_key": "!secret api_key_meteoserver",
            "model": "gfs",
            "attemps": 3,
        }
        m = MeteoConfig.model_validate(data)
        assert m.source == "meteoserver"
        assert str(m.api_key) == "!secret api_key_meteoserver"
        assert m.model == "gfs"
        assert m.attempts == 3
        assert m.attemps == 3

    def test_legacy_field_normalization(self):
        from dao.prog.config.models.meteo import MeteoConfig
        legacy = {
            "meteoserver-key": "!secret old_key",
            "meteoserver-model": "gfs",
            "meteoserver-attempts": 4,
        }
        m = MeteoConfig.model_validate(legacy)
        assert str(m.api_key) == "!secret old_key"
        assert m.model == "gfs"
        assert m.attempts == 4
        assert m.meteoserver_key == m.api_key
        assert m.meteoserver_model == m.model
        assert m.meteoserver_attempts == m.attempts

    def test_property_setters(self):
        from dao.prog.config.models.meteo import MeteoConfig
        m = MeteoConfig()
        m.meteoserver_key = SecretStr("new_key")
        assert str(m.api_key) == "new_key"
        m.meteoserver_model = "gfs"
        assert m.model == "gfs"
        m.meteoserver_attempts = 5
        assert m.attempts == 5
        m.attemps = 6
        assert m.attempts == 6

    def test_v3_configuration_meteo_section_and_weather_property(self, prices):
        from dao.prog.config.versions.v3 import ConfigurationV3
        v3 = ConfigurationV3.model_validate({
            "prices": prices,
            "meteo": {
                "source": "meteoserver",
                "api_key": "!secret api_key_meteoserver",
                "model": "gfs",
                "attemps": 2,
            }
        })
        assert v3.meteo.source == "meteoserver"
        assert str(v3.meteo.api_key) == "!secret api_key_meteoserver"
        assert v3.meteo.model == "gfs"
        assert v3.meteo.attempts == 2
        # Backwards compatible property
        assert v3.weather is v3.meteo
        assert str(v3.weather.meteoserver_key) == "!secret api_key_meteoserver"
        assert v3.weather.meteoserver_model == "gfs"
        assert v3.weather.meteoserver_attempts == 2

    def test_schema_contains_ui_rules(self):
        from dao.prog.config.models.meteo import MeteoConfig
        schema = MeteoConfig.model_json_schema(by_alias=False)
        assert schema["x-ui-group"] == "Meteo"
        props = schema["properties"]
        assert "api_key" in props
        assert "x-ui-rules" in props["api_key"]
        assert props["api_key"]["x-ui-rules"]["condition"]["schema"] == {"enum": ["meteoserver"]}
        assert "x-ui-rules" in props["model"]
        assert "x-ui-rules" in props["attempts"]


def test_entity_control_filters_include_both_home_assistant_domains():
    from dao.prog.config.models.devices.battery import BatteryConfig
    from dao.prog.config.models.devices.boiler import BoilerEnabled
    from dao.prog.config.models.devices.ev import EVChargeScheduler, EVConfig
    from dao.prog.config.models.devices.heating import HeatingEnabled
    from dao.prog.config.models.devices.machines import MachineConfig
    from dao.prog.config.models.devices.solar import SolarConfig
    from dao.prog.config.models.grid import GridConfig

    for model in (BatteryConfig, BoilerEnabled, EVChargeScheduler, EVConfig,
                  HeatingEnabled, MachineConfig, SolarConfig, GridConfig):
        for field in model.model_fields.values():
            extra = field.json_schema_extra
            if not isinstance(extra, dict):
                continue
            domains = set(extra.get("x-ui-widget-filter", "").split(","))
            if domains & {"sensor", "binary_sensor"}:
                continue
            for pair in ({"switch", "input_boolean"}, {"number", "input_number"}):
                if domains & pair:
                    assert pair <= domains, (model.__name__, domains)


class TestPricingTariffsConfig:
    def test_tariff_schema_uses_persisted_date_key(self):
        from dao.prog.config.models.pricing import PriceTariff

        schema = PriceTariff.model_json_schema(by_alias=False)
        assert "from" in schema["properties"]
        assert "from_date" not in schema["properties"]
        assert "from" in schema["required"]

    def test_conflicting_tariff_date_keys_are_rejected(self):
        from dao.prog.config.models.pricing import PriceTariff

        with pytest.raises(ValueError, match="conflicts"):
            PriceTariff.model_validate({"from": "2025-01-01", "from_date": "2026-01-01"})

    def test_tariff_rates_defaults(self):
        from dao.prog.config.models.pricing import TariffRates
        rates = TariffRates()
        assert rates.tax == 0.0
        assert rates.supplier_surcharge == 0.0
        assert rates.vat_percentage == 21.0
        assert rates.multiplier == 1.0

    def test_price_tariff_from_alias_and_properties(self):
        from datetime import date

        from dao.prog.config.models.pricing import PriceTariff
        data = {
            "from": "2025-01-01",
            "consumption": {
                "tax": 0.10154,
                "supplier_surcharge": 0.020496,
                "vat_percentage": 21.0,
                "multiplier": 1.0,
            },
            "production": {
                "tax": 0.10154,
                "supplier_surcharge": 0.020496,
                "vat_percentage": 21.0,
                "multiplier": 1.0,
            },
        }
        tariff = PriceTariff.model_validate(data)
        assert tariff.from_date == date(2025, 1, 1)
        assert tariff.from_ == date(2025, 1, 1)
        assert tariff.consumption.tax == 0.10154
        assert tariff.consumption.supplier_surcharge == 0.020496
        assert tariff.production.tax == 0.10154
        assert tariff.production.supplier_surcharge == 0.020496

    def test_pricing_config_with_tariffs_structure(self):
        from datetime import date

        from dao.prog.config.models.pricing import PricingConfig
        data = {
            "source_day_ahead": "nordpool",
            "ha_epex_spot": {
                "ha_entity": "sensor.epex_spot_data_market_price",
                "ha_attribute": "data",
                "ha_datetime_field": "start_time",
                "ha_value_field": "price_per_kwh",
            },
            "prediction": {
                "extension": 0,
                "source": "dap",
                "api": "https://raw.githubusercontent.com/corneel27/day-ahead-prediction/main/dap/data/prediction.json",
            },
            "tariffs": [
                {
                    "from": "2026-01-01",
                    "consumption": {
                        "tax": 0.09157,
                        "supplier_surcharge": 0.0248,
                        "vat_percentage": 21.0,
                        "multiplier": 1.0,
                    },
                    "production": {
                        "tax": 0.09157,
                        "supplier_surcharge": 0.0248,
                        "vat_percentage": 21.0,
                        "multiplier": 1.0,
                    },
                },
                {
                    "from": "2025-01-01",
                    "consumption": {
                        "tax": 0.10154,
                        "supplier_surcharge": 0.020496,
                        "vat_percentage": 21.0,
                        "multiplier": 1.0,
                    },
                    "production": {
                        "tax": 0.10154,
                        "supplier_surcharge": 0.020496,
                        "vat_percentage": 21.0,
                        "multiplier": 1.0,
                    },
                },
            ],
        }
        pricing = PricingConfig.model_validate(data)
        assert pricing.source_day_ahead == "nordpool"
        assert pricing.ha_epex_spot.ha_entity == "sensor.epex_spot_data_market_price"
        assert pricing.prediction.source == "dap"
        # Tariffs should be sorted chronologically
        assert len(pricing.tariffs) == 2
        assert pricing.tariffs[0].from_date == date(2025, 1, 1)
        assert pricing.tariffs[1].from_date == date(2026, 1, 1)

        # Verify backwards-compatible property dicts
        assert pricing.energy_taxes_consumption == {"2025-01-01": 0.10154, "2026-01-01": 0.09157}
        assert pricing.energy_taxes_production == {"2025-01-01": 0.10154, "2026-01-01": 0.09157}
        assert pricing.cost_supplier_consumption == {"2025-01-01": 0.020496, "2026-01-01": 0.0248}
        assert pricing.cost_supplier_production == {"2025-01-01": 0.020496, "2026-01-01": 0.0248}
        assert pricing.vat_consumption == {"2025-01-01": 21.0, "2026-01-01": 21.0}
        assert pricing.vat_production == {"2025-01-01": 21.0, "2026-01-01": 21.0}
        assert pricing.multiplier_consumption == {"2025-01-01": 1.0, "2026-01-01": 1.0}
        assert pricing.multiplier_production == {"2025-01-01": 1.0, "2026-01-01": 1.0}

    def test_legacy_dict_migration_into_pricing_config(self):
        from datetime import date

        from dao.prog.config.models.pricing import PricingConfig
        legacy = {
            "source day ahead": "nordpool",
            "energy taxes consumption": {"2025-01-01": 0.10154, "2026-01-01": 0.09157},
            "energy taxes production": {"2025-01-01": 0.10154, "2026-01-01": 0.09157},
            "cost supplier consumption": {"2025-01-01": 0.020496, "2026-01-01": 0.0248},
            "cost supplier production": {"2025-01-01": 0.020496, "2026-01-01": 0.0248},
            "vat consumption": {"2025-01-01": 21.0},
            "vat production": {"2025-01-01": 21.0},
        }
        pricing = PricingConfig.model_validate(legacy)
        assert len(pricing.tariffs) == 2
        assert pricing.tariffs[0].from_date == date(2025, 1, 1)
        assert pricing.tariffs[0].consumption.tax == 0.10154
        assert pricing.tariffs[0].consumption.supplier_surcharge == 0.020496
        assert pricing.tariffs[1].from_date == date(2026, 1, 1)
        assert pricing.tariffs[1].consumption.tax == 0.09157
        assert pricing.tariffs[1].consumption.supplier_surcharge == 0.0248

    def test_v3_configuration_roundtrip_with_tariffs(self):
        from datetime import date

        from dao.prog.config.versions.v3 import ConfigurationV3
        v3 = ConfigurationV3.model_validate({
            "prices": {
                "source_day_ahead": "nordpool",
                "ha_epex_spot": {
                    "ha_entity": "sensor.epex_spot_data_market_price",
                    "ha_attribute": "data",
                    "ha_datetime_field": "start_time",
                    "ha_value_field": "price_per_kwh",
                },
                "prediction": {
                    "extension": 0,
                    "source": "dap",
                    "api": "https://raw.githubusercontent.com/corneel27/day-ahead-prediction/main/dap/data/prediction.json",
                },
                "tariffs": [
                    {
                        "from": "2025-01-01",
                        "consumption": {
                            "tax": 0.10154,
                            "supplier_surcharge": 0.020496,
                            "vat_percentage": 21.0,
                            "multiplier": 1.0,
                        },
                        "production": {
                            "tax": 0.10154,
                            "supplier_surcharge": 0.020496,
                            "vat_percentage": 21.0,
                            "multiplier": 1.0,
                        },
                    },
                ],
            }
        })
        dumped = v3.model_dump()
        assert "prices" in dumped
        assert "tariffs" in dumped["prices"]
        assert dumped["prices"]["tariffs"][0]["from"] == date(2025, 1, 1)
        assert dumped["prices"]["tariffs"][0]["consumption"]["tax"] == 0.10154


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


def test_price_prediction_api_help_lists_each_source_on_its_own_line():
    x_help = PricePrediction.model_fields["api"].json_schema_extra["x-help"]
    lines = x_help.splitlines()

    for source in ("Epexpredictor", "energypriceforecast.eu", "da_prediction", "jeroen_nl"):
        # Code spans keep placeholders such as <region> visible in rendered markdown.
        assert any(
            line.startswith(f"- for {source}: `https://") and line.endswith("`")
            for line in lines
        ), source
