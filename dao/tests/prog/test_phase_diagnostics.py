"""Verify diagnostics against the actual phase constraints."""

import pytest
from mip import HIGHS, Model, OptimizationStatus

from dao.prog.config.models.phase import GridPhaseLimits
from dao.prog.phase_limits import PhaseCurrentBalance


def limits():
    return GridPhaseLimits(
        max_current_per_phase=[25, 25, 25],
        reserve_current_per_phase=[2, 0, 0],
    )


def test_solution_envelope():
    model = Model(solver_name=HIGHS)
    balance = PhaseCurrentBalance(1)
    load = model.add_var(lb=0, ub=16)
    balance.add_current("L1", 0, load)
    balance.add_current("L1", 0, 6, minimum=-3)

    assert balance.apply(model, limits()) == 2

    model += load == 16
    assert model.optimize() == OptimizationStatus.OPTIMAL

    row, = balance.diagnostic_rows(limits())
    assert row["phase"] == "L1"
    assert row["max_A"] == pytest.approx(22)
    assert row["min_A"] == pytest.approx(-3)
    assert row["import_margin_A"] == pytest.approx(1)
    assert row["export_margin_A"] == pytest.approx(20)


@pytest.mark.parametrize("direction", ["import", "export"])
def test_conflict_without_solution(direction):
    balance = PhaseCurrentBalance(1)
    if direction == "import":
        balance.add_current("L1", 0, 24, minimum=24)
    else:
        balance.add_current("L1", 0, 0, minimum=-24)

    row, = balance.bound_conflicts(limits())
    assert row["direction"] == direction
    assert row["minimum_A"] == pytest.approx(24)
    assert row["available_A"] == pytest.approx(23)
    assert row["excess_A"] == pytest.approx(1)


def test_possible_offset_is_not_reported_as_proven_conflict():
    model = Model(solver_name=HIGHS)
    balance = PhaseCurrentBalance(1)
    generation = model.add_var(lb=0, ub=5)
    balance.add_current("L1", 0, 24, minimum=24)
    balance.add_current("L1", 0, -generation, minimum=-generation)

    assert balance.bound_conflicts(limits()) == []


def test_variable_minimum_contributes_to_conflict():
    model = Model(solver_name=HIGHS)
    balance = PhaseCurrentBalance(1)
    load = model.add_var(lb=6, ub=16)
    balance.add_current("L1", 0, 20, minimum=20)
    balance.add_current("L1", 0, load)

    row, = balance.bound_conflicts(limits())
    assert row["minimum_A"] == pytest.approx(26)
    assert row["excess_A"] == pytest.approx(3)


def test_unmodeled_phases_are_not_reported_as_zero():
    balance = PhaseCurrentBalance(1)
    assert balance.diagnostic_rows(limits()) == []
    assert balance.bound_conflicts(limits()) == []
