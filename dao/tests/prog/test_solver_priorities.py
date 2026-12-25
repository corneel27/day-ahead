"""Test the shared solver budget and validated warm-start recovery."""

import mip
import pytest

from dao.prog import solver_priorities as sp


def make_model():
    model = mip.Model(solver_name="HIGHS")
    model.threads = 1
    model.verbose = 0
    x = model.add_var(var_type=mip.BINARY, name="x")
    y = model.add_var(var_type=mip.BINARY, name="y")
    model += x + y == 1
    return model, x, y


def test_legacy_single_solve():
    model, x, y = make_model()
    calls = []

    def solve(seconds):
        calls.append(seconds)
        return model.optimize(max_seconds=seconds)

    result = sp.solve_priorities(model, [], x, solve, max_seconds=10)
    assert result.optimal
    assert len(calls) == 1
    assert 0 < calls[0] <= 10
    assert x.x == pytest.approx(0)
    assert y.x == pytest.approx(1)


def test_priorities_preserved_and_gaps_restored():
    model, x, y = make_model()
    gaps = model.max_mip_gap, model.max_mip_gap_abs
    result = sp.solve_priorities(
        model, [("shortfall", "kWh", x + 0)], y,
        lambda seconds: model.optimize(max_seconds=seconds), max_seconds=10,
    )
    assert result.optimal
    assert x.x == pytest.approx(0)
    assert y.x == pytest.approx(1)
    assert (model.max_mip_gap, model.max_mip_gap_abs) == gaps
    model.check_optimization_results()


def test_budget_is_shared(monkeypatch):
    model, x, y = make_model()
    clock = [0.0]
    calls = []
    monkeypatch.setattr(sp.time, "perf_counter", lambda: clock[0])

    def solve(seconds):
        calls.append(seconds)
        clock[0] += 2
        return model.optimize(max_seconds=seconds)

    result = sp.solve_priorities(
        model, [("first", "kWh", x + 0), ("second", "kWh", y + 0)], y,
        solve, max_seconds=10,
    )
    assert result.optimal
    assert calls == pytest.approx([9, 7, 5])


@pytest.mark.parametrize("fail_at", [2, 3])
def test_recovery_after_missing_solution(fail_at):
    model, x, y = make_model()
    calls = []

    def solve(seconds):
        calls.append(seconds)
        if len(calls) == fail_at:
            # Deliberately return a failure, even if stale .x values exist.
            return mip.OptimizationStatus.NO_SOLUTION_FOUND
        return model.optimize(max_seconds=seconds)

    result = sp.solve_priorities(
        model, [("first", "kWh", x + 0), ("second", "kWh", y + 0)], y,
        solve, max_seconds=10,
    )
    assert result.recovered and not result.optimal
    assert len(calls) == fail_at + 1
    assert x.x == pytest.approx(0)
    assert y.x == pytest.approx(1)
    model.check_optimization_results()


def test_no_recovery_without_valid_incumbent():
    model, x, y = make_model()
    calls = []

    def solve(seconds):
        calls.append(seconds)
        return mip.OptimizationStatus.NO_SOLUTION_FOUND

    assert sp.solve_priorities(model, [("first", "kWh", x + 0)], y, solve) is None
    assert len(calls) == 1


def test_failed_recovery_is_not_a_solution():
    model, x, y = make_model()
    calls = []

    def solve(seconds):
        calls.append(seconds)
        if len(calls) == 1:
            return model.optimize(max_seconds=seconds)
        return mip.OptimizationStatus.NO_SOLUTION_FOUND

    assert sp.solve_priorities(model, [("first", "kWh", x + 0)], y, solve) is None
    assert len(calls) == 3


def test_budget_exhausted_does_not_run_again(monkeypatch):
    model, x, y = make_model()
    clock = [0.0]
    calls = []
    monkeypatch.setattr(sp.time, "perf_counter", lambda: clock[0])

    def solve(seconds):
        calls.append(seconds)
        clock[0] = 11
        return model.optimize(max_seconds=seconds)

    assert sp.solve_priorities(
        model, [("first", "kWh", x + 0)], y, solve, max_seconds=10,
    ) is None
    assert len(calls) == 1


