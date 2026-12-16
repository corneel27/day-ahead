"""
Tests for configuration migrations.
"""

from dao.prog.config.migrations.migrator import migrate_config
from dao.prog.config.migrations.unversioned_to_v0 import migrate_unversioned_to_v0
from dao.prog.config.migrations.v1_to_v2 import migrate_v1_to_v2
from dao.prog.config.migrations.v2_to_v3 import migrate_v2_to_v3
from dao.prog.config.models.database import DatabaseConfig, HADatabaseConfig
from dao.prog.config.models.pricing import PricingConfig
from dao.prog.config.models.scheduler import SchedulerConfig


def test_weather_and_optimize_settings_migrate_and_validate(prices):
    from dao.prog.config.versions.v3 import ConfigurationV3

    old = {"config_version": 2, "prices": prices, "meteoserver-key": "!secret weather",
           "meteoserver-model": "gfs", "meteoserver-attempts": 4,
           "interval": "15min", "strategy": "minimize consumption", "max gap": 0.01}
    migrated = migrate_v2_to_v3(old)
    config = ConfigurationV3.model_validate(migrated)
    assert config.meteo.model == "gfs"
    assert config.meteo.attempts == 4
    assert config.weather.meteoserver_model == "gfs"
    assert config.weather.meteoserver_attempts == 4
    assert config.optimize.interval == "15min"
    assert config.optimize.strategy.value == "minimize consumption"
    assert config.optimize.max_gap.value == 0.01
    assert ConfigurationV3.model_validate(config.model_dump()).weather == config.weather


def test_nested_settings_reject_conflicting_legacy_values():
    import pytest

    with pytest.raises(ValueError, match="conflicts"):
        migrate_v2_to_v3({"interval": "1hour", "optimize": {"interval": "15min"}})


def test_migration_handles_both_v2_retry_spellings():
    from dao.prog.config.versions.v2 import ConfigurationV2

    old = ConfigurationV2.model_validate({
        "config_version": 2,
        "homeassistant": {"ip port": None},
        "meteoserver-key": "key",
    }).model_dump()
    assert "meteoserver_attempts" in old and "meteoserver_attemps" in old
    assert migrate_v2_to_v3(old)["meteo"]["attempts"] == 2
    old["meteoserver_attemps"] = 5
    assert migrate_v2_to_v3(old)["meteo"]["attempts"] == 5
    old["meteoserver_attempts"] = 3
    assert migrate_v2_to_v3(old)["meteo"]["attempts"] == 3


def test_v3_json_is_converted_to_yaml(tmp_path, prices):
    import json

    from dao.prog.config.loader import ConfigurationLoader, read_configuration

    source = tmp_path / "options.json"
    source.write_text(json.dumps({"config_version": 3, "prices": prices, "meteoserver_key": "key"}), encoding="utf-8")
    loader = ConfigurationLoader(source)
    loader.load_and_validate()
    assert loader.config_path == tmp_path / "options.yaml"
    with loader.config_path.open(encoding="utf-8") as stream:
        assert read_configuration(stream, loader.config_path)["meteo"]["api_key"] == "key"
    assert source.exists()


def test_file_migration_writes_yaml_with_unsupported_settings_as_comments(tmp_path, prices):
    import json

    from dao.prog.config.loader import ConfigurationLoader, read_configuration

    source = tmp_path / "options.json"
    original = {"config_version": 2, "prices": prices, "meteoserver-key": "!secret ha_token",
                "meteoserver-attempts": 2, "meteoserver-attemps": 4, "future setting": {"enabled": False},
                "homeassistant": {"unknown setting": [1, 2]}}
    source.write_text(json.dumps(original), encoding="utf-8")
    secrets = tmp_path / "secrets.json"
    secrets.write_text(json.dumps({"ha_token": "sample: value"}), encoding="utf-8")
    loader = ConfigurationLoader(source)
    result = loader.load_and_validate()
    target = tmp_path / "options.yaml"
    text = target.read_text(encoding="utf-8")
    with target.open(encoding="utf-8") as stream:
        data = read_configuration(stream, target)
    assert data["config_version"] == 3
    assert "future_setting" not in data
    assert "unknown_setting" not in data["homeassistant"]
    assert "# future_setting:" in text
    assert "# unknown_setting:" in text
    assert result.config_version == 3
    assert result.weather.meteoserver_attempts == 4
    loader.save({})
    assert "# future_setting:" in target.read_text(encoding="utf-8")
    assert json.loads(source.read_text(encoding="utf-8")) == original
    assert json.loads((tmp_path / "options_v2.json").read_text(encoding="utf-8")) == original
    assert loader.secrets == {"ha_token": "sample: value"}
    assert json.loads(secrets.read_text(encoding="utf-8")) == {"ha_token": "sample: value"}
    assert (tmp_path / "secrets.yaml").stat().st_mode & 0o077 == 0


