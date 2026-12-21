"""
Tests for Config UI, schema-based forms, and routes.
"""

import fcntl
import importlib
import json
import logging
import os
import re
import stat
from pathlib import Path
from unittest.mock import Mock, patch

import pytest
from pydantic import BaseModel, Field
from ruamel.yaml import YAML

from dao.prog.config.loader import (
    ConfigurationLoader,
    read_configuration,
    write_configuration,
)

with patch("dao.prog.config.loader.load_v3_configuration", return_value=None), \
        patch("logging.handlers.TimedRotatingFileHandler", return_value=logging.NullHandler()):
    from dao.webserver.app import app

v2_routes = importlib.import_module("dao.webserver.app.v2.routes")
from dao.prog.config.versions.v3 import ConfigurationV3  # noqa: E402
from dao.webserver.app.v2.config_form import apply_form_values, build_form_sections  # noqa: E402

EXAMPLE = Path(__file__).resolve().parents[2] / "data/options_example.yaml"


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("VITE_DEV", "1")
    return app.test_client()


@pytest.fixture
def sample_config():
    with EXAMPLE.open(encoding="utf-8") as f:
        return read_configuration(f, EXAMPLE)


class TestConfigForm:
    def test_setup_order_groups_related_controls(self, sample_config):
        sections = build_form_sections(ConfigurationV3, sample_config)
        groups = {section['name']: section for section in sections}
        boiler = [f['name'] for f in groups['Boiler']['fields']]
        assert boiler.index('boiler_heated_by_heatpump') + 1 == boiler.index('cop')
        assert boiler.index('entity_hysterese') < boiler.index('heating_allowed_below')
        ev = next(f for f in groups['EV']['fields'] if f['name'] == 'electric_vehicle')
        properties = list(json.loads(ev['item_schema_json'])['properties'])
        assert properties.index('entity_instant_start') + 1 == properties.index('entity_instant_level')
        assert properties.index('entity_instant_level') + 1 == properties.index('charge_scheduler')
        assert properties.index('capacity') < properties.index('switch_cost')
        assert list(groups).index('Home Assistant') < list(groups).index('Grid') < list(groups).index('EV')

    def test_simple_heating_lists_use_tables(self, sample_config):
        sections = build_form_sections(ConfigurationV3, sample_config)
        fields = {f['python_path']: f for section in sections for f in section['fields']}
        for name in ('stages', 'cop_temperature_curve'):
            assert fields[f'["heating","{name}"]']['table_model_list'] is True
        assert fields['["prices","tariffs"]']['table_model_list'] is False

    def test_boiler_present_is_checkbox_for_both_states(self, sample_config):
        for enabled in (True, False):
            config = {**sample_config, "boiler": {"boiler_present": enabled}}
            sections = build_form_sections(ConfigurationV3, config)
            fields = {f["python_path"]: f for s in sections for f in s["fields"]}
            present = fields['["boiler","boiler_present"]']
            assert present["kind"] == "boolean"
            assert present["value"] is enabled
            assert '["boiler","entity_actual_temp"]' in fields
            updated = apply_form_values(config, sections, {present["path_key"]: str(not enabled).lower()})
            assert updated["boiler"][present["path"][-1]] is not enabled

    def test_meteo_fields_save_with_distinct_paths(self, sample_config):
        sections = build_form_sections(ConfigurationV3, sample_config)
        fields = {f["python_path"]: f for s in sections for f in s["fields"]}
        source = fields['["meteo","source"]']
        attempts = fields['["meteo","attempts"]']
        assert source["path_key"] != attempts["path_key"]
        updated = apply_form_values(sample_config, sections, {
            source["path_key"]: "meteoserver",
            attempts["path_key"]: "2",
        })
        assert updated["meteo"]["source"] == "meteoserver"
        assert updated["meteo"][attempts["path"][-1]] == 2

    def test_required_is_distinct_from_nullable(self):
        class Root(BaseModel):
            required_nullable: str | None
            defaulted: str = "value"
            optional_nullable: str | None = None

        fields = {f["name"]: f for s in build_form_sections(Root, {}) for f in s["fields"]}
        assert fields["required_nullable"]["required"] is True
        assert fields["defaulted"]["required"] is False
        assert fields["optional_nullable"]["required"] is False

    def test_numeric_constraints_are_exposed_to_form(self, sample_config):
        sections = build_form_sections(ConfigurationV3, sample_config)
        fields = {f["path"]: f for section in sections for f in section["fields"]}
        assert fields[("optimize", "max_gap")]["constraints"]["gt"] == 0
        assert fields[("dao", "dashboard_port")]["constraints"] == {"ge": 1024, "le": 65535}

    def test_fields_keep_model_order_including_nested_and_list_models(self):
        class Item(BaseModel):
            zebra: str = ""
            alpha: str = ""

        class Root(BaseModel):
            zebra: str = ""
            nested: Item = Field(default_factory=Item)
            alpha: str = Field(default="", json_schema_extra={"x-order": 1})
            items: list[Item] = []

        fields = build_form_sections(Root, {})[0]["fields"]
        assert [field["path"] for field in fields] == [
            ("zebra",), ("nested", "zebra"), ("nested", "alpha"), ("alpha",), ("items",)
        ]
        assert list(json.loads(fields[-1]["item_schema_json"])["properties"]) == ["zebra", "alpha"]

    def test_fixed_baseload_hourly_values(self, sample_config):
        sections = build_form_sections(ConfigurationV3, sample_config)
        field = next(f for s in sections for f in s["fields"] if f["path"] == ("baseload", "fixed"))
        assert field["kind"] == "hourly_baseload"
        key = field["path_key"]
        form = {key + "::present": "1", **{f"{key}::hour:{hour}": str(hour / 10) for hour in range(24)}}
        assert apply_form_values(sample_config, sections, form)["baseload"]["fixed"] == [hour / 10 for hour in range(24)]
        form[f"{key}::hour:12"] = ""
        with pytest.raises(ValueError, match="24 hours"):
            apply_form_values(sample_config, sections, form)
        assert apply_form_values(sample_config, sections, {})["baseload"]["fixed"] == sample_config["baseload"]["fixed"]

    def test_v3_sections_follow_nested_configuration(self, sample_config):
        sections = build_form_sections(ConfigurationV3, sample_config)
        fields = {f["path"]: f for s in sections for f in s["fields"]}
        for path, group in {
            ("homeassistant", "db", "engine"): "Home Assistant",
            ("dao", "db", "engine"): "DAO",
            ("dao", "graphics", "style"): "DAO",
            ("baseload", "fixed"): "Baseload",
            ("meteo", "api_key"): "Meteo",
            ("meteo", "history_source"): "Meteo",
            ("optimize", "interval"): "Optimization",
        }.items():
            assert fields[path]["group"] == group
        assert fields[("dao", "db", "engine")]["subsection"] == "Database"
        assert fields[("dao", "db", "engine")]["label"] == "Engine"

    def test_database_placeholders_when_sections_are_missing(self):
        sections = build_form_sections(ConfigurationV3, {})
        fields = {f["path"]: f for section in sections for f in section["fields"]}
        for root, filename, directory in (
            ("dao", "day_ahead.db", "../data"),
            ("homeassistant", "home-assistant_v2.db", "/homeassistant"),
        ):
            for name, placeholder in (
                ("database", f"[Not set, defaults to:] {filename}"),
                ("db_path", f"[Not set, defaults to:] {directory}"),
                ("password", "[Not set]"),
            ):
                field = fields[(root, "db", name)]
                assert field["value"] is None
                assert field["placeholder"] == placeholder

    def test_scalar_defaults_use_placeholders_and_preserve_explicit_nulls(self):
        config = {"optimize": {"interval": "15min"}, "meteo": {"attempts": None}}
        sections = build_form_sections(ConfigurationV3, config)
        fields = {field["path"]: field for section in sections for field in section["fields"]}
        for path, placeholder in (
            (("optimize", "max_gap"), "[Not set, defaults to:] 0.005"),
            (("dao", "dashboard_port"), "[Not set, defaults to:] 5000"),
            (("dao", "graphics", "style"), "[Not set, defaults to:] dark_background"),
            (("prices", "prediction", "extension"), "[Not set, defaults to:] 0"),
        ):
            field = fields[path]
            assert field["value"] is None
            assert field["placeholder"] == placeholder

        updated = apply_form_values(config, sections, {
            fields[("optimize", "max_gap")]["path_key"]: "",
            fields[("meteo", "attempts")]["path_key"]: "",
        })
        assert updated == config
        assert fields[("meteo", "attempts")]["placeholder"] is None

    @pytest.mark.parametrize(("name", "default", "override"), [
        ("history_source", "knmi", "openmeteo"),
        ("model", "harmonie", "gfs"),
    ])
    def test_null_meteo_choices_use_the_default_option(self, name, default, override):
        config = {"meteo": {name: None}}
        sections = build_form_sections(ConfigurationV3, config)
        choice = next(field for section in sections for field in section["fields"]
                      if field["path"] == ("meteo", name))
        assert choice["default_text"] == default
        assert choice["use_default_option"] is True
        assert apply_form_values(
            config, sections, {choice["path_key"]: choice["default_option"]}
        ) == {"meteo": {}}
        assert apply_form_values(
            config, sections, {choice["path_key"]: override}
        ) == {"meteo": {name: override}}

    def test_report_entity_fields_roundtrip(self, sample_config):
        sections = build_form_sections(ConfigurationV3, sample_config)
        fields = {f["python_path"]: f for s in sections for f in s["fields"]}
        co2 = fields['["report","co2_intensity_sensor"]']
        grid = fields['["report","entities_grid_consumption"]']
        assert co2["kind"] == "text"
        assert grid["kind"] == "entity_list"
        updated = apply_form_values(sample_config, sections, {
            co2["path_key"]: "sensor.co2", grid["path_key"]: '["sensor.grid"]'
        })
        assert updated["report"][co2["path"][-1]] == "sensor.co2"
        assert updated["report"][grid["path"][-1]] == ["sensor.grid"]

    def test_multiple_legacy_co2_sensors_require_a_selection(self, sample_config):
        config = {**sample_config, "report": {"co2_intensity_sensor": ["sensor.one", "sensor.two"]}}
        field = next(f for s in build_form_sections(ConfigurationV3, config) for f in s["fields"]
                     if f["python_path"] == '["report","co2_intensity_sensor"]')
        assert field["co2_multiple"] is True
        assert field["value"] is None

    def test_removing_final_date_row_clears_the_mapping(self):
        from dao.prog.config.versions.v0 import ConfigurationV0

        config = {"prices": {"energy taxes consumption": {"2024-01-01": 0.05}}}
        sections = build_form_sections(ConfigurationV0, config)
        field = next(f for s in sections for f in s["fields"] if f["kind"] == "date_dict")
        updated = apply_form_values(config, sections, {field["path_key"] + "::present": "1"})
        target = updated
        for part in field["path"]:
            target = target[part]
        assert target == {}

    def test_build_form_sections_structure(self, sample_config):
        sections = build_form_sections(ConfigurationV3, sample_config)
        group_names = [s["name"] for s in sections]

        assert "DAO" in group_names
        assert "Home Assistant" in group_names
        assert "Grid" in group_names
        assert "Scheduler" in group_names
        assert {"Boiler", "Heating", "EV", "Machines"} <= set(group_names)
        assert "Devices" not in group_names

        groups = {f["path"]: s["name"] for s in sections for f in s["fields"]}
        assert groups[("battery",)] == "Batteries"
        assert groups[("solar",)] == "Solar Panels"
        assert groups[("boiler", "boiler_present")] == "Boiler"
        assert groups[("heating", "stages")] == "Heating"
        assert groups[("electric_vehicle",)] == "EV"
        assert groups[("chargers",)] == "EV"
        assert groups[("charger_groups",)] == "EV"
        assert groups[("machines",)] == "Machines"

        fields = {field["path"]: field for section in sections for field in section["fields"]}
        ac_solar = fields[("solar",)]["item_schema"]
        dc_solar = fields[("battery",)]["item_schema"]["$defs"]["SolarConfig"]
        for solar in (ac_solar, dc_solar):
            azimuth = solar["properties"]["azimuth"]["anyOf"][0]
            assert (azimuth["minimum"], azimuth["maximum"]) == (0, 360)
            assert "orientation" not in solar["properties"]
        assert "azimuth" in ac_solar["$defs"]["SolarString"]["required"]

        all_paths = [f["path"] for s in sections for f in s["fields"]]
        assert ("homeassistant", "address") in all_paths
        assert ("homeassistant", "db", "engine") in all_paths
        assert ("dao", "db", "engine") in all_paths
        assert ("dao", "log_level") in all_paths
        assert ("dao", "keep_history_days") in all_paths
        assert ("dao", "dashboard_port") in all_paths
        assert ("dao", "graphics", "style") in all_paths
        assert ("dao", "xgboost", "tune_hyperparameters") in all_paths
        assert ("baseload", "fixed") in all_paths
        assert ("baseload", "calc") in all_paths
        assert ("baseload", "calc_period_days") in all_paths
        assert ("boiler", "boiler_present") in all_paths

    def test_optional_phase_settings_roundtrip(self, sample_config):
        sections = build_form_sections(ConfigurationV3, sample_config)
        settings = {
            ("grid", "phase_limits"): {"max_current_per_phase": [25, 20, 16]},
            ("grid", "phase_history"): {"per_phase": {"L1": "sensor.grid_l1"}},
            ("boiler", "historical_measurement"): {"total": "sensor.boiler"},
            ("boiler", "phase_connection"): {"phases": ["L2"]},
            ("heating", "historical_measurement"): {"per_phase": {"L3": "sensor.heat_pump"}},
            ("heating", "phase_connection"): {"phases": ["L3"]},
        }
        fields = {
            f["path"]: f for section in sections for f in section["fields"]
            if f["path"][:2] in settings
        }
        assert fields.keys() == settings.keys()
        assert all(f["kind"] == "json" and f["value_json"] == "" for f in fields.values())
        blank = {f["path_key"]: f["value_json"] for f in fields.values()}
        unchanged = apply_form_values(sample_config, sections, blank)
        assert unchanged == sample_config
        ConfigurationV3.model_validate(unchanged)

        form = {fields[path]["path_key"]: json.dumps(v) for path, v in settings.items()}
        updated = apply_form_values(sample_config, sections, form)
        ConfigurationV3.model_validate(updated)
        reloaded = build_form_sections(ConfigurationV3, updated)
        saved = {f["path"]: f for s in reloaded for f in s["fields"]}
        for path, value in settings.items():
            assert json.loads(saved[path]["value_json"]) == value
        assert apply_form_values(updated, reloaded, blank) == sample_config

    def test_modal_subforms_for_nested_objects(self, sample_config):
        sections = build_form_sections(ConfigurationV3, sample_config)
        all_fields = [f for s in sections for f in s["fields"]]
        model_list_fields = [f for f in all_fields if f["kind"] in {"model_list", "schedule_list"}]

        assert len(model_list_fields) > 0
        field_paths = [f["path"] for f in model_list_fields]
        assert ("heating", "stages") in field_paths

    def test_apply_form_values_coercion_and_updates(self, sample_config):
        sections = build_form_sections(ConfigurationV3, sample_config)
        fields = {f["path"]: f for s in sections for f in s["fields"]}

        host_key = fields[("homeassistant", "address")]["path_key"]
        boiler_present_key = fields[("boiler", "boiler_present")]["path_key"]
        elec_power_key = fields[("boiler", "elec_power")]["path_key"]
        boiler_temp_key = fields[("boiler", "entity_actual_temp")]["path_key"]

        form_data = {
            host_key: "https://192.168.1.100:8123",
            boiler_present_key: "true",
            elec_power_key: "2500.5",
            boiler_temp_key: "sensor.my_boiler_temp",
        }

        updated = apply_form_values(sample_config, sections, form_data)

        assert updated["homeassistant"]["address"] == "https://192.168.1.100:8123"
        assert updated["boiler"]["boiler_present"] is True
        assert updated["boiler"]["elec_power"] == 2500.5
        assert updated["boiler"]["entity_actual_temp"] == "sensor.my_boiler_temp"


