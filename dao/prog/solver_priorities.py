"""Bound the total solve time and preserve feasible lexicographic EV plans."""

import logging
import math
import time
from dataclasses import dataclass

import mip

PRIORITY_TOL = 0.001
VALID_STATUSES = (mip.OptimizationStatus.OPTIMAL, mip.OptimizationStatus.FEASIBLE)


@dataclass(frozen=True)
class SolveOutcome:
    status: mip.OptimizationStatus
    priorities_proven: bool
    recovered: bool = False

    @property
    def optimal(self):
        return (self.status == mip.OptimizationStatus.OPTIMAL
                and self.priorities_proven and not self.recovered)


def _valid(model, status):
    if status not in VALID_STATUSES or model.num_solutions == 0:
        return False
    try:
        model.check_optimization_results()
        for var in model.vars:
            if var.x is None or not math.isfinite(var.x):
                raise ValueError(f"Non-finite solution value: {var.name}")
            if (var.var_type in (mip.BINARY, mip.INTEGER)
                    and abs(var.x - round(var.x)) > 1.1 * model.integer_tol):
                raise ValueError(f"Non-integral solution value: {var.name}")
    except (mip.InfeasibleSolution, AssertionError, ValueError) as exc:
        logging.warning("Invalid solver solution: %s", exc)
        return False
    return True


def _warm_start(model, solution):
    if solution is not None:
        try:
            model.start = solution
        except (NotImplementedError, ValueError, RuntimeError) as exc:
            logging.warning("Solver warm start unavailable: %s", exc)


def solve_priorities(model, priorities, objective, solve, max_seconds=240.0):
    """Return a validated live solver solution, or None without actuation.

    ``solve(seconds)`` invokes the native solver (and DAO's log capture).
    Explicit warm starts are used only for recovery; ordinary starts
    increased solve time in the EV benchmark.
    Keep up to five seconds inside the shared budget for a warm-start
    recovery after a failed later stage. Never read stale .x after failure.
    All priority expressions must be non-negative (EV shortfall/delay).
    A validated incumbent at zero already proves that priority optimal;
    no additional solve is needed to establish its bound.
    A recovery retains all previously imposed bounds, and bounds unfinished
    priorities by their values in the last validated solution.
    """
    deadline = time.perf_counter() + max_seconds
    original_gaps = model.max_mip_gap, model.max_mip_gap_abs
    recovery_reserve = min(5.0, max_seconds * 0.1) if priorities else 0.0
    saved = None
    saved_values = None
    saved_economic = None
    completed = 0
    proven = True

    def run(reserve):
        remaining = deadline - time.perf_counter() - reserve
        if remaining <= 0:
            return None
        logging.info("Solver time available: %.3f s", remaining)
        return solve(remaining)

    try:
        if priorities:
            model.max_mip_gap = 0.0
            model.max_mip_gap_abs = 0.00001
        for label, unit, priority in priorities:
            if saved_values is not None and saved_values[completed] == 0.0:
                # All EV priorities have a mathematical lower bound of zero.
                # The saved feasible plan satisfies every earlier bound.
                # Lock this priority just as after a successful solve.
                model += priority <= PRIORITY_TOL
                completed += 1
                logging.info("EV-prioriteit %s al optimaal (0 %s); solve overgeslagen",
                             label, unit)
                continue
            model.objective = mip.minimize(priority)
            status = run(recovery_reserve)
            if not _valid(model, status):
                logging.warning("No validated solution for EV priority %s: %s", label, status)
                break
            best = max(0.0, model.objective_value)
            if saved_values is not None and best > saved_values[completed] + PRIORITY_TOL:
                logging.warning("EV priority %s worse than previous feasible plan", label)
                break
            if status != mip.OptimizationStatus.OPTIMAL:
                proven = False
                logging.warning("EV-prioriteit %s niet bewezen: %s", label, status)
            logging.info("Beste gevonden EV %s: %.3f %s", label, best, unit)
            saved = [(var, var.x) for var in model.vars]
            saved_values = [max(0.0, expr.x) for _, _, expr in priorities]
            saved_economic = objective.x
            model += priority <= best + PRIORITY_TOL
            completed += 1
    finally:
        model.max_mip_gap, model.max_mip_gap_abs = original_gaps

    if completed == len(priorities):
        model.objective = mip.minimize(objective)
        status = run(recovery_reserve)
        if _valid(model, status):
            if saved_economic is None or model.objective_value <= saved_economic + PRIORITY_TOL:
                return SolveOutcome(status, proven)
            logging.warning("DAO objective worse than previous feasible plan")
        logging.warning("No validated solution for DAO objective: %s", status)

    if saved is None:
        return None

    # Do not let a recovery trade away a previously achieved charge target
    # or delay, even when that priority could not be optimized separately.
    for (_, _, priority), value in zip(priorities[completed:], saved_values[completed:], strict=True):
        model += priority <= value + PRIORITY_TOL
    model += objective <= saved_economic + PRIORITY_TOL
    model.objective = mip.minimize(objective)
    _warm_start(model, saved)
    logging.warning("Trying to recover the last feasible plan within the remaining budget")
    status = run(0.0)
    if _valid(model, status):
        return SolveOutcome(status, False, recovered=True)
    logging.warning("No validated recovery plan: %s", status)
    return None
