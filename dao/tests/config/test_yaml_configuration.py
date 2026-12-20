import json
import multiprocessing
import os
import stat
from pathlib import Path
from unittest.mock import Mock

import pytest
import yaml

from dao.prog.config.loader import (
    ConfigurationLoader,
    read_configuration,
    write_configuration,
)


def _migrate_in_process(path, barrier, results):
    loader = ConfigurationLoader(path)
    barrier.wait(timeout=15)
    config = loader.load_and_validate()
    results.put((config.config_version, loader.config_path.name, loader.secrets))


def test_stale_loader_uses_migrated_configuration_and_secrets(tmp_path, prices):
    source = tmp_path / "options.json"
    source.write_text(json.dumps({"config_version": 2, "prices": prices}))
    (tmp_path / "secrets.json").write_text('{"token": "private"}')
    preferred = tmp_path / "options.yaml"
    first, second = ConfigurationLoader(preferred), ConfigurationLoader(preferred)
    first.load_and_validate()
    first.save({"config_version": 3, "dao": {"log_level": "debug"}})
    config = second.load_and_validate()
    assert config.dao.log_level == "debug"
    assert second.config_path == tmp_path / "options.yaml"
    assert second.secrets_path == tmp_path / "secrets.yaml"
    assert second.secrets == {"token": "private"}
    assert json.loads(source.read_text()) == {"config_version": 2, "prices": prices}


@pytest.mark.parametrize(("mode", "effective_uid"), [(0o640, 1000), (0o600, 1000), (0o640, 0)])
def test_migration_preserves_options_metadata_and_keeps_secrets_private(tmp_path, prices, monkeypatch, mode, effective_uid):
    source = tmp_path / "options.json"
    source.write_text(json.dumps({"config_version": 2, "prices": prices}))
    source.chmod(mode)
    source_stat = source.stat()
    secrets = tmp_path / "secrets.json"
    secrets.write_text('{"token": "private"}')
    secrets.chmod(0o644)
    ownership_changes = []

    def record_ownership(fd, uid, gid):
        ownership_changes.append((os.fstat(fd).st_ino, uid, gid))

    monkeypatch.setattr(os, "geteuid", lambda: effective_uid)
    monkeypatch.setattr(os, "fchown", record_ownership)

    loader = ConfigurationLoader(source)
    assert loader.load_and_validate().config_version == 3

    target_stat = (tmp_path / "options.yaml").stat()
    assert stat.S_IMODE(target_stat.st_mode) == mode
    assert stat.S_IMODE((tmp_path / "secrets.yaml").stat().st_mode) == 0o600
    assert loader.secrets == {"token": "private"}
    if effective_uid == 0:
        assert ownership_changes == [(target_stat.st_ino, source_stat.st_uid, source_stat.st_gid)]
    else:
        assert ownership_changes == []


def test_failed_migration_metadata_change_keeps_legacy_files(tmp_path, prices, monkeypatch):
    source = tmp_path / "options.json"
    original = json.dumps({"config_version": 2, "prices": prices})
    source.write_text(original)
    secrets = tmp_path / "secrets.json"
    secrets.write_text('{"token": "private"}')
    loader = ConfigurationLoader(source)

    with monkeypatch.context() as root:
        root.setattr(os, "geteuid", lambda: 0)
        root.setattr(os, "fchown", Mock(side_effect=PermissionError("ownership change failed")))
        with pytest.raises(PermissionError, match="ownership change failed"):
            loader.load_and_validate()

    assert source.read_text() == original
    assert secrets.read_text() == '{"token": "private"}'
    assert {path.name for path in tmp_path.iterdir()} == {
        ".options.lock", "options.json", "options_v2.json", "secrets.json",
    }
    assert loader.load_and_validate().config_version == 3
    assert loader.secrets == {"token": "private"}


def test_migration_preserves_ignored_v2_settings_as_comments(tmp_path, prices):
    source = tmp_path / "options.json"
    source.write_text(json.dumps({
        "config_version": 2,
        "prices": prices,
        "database ha": {"database": "active.db"},
        "database_ha": {"database": "ignored.db", "db_path": "/old"},
        "solar": [{
            "name": "Roof", "tilt": 30, "orientation": 180, "capacity": 4,
            "yield": 0.9, "max power": 3, "max_power": 2,
        }],
    }), encoding="utf-8")

    loader = ConfigurationLoader(source)
    config = loader.load_and_validate()
    assert config.homeassistant.db.database == "active.db"
    assert config.solar[0].max_power == 3
    assert config.solar[0].azimuth == 0
    expected_comments = (
        "\n# Ignored v2 setting at root:\n"
        "# database_ha:\n"
        "#   database: ignored.db\n"
        "#   db_path: /old\n"
        "\n# Ignored v2 setting at solar / 0:\n"
        "# max_power: 2\n"
    )
    target = tmp_path / "options.yaml"
    saved_solar = yaml.safe_load(target.read_text(encoding="utf-8"))["solar"][0]
    assert saved_solar["azimuth"] == 0
    assert "orientation" not in saved_solar
    assert target.read_text(encoding="utf-8").endswith(expected_comments)
    loader.save({"config_version": 3})
    assert target.read_text(encoding="utf-8").endswith(expected_comments)
    assert ConfigurationLoader(target).load_and_validate() == config


