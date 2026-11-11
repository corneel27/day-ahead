"""
Tests for configuration loader.
"""

import json

import pytest

from dao.prog.config.loader import (
    CURRENT_VERSION,
    ConfigurationLoader,
    read_configuration,
    write_configuration,
)


@pytest.fixture
def temp_config_dir(tmp_path):
    """Create temporary config directory."""
    return tmp_path


@pytest.fixture
def sample_unversioned_config(prices):
    """Sample unversioned configuration."""
    return {
        "prices": prices,
        "database ha": {
            "engine": "sqlite",
            "database": "test.db"
        },
        "logging level": "info",
        "custom_field": "should_be_preserved",
        "meteoserver-key": "test_api_key"
    }


@pytest.fixture
def sample_secrets():
    """Sample secrets."""
    return {
        "db_password": "secret123",
        "api_key": "key456"
    }


class TestConfigurationLoader:
    """Test configuration loader functionality."""
    
    def test_load_nonexistent_config(self, temp_config_dir):
        """Test error when config file doesn't exist."""
        config_path = temp_config_dir / "nonexistent.json"
        loader = ConfigurationLoader(config_path)
        
        with pytest.raises(FileNotFoundError):
            loader.load_and_validate()
    
    def test_load_secrets(self, temp_config_dir, sample_secrets):
        """Test loading secrets via property."""
        config_path = temp_config_dir / "options.yaml"
        secrets_path = temp_config_dir / "secrets.yaml"
        
        config_path.write_text(json.dumps({}))
        secrets_path.write_text(json.dumps(sample_secrets))
        
        loader = ConfigurationLoader(config_path, secrets_path)
        secrets = loader.secrets
        
        assert secrets == sample_secrets
    
    def test_load_secrets_file_missing(self, temp_config_dir):
        """Test loading when secrets file doesn't exist."""
        config_path = temp_config_dir / "options.yaml"
        secrets_path = temp_config_dir / "nonexistent_secrets.yaml"
        
        config_path.write_text(json.dumps({}))
        
        loader = ConfigurationLoader(config_path, secrets_path)
        secrets = loader.secrets
        
        assert secrets == {}
    
    def test_migrate_unversioned_to_v0(self, temp_config_dir, sample_unversioned_config):
        """Test migration from unversioned to current version."""
        config_path = temp_config_dir / "options.json"
        config_path.write_text(json.dumps(sample_unversioned_config))

        loader = ConfigurationLoader(config_path)
        loader.load_and_validate()

        # Config file should have been updated with a version field
        with loader.config_path.open(encoding="utf-8") as f:
            migrated = read_configuration(f, loader.config_path)
        assert migrated["config_version"] == CURRENT_VERSION

    def test_backup_creation(self, temp_config_dir, sample_unversioned_config):
        """Test backup creation before migration."""
        config_path = temp_config_dir / "options.json"
        backup_path = temp_config_dir / "options_unversioned.json"

        config_path.write_text(json.dumps(sample_unversioned_config))

        loader = ConfigurationLoader(config_path)
        loader.load_and_validate()

        # Backup should exist with the pre-migration version name
        assert backup_path.exists()

        # Backup should contain original data
        backup_data = json.loads(backup_path.read_text())
        assert backup_data == sample_unversioned_config

    def test_save_preserves_unknown_keys(self, temp_config_dir, prices):
        """Test that saving preserves unknown keys."""
        config_path = temp_config_dir / "options2.yaml"

        original_data = {
            "prices": prices,
            "meteoserver_key": "test_api_key",
            "unknown_field": "should_be_kept",
            "config_version": CURRENT_VERSION,
        }

        with config_path.open("w", encoding="utf-8") as f:
            write_configuration(original_data, f, config_path)

        loader = ConfigurationLoader(config_path)
        loader.load_and_validate()

        # Save with only known fields
        new_data = {
            "meteoserver_key": "updated_api_key",
            "config_version": CURRENT_VERSION,
        }

        loader.save(new_data)

        # Read back and check
        with loader.config_path.open(encoding="utf-8") as f:
            saved_data = read_configuration(f, loader.config_path)

        assert saved_data.get("meteoserver_key") == "updated_api_key" or saved_data.get("weather", {}).get("meteoserver_key") == "updated_api_key"
        assert saved_data["unknown_field"] == "should_be_kept"
        assert saved_data["config_version"] == CURRENT_VERSION
