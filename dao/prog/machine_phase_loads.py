"""Register conservative machine load envelopes in the shared phase current balance.

Machine profiles contain watts per 15-minute program step. Reserve the peak
of all steps overlapping a solver interval, not the interval-average energy.
At most one of the mutually exclusive candidate starts may be selected.
"""

import math
from datetime import timedelta

from mip import xsum


def interval_peak_w(profile, run_start, interval_start, interval_end, latest_start=None):
    """Maximum profile power overlapping a half-open interval.

    latest_start optionally covers start rounding uncertainty between the
    nominal and latest start. The profile may shift within that range.
    """
    if interval_end <= interval_start or not profile:
        return 0.0
    latest_start = run_start if latest_start is None else latest_start
    if latest_start < run_start:
        raise ValueError("Latest start cannot precede nominal start")
    first = max(0, math.floor((interval_start - latest_start).total_seconds() / 900))
    stop = min(len(profile), math.ceil((interval_end - run_start).total_seconds() / 900))
    return max(profile[first:stop], default=0.0) if stop > first else 0.0


def interval_min_w(profile, run_start, interval_start, interval_end, latest_start=None):
    latest_start = run_start if latest_start is None else latest_start
    if (not profile or interval_end <= interval_start or interval_start < latest_start
            or interval_end > run_start + timedelta(minutes=15 * len(profile))):
        return 0.0
    first = max(0, math.floor((interval_start - latest_start).total_seconds() / 900))
    stop = min(len(profile), math.ceil((interval_end - run_start).total_seconds() / 900))
    return min(profile[first:stop], default=0.0)


def register_machine_load(balance, connection, power, peak_power_w, intervals,
                          candidates, now, running_start=None, running_end=None):
    """Add fixed running loads and peak-weighted candidate start variables.

    A scalar peak override reserves at least that power during every step,
    including nominal zero-power steps. Previously planned start/end values
    are DAO's proxy for an already running program; they are not live telemetry.
    """
    profile = [max(w, peak_power_w or 0.0) for w in power]
    candidates = list(candidates)
    if len(intervals) != balance.intervals:
        raise ValueError("Machine intervals do not match phase current balance")
    for u, (begin, end) in enumerate(intervals):
        fixed = 0.0
        minimum = 0.0
        if running_start is not None:
            fixed = interval_peak_w(profile, running_start, begin, end)
            if running_end is None or end <= running_end:
                minimum = interval_min_w(power, running_start, begin, end)
            # The stored end can extend beyond the selected program's profile.
            # Reserve the program maximum in that uncertain remainder.
            profile_end = running_start + timedelta(minutes=15 * len(profile))
            if running_end is not None and max(begin, profile_end) < min(end, running_end):
                fixed = max(fixed, max(profile, default=0.0))
        terms = []
        minimum_terms = []
        for start, selected in candidates:
            peak = interval_peak_w(profile, start, begin, end, max(now, start))
            if peak:
                terms.append(peak / 1000 * selected)
                minimum_terms.append(interval_min_w(power, start, begin, end, max(now, start)) / 1000 * selected)
        if fixed or terms:
            balance.add_power(connection, u, fixed / 1000 + xsum(terms),
                             minimum / 1000 + xsum(minimum_terms))