class TestConfigUIRoutes:
    def test_optional_phase_fields_yaml_save(self, client, monkeypatch, tmp_path):
        path = tmp_path / "options.yaml"
        path.write_bytes(EXAMPLE.read_bytes())
        monkeypatch.setattr(v2_routes, "app_datapath", str(tmp_path) + "/")
        phase = json.dumps(["boiler", "phase_connection"])
        meter = json.dumps(["heating", "historical_measurement"])
        configured = {phase: "phases: [L2]", meter: "total: sensor.heat_pump"}
        blank = {phase: "", meter: ""}
        for form in (blank, configured, blank):
            response = client.post("/v2/config-ui", data=form)
            assert "Config updated successfully" in response.text
            with path.open(encoding="utf-8") as file:
                saved = read_configuration(file, path)
            ConfigurationV3.model_validate(saved)
            if form == configured:
                assert saved["boiler"]["phase_connection"] == {"phases": ["L2"]}
                assert saved["heating"]["historical_measurement"] == {"total": "sensor.heat_pump"}
            else:
                assert "phase_connection" not in saved["boiler"]
                assert "historical_measurement" not in saved["heating"]

        original = path.read_bytes()
        response = client.post("/v2/config-ui", data={phase: "phases: []", meter: "{}"})
        assert "Configuration validation failed" in response.text
        assert path.read_bytes() == original

    def test_config_ui_get_renders_form(self, client, monkeypatch, tmp_path, sample_config):
        options_file = tmp_path / "options.json"
        options_file.write_text(json.dumps(sample_config), encoding="utf-8")
        monkeypatch.setattr(v2_routes, "app_datapath", str(tmp_path) + "/")

        response = client.get("/v2/config-ui")
        assert response.status_code == 200
        html = response.get_data(as_text=True)

        assert "Configuration" in html or "Config" in html
        assert "accordion" in html
        assert "config-grid" in html
        assert "config-row" in html
        assert "data-help-trigger" in html
        assert "data-help-content" in html
        assert "bi-question-circle-fill" in html
        assert "data-config-modal" not in html
        assert "data-schedule-modal" not in html
        assert "data-model-item-modal" not in html
        assert "<textarea" in html
        assert "data-ha-entity-picker" in html
        assert html.count('::hour:') == 24
        assert "homeassistant" in html
        # Verify conditional rule attributes are properly HTML-escaped and valid JSON
        import html as html_lib
        import re
        rule_matches = re.findall(r'data-ui-rule="([^"]+)"', html)
        assert len(rule_matches) > 0
        for raw_rule in rule_matches:
            parsed = json.loads(html_lib.unescape(raw_rule))
            assert "effect" in parsed
            assert "scope" in parsed

    def test_menu_contains_config_ui_and_config(self, client, monkeypatch, tmp_path, sample_config):
        options_file = tmp_path / "options.json"
        options_file.write_text(json.dumps(sample_config), encoding="utf-8")
        monkeypatch.setattr(v2_routes, "app_datapath", str(tmp_path) + "/")

        response = client.get("/v2/config-ui")
        assert response.status_code == 200
        html = response.get_data(as_text=True)

        assert 'href="/v2/config-ui"' in html
        assert 'href="/v2/config"' in html

    def test_old_config_editor_remains_intact(self, client, monkeypatch, tmp_path, sample_config):
        options_file = tmp_path / "options.json"
        options_file.write_text(json.dumps(sample_config), encoding="utf-8")
        monkeypatch.setattr(v2_routes, "app_datapath", str(tmp_path) + "/")

        response = client.get("/v2/config")
        assert response.status_code == 200
        html = response.get_data(as_text=True)
        assert "<textarea" in html

    def test_config_ui_post_valid_writes_whole_json_at_once(self, client, monkeypatch, tmp_path, sample_config):
        options_file = tmp_path / "options.json"
        options_file.write_text(json.dumps(sample_config), encoding="utf-8")
        monkeypatch.setattr(v2_routes, "app_datapath", str(tmp_path) + "/")

        sections = build_form_sections(ConfigurationV3, sample_config)
        fields = {f["path"]: f for s in sections for f in s["fields"]}

        host_key = fields[("homeassistant", "address")]["path_key"]
        token_key = fields[("homeassistant", "hasstoken")]["path_key"]
        db_engine_key = fields[("homeassistant", "db", "engine")]["path_key"]
        db_name_key = fields[("homeassistant", "db", "database")]["path_key"]
        src_day_ahead_key = fields[("prices", "source_day_ahead")]["path_key"]
        boiler_present_key = fields[("boiler", "boiler_present")]["path_key"]
        boiler_temp_key = fields[("boiler", "entity_actual_temp")]["path_key"]
        elec_power_key = fields[("boiler", "elec_power")]["path_key"]

        form_data = {
            host_key: "http://homeassistant.local:8123",
            token_key: "test_token",
            db_engine_key: "sqlite",
            db_name_key: "test_ha.db",
            src_day_ahead_key: "nordpool",
            boiler_present_key: "true",
            boiler_temp_key: "sensor.boiler_temp",
            elec_power_key: "2200",
        }

        response = client.post("/v2/config-ui", data=form_data)
        assert response.status_code == 200
        html = response.get_data(as_text=True)
        assert "Config updated successfully" in html

        text = options_file.read_text(encoding="utf-8")
        assert text.endswith("}\n")
        saved = json.loads(text)
        assert saved["config_version"] == 3
        assert saved["homeassistant"]["address"] == "http://homeassistant.local:8123"
        assert "host" not in saved["homeassistant"]
        assert ConfigurationV3.model_validate(saved).homeassistant.address == "http://homeassistant.local:8123"
        assert saved["boiler"]["elec_power"] == 2200.0
        assert saved["homeassistant"]["db"]["database"] == "test_ha.db"
        assert "database_ha" not in saved
        assert "database ha" not in saved

    def test_database_blanks_omit_yaml_keys(self, client, monkeypatch, tmp_path, sample_config):
        options_file = tmp_path / "options.yaml"
        sample_config["dao"]["db"] = {"engine": "sqlite", "database": "custom.db", "db_path": None}
        with options_file.open("w", encoding="utf-8") as file:
            write_configuration(sample_config, file, options_file)
        monkeypatch.setattr(v2_routes, "app_datapath", str(tmp_path) + "/")

        response = client.post("/v2/config-ui", data={
            json.dumps(["dao", "db", "database"]): "",
            json.dumps(["dao", "db", "db_path"]): "",
        })
        assert "Config updated successfully" in response.get_data(as_text=True)
        with options_file.open(encoding="utf-8") as file:
            saved = read_configuration(file, options_file)
        assert saved["dao"]["db"] == {"engine": "sqlite"}
        database = ConfigurationV3.model_validate(saved).dao.db
        assert database.database == "day_ahead.db"
        assert database.db_path == "../data"

    def test_existing_blank_numeric_override_displays_and_restores_default(
        self, client, monkeypatch, tmp_path, sample_config
    ):
        options_file = tmp_path / "options.yaml"
        sample_config["optimize"]["max_gap"] = ""
        with options_file.open("w", encoding="utf-8") as file:
            write_configuration(sample_config, file, options_file)
        monkeypatch.setattr(v2_routes, "app_datapath", str(tmp_path) + "/")

        response = client.get("/v2/config-ui")
        assert response.status_code == 200
        input_tag = re.search(r'<input\b[^>]*placeholder="\[Not set, defaults to:\] 0\.005"[^>]*>', response.text)
        assert input_tag is not None
        assert "data-max-gap-input" in input_tag.group()
        assert 'value=""' in input_tag.group()

        response = client.post("/v2/config-ui", data={json.dumps(["optimize", "max_gap"]): ""})
        assert "Config updated successfully" in response.text
        with options_file.open(encoding="utf-8") as file:
            saved = read_configuration(file, options_file)
        assert "max_gap" not in saved["optimize"]
        assert ConfigurationV3.model_validate(saved).optimize.max_gap.value == 0.005

    @pytest.mark.parametrize("effective_uid", [1000, 0])
    def test_config_ui_preserves_options_metadata(self, client, monkeypatch, tmp_path, sample_config, effective_uid):
        options = tmp_path / "options.yaml"
        comments = "\n# Ignored v2 setting at root:\n# old_setting: true\n"
        with options.open("w", encoding="utf-8") as file:
            write_configuration(sample_config, file, options)
            file.write(comments)
        options.chmod(0o664)
        source_stat = options.stat()
        ownership_changes = []

        def record_ownership(fd, uid, gid):
            ownership_changes.append((os.fstat(fd).st_ino, uid, gid))

        monkeypatch.setattr(v2_routes, "app_datapath", str(tmp_path))
        monkeypatch.setattr(os, "geteuid", lambda: effective_uid)
        monkeypatch.setattr(os, "fchown", record_ownership)

        response = client.post("/v2/config-ui", data={json.dumps(["dao", "log_level"]): "debug"})

        assert b"Config updated successfully" in response.data
        with options.open(encoding="utf-8") as file:
            assert read_configuration(file, options)["dao"]["log_level"] == "debug"
        assert options.read_text(encoding="utf-8").endswith(comments)
        saved_stat = options.stat()
        assert stat.S_IMODE(saved_stat.st_mode) == 0o664
        if effective_uid == 0:
            assert ownership_changes == [(saved_stat.st_ino, source_stat.st_uid, source_stat.st_gid)]
        else:
            assert ownership_changes == []

    def test_failed_config_ui_metadata_change_keeps_original_file(self, client, monkeypatch, tmp_path, sample_config):
        options = tmp_path / "options.yaml"
        original = json.dumps(sample_config)
        options.write_text(original, encoding="utf-8")
        options.chmod(0o640)
        monkeypatch.setattr(v2_routes, "app_datapath", str(tmp_path))

        with patch("dao.prog.config.loader.os.fchmod", side_effect=PermissionError("mode change failed")):
            response = client.post("/v2/config-ui", data={json.dumps(["dao", "log_level"]): "debug"})

        assert b"mode change failed" in response.data
        assert options.read_text(encoding="utf-8") == original
        assert stat.S_IMODE(options.stat().st_mode) == 0o640
        assert set(tmp_path.iterdir()) == {options, tmp_path / ".options.lock"}

    def test_config_ui_post_validation_error_does_not_save(self, client, monkeypatch, tmp_path, sample_config):
        options_file = tmp_path / "options.json"
        options_file.write_text(json.dumps(sample_config), encoding="utf-8")
        monkeypatch.setattr(v2_routes, "app_datapath", str(tmp_path) + "/")

        sections = build_form_sections(ConfigurationV3, sample_config)
        fields = {f["path"]: f for s in sections for f in s["fields"]}

        host_key = fields[("homeassistant", "address")]["path_key"]

        # Invalid port: out of range
        form_data = {
            host_key: "http://homeassistant.local:999999",
        }

        response = client.post("/v2/config-ui", data=form_data)
        assert response.status_code == 200
        html = response.get_data(as_text=True)
        assert "Configuration validation failed" in html

        # File content should remain original uncorrupted
        saved = json.loads(options_file.read_text(encoding="utf-8"))
        assert saved["config_version"] == 3

    def test_config_ui_entities_endpoint(self, client, monkeypatch, tmp_path, sample_config):
        sample_config["homeassistant"]["token"] = "valid_token"
        options_file = tmp_path / "options.json"
        options_file.write_text(json.dumps(sample_config), encoding="utf-8")
        monkeypatch.setattr(v2_routes, "app_datapath", str(tmp_path) + "/")

        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.json.return_value = [
            {
                "entity_id": "sensor.boiler_temp",
                "state": "55.4",
                "attributes": {"friendly_name": "Boiler Temperature", "unit_of_measurement": "°C"},
            },
            {
                "entity_id": "switch.boiler",
                "state": "on",
                "attributes": {"friendly_name": "Boiler Switch"},
            },
        ]

        with patch("requests.get", return_value=mock_response):
            response = client.get("/v2/config-ui/entities")
            assert response.status_code == 200
            data = response.get_json()
            assert "entities" in data
            assert len(data["entities"]) == 2
            assert data["entities"][0]["entity_id"] == "sensor.boiler_temp"
            assert data["entities"][0]["friendly_name"] == "Boiler Temperature"

    @pytest.mark.parametrize("address", ["http://ha.local:8123", "https://supervisor", "http://supervisor:8123"])
    def test_custom_origin_requires_token_before_entity_lookup(self, client, monkeypatch, tmp_path, address):
        monkeypatch.setenv("SUPERVISOR_TOKEN", "addon-token")
        monkeypatch.setattr(v2_routes, "app_datapath", str(tmp_path) + "/")
        (tmp_path / "options.json").write_text(json.dumps({"homeassistant": {"address": address}}))
        with patch("requests.get") as get:
            response = client.get("/v2/config-ui/entities")
        assert response.status_code == 400
        assert "explicit access token" in response.get_json()["error"]
        get.assert_not_called()

    def test_invalid_home_assistant_settings_hide_input_values(self, client, monkeypatch, tmp_path):
        monkeypatch.setattr(v2_routes, "app_datapath", str(tmp_path))
        (tmp_path / "options.yaml").write_text("homeassistant: {address: private-setting}\n", encoding="utf-8")
        with patch("requests.get") as get:
            response = client.get("/v2/config-ui/entities")
        assert response.status_code == 400
        assert response.get_json() == {
            "error": "Could not load Home Assistant settings. Check the configuration and secrets files.",
        }
        get.assert_not_called()

    @pytest.mark.parametrize(("ha", "expected_url", "expected_token"), [
        ({"address": "http://Supervisor:80/"}, "http://supervisor/core/api/states", "addon-token"),
        ({"address": "http://ha.local:8123", "token": "!secret ha_token"}, "http://ha.local:8123/api/states", "custom-token"),
    ])
    def test_entity_lookup_uses_credentials_for_selected_origin(self, client, monkeypatch, tmp_path, ha, expected_url, expected_token):
        monkeypatch.setenv("SUPERVISOR_TOKEN", "addon-token")
        monkeypatch.setattr(v2_routes, "app_datapath", str(tmp_path) + "/")
        (tmp_path / "options.json").write_text(json.dumps({"homeassistant": ha}))
        (tmp_path / "secrets.yaml").write_text("ha_token: custom-token\n")
        with patch("requests.get") as get:
            get.return_value.json.return_value = []
            response = client.get("/v2/config-ui/entities")
        assert response.status_code == 200
        assert get.call_args.args == (expected_url,)
        assert get.call_args.kwargs["headers"]["Authorization"] == f"Bearer {expected_token}"

    def test_report_entity_list_and_co2_save(self, client, monkeypatch, tmp_path, sample_config):
        options_file = tmp_path / "options.json"
        options_file.write_text(json.dumps(sample_config), encoding="utf-8")
        monkeypatch.setattr(v2_routes, "app_datapath", str(tmp_path) + "/")

        sections = build_form_sections(ConfigurationV3, sample_config)
        fields = {f["path"]: f for s in sections for f in s["fields"]}

        co2_key = fields[("report", "co2_intensity_sensor")]["path_key"]
        grid_key = fields[("report", "entities_grid_consumption")]["path_key"]
        form_data = {
            co2_key: "sensor.co2_grid",
            grid_key: '["sensor.grid", "sensor.backup"]',
        }
        response = client.post("/v2/config-ui", data=form_data)
        assert response.status_code == 200
        saved = json.loads(options_file.read_text())
        assert saved["report"]["co2_intensity_sensor"] == "sensor.co2_grid"
        assert saved["report"]["entities_grid_consumption"] == ["sensor.grid", "sensor.backup"]