def test_infeasible_hard_limit_not_relaxed():
    model, x, y = make_model()
    model += x + y <= 0
    assert sp.solve_priorities(
        model, [("first", "kWh", x + 0)], y,
        lambda seconds: model.optimize(max_seconds=seconds), max_seconds=10,
    ) is None


def test_early_feasible_priority_is_not_reported_as_proven():
    model, x, y = make_model()
    calls = []

    def solve(seconds):
        calls.append(seconds)
        status = model.optimize(max_seconds=seconds)
        if len(calls) == 1:
            assert status == mip.OptimizationStatus.OPTIMAL
            return mip.OptimizationStatus.FEASIBLE
        return status

    result = sp.solve_priorities(model, [("first", "kWh", x + 0)], y, solve)
    assert result.status == mip.OptimizationStatus.OPTIMAL
    assert not result.priorities_proven
    assert not result.optimal


def test_zero_priorities_skip_redundant_solves():
    model, x, y = make_model()
    calls = []
    rows = model.num_rows

    def solve(seconds):
        calls.append(seconds)
        return model.optimize(max_seconds=seconds)

    result = sp.solve_priorities(
        model,
        [("first", "kWh", x + 0), ("second", "kWh*h", 2 * x),
         ("third", "kWh", 3 * x)],
        y, solve, max_seconds=10,
    )
    assert result.optimal
    assert len(calls) == 2  # first priority and final objective
    assert model.num_rows == rows + 3  # every priority still has a bound
    assert x.x == pytest.approx(0)
    assert y.x == pytest.approx(1)
    model.check_optimization_results()


def test_zero_skip_does_not_claim_unproven_first_priority():
    model, x, y = make_model()
    calls = []

    def solve(seconds):
        calls.append(seconds)
        status = model.optimize(max_seconds=seconds)
        if len(calls) == 1:
            assert status == mip.OptimizationStatus.OPTIMAL
            return mip.OptimizationStatus.FEASIBLE
        return status

    result = sp.solve_priorities(
        model, [("first", "kWh", x + 0), ("second", "kWh*h", 2 * x)],
        y, solve, max_seconds=10,
    )
    assert len(calls) == 2
    assert not result.priorities_proven
    assert not result.optimal
    model.check_optimization_results()


def test_normal_solves_do_not_use_explicit_warm_starts(monkeypatch):
    model, x, y = make_model()
    calls = []

    def no_warm_start(*args):
        pytest.fail("Normal optimization must not set an explicit warm start")

    monkeypatch.setattr(sp, "_warm_start", no_warm_start)

    def solve(seconds):
        calls.append(seconds)
        return model.optimize(max_seconds=seconds)

    result = sp.solve_priorities(
        model, [("first", "kWh", x + 0), ("second", "kWh", y + 0)],
        y, solve, max_seconds=10,
    )
    assert result.optimal
    assert len(calls) == 3
    model.check_optimization_results()


def test_recovery_uses_saved_full_warm_start_once(monkeypatch):
    model, x, y = make_model()
    calls = []
    starts = []
    original_warm_start = sp._warm_start

    def record_start(model, solution):
        starts.append([(var.idx, value) for var, value in solution])
        original_warm_start(model, solution)

    monkeypatch.setattr(sp, "_warm_start", record_start)

    def solve(seconds):
        calls.append(seconds)
        if len(calls) == 2:
            return mip.OptimizationStatus.NO_SOLUTION_FOUND
        return model.optimize(max_seconds=seconds)

    result = sp.solve_priorities(
        model, [("first", "kWh", x + 0)], y, solve, max_seconds=10,
    )
    assert result.recovered and not result.optimal
    assert len(calls) == 3
    assert len(starts) == 1
    assert dict(starts[0]) == {x.idx: 0.0, y.idx: 1.0}
    model.check_optimization_results()