def test_migrate_unversioned_to_v0():
    """Test migration from unversioned config to v0."""
    old_config = {
        "latitude": 52.0,
        "longitude": 5.0,
        "battery": [{"name": "Test", "capacity": 10}]
    }
    
    new_config = migrate_unversioned_to_v0(old_config)
    
    assert new_config["config_version"] == 0
    assert new_config["latitude"] == 52.0
    assert new_config["longitude"] == 5.0
    assert new_config["battery"][0]["name"] == "Test"


def test_migrate_unversioned_to_v0_with_vat():
    """Test migration of prices.vat to prices.vat_consumption and prices.vat_production."""
    old_config = {
        "latitude": 52.0,
        "prices": {
            "source day ahead": "nordpool",
            "energy taxes consumption": {},
            "energy taxes production": {},
            "cost supplier consumption": {},
            "cost supplier production": {},
            "last invoice": "2024-01-01",
            "vat": {"2024-01-01": 21}
        }
    }
    
    new_config = migrate_unversioned_to_v0(old_config)
    
    assert new_config["config_version"] == 0
    assert "vat" not in new_config["prices"]
    assert new_config["prices"]["vat consumption"] == {"2024-01-01": 21}
    assert new_config["prices"]["vat production"] == {"2024-01-01": 21}
    
    # Validate that PricingConfig still works with migrated prices data
    pricing = PricingConfig(**new_config["prices"])
    assert pricing.vat_consumption == {"2024-01-01": 21}
    assert pricing.vat_production == {"2024-01-01": 21}


def test_migrate_unversioned_to_v0_database_engines():
    """Test migration sets database engines to mysql if not specified."""
    old_config = {
        "latitude": 52.0,
        "database ha": {"password": "secret"},
        "database da": {"password": "secret"}
    }
    
    new_config = migrate_unversioned_to_v0(old_config)
    
    assert new_config["config_version"] == 0
    assert new_config["database ha"]["engine"] == "mysql"
    assert new_config["database da"]["engine"] == "mysql"

    # Validate that database models still work with migrated data
    ha_db = HADatabaseConfig(**new_config["database ha"])
    assert ha_db.engine == "mysql"
    assert ha_db.username == "homeassistant"
    da_db = DatabaseConfig(**new_config["database da"])
    assert da_db.engine == "mysql"
    assert da_db.username == "day_ahead"



def test_migrate_unversioned_to_v0_scheduler():
    """Test migration of scheduler from dict format to array format."""
    old_config = {
        "scheduler": {
            "active": "True",
            "0435": "get_day_ahead_prices",
            "0445": "get_meteo_data",
            "0500": "calc_optimum",
        }
    }

    new_config = migrate_unversioned_to_v0(old_config)

    assert new_config["config_version"] == 0
    assert new_config["scheduler"]["active"] is True
    assert len(new_config["scheduler"]["schedule"]) == 3

    # Validate that SchedulerConfig still works with migrated data
    scheduler = SchedulerConfig(**new_config["scheduler"])
    assert scheduler.active is True
    assert len(scheduler.schedule) == 3
    assert scheduler.schedule[0].time == "0435"
    assert scheduler.schedule[0].action == "get_day_ahead_prices"


def test_migrate_config_with_target_version():
    """Test migrate_config with explicit target version."""
    config = {
        "latitude": 52.0,
        "longitude": 5.0,
    }
    
    # Migrate to v0 (adds version field)
    migrated = migrate_config(config, target_version=0)
    
    assert migrated["config_version"] == 0
    assert migrated["latitude"] == 52.0


def test_migrate_config_already_at_target():
    """Test that migration is no-op when already at target version."""
    config = {
        "config_version": 0,
        "latitude": 52.0,
    }
    
    migrated = migrate_config(config, target_version=0)
    
    assert migrated["config_version"] == 0
    assert migrated["latitude"] == 52.0