def test_raw_editor_preserves_submitted_yaml_and_mode(client, monkeypatch, tmp_path):
    options = tmp_path / "options.yaml"
    original = EXAMPLE.read_text(encoding="utf-8")
    options.write_text(original, encoding="utf-8")
    options.chmod(0o640)
    monkeypatch.setattr(v2_routes, "app_datapath", str(tmp_path))
    content = "# Instellingen voor één woning\n" + original

    response = client.post("/v2/config", data={"config": content})

    assert b"Config updated successfully" in response.data
    assert options.read_text(encoding="utf-8") == content
    assert stat.S_IMODE(options.stat().st_mode) == 0o640


def test_config_ui_preserves_yaml_comments_on_repeated_saves(client, monkeypatch, tmp_path):
    options = tmp_path / "options.yml"
    original = EXAMPLE.read_text(encoding="utf-8")
    before_schedule, after_schedule = original.split("\nscheduler:\n")
    schedule, dao = after_schedule.split("\ndao:\n")
    footer = "\n# Ignored v2 setting at root:\n# old_setting: true\n"
    original = (
        "# My installation\n" + before_schedule + "\ndao:\n"
        + dao.replace("  log_level: info", "  # Logging\n  log_level: info # my log level")
        + "scheduler:\n" + schedule.replace("time: '0544'", "time: 0430 # morning run")
        + "\n" + footer
    )
    options.write_text(original, encoding="utf-8")
    monkeypatch.setattr(v2_routes, "app_datapath", str(tmp_path))

    with options.open(encoding="utf-8") as file:
        rows = read_configuration(file, options)["scheduler"]["schedule"]
    reordered = rows[1:] + rows[:1]
    log_key = json.dumps(["dao", "log_level"])
    schedule_key = json.dumps(["scheduler", "schedule"])
    response = client.post("/v2/config-ui", data={
        log_key: "debug",
        schedule_key: json.dumps(reordered),
    })
    assert b"Config updated successfully" in response.data

    for level in ("debug", "info"):
        response = client.post("/v2/config-ui", data={log_key: level})
        assert b"Config updated successfully" in response.data
        saved = options.read_text(encoding="utf-8")
        assert saved.startswith("# My installation\n")
        assert re.search(rf"  # Logging\n  log_level: {level} +# my log level\n", saved)
        assert "    - time: 0430 # morning run\n      action: get_meteo_data" in saved
        assert saved.count("# Ignored v2 setting at root:") == 1
        assert saved.endswith(footer)
        with options.open(encoding="utf-8") as file:
            config = read_configuration(file, options)
        assert config["scheduler"]["schedule"] == reordered


