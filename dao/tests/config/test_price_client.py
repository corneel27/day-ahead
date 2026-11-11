"""Price clients accept both legacy and current configuration layouts."""

from unittest.mock import Mock

import pytest

from dao.lib.da_prices import DaPrices
from dao.prog.config.versions.v2 import ConfigurationV2
from dao.prog.config.versions.v3 import ConfigurationV3


@pytest.mark.parametrize("interval", ["1hour", "15min"])
@pytest.mark.parametrize("version", [2, 3])
def test_price_client_uses_configured_interval(version, interval, prices):
    config = (
        ConfigurationV3.model_validate({"optimize": {"interval": interval}, "prices": prices})
        if version == 3
        else ConfigurationV2.model_validate({"interval": interval, "meteoserver_key": "unused"})
    )
    client = DaPrices(config, Mock())
    assert client.interval == interval