class TestGraphicsKeyMigration:
    def test_prices_delivery_renamed(self):
        config = {"graphics": {"prices delivery": True, "style": "dark_background"}}
        result = migrate_unversioned_to_v0(config)
        assert "prices delivery" not in result["graphics"]
        assert result["graphics"]["prices consumption"] is True

    def test_prices_redelivery_renamed(self):
        config = {"graphics": {"prices redelivery": False}}
        result = migrate_unversioned_to_v0(config)
        assert "prices redelivery" not in result["graphics"]
        assert result["graphics"]["prices production"] is False

    def test_average_delivery_renamed(self):
        config = {"graphics": {"average delivery": True}}
        result = migrate_unversioned_to_v0(config)
        assert "average delivery" not in result["graphics"]
        assert result["graphics"]["average consumption"] is True

    def test_all_three_renamed_together(self):
        config = {"graphics": {
            "prices delivery": True,
            "prices redelivery": False,
            "average delivery": True,
            "style": "dark_background",
        }}
        result = migrate_unversioned_to_v0(config)
        g = result["graphics"]
        assert "prices delivery" not in g
        assert "prices redelivery" not in g
        assert "average delivery" not in g
        assert g["prices consumption"] is True
        assert g["prices production"] is False
        assert g["average consumption"] is True
        assert g["style"] == "dark_background"

    def test_new_key_wins_when_both_present(self):
        # If config already has the new key, old key is dropped and new key is kept
        config = {"graphics": {"prices delivery": False, "prices consumption": True}}
        result = migrate_unversioned_to_v0(config)
        assert "prices delivery" not in result["graphics"]
        assert result["graphics"]["prices consumption"] is True

    def test_no_graphics_section(self):
        config = {}
        result = migrate_unversioned_to_v0(config)
        assert "graphics" not in result

    def test_graphics_without_old_keys(self):
        config = {"graphics": {"prices consumption": True, "style": "dark_background"}}
        result = migrate_unversioned_to_v0(config)
        assert result["graphics"] == {"prices consumption": True, "style": "dark_background"}


class TestSolarOrientationMigration:
    def test_top_level_solar_flat_orientation_normalized(self):
        config = {"solar": [{"name": "roof", "orientation": 270}]}
        result = migrate_unversioned_to_v0(config)
        assert result["solar"][0]["orientation"] == -90

    def test_top_level_solar_string_orientation_normalized(self):
        config = {"solar": [{"name": "roof", "strings": [{"orientation": 270, "tilt": 35}]}]}
        result = migrate_unversioned_to_v0(config)
        assert result["solar"][0]["strings"][0]["orientation"] == -90

    def test_battery_dc_solar_flat_orientation_normalized(self):
        config = {"battery": [{"name": "bat", "solar": [{"name": "dc", "orientation": 315}]}]}
        result = migrate_unversioned_to_v0(config)
        assert result["battery"][0]["solar"][0]["orientation"] == -45

    def test_battery_dc_solar_string_orientation_normalized(self):
        config = {"battery": [{"name": "bat", "solar": [
            {"name": "dc", "strings": [{"orientation": 225, "tilt": 30}]}
        ]}]}
        result = migrate_unversioned_to_v0(config)
        assert result["battery"][0]["solar"][0]["strings"][0]["orientation"] == -135

    def test_orientation_already_in_range_untouched(self):
        config = {"solar": [{"name": "roof", "orientation": 5}]}
        result = migrate_unversioned_to_v0(config)
        assert result["solar"][0]["orientation"] == 5

    def test_orientation_exactly_180_untouched(self):
        config = {"solar": [{"name": "roof", "orientation": 180}]}
        result = migrate_unversioned_to_v0(config)
        assert result["solar"][0]["orientation"] == 180

    def test_negative_orientation_untouched(self):
        config = {"solar": [{"name": "roof", "orientation": -90}]}
        result = migrate_unversioned_to_v0(config)
        assert result["solar"][0]["orientation"] == -90

    def test_multiple_strings_all_normalized(self):
        config = {"solar": [{"name": "roof", "strings": [
            {"orientation": 270, "tilt": 35},
            {"orientation": 90, "tilt": 35},
            {"orientation": 181, "tilt": 35},
        ]}]}
        result = migrate_unversioned_to_v0(config)
        strings = result["solar"][0]["strings"]
        assert strings[0]["orientation"] == -90
        assert strings[1]["orientation"] == 90   # <= 180, untouched
        assert strings[2]["orientation"] == -179

    def test_no_solar_section(self):
        config = {}
        result = migrate_unversioned_to_v0(config)
        assert "solar" not in result


