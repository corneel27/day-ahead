"""Regression tests for EV interval duration and dispatch timing."""

from datetime import datetime

import pytest

from dao.prog.ev_schedule import (
    available_ev_interval_hours,
    ev_stop_time,
)


def at(hour, minute):
    return datetime(2026, 12, 9, hour, minute)


@pytest.mark.parametrize(
    "interval, start, deadline, duration, expected",
    [
        (at(16, 0), at(16, 0), at(16, 15), 15, 15),
        (at(16, 0), at(16, 7), at(17, 0), 8, 8),
        (at(16, 0), at(16, 0), at(16, 12), 15, 12),
        (at(16, 0), at(16, 7), at(16, 12), 8, 5),
        (at(16, 0), at(16, 7), at(16, 5), 8, 0),
        (at(17, 0), at(16, 7), at(17, 8), 15, 8),
        (at(16, 0), at(16, 20), at(16, 45), 40, 25),
    ],
)
def test_available_ev_interval_hours(
    interval, start, deadline, duration, expected
):
    actual = available_ev_interval_hours(
        interval, start, deadline, duration / 60
    )
    assert actual * 60 == pytest.approx(expected)


def test_stop_at_deadline_with_full_stage():
    # Five minutes of charging in an eight-minute interval.
    # The stage factor can be 1 although charging ends early.
    assert ev_stop_time(
        at(16, 7), 11.04 * 5 / 60, 11.04, 8 / 60
    ) == "2026-12-09 16:12:00"


def test_full_interval_needs_no_stop():
    assert ev_stop_time(
        at(16, 7), 11.04 * 8 / 60, 11.04, 8 / 60
    ) is None


def test_partial_stage_stop():
    assert ev_stop_time(
        at(16, 7), 11.04 * 2.5 / 60, 11.04, 8 / 60
    ) == "2026-12-09 16:09:30"
