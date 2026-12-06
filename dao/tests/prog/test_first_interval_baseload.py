"""The baseload of a partial first interval is counted once in the energy balance.

calc_optimum() scales the first baseload value by the remaining fraction of
the first interval. The balance constraint must use that value as is, so in
a scenario without battery, solar or flexible loads the grid consumption of
the first interval equals the scaled baseload.
"""

from __future__ import annotations

import datetime as dt
import os
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[3]
_PROG_DIR = _REPO_ROOT / "dao" / "prog"
for _p in (str(_REPO_ROOT), str(_PROG_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)


def _solver_ready() -> bool:
    if os.environ.get("DAO_RUN_SCENARIOS", "").strip() in ("", "0", "false"):
        return False
    try:
        import mip  # noqa: F401
    except Exception:  # noqa: BLE001
        return False
    return True


@pytest.mark.skipif(
    not _solver_ready(),
    reason="set DAO_RUN_SCENARIOS=1 (and install mip) to run solving tests",
)
def test_first_interval_baseload_counted_once(monkeypatch):
    from dao.prog import scenarios
    from dao.prog.scenarios import runner
    import dao.prog.da_debug  # noqa: F401  (puts dao/prog on sys.path)
    import dao.prog.day_ahead as day_ahead
    import da_debug

    offset = dt.timedelta(minutes=7, seconds=30)
    original_calc = day_ahead.DaCalc.calc_optimum

    def calc_mid_interval(self, _start_dt=None, **kwargs):
        return original_calc(self, _start_dt=_start_dt + offset, **kwargs)

    monkeypatch.setattr(day_ahead.DaCalc, "calc_optimum", calc_mid_interval)

    captured = {}
    original_registry = da_debug.build_var_registry

    def capture_registry(local_vars):
        captured.update(
            {name: local_vars[name] for name in ("b_l", "c_l", "c_t", "interval_fraction")}
        )
        return original_registry(local_vars)

    monkeypatch.setattr(da_debug, "build_var_registry", capture_registry)

    scenario = scenarios.load(["s1-flat"])[0]
    runner.run_scenario(scenario)

    assert captured, "calc_optimum did not reach the solver"
    assert captured["interval_fraction"][0] == pytest.approx(0.5)
    assert captured["b_l"][0] == pytest.approx(captured["b_l"][1] * 0.5)
    first_net = captured["c_l"][0].x - captured["c_t"][0].x
    assert first_net == pytest.approx(captured["b_l"][0], abs=1e-6)