def test_migration_preserves_both_unsupported_keys_in_a_collision(tmp_path, prices):
    source = tmp_path / "options.json"
    source.write_text(json.dumps({
        "config_version": 2,
        "prices": prices,
        r"\database da": {"database": "first.db"},
        r"\database_da": {"database": "second.db"},
        "database da": {"database": "active.db"},
        "grid": {"old switch": "first", "old_switch": "second"},
        "extra": {"old setting": 1, "old_setting": 2},
    }), encoding="utf-8")

    loader = ConfigurationLoader(source)
    config = loader.load_and_validate()
    assert config.dao.db.database == "active.db"
    target = tmp_path / "options.yaml"
    rendered = target.read_text(encoding="utf-8")
    saved = yaml.safe_load(rendered)
    assert r"\database_da" not in saved
    assert "old_switch" not in saved["grid"]
    assert "extra" not in saved
    assert "# \\database da:\n#   database: first.db" in rendered
    assert "# \\database_da:\n#   database: second.db" in rendered
    assert "# Unsupported setting at grid:\n# old switch: first\n# old_switch: second" in rendered
    assert "# extra:\n#   old setting: 1\n#   old_setting: 2" in rendered
    loader.save({"config_version": 3})
    assert target.read_text(encoding="utf-8") == rendered
    assert ConfigurationLoader(target).load_and_validate() == config


def test_migration_rejects_collision_for_a_supported_v3_key(tmp_path, prices):
    source = tmp_path / "options.json"
    source.write_text(json.dumps({
        "config_version": 2,
        "prices": prices,
        "dao": {"log level": "debug", "log_level": "error"},
    }), encoding="utf-8")

    with pytest.raises(ValueError, match="collide.*log_level"):
        ConfigurationLoader(source).load_and_validate()
    assert not (tmp_path / "options.yaml").exists()


def test_processes_migrate_configuration_once(tmp_path, prices):
    source = tmp_path / "options.json"
    source.write_text(json.dumps({"config_version": 2, "prices": prices}))
    (tmp_path / "secrets.json").write_text('{"token": "private"}')
    context = multiprocessing.get_context("spawn")
    barrier, results = context.Barrier(2), context.Queue()
    processes = [context.Process(target=_migrate_in_process, args=(source, barrier, results)) for _ in range(2)]
    try:
        for process in processes:
            process.start()
        for process in processes:
            process.join(timeout=20)
            assert process.exitcode == 0
        assert [results.get(timeout=5) for _ in processes] == [(3, "options.yaml", {"token": "private"})] * 2
        assert (tmp_path / "options_v2.json").read_text() == source.read_text()
        assert ConfigurationLoader(source).load_and_validate().config_version == 3
    finally:
        for process in processes:
            if process.is_alive():
                process.terminate()
                process.join(timeout=5)
        results.close()


def test_yaml_writer_indents_nested_sequences(tmp_path: Path):
    path = tmp_path / "options.yaml"
    data = {"battery": [{"name": "one", "stages": [1, 2]}]}
    with path.open("w", encoding="utf-8") as file:
        write_configuration(data, file, path)
    assert path.read_text(encoding="utf-8") == (
        "battery:\n  - name: one\n    stages:\n      - 1\n      - 2\n"
    )
    with path.open(encoding="utf-8") as file:
        assert read_configuration(file, path) == data


def test_yaml_leading_zero_times_keep_their_hhmm_digits(tmp_path):
    example = Path(__file__).resolve().parents[2] / "data/options_example.yaml"
    text = example.read_text(encoding="utf-8").replace(
        "      - from: 100\n        till: 300\n        power: 2000\n",
        "      - from: 0200\n        till: 0600\n        power: 0200\n",
    ).replace("time: '0544'", "time: 0430")
    path = tmp_path / "options.yaml"
    path.write_text(text, encoding="utf-8")

    loader = ConfigurationLoader(path)
    config = loader.load_and_validate()
    window, existing_window = config.battery[0].reduced_hours
    assert (window.from_time, window.till, window.power) == (200, 600, 128)
    assert (existing_window.from_time, existing_window.till) == (1800, 2000)
    assert config.scheduler.schedule[0].time == "0430"

    loader.save({})
    assert loader.load_and_validate() == config