# Example test for future v0→v1 migration (uncomment when implementing):
# def test_v0_to_v1_adds_efficiency():
#     """Test v0→v1 migration adds efficiency to batteries."""
#     old_config = {
#         "config_version": 0,
#         "battery": [{"name": "Test", "capacity": 10, "max_charge_power": 5}]
#     }
#     
#     from dao.prog.config.migrations.v0_to_v1 import migrate_v0_to_v1
#     new_config = migrate_v0_to_v1(old_config)
#     
#     assert new_config['config_version'] == 1
#     assert new_config['battery'][0]['efficiency'] == 0.95
#
#
# def test_migrate_v0_to_v1_via_migrate_config():
#     """Test full migration chain from v0 to v1 using migrate_config."""
#     old_config = {
#         "config_version": 0,
#         "battery": [{"name": "Test", "capacity": 10, "max_charge_power": 5}]
#     }
#     
#     migrated = migrate_config(old_config, target_version=1)
#     
#     assert migrated['config_version'] == 1
#     assert migrated['battery'][0]['efficiency'] == 0.95

def test_migrate_v1_to_v2():
    old_config = {
        "config_version": 1,
        "battery": [
            {"name": "Test1",
             "entity_balance_switch": "input_boolean.nom"},
            {"name": "Test2",
             "entity_grid_setpoint": "input_number.grid_setpoint"}
        ],
        "grid": {
            "max_power": 17.0
        },
    }

    new_config = migrate_v1_to_v2(old_config)

    assert new_config['config_version'] == 2
    assert new_config['grid']["entity_balance_switch"] == "input_boolean.nom"
    assert new_config['grid']["entity_grid_setpoint"] == "input_number.grid_setpoint"


def test_migrate_v2_to_v3():
    old_config = {
        "config_version": 2,
        "database ha": {
            "engine": "sqlite",
            "database": "test.db"
        },
        "prices": {
            "source day ahead": "nordpool",
            "energy taxes consumption": {"2026-01-01": 0.09}
        },
        "boiler": {
            "boiler present": True,
            "entity actual temp.": "sensor.boiler_temp",
            "elec. power": 2000.0
        }
    }

    new_config = migrate_v2_to_v3(old_config)

    assert new_config["config_version"] == 3
    assert "database ha" not in new_config
    assert "database_ha" not in new_config
    assert new_config["homeassistant"]["db"]["database"] == "test.db"
    assert "source day ahead" not in new_config["prices"]
    assert "source_day_ahead" in new_config["prices"]
    assert "tariffs" in new_config["prices"]
    assert new_config["prices"]["tariffs"][0]["from"] == "2026-01-01"
    assert new_config["prices"]["tariffs"][0]["consumption"]["tax"] == 0.09
    assert "boiler_present" in new_config["boiler"]
    assert "entity_actual_temp" in new_config["boiler"]
    assert "elec_power" in new_config["boiler"]


def test_migrate_full_chain_to_v3():
    old_config = {
        "database ha": {"password": "secret"},
        "prices": {
            "source day ahead": "nordpool",
            "vat": {"2024-01-01": 21}
        }
    }

    migrated = migrate_config(old_config, target_version=3)

    assert migrated["config_version"] == 3
    assert "database_ha" not in migrated
    assert migrated["homeassistant"]["db"]["engine"] == "mysql"
    assert "tariffs" in migrated["prices"]
    assert migrated["prices"]["tariffs"][0]["from"] == "2024-01-01"
    assert migrated["prices"]["tariffs"][0]["consumption"]["vat_percentage"] == 21.0
    assert migrated["prices"]["tariffs"][0]["production"]["vat_percentage"] == 21.0


def test_tariff_migration_fills_each_effective_date():
    prices = {
        "energy taxes consumption": {"2026-01-01": 0.2, "2024-01-01": 0.1},
        "cost supplier consumption": {"2025-01-01": 0.03},
        "vat production": {"2026-06-01": 9},
    }
    migrated = migrate_v2_to_v3({"prices": prices})["prices"]
    tariffs = migrated["tariffs"]
    assert [t["from"] for t in tariffs] == [
        "2024-01-01", "2025-01-01", "2026-01-01", "2026-06-01"
    ]
    assert [t["consumption"]["tax"] for t in tariffs] == [0.1, 0.1, 0.2, 0.2]
    assert [t["consumption"]["supplier_surcharge"] for t in tariffs] == [0, 0.03, 0.03, 0.03]
    assert [t["production"]["vat_percentage"] for t in tariffs] == [21, 21, 21, 9]
    assert all(t["production"]["multiplier"] == 1 for t in tariffs)
    assert "energy_taxes_consumption" not in migrated
    assert prices["energy taxes consumption"]["2024-01-01"] == 0.1