def test_config_ui_rejects_yaml_rewrite_that_changes_other_values(client, monkeypatch, tmp_path):
    options = tmp_path / "options.yaml"
    original = EXAMPLE.read_text(encoding="utf-8")
    options.write_text(original, encoding="utf-8")
    monkeypatch.setattr(v2_routes, "app_datapath", str(tmp_path))

    dump = YAML.dump

    def dump_wrong_values(self, document, stream):
        document["dao"]["dashboard_port"] += 1
        return dump(self, document, stream)

    with patch("dao.webserver.app.v2.config_yaml.YAML.dump", dump_wrong_values):
        response = client.post("/v2/config-ui", data={json.dumps(["dao", "log_level"]): "debug"})

    assert b"The YAML rewrite would change configuration values" in response.data
    assert options.read_text(encoding="utf-8") == original
    assert set(tmp_path.iterdir()) == {options, tmp_path / ".options.lock"}


@pytest.mark.parametrize("editor", ["config", "config-ui"])
def test_failed_atomic_save_keeps_original_file(client, monkeypatch, tmp_path, sample_config, editor):
    options = tmp_path / "options.json"
    original = json.dumps(sample_config)
    options.write_text(original)
    lock_path = tmp_path / ".options.lock"
    monkeypatch.setattr(v2_routes, "app_datapath", str(tmp_path))
    sample_config["dao"]["log_level"] = "debug"
    updated = json.dumps(sample_config)
    data = {"config": updated} if editor == "config" else {json.dumps(["dao", "log_level"]): "debug"}

    def fail_replace(source, target):
        assert target == options
        assert source.parent == options.parent
        assert json.loads(source.read_text(encoding="utf-8"))["dao"]["log_level"] == "debug"
        assert options.read_text() == original
        with lock_path.open() as lock, pytest.raises(BlockingIOError):
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        raise OSError("replace failed")

    with patch("dao.prog.config.loader.os.replace", side_effect=fail_replace):
        response = client.post(f"/v2/{editor}", data=data)

    assert b"replace failed" in response.data
    assert options.read_text() == original
    assert set(tmp_path.iterdir()) == {options, lock_path}


