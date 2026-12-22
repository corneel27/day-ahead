"""Nominal per-phase current bounds for forecast and scheduled AC flows.

Use signed ranges to distinguish active power from interval-average energy.
Non-unity-PF and line-to-line connections use a conservative magnitude
allowance on both sides, rather than assuming collinear currents.
This is a planning approximation, not an electrical protection model.
"""
import logging
import math

from mip import xsum

from dao.prog.config.models.phase import PHASES, GridPhaseLimits, PhaseConnection


class PhaseCurrentBalance:
    def __init__(self, intervals: int):
        if intervals <= 0:
            raise ValueError("Phase balance requires a positive interval count")
        self.intervals = intervals
        self._upper = {phase: [[] for _ in range(intervals)] for phase in PHASES}
        self._lower = {phase: [[] for _ in range(intervals)] for phase in PHASES}
        self._uncertain = {phase: [[] for _ in range(intervals)] for phase in PHASES}

    def _check(self, phase, interval):
        if phase not in self._upper or not 0 <= interval < self.intervals:
            raise ValueError("Invalid phase or interval")

    def add_current(self, phase, interval, current, minimum=0):
        """Register a consuming current range in A (positive import)."""
        self._check(phase, interval)
        self._upper[phase][interval].append(current)
        self._lower[phase][interval].append(minimum)

    def add_power(self, connection: PhaseConnection, interval, power_kw, minimum_kw=0):
        """Register positive consuming power, with an optional continuous floor."""
        self._add_range(connection, interval, minimum_kw, power_kw, power_kw)

    def add_generation(self, connection, interval, minimum_kw, maximum_kw):
        """Register positive generation magnitudes as negative net demand."""
        self._add_range(connection, interval, -maximum_kw, -minimum_kw, maximum_kw)

    def _add_range(self, connection, interval, lower_kw, upper_kw, magnitude_kw):
        for phase, coefficient in connection.amps_per_kw().items():
            self._check(phase, interval)
            if connection.connection == "line_to_neutral" and connection.power_factor == 1.0:
                self._lower[phase][interval].append(coefficient * lower_kw)
                self._upper[phase][interval].append(coefficient * upper_kw)
            else:
                self._uncertain[phase][interval].append(coefficient * magnitude_kw)

    def _bounds(self, limits):
        """Yield the exact expressions used by the phase constraints."""
        for i, phase in enumerate(PHASES):
            limit = limits.max_current_per_phase[i]
            reserve = limits.reserve_current_per_phase[i]
            for u, upper in enumerate(self._upper[phase]):
                lower = self._lower[phase][u]
                uncertain = self._uncertain[phase][u]
                if upper or lower or uncertain:
                    yield (
                        phase, u, limit, reserve,
                        xsum(upper + uncertain),
                        xsum(uncertain) - xsum(lower),
                    )

    def apply(self, model, limits: GridPhaseLimits) -> int:
        count = 0
        for _, _, limit, reserve, imp, exp in self._bounds(limits):
            available = limit - reserve
            model += imp <= available
            model += exp <= available
            count += 2
        return count

    def diagnostic_rows(self, limits):
        """Evaluate phase envelopes using a validated solver solution."""
        rows = []
        for phase, u, limit, reserve, imp, exp in self._bounds(limits):
            upper = imp.x
            export = exp.x
            if upper is None or export is None:
                raise ValueError("Phase diagnostics require a solution")
            if not all(math.isfinite(v) for v in (upper, export)):
                raise ValueError("Nonfinite phase diagnostic value")
            available = limit - reserve
            rows.append({
                "phase": phase,
                "interval": u,
                "limit_A": limit,
                "reserve_A": reserve,
                "min_A": -export,
                "max_A": upper,
                "import_margin_A": available - upper,
                "export_margin_A": available - export,
            })
        return rows

    @staticmethod
    def _expression_minimum(expression):
        """Lower bound using independent variable bounds, not solution values."""
        return expression.const + sum(
            coefficient * (var.lb if coefficient >= 0 else var.ub)
            for var, coefficient in expression.expr.items()
            if coefficient != 0
        )

    def bound_conflicts(self, limits):
        """Find provable conflicts using variable bounds alone."""
        conflicts = []
        for phase, u, limit, reserve, imp, exp in self._bounds(limits):
            available = limit - reserve
            for direction, expression in (("import", imp), ("export", exp)):
                minimum = self._expression_minimum(expression)
                if math.isfinite(minimum) and minimum > available + 1e-4:
                    conflicts.append({
                        "phase": phase,
                        "interval": u,
                        "direction": direction,
                        "minimum_A": minimum,
                        "available_A": available,
                        "excess_A": minimum - available,
                    })
        return conflicts

    def log_diagnostics(self, limits, timestamps, solved):
        """Log phase diagnostics without changing the optimization model."""
        if not solved:
            conflicts = self.bound_conflicts(limits)
            if not conflicts:
                logging.info(
                    "No simple phase-bound conflict identified; "
                    "combined model constraints may be responsible"
                )
            for phase in PHASES:
                for direction in ("import", "export"):
                    matching = [
                        row for row in conflicts
                        if row["phase"] == phase
                        and row["direction"] == direction
                    ]
                    if matching:
                        row = max(matching, key=lambda r: r["excess_A"])
                        logging.warning(
                            "Phase %s %s conflict at %s: "
                            "minimum %.3f A, available %.3f A, "
                            "excess %.3f A (%d affected intervals)",
                            phase, direction, timestamps[row["interval"]],
                            row["minimum_A"], row["available_A"],
                            row["excess_A"], len(matching),
                        )
            return

        rows = self.diagnostic_rows(limits)
        for phase in PHASES:
            matching = [row for row in rows if row["phase"] == phase]
            if not matching:
                logging.info("Phase %s: no modeled current contributions", phase)
                continue
            imp = min(matching, key=lambda r: r["import_margin_A"])
            exp = min(matching, key=lambda r: r["export_margin_A"])
            logging.info(
                "Phase %s: limit %.3f A, reserve %.3f A; "
                "minimum import margin %.3f A at %s; "
                "minimum export margin %.3f A at %s",
                phase, imp["limit_A"], imp["reserve_A"],
                imp["import_margin_A"], timestamps[imp["interval"]],
                exp["export_margin_A"], timestamps[exp["interval"]],
            )

        for row in rows:
            logging.debug(
                "Phase envelope %s %s: min %.3f A, max %.3f A, "
                "import margin %.3f A, export margin %.3f A",
                row["phase"], timestamps[row["interval"]],
                row["min_A"], row["max_A"],
                row["import_margin_A"], row["export_margin_A"],
            )