def test_v2_migration_preserves_active_database_settings_when_both_spellings_exist():
    from dao.prog.config.versions.v2 import ConfigurationV2

    old_config = {
        "config_version": 2,
        "meteo_forecast_source": "openmeteo",
        "database_ha": {"engine": "mysql", "server": "inactive-ha"},
        "database ha": {"engine": "sqlite", "database": "ha.db", "db_path": "/ha"},
        "database da": {"engine": "sqlite", "database": "dao.db", "db_path": "/dao"},
        "database_da": {"engine": "mysql", "server": "inactive-dao"},
    }
    active = ConfigurationV2.model_validate(old_config)
    migrated = migrate_v2_to_v3(old_config)

    assert migrated["homeassistant"]["db"] == active.database_ha.model_dump(exclude_none=True)
    assert migrated["dao"]["db"] == active.database_da.model_dump(exclude_none=True)
    for key in ("database_ha", "database_da", "database ha", "database da"):
        assert key not in migrated
        assert key in old_config


def test_v2_migration_uses_validation_aliases_at_each_level():
    from dao.prog.config.versions.v2 import ConfigurationV2

    old_config = {
        "config_version": 2,
        "logging level": "debug",
        "logging_level": "error",
        "meteo_forecast_source": "openmeteo",
        "meteo forecast source": "meteoserver",
        "homeassistant": {"ip_address": "unused.local", "host": "active.local"},
        "grid": {"entity grid setpoint": None, "entity_grid_setpoint": "sensor.unused"},
        "solar": [{
            "name": "Roof", "tilt": 30, "orientation": 180, "capacity": 4,
            "yield": 0.9, "max_power": 2, "max power": 3,
        }],
        "boiler": {"boiler present": False, "boiler_present": False},
    }
    active = ConfigurationV2.model_validate(old_config)
    migrated = migrate_v2_to_v3(old_config)

    assert migrated["dao"]["log_level"] == active.logging_level == "debug"
    assert migrated["meteo"]["source"] == active.meteo_forecast_source == "openmeteo"
    assert migrated["homeassistant"] == {"address": f"http://{active.homeassistant.ip_address}"}
    assert migrated["grid"] == {"entity_grid_setpoint": active.grid.entity_grid_setpoint}
    assert migrated["solar"] == [{
        "name": "Roof", "tilt": 30, "azimuth": 0, "capacity": 4,
        "yield_factor": 0.9, "max_power": active.solar[0].max_power,
    }]
    assert migrated["boiler"] == {"boiler_present": active.boiler.boiler_present}


def test_v3_migration_rejects_ambiguous_key_collisions():
    import pytest

    with pytest.raises(ValueError, match="collide"):
        migrate_v2_to_v3({"extension key": "first", "extension_key": "second"})

    with pytest.raises(ValueError, match="collide.*boiler_present"):
        migrate_v2_to_v3({"boiler": {"boiler present": False, "boiler_present": True}})

    with pytest.raises(ValueError, match="conflicts"):
        migrate_v2_to_v3({"database_ha": {}, "homeassistant": {"db": {}}})


def test_existing_v3_database_is_moved_without_losing_extensions():
    from dao.prog.config.migrations.v2_to_v3 import normalize_v3_config

    original = {"config_version": 3, "database_ha": {"engine": "sqlite", "extra": 42}, "homeassistant": {"address": "http://ha.local"}}
    migrated = normalize_v3_config(original)
    assert migrated["homeassistant"]["db"] == {"engine": "sqlite", "extra": 42}
    assert "database_ha" not in migrated
    assert "database_ha" in original


def test_v3_moves_dao_settings_and_preserves_extensions():
    from dao.prog.config.migrations.v2_to_v3 import normalize_v3_config

    original = {
        "config_version": 3,
        "database_da": {"engine": "sqlite"},
        "logging_level": "debug",
        "graphical_backend": "Agg",
        "graphics": {"battery_balance": False},
        "history": {"save_days": 30, "custom": "keep"},
        "dashboard": {"port": 8080, "custom": "keep"},
        "xgboost": {"tune_hyperparameters": False},
    }
    result = normalize_v3_config(original)
    assert result["dao"] == {
        "db": {"engine": "sqlite"}, "log_level": "debug",
        "graphics": {"battery_balance": False, "backend": "Agg"}, "keep_history_days": 30,
        "dashboard_port": 8080, "xgboost": {"tune_hyperparameters": False},
    }
    assert result["history"] == {"custom": "keep"}
    assert result["dashboard"] == {"custom": "keep"}
    assert original["history"]["save_days"] == 30
    assert normalize_v3_config(result) == result