@pytest.mark.parametrize("version", [None, 2, 4, "3"])
@pytest.mark.parametrize("editor", ["config", "config-ui"])
def test_editors_show_version_error_without_migration(client, monkeypatch, tmp_path, editor, version):
    options = tmp_path / "options.json"
    original = json.dumps({} if version is None else {"config_version": version})
    options.write_text(original)
    monkeypatch.setattr(v2_routes, "app_datapath", str(tmp_path))
    for method in ("GET", "POST"):
        response = client.open(
            f"/v2/{editor}", method=method, data={"config": original}, follow_redirects=True
        )
        html = response.get_data(as_text=True)
        assert response.status_code == 200
        assert response.request.path == "/v2/config"
        assert "requires configuration version 3" in html
        assert 'id="config-form"' not in html
    assert options.read_text() == original
    assert set(tmp_path.iterdir()) == {options, tmp_path / ".options.lock"}


@pytest.mark.parametrize("pricing", [None, {}, {"tariffs": []}])
def test_raw_editor_rejects_missing_tariff_group(client, monkeypatch, tmp_path, sample_config, pricing):
    options = tmp_path / "options.yaml"
    original = json.dumps(sample_config)
    options.write_text(original)
    monkeypatch.setattr(v2_routes, "app_datapath", str(tmp_path))
    sample_config["prices"] = pricing
    response = client.post("/v2/config", data={"config": json.dumps(sample_config)})
    assert response.status_code == 200
    assert "Configuration validation failed" in response.get_data(as_text=True)
    assert options.read_text() == original


