"""
get_prognose_data with interval "15min" gives every quarter its unix time in
seconds, whatever the unit (ns, us) of the datetime column.
"""

import os
import time

import pytest
from sqlalchemy import Column, Float, Integer, MetaData, String, Table

from dao.lib.db_manager import DBmanagerObj

T0 = 1795856400  # 2026-11-28 09:00 UTC, 10:00 in Amsterdam


@pytest.fixture
def amsterdam():
    old = os.environ.get("TZ")
    os.environ["TZ"] = "Europe/Amsterdam"
    time.tzset()
    yield
    if old is None:
        del os.environ["TZ"]
    else:
        os.environ["TZ"] = old
    time.tzset()


def make_db(tmp_path, t0=T0):
    db = DBmanagerObj("sqlite", "da.db", db_path=str(tmp_path))
    md = MetaData()
    variabel = Table(
        "variabel",
        md,
        Column("id", Integer, primary_key=True),
        Column("code", String(10)),
    )
    prognoses = Table(
        "prognoses",
        md,
        Column("id", Integer, primary_key=True),
        Column("variabel", Integer),
        Column("time", Integer),
        Column("value", Float),
    )
    md.create_all(db.engine)
    with db.engine.begin() as connection:
        connection.execute(variabel.insert(), [{"id": 1, "code": "temp"}, {"id": 2, "code": "gr"}])
        connection.execute(
            prognoses.insert(),
            [
                {"variabel": v, "time": t0 + h * 3600, "value": 10.0 + h}
                for v in (1, 2)
                for h in range(6)
            ],
        )
    return db


def test_quarters_carry_their_unix_time(tmp_path, amsterdam):
    db = make_db(tmp_path)
    df = db.get_prognose_data(start=T0, end=T0 + 6 * 3600, interval="15min")
    times = list(df["time"])
    assert times[0] == T0
    assert all(b - a == 900 for a, b in zip(times, times[1:], strict=False))
    # the local time of each row matches its unix time
    for t, tijd in zip(df["time"], df["tijd"], strict=True):
        assert time.strftime("%Y-%m-%d %H:%M", time.localtime(t)) == tijd.strftime(
            "%Y-%m-%d %H:%M"
        )


@pytest.mark.parametrize(
    "t0",
    [
        1792886400,  # 2026-10-25 00:00 UTC: 02:00 local occurs twice
        1774742400,  # 2026-03-29 00:00 UTC: 02:00 local is skipped
    ],
)
def test_quarters_stay_continuous_over_a_clock_change(tmp_path, amsterdam, t0):
    db = make_db(tmp_path, t0)
    df = db.get_prognose_data(start=t0, end=t0 + 6 * 3600, interval="15min")
    times = list(df["time"])
    assert times == [t0 + 900 * q for q in range(len(times))]
