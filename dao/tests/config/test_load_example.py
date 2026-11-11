"""
Test loading the actual options_example.yaml with Pydantic models.
"""

from datetime import date
from pathlib import Path

import pytest

from dao.prog.config.loader import read_configuration
from dao.prog.config.versions.v3 import ConfigurationV3


@pytest.fixture
def options_example_path():
    """Path to options_example.yaml."""
    return Path(__file__).parent.parent.parent / "data" / "options_example.yaml"


@pytest.fixture
def options_example_data(options_example_path):
    """Load options_example.yaml as dict."""
    with open(options_example_path, encoding="utf-8") as f:
        return read_configuration(f, options_example_path)


def test_load_options_example(options_example_data):
    """Test that options_example.yaml can be loaded into ConfigurationV3."""
    try:
        config = ConfigurationV3(**options_example_data)
        assert config.config_version == 3
        assert config.optimize.interval in ["15min", "1hour"]
        assert len(config.baseload.fixed) == 24
        assert len(config.battery) >= 1
        assert len(config.solar) >= 1
        assert len(config.electric_vehicle) >= 1
        assert len(config.machines) >= 1
        print("✅ Successfully loaded options_example.yaml")
        print(f"  - {len(config.battery)} battery config(s)")
        print(f"  - {len(config.solar)} solar config(s)")
        print(f"  - {len(config.electric_vehicle)} EV config(s)")
        print(f"  - {len(config.machines)} machine config(s)")
    except Exception as e:
        pytest.fail(f"Failed to parse options_example.yaml: {e}")


def test_battery_has_all_fields(options_example_data):
    """Test that battery config has all expected fields including nested solar."""
    config = ConfigurationV3(**options_example_data)
    
    battery = config.battery[0]
    assert battery.name == "Accu1"
    assert battery.capacity == 28
    assert battery.charge_stages is not None
    assert len(battery.charge_stages) > 0
    
    # Check new fields exist
    assert [window.model_dump() for window in battery.reduced_hours] == options_example_data["battery"][0]["reduced_hours"]
    assert battery.minimum_power is not None
    assert battery.dc_to_bat_efficiency is not None
    assert battery.cycle_cost is not None
    
    # Check nested solar
    assert battery.solar is not None
    assert len(battery.solar) > 0
    print(f"✅ Battery has {len(battery.solar)} DC-coupled solar installation(s)")


def test_ev_has_charging_schedule_entity(options_example_data):
    """The optional EV schedule text entity is accepted and exposed by the model."""
    config = ConfigurationV3(**options_example_data)

    ev = config.electric_vehicle[0]
    assert ev.entity_charging_schedule == "input_text.ev_laadplanning"


def test_pricing_date_based_fields(options_example_data):
    """Test that pricing date-based fields are loaded correctly."""
    config = ConfigurationV3(**options_example_data)
    
    pricing = config.prices
    assert isinstance(pricing.tariffs, list)
    assert len(pricing.tariffs) == 2
    assert pricing.tariffs[0].from_date == date(2025, 1, 1)
    assert pricing.tariffs[0].consumption.tax == 0.10154
    assert pricing.tariffs[1].from_date == date(2026, 1, 1)
    assert pricing.tariffs[1].consumption.tax == 0.09157
    assert isinstance(pricing.energy_taxes_consumption, dict)
    assert isinstance(pricing.vat_consumption, dict)
    assert "2025-01-01" in pricing.energy_taxes_consumption
    assert pricing.energy_taxes_consumption["2025-01-01"] == 0.10154
    assert "2026-01-01" in pricing.energy_taxes_consumption
    assert pricing.energy_taxes_consumption["2026-01-01"] == 0.09157
    print(f"✅ Pricing has {len(pricing.tariffs)} tariff periods and {len(pricing.energy_taxes_consumption)} energy tax entries")


def test_optional_devices(options_example_data):
    """Test that optional devices are handled correctly."""
    config = ConfigurationV3(**options_example_data)
    
    # Boiler and heating are present in example
    assert config.boiler is not None
    assert config.heating is not None
    
    # Tibber is present in example
    assert config.tibber is not None
    
    print("✅ Optional devices loaded correctly")


def test_scheduler_dict_access(options_example_data):
    """Test that scheduler config allows dict-like access."""
    config = ConfigurationV3(**options_example_data)

    scheduler = config.scheduler
    tasks = scheduler.schedule
    assert len(tasks) > 0
    print(f"✅ Scheduler has {len(tasks)} scheduled tasks")


def test_unknown_keys_preserved(options_example_data):
    """Test that unknown keys in config are preserved."""
    # Add a custom unknown key
    options_example_data["custom_unknown_field"] = "test_value"
    
    config = ConfigurationV3(**options_example_data)
    
    # Pydantic should preserve it with extra='allow'
    # We can check via model_dump()
    dumped = config.model_dump()
    assert dumped.get("custom_unknown_field") == "test_value"
    print("✅ Unknown key handling test complete")
