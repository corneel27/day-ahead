import json
from unittest.mock import Mock

import pandas as pd
import pytest
from pydantic import ValidationError

from dao.lib.da_meteo import Meteo
from dao.prog.config.loader import ConfigurationLoader
from dao.prog.config.versions.v3 import ConfigurationV3


def test_history_source_defaults_to_knmi(prices):
    assert ConfigurationV3(prices=prices).meteo_history_source == "knmi"


def test_history_source_preserves_openmeteo(prices):
    config = ConfigurationV3(prices=prices, meteo_history_source="openmeteo")
    assert config.model_dump()["meteo"]["history_source"] == "openmeteo"
    assert "meteo_history_source" not in config.model_dump()


def test_unset_history_source_falls_back_to_knmi(prices):
    config = ConfigurationV3(prices=prices, meteo={"history_source": None})
    assert config.meteo_history_source == "knmi"
    assert config.model_dump()["meteo"]["history_source"] is None


def test_conflicting_legacy_and_nested_history_sources_are_rejected(prices):
    with pytest.raises(ValidationError):
        ConfigurationV3(prices=prices, meteo_history_source="knmi", meteo={"history_source": "openmeteo"})


def test_history_source_rejects_unknown_provider(prices):
    with pytest.raises(ValidationError):
        ConfigurationV3(prices=prices, meteo_history_source="unknown")


def test_v2_openmeteo_forecast_survives_migration_and_runs_without_a_key(tmp_path, monkeypatch, prices):
    path = tmp_path / "options.json"
    path.write_text(json.dumps({
        "config_version": 2, "prices": prices, "meteo_forecast_source": "openmeteo", "time_zone": "UTC",
    }))
    ConfigurationLoader(path).load_and_validate()
    config = ConfigurationLoader(tmp_path / "options.yaml").load_and_validate()
    assert config.meteo.history_source == "knmi"
    assert config.meteo.api_key is None

    meteo = Meteo(config, Mock(), latitude=52, longitude=5)
    forecast = Mock(return_value=pd.DataFrame())
    monkeypatch.setattr(meteo, "get_from_openmeteo", forecast)
    meteo.get_meteo_data()
    forecast.assert_called_once_with()


def test_conflicting_forecast_sources_are_rejected():
    with pytest.raises(ValidationError, match="meteo.source conflicts"):
        ConfigurationV3(meteo_forecast_source="openmeteo", meteo={"source": "meteoserver"})
