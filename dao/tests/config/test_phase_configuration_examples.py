"""Validate the documented phase-aware V3 fragments with DAO's real loader."""

import json
import re
from copy import deepcopy
from pathlib import Path

import pytest
import yaml

from dao.prog.config.loader import ConfigurationLoader

ROOT = Path(__file__).resolve().parents[3]
DOC = ROOT / "docs/phase-aware-configuration.md"
EXAMPLES = re.findall(r"```json\n(.*?)\n```", DOC.read_text(), re.DOTALL)
IDS = (
    "single-charger", "shared-group", "phase-rotation", "single-phase-grid",
    "three-phase-grid", "appliances-heating", "ac-solar-battery", "hybrid-inverter",
    "historical-phase-baseload",
)
TWO_EV = {"shared-group", "phase-rotation", "three-phase-grid"}
# These lists contain existing objects, not scalar settings such as phase_mapping.
DEVICE_LISTS = {"electric_vehicle", "machines", "solar", "battery", "programs"}


def _merge_fragment(base, fragment):
    """Keep the other existing device fields, as described in the documentation."""
    for key, value in fragment.items():
        if isinstance(value, dict):
            _merge_fragment(base.setdefault(key, {}), value)
        elif key in DEVICE_LISTS:
            assert len(base[key]) >= len(value), key
            for original, overlay in zip(base[key], value, strict=False):
                _merge_fragment(original, overlay)
        else:
            base[key] = value


def _assert_included(actual, expected):
    """Check that fields survived validation rather than being silently ignored."""
    if isinstance(expected, dict):
        for key, value in expected.items():
            _assert_included(actual[key], value)
    elif isinstance(expected, list) and expected and all(isinstance(item, dict) for item in expected):
        assert len(actual) >= len(expected)
        for original, overlay in zip(actual, expected, strict=False):
            _assert_included(original, overlay)
    else:
        assert actual == expected


def test_documented_example_count():
    assert len(EXAMPLES) == len(IDS)


@pytest.mark.parametrize("example_id,fragment_text", list(zip(IDS, EXAMPLES, strict=True)), ids=IDS)
def test_documented_phase_configuration(tmp_path, example_id, fragment_text):
    options = yaml.safe_load((ROOT / "dao/data/options_example.yaml").read_text())
    if example_id in TWO_EV:
        second = deepcopy(options["electric_vehicle"][0])
        second["name"] = "Second EV"
        options["electric_vehicle"].append(second)
    fragment = json.loads(fragment_text)
    _merge_fragment(options, fragment)
    path = tmp_path / "options.yaml"
    path.write_text(yaml.safe_dump(options))
    (tmp_path / "secrets.yaml").write_text("{}\n")
    config = ConfigurationLoader(path).load_and_validate()
    assert config is not None
    _assert_included(config.model_dump(mode="json", by_alias=False), fragment)
    if example_id == "hybrid-inverter":
        assert config.battery[0].solar, "The example must retain its DC-coupled PV"
        assert all(panel.phase_connection is None for panel in config.battery[0].solar)


def test_v3_charger_references_and_saved_fields():
    from pydantic import ValidationError

    from dao.prog.config.versions.v3 import ConfigurationV3

    options = yaml.safe_load((ROOT / "dao/data/options_example.yaml").read_text())
    original = ConfigurationV3.model_validate(options)
    assert original.chargers == original.charger_groups == []
    assert original.grid.phase_limits is None
    options["electric_vehicle"][0]["charger"] = "primary"
    with pytest.raises(ValidationError, match="unknown charger"):
        ConfigurationV3.model_validate(options)
    options["chargers"] = [{"id": "primary", "max_current": 16, "group": "home"}]
    with pytest.raises(ValidationError, match="unknown charger group"):
        ConfigurationV3.model_validate(options)
    options["charger_groups"] = [{"name": "home", "max_current_per_phase": [25] * 3}]
    cfg = ConfigurationV3.model_validate(options)
    saved = ConfigurationV3.model_validate_json(cfg.model_dump_json())
    assert saved.electric_vehicle[0].charger == saved.chargers[0].id == "primary"
    assert saved.chargers[0].group == saved.charger_groups[0].name == "home"
    duplicate = deepcopy(options["electric_vehicle"][0])
    duplicate["name"] = "Second EV"
    options["electric_vehicle"].append(duplicate)
    with pytest.raises(ValidationError, match="multiple EVs"):
        ConfigurationV3.model_validate(options)
