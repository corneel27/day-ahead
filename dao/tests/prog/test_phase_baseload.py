"""Phase baseload arithmetic, sample quality and local time aggregation."""

from datetime import datetime

import numpy as np
import pandas as pd
import pytest

from dao.prog.phase_baseload import build_weekly_phase_profile, calculate_phase_residual

PHASES = ("L1", "L2", "L3")
INDEX = pd.date_range("2026-12-07", periods=4, freq="h", tz="UTC", name="utc")


def frame(rows, index=INDEX):
    return pd.DataFrame(rows, index=index, columns=PHASES, dtype=float)


def test_signed_flows_and_unmodeled_load():
    expected = frame([[.3, .2, .1], [.4, .3, .2], [0, 0, 0], [-.1, .2, .3]])
    ev = frame([[3.6, 0, 0], [1, 2, 3], [0, 0, 0], [0, 0, 0]])
    pv = frame([[-1.5, 0, 0], [-2, 0, 0], [0, 0, 0], [-1, 0, 0]])
    battery = frame([[0, -1, 0], [0, 1, 0], [0, 0, 0], [0, 0, 0]])
    grid = expected + ev + pv + battery
    actual = calculate_phase_residual(grid, {"ev": ev, "pv": pv, "battery": battery}, phases=PHASES)
    pd.testing.assert_frame_equal(actual, expected)


def test_missing_or_nonfinite_correction_invalidates_common_hour():
    grid = frame([[1, 2, 3]] * 4)
    device = frame([[0, 0, 0], [0, None, 0], [0, 0, np.inf], [1, 2, 3]])
    result = calculate_phase_residual(grid, {"device": device}, phases=PHASES)
    assert result.iloc[0].tolist() == [1, 2, 3]
    assert result.iloc[1:3].isna().all().all()
    assert result.iloc[3].tolist() == [0, 0, 0]


def test_requested_single_phase_does_not_invent_other_phases():
    grid = frame([[1, None, None]] * 4)
    result = calculate_phase_residual(grid, {}, phases=["L1"])
    assert list(result.columns) == ["L1"]
    assert result.L1.tolist() == [1] * 4
    assert calculate_phase_residual(grid, {}, phases=PHASES).isna().all().all()


def test_cutoff_rounds_up_in_utc():
    result = calculate_phase_residual(frame([[1, 2, 3]] * 4), {}, phases=PHASES,
                                      history_start=datetime.fromisoformat("2026-12-07T02:12:00+01:00"))
    assert result.index.equals(INDEX[2:])


def test_aligned_cutoff_includes_hour():
    result = calculate_phase_residual(frame([[1, 2, 3]] * 4), {}, phases=PHASES,
                                      history_start=INDEX[1].to_pydatetime())
    assert result.index.equals(INDEX[1:])


def test_naive_cutoff_rejected():
    with pytest.raises(ValueError, match="timezone"):
        calculate_phase_residual(frame([[1, 2, 3]] * 4), {}, phases=PHASES,
                                 history_start=datetime(2026, 12, 7))


def test_misaligned_device_rejected():
    grid = frame([[1, 2, 3]] * 4)
    with pytest.raises(ValueError, match="hours do not match"):
        calculate_phase_residual(grid, {"ev": grid.iloc[1:]}, phases=PHASES)


@pytest.mark.parametrize("index", [INDEX.tz_localize(None), INDEX[[0, 2, 3]],
                                    INDEX[[0, 0, 1, 2]], INDEX[::-1],
                                    INDEX + pd.Timedelta(minutes=1)])
def test_invalid_history_index(index):
    with pytest.raises(ValueError):
        calculate_phase_residual(frame([[1, 2, 3]] * len(index), index), {}, phases=PHASES)


def test_week_profile_missing_and_min_samples():
    index = pd.date_range("2026-12-06T23:00Z", periods=14*24, freq="h", name="utc")
    residual = frame([[1, 2, 3]] * len(index), index)
    residual.iloc[0] = [3, 4, 5]
    residual.iloc[1, 1] = np.nan
    profile = build_weekly_phase_profile(residual, "Europe/Amsterdam", min_days=2)
    assert profile.energy_kwh.shape == (168, 3)
    assert profile.energy_kwh.loc[(0, 0)].tolist() == [2, 3, 4]
    assert profile.sample_days.loc[(0, 1)] == 1
    assert profile.possible_days.loc[(0, 1)] == 2
    assert profile.energy_kwh.loc[(0, 1)].isna().all()
    assert profile.sample_days.sum() == 335


def test_fall_back_hour_each_date_equal_weight():
    index = pd.date_range("2026-10-24T22:00Z", "2026-11-02T00:00Z", freq="h", inclusive="left")
    residual = frame([[0, 0, 0]] * len(index), index)
    residual.loc["2026-10-25T00:00Z", :] = 2
    residual.loc["2026-10-25T01:00Z", :] = 6
    residual.loc["2026-11-01T01:00Z", :] = 8
    profile = build_weekly_phase_profile(residual, "Europe/Amsterdam", min_days=2)
    assert profile.energy_kwh.loc[(6, 2)].tolist() == [6, 6, 6]
    assert profile.sample_days.loc[(6, 2)] == profile.possible_days.loc[(6, 2)] == 2


def test_spring_missing_clock_hour_not_expected():
    index = pd.date_range("2026-03-28T23:00Z", periods=23, freq="h")
    profile = build_weekly_phase_profile(frame([[0, 0, 0]] * len(index), index),
                                         "Europe/Amsterdam", min_days=1)
    assert profile.possible_days.loc[(6, 2)] == 0
    assert profile.energy_kwh.loc[(6, 2)].isna().all()
    assert profile.sample_days.sum() == 23


def test_empty_after_cutoff():
    residual = calculate_phase_residual(frame([[1, 2, 3]] * 4), {}, phases=PHASES,
                                        history_start=datetime.fromisoformat("2026-12-10T00:00:00+00:00"))
    profile = build_weekly_phase_profile(residual, "Europe/Amsterdam", min_days=1)
    assert profile.energy_kwh.isna().all().all()
    assert profile.sample_days.sum() == profile.possible_days.sum() == 0


def test_invalid_min_days():
    with pytest.raises(ValueError, match="min_days"):
        build_weekly_phase_profile(frame([[1, 2, 3]] * 4), "Europe/Amsterdam", min_days=0)