@pytest.mark.parametrize("version", [2, 3])
def test_legacy_battery_hours_load_as_v3_windows(tmp_path, version):
    example = Path(__file__).resolve().parents[2] / "data/options_example.yaml"
    data = yaml.safe_load(example.read_text(encoding="utf-8"))
    data["config_version"] = version
    battery = data["battery"][0]
    del battery["reduced_hours"]
    battery["reduced hours"] = {"23": 1000, 0: 0, "22": 1000, "1": 0, "15": 2000}
    data["battery"].append({**battery, "name": "No limits", "reduced hours": None})
    path = tmp_path / "options.yaml"
    original = yaml.safe_dump(data)
    path.write_text(original, encoding="utf-8")

    loader = ConfigurationLoader(path)
    config = loader.load_and_validate()
    windows = [
        {"from": 0, "till": 200, "power": 0},
        {"from": 1500, "till": 1600, "power": 2000},
        {"from": 2200, "till": 2400, "power": 1000},
    ]
    assert config.config_version == 3
    assert config.model_dump()["battery"][0]["reduced_hours"] == windows
    assert config.battery[1].reduced_hours == []

    if version == 2:
        assert (tmp_path / "options_v2.yaml").read_text(encoding="utf-8") == original
    else:
        assert path.read_text(encoding="utf-8") == original
        loader.save({})

    saved = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert saved["config_version"] == 3
    assert saved["battery"][0]["reduced_hours"] == windows
    assert loader.load_and_validate() == config


@pytest.mark.parametrize("version", [2, 3])
def test_solar_azimuth_loads_for_ac_and_dc_installations(tmp_path, version):
    example = Path(__file__).resolve().parents[2] / "data/options_example.yaml"
    data = yaml.safe_load(example.read_text(encoding="utf-8"))
    data["config_version"] = version
    flat = {"name": "Flat", "tilt": 35, "orientation": "90", "capacity": 4, "yield": 0.01}
    strings = {"name": "Strings", "strings": [
        {"tilt": 35, "orientation": -90, "capacity": 2, "yield": 0.01},
        {"tilt": 35, "azimuth": 185, "capacity": 2, "yield": 0.01},
    ]}
    data["solar"] = [flat, strings]
    data["battery"][0]["solar"] = [flat, strings]

    path = tmp_path / "options.yaml"
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    loader = ConfigurationLoader(path)
    config = loader.load_and_validate()
    assert config.config_version == 3
    for flat_config, multi_config in (config.solar, config.battery[0].solar):
        assert flat_config.azimuth == 270
        assert [string.azimuth for string in multi_config.strings] == [90, 185]

    loader.save({})
    saved = path.read_text(encoding="utf-8")
    assert "orientation:" not in saved
    assert loader.load_and_validate() == config


@pytest.mark.parametrize("suffix", [".yaml", ".yml"])
def test_yaml_load_save_and_default_path_selection(tmp_path: Path, suffix: str):
    path = tmp_path / f"options{suffix}"
    path.write_text('config_version: 3\nprices: {tariffs: [{from: "2025-01-01"}]}\nmeteoserver_key: "!secret example"\ncustom_setting: "!secret example"\n', encoding="utf-8")
    (tmp_path / f"secrets{suffix}").write_text("example: placeholder\n")
    loader = ConfigurationLoader(tmp_path / "options.yaml")
    loader.load_and_validate()
    assert loader.config_path == path
    assert loader.secrets == {"example": "placeholder"}
    loader.save({"meteoserver_key": "!secret example", "custom_setting": "!secret changed"})
    with path.open(encoding="utf-8") as file:
        assert read_configuration(file, path)["custom_setting"] == "!secret changed"


def test_yaml_dates_stay_strings_and_invalid_root_is_rejected(tmp_path: Path):
    path = tmp_path / "options.yaml"
    path.write_text("dates:\n  2026-01-01: 0.5\n", encoding="utf-8")
    with path.open(encoding="utf-8") as file:
        assert read_configuration(file, path) == {"dates": {"2026-01-01": 0.5}}
    path.write_text("- item\n", encoding="utf-8")
    with path.open(encoding="utf-8") as file, pytest.raises(ValueError, match="mapping"):
        read_configuration(file, path)


def test_yaml_rejects_unknown_tags(tmp_path: Path):
    path = tmp_path / "options.yaml"
    path.write_text("value: !secret example\n", encoding="utf-8")
    with path.open(encoding="utf-8") as file, pytest.raises(yaml.YAMLError):
        read_configuration(file, path)
