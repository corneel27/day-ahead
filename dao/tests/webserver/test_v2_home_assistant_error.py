import logging
from unittest.mock import patch

import pytest
from hassapi.exceptions import ClientError, Unauthorised
from requests.exceptions import ConnectTimeout

with patch("dao.prog.config.loader.load_v3_configuration", return_value=None), \
        patch("logging.handlers.TimedRotatingFileHandler", return_value=logging.NullHandler()):
    from dao.webserver.app import app
    from dao.webserver.app.v2 import routes


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(routes, "co2_sensor_config", lambda: None)
    monkeypatch.setenv("VITE_DEV", "1")
    return app.test_client()


def test_reports_shows_authentication_error(client, monkeypatch):
    def reject_credentials(*args, **kwargs):
        raise Unauthorised("401 from Home Assistant")

    monkeypatch.setattr(routes, "reports_gen", reject_credentials)

    response = client.get("/v2/reports")

    assert response.status_code == 503
    assert b"Home Assistant rejected the API credentials" in response.data
    assert b"Traceback" not in response.data


def test_reports_shows_connection_error(client, monkeypatch):
    def unavailable(*args, **kwargs):
        raise ClientError("Home Assistant API is not running.")

    monkeypatch.setattr(routes, "reports_gen", unavailable)

    response = client.get("/v2/reports")

    assert response.status_code == 503
    assert b"Check the Home Assistant address and availability" in response.data
    assert b"Traceback" not in response.data


def test_reports_shows_connection_timeout(client, monkeypatch):
    def timeout(*args, **kwargs):
        raise ConnectTimeout("Connection timed out")

    monkeypatch.setattr(routes, "Report", timeout)

    response = client.get("/v2/reports")

    assert response.status_code == 503
    assert b"Check the Home Assistant address and availability" in response.data
    assert b"Traceback" not in response.data