@pytest.mark.parametrize(("content", "error"), [
    ("config_version: 3\n", "prices: Field required"),
    ("config_version: 3\nprices: [\n", "line 3, column 1"),
])
def test_invalid_config_redirects_to_raw_editor(client, monkeypatch, tmp_path, content, error):
    options = tmp_path / "options.yaml"
    options.write_text(content, encoding="utf-8")
    monkeypatch.setattr(v2_routes, "app_datapath", str(tmp_path))

    response = client.get("/v2/config-ui", follow_redirects=True)

    assert response.status_code == 200
    assert response.request.path == "/v2/config"
    assert b'<textarea name="config">' in response.data
    assert content in response.get_data(as_text=True)
    assert error in response.get_data(as_text=True)
    assert options.read_text(encoding="utf-8") == content


def test_invalid_tariffs_can_be_repaired_in_raw_editor(client, monkeypatch, tmp_path, sample_config):
    options = tmp_path / "options.json"
    original = json.dumps(sample_config)
    options.write_text(original)
    monkeypatch.setattr(v2_routes, "app_datapath", str(tmp_path))
    key = json.dumps(["prices", "tariffs"])
    response = client.post("/v2/config-ui", data={key: "[]"})
    assert "prices → tariffs" in response.get_data(as_text=True)
    assert options.read_text() == original

    sample_config["prices"]["tariffs"] = []
    options.write_text(json.dumps(sample_config))
    response = client.get("/v2/config-ui", follow_redirects=True)
    assert response.request.path == "/v2/config"
    assert "prices → tariffs" in response.get_data(as_text=True)
    tariff = {"from": "2025-01-01"}
    sample_config["prices"]["tariffs"] = [tariff]
    response = client.post("/v2/config", data={"config": json.dumps(sample_config)})
    assert "Config updated successfully" in response.get_data(as_text=True)
    assert json.loads(options.read_text())["prices"]["tariffs"] == [tariff]
    assert client.get("/v2/config-ui").status_code == 200


