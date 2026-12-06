"""Open-Meteo forecast parsing: units and time alignment."""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytz

from dao.lib import da_meteo

START = 1_765_000_800  # 2025-12-06 06:00 UTC
HOURS = 4


class _Var:
    def __init__(self, values):
        self._values = np.array(values, dtype=float)

    def ValuesAsNumpy(self):
        return self._values


class _Hourly:
    def __init__(self, variables):
        self._variables = variables

    def Time(self):
        return START

    def TimeEnd(self):
        return START + HOURS * 3600

    def Interval(self):
        return 3600

    def Variables(self, i):
        return _Var(self._variables[i])


class _Response:
    def __init__(self, variables):
        self._hourly = _Hourly(variables)

    def UtcOffsetSeconds(self):
        return 0

    def Hourly(self):
        return self._hourly


def _fetch(monkeypatch):
    temp = [1.0, 2.0, 3.0, 4.0]
    precipitation = [0.0, 0.1, 0.2, 0.3]
    wind = [5.0, 6.0, 7.0, 8.0]
    radiation = [0.0, 100.0, 200.0, 300.0]
    calls = []

    class _Client:
        def weather_api(self, url, params):
            calls.append(params)
            return [_Response([temp, precipitation, wind, radiation])]

    monkeypatch.setattr(da_meteo.openmeteo_requests, "Client", _Client)
    meteo = da_meteo.Meteo.__new__(da_meteo.Meteo)
    meteo.latitude = 52.0
    meteo.longitude = 4.5
    meteo.timezone = pytz.timezone("Europe/Amsterdam")
    return meteo.get_from_openmeteo(), calls


def test_openmeteo_requests_wind_in_m_per_s(monkeypatch):
    _df, calls = _fetch(monkeypatch)
    assert calls[0]["wind_speed_unit"] == "ms"


def test_openmeteo_aligns_rows_to_interval_start(monkeypatch):
    df, _calls = _fetch(monkeypatch)
    # one row per hour start, the last hour has no following radiation value
    assert len(df) == HOURS - 1
    first = df.iloc[0]
    assert first["time"] == pd.Timestamp(START, unit="s", tz="UTC")
    assert df.index[0] == START
    # instantaneous values at the hour start
    assert df["temp"].tolist() == [1.0, 2.0, 3.0]
    assert df["winds"].tolist() == [5.0, 6.0, 7.0]
    # preceding-hour totals/means, reported at the end of the hour
    assert df["neersl"].tolist() == [0.1, 0.2, 0.3]
    assert df["gr"].tolist() == [36.0, 72.0, 108.0]