def test_v3_graphics_backend_takes_precedence():
    from dao.prog.config.migrations.v2_to_v3 import normalize_v3_config

    result = normalize_v3_config({"dao": {"graphical_backend": "Agg", "graphics": {"backend": "QtAgg"}}})
    assert result["dao"] == {"graphics": {"backend": "QtAgg"}}


def test_v3_dao_migration_rejects_conflicting_values():
    import pytest

    from dao.prog.config.migrations.v2_to_v3 import normalize_v3_config

    with pytest.raises(ValueError, match="conflicts"):
        normalize_v3_config({"history": {"save_days": 7}, "dao": {"keep_history_days": 30}})


def test_v3_baseload_migration_preserves_values_and_rejects_conflicts():
    import pytest

    from dao.prog.config.migrations.v2_to_v3 import normalize_v3_config
    from dao.prog.config.models.baseload import BaseloadConfig

    original = {"baseload": [0.5] * 24, "use_calc_baseload": True, "baseload calc periode": 42}
    migrated = normalize_v3_config(original)
    assert migrated["baseload"] == {"fixed": [0.5] * 24, "calc": True, "calc_period_days": 42}
    assert original["baseload"] == [0.5] * 24
    assert normalize_v3_config(migrated) == migrated
    with pytest.raises(ValueError, match="conflicts"):
        normalize_v3_config({"baseload": {"calc": True}, "use_calc_baseload": False})
    with pytest.raises(ValueError):
        BaseloadConfig(fixed=[1.0] * 23)
    with pytest.raises(ValueError):
        BaseloadConfig(calc_period_days=0)


def test_v3_migration_canonicalizes_aliases_without_mutating_source():
    original = {"config_version": 2, "homeassistant": {"host": "ha.local", "token": "!secret ha"}}
    migrated = migrate_v2_to_v3(original)
    assert migrated["homeassistant"] == {"address": "http://ha.local", "hasstoken": "!secret ha"}
    assert original["homeassistant"]["host"] == "ha.local"


def test_v3_home_assistant_address_migration_and_validation():
    import pytest

    from dao.prog.config.models.homeassistant import HomeAssistantConfigV3

    for scheme, port in (("http", 80), ("https", 443)):
        migrated = migrate_v2_to_v3({"homeassistant": {"host": "ha.local", "ip port": port, "protocol api": scheme}})
        assert migrated["homeassistant"]["address"] == f"{scheme}://ha.local"
    assert HomeAssistantConfigV3(address="http://[::1]:8123").address == "http://[::1]:8123"
    with pytest.raises(ValueError):
        HomeAssistantConfigV3(address="http://host:999999")


def test_v3_moves_time_zone_and_country_to_dao(prices):
    from dao.prog.config.versions.v3 import ConfigurationV3

    original = {
        "config_version": 2,
        "time_zone": "Europe/Amsterdam",
        "country": "NL",
        "prices": prices,
        "meteoserver-key": "test_key",
    }
    migrated = migrate_v2_to_v3(original)
    assert migrated["dao"]["time_zone"] == "Europe/Amsterdam"
    assert migrated["dao"]["country"] == "NL"
    assert "time_zone" not in migrated
    assert "country" not in migrated

    config = ConfigurationV3.model_validate(migrated)
    assert config.time_zone == "Europe/Amsterdam"
    assert config.country == "NL"
    assert config.dao.time_zone == "Europe/Amsterdam"
    assert config.dao.country == "NL"


def test_v3_time_zone_and_country_conflict_rejection():
    import pytest

    from dao.prog.config.migrations.v2_to_v3 import normalize_v3_config

    with pytest.raises(ValueError, match="conflicts"):
        normalize_v3_config({"time_zone": "Europe/Amsterdam", "dao": {"time_zone": "Europe/Paris"}})

    with pytest.raises(ValueError, match="conflicts"):
        normalize_v3_config({"country": "NL", "dao": {"country": "BE"}})