@pytest.mark.parametrize("existing", [None, "secrets.yml", "secrets.json"])
def test_secrets_editor_saves_to_the_file_used_by_the_loader(client, monkeypatch, tmp_path, existing):
    monkeypatch.setattr(v2_routes, "app_datapath", str(tmp_path))
    path = tmp_path / (existing or "secrets.yaml")
    if existing:
        path.write_text("{}\n", encoding="utf-8")
        path.chmod(0o644)

    page = client.get("/v2/secrets")
    assert page.status_code == 200
    assert page.cache_control.no_store
    content = '{"token": "placeholder"}' if path.suffix == ".json" else "token: placeholder\n"
    response = client.post("/v2/secrets", data={"secrets": content})

    assert "Secrets updated successfully" in response.get_data(as_text=True)
    assert response.cache_control.no_store
    assert path.read_text(encoding="utf-8") == content
    assert path.stat().st_mode & 0o777 == 0o600
    assert ConfigurationLoader(tmp_path / "options.yaml").secrets == {"token": "placeholder"}


def test_failed_secrets_replace_keeps_original_file(client, monkeypatch, tmp_path):
    monkeypatch.setattr(v2_routes, "app_datapath", str(tmp_path))
    path = tmp_path / "secrets.yaml"
    path.write_text("token: original\n", encoding="utf-8")

    with patch("dao.prog.config.loader.os.replace", side_effect=OSError("replace failed")):
        response = client.post("/v2/secrets", data={"secrets": "token: updated\n"})

    assert b"replace failed" in response.data
    assert path.read_text(encoding="utf-8") == "token: original\n"
    assert set(tmp_path.iterdir()) == {path, tmp_path / ".options.lock"}
