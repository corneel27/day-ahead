"""Assertions run against a solved scenario.

The Tier A structural invariants are properties that hold for any optimal
solution, so they survive solver-version, CPU, and tie-breaking changes.
They read the model through ModelView, the variable registry. Two read the
log too: Solved (the success line) and PlannedMachinesReported, which
checks that day_ahead.py reports the machine starts the model chose. Hard
fail, always run, never listed in expect.

The setup checks are the always-on SETUP_MISMATCH, echo, and duty-sliver
checks on a scenario's own overrides. Their own registry (@setup_check,
dispatched by run_setup_checks below) keeps them apart from Tier A and
from the case checks: a failure here says the scenario tests nothing,
which is a different claim from "the model is broken" or "the behaviour
is wrong".

The rest of the expect vocabulary is handled as Tier B, case checks: one
function per expect key, dispatched by run_case_checks below. Most read
ModelView too; the EV-specific ones (scheduled, reason_contains, and so
on) read the parsed EV log instead, since day_ahead.py's scheduling
decision, and its Dutch reason string, isn't a model variable. Also here:
Tier C, the objective baseline (objective_within_baseline), dispatched
through the same registry as an implementation detail, not a statement
about which group it belongs to.
"""

from __future__ import annotations

import datetime as dt
import math
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

SUCCESS_LINE = "Het programma heeft een optimale oplossing gevonden."

# stage_factor is [e][ecs][u] (stage-before-interval), unlike every other
# per-EV container. A transposed read produces plausible wrong numbers.
_DUTY_ZERO_TOL = 1e-4


@dataclass
class CheckResult:
    name: str
    ok: bool
    detail: str = ""


class ResultContext:
    """What the invariants see after a solve."""

    def __init__(self, *, model, registry, log_text: str, num_solutions: int,
                 config: dict | None = None):
        self.model = model
        self.registry = registry
        self.log_text = log_text
        self.num_solutions = num_solutions
        # the sanitised config the scenario solved with; None in unit tests
        self.config = config or {}
        self._mv = None
        if model is not None and registry:
            from .modelview import ModelView

            self._mv = ModelView(model, registry)

    @property
    def mv(self):
        return self._mv


# --- Tier A invariants -----------------------------------------------------


class Invariant:
    name = "invariant"

    def check(self, rc: ResultContext) -> CheckResult:
        raise NotImplementedError

    def _ok(self, detail: str = "") -> CheckResult:
        return CheckResult(self.name, True, detail)

    def _fail(self, detail: str) -> CheckResult:
        return CheckResult(self.name, False, detail)


class Solved(Invariant):
    """Fail-closed: the exact Dutch success line was logged and the model
    carries a solution. Not "no failure seen": a fully infeasible solve
    returns None before any dispatch logging."""

    name = "solved"

    def check(self, rc):
        has_line = SUCCESS_LINE in rc.log_text
        has_sol = rc.model is not None and rc.num_solutions > 0
        if has_line and has_sol:
            return self._ok()
        bits = []
        if not has_sol:
            bits.append("model has no solution")
        if not has_line:
            bits.append(f"{SUCCESS_LINE!r} not in log")
        return self._fail("; ".join(bits))


class NoSimultaneousChargeDischarge(Invariant):
    """No interval charges and discharges the same battery on the AC side.
    The DC-side dc_to_bat/dc_from_bat pair is deliberately not checked: it
    is not exclusivity-constrained in the current formulation (see
    docs/scenario-suite-architecture.md §7); Tier D counts it instead."""

    name = "no_simultaneous_charge_discharge"

    def check(self, rc):
        mv = rc.mv
        if mv is None or not (mv.has("ac_to_dc_on") and mv.has("ac_from_dc_on")):
            return self._ok("no AC-coupled battery in this model")
        charge = dict(mv.items("ac_to_dc_on"))
        bad = [
            f"b{b} u{u}"
            for (b, u), disc in mv.items("ac_from_dc_on")
            if disc > 0.5 and charge.get((b, u), 0.0) > 0.5
        ]
        if bad:
            return self._fail(f"battery charging AND discharging at: {', '.join(bad[:8])}")
        return self._ok()


class Sos2Adjacent(Invariant):
    """Every active SOS2 weight pair is a single stage or two adjacent
    stages, on every interval, for every curve (battery charge and
    discharge, plus heat pump). A non-adjacent pair is a solver-correctness
    signal and, given the mip 1.17.6 SOS2 crash class (see
    docs/scenario-suite-architecture.md §3), worth watching on every
    case."""

    name = "sos2_adjacent"

    def check(self, rc):
        if rc.mv is None:
            return self._ok("no solved model")
        from dao.prog.da_debug import _sos2_reports

        failures = []
        for u in range(rc.mv.max_u + 1):
            for report in _sos2_reports(
                rc.model, rc.registry.by_idx, rc.registry.samples, u
            ):
                if report["case"] == "error" or not report["adjacent"]:
                    failures.append(
                        f"{report['curve']} asset {report['asset']} u{u}: "
                        f"non-adjacent weights {report['weights']}"
                    )
        if failures:
            return self._fail("; ".join(failures[:6]))
        return self._ok()


class VarBoundsRespected(Invariant):
    """Every variable sits within its own declared [lb, ub]. CBC
    guarantees this for a returned solution; checking it catches
    serialization corruption and feasibility-tolerance blow-ups that would
    otherwise surface only as a weird dispatch."""

    name = "var_bounds_respected"

    def check(self, rc):
        if rc.model is None:
            return self._ok("no model")
        from dao.prog.da_debug import label_for_var

        tol = 1e-6
        bad = []
        for v in rc.model.vars:
            x = v.x
            if x is None:
                continue
            if x < v.lb - tol or x > v.ub + tol:
                bad.append(
                    f"{label_for_var(v, rc.registry.by_idx)}={x:.4f} not in [{v.lb},{v.ub}]"
                )
            if len(bad) >= 6:
                break
        if bad:
            return self._fail("; ".join(bad))
        return self._ok()


class SocWithinLimits(Invariant):
    """State of charge stays within each battery's soc variable bounds
    across the whole horizon. Needs no config parsing, holds for any
    optimal solution."""

    name = "soc_within_limits"

    def check(self, rc):
        mv = rc.mv
        if mv is None or not mv.has("soc"):
            return self._ok("no battery SoC in this model")
        tol = 1e-4
        bad = []
        for (b, u), soc in mv.items("soc"):
            var = mv.var("soc", b, u)
            if soc < var.lb - tol or soc > var.ub + tol:
                bad.append(f"soc[b{b}][{u}]={soc:.3f} not in [{var.lb},{var.ub}]")
        if bad:
            return self._fail("; ".join(bad[:6]))
        return self._ok()


def _ev_indices(mv) -> list[int]:
    if mv is None or not mv.has("stage_factor"):
        return []
    return sorted({idx[0] for idx in mv.by_container["stage_factor"]})


class EvSingleRealStagePerInterval(Invariant):
    """At most one real charge stage (ecs >= 1) active per interval, per
    EV: multi-stage exclusivity, read from stage_factor[e][ecs][u]."""

    name = "ev_single_real_stage_per_interval"

    def check(self, rc):
        mv = rc.mv
        evs = _ev_indices(mv)
        if not evs:
            return self._ok("no EV in this model")
        failures = []
        for e in evs:
            per_u: dict[int, list[float]] = {}
            for (ee, ecs, u), val in mv.items("stage_factor"):
                if ee == e and ecs >= 1:
                    per_u.setdefault(u, []).append(val)
            hot = [u for u, fs in per_u.items() if sum(1 for f in fs if f > _DUTY_ZERO_TOL) > 1]
            if hot:
                failures.append(f"e{e}: multiple real stages at u={sorted(hot)[:8]}")
        if failures:
            return self._fail("; ".join(failures))
        return self._ok()


class EvChargeNonNegative(Invariant):
    """Every EV charge quantity is >= 0 and no stage factor exceeds 1: the
    cheap "the EV block isn't producing nonsense" check that needs no
    per-case duty tolerance."""

    name = "ev_charge_non_negative"

    def check(self, rc):
        mv = rc.mv
        if mv is None or not mv.has("stage_factor"):
            return self._ok("no EV in this model")
        bad = [
            f"stage_factor[{e}][{cs}][{u}]={f:.4f}"
            for (e, cs, u), f in mv.items("stage_factor")
            if f < -1e-6 or f > 1.0 + 1e-6
        ]
        if bad:
            return self._fail("; ".join(bad[:6]))
        return self._ok()


class PlannedMachinesReported(Invariant):
    """A machine the solver starts (an ma_start > 0.5) is not reported as
    "Niet ingepland" after the solve. day_ahead.py writes the planned start
    and end to HA from that same reading, so a mismatch means they never
    reach HA. HiGHS returns binaries within its tolerance (0.9999999999999999),
    which an exact == 1 comparison missed."""

    name = "planned_machines_reported"

    def check(self, rc):
        mv = rc.mv
        if mv is None or not mv.has("ma_start"):
            return self._ok("no machines in this model")
        planned = {m for (m, _kw), v in mv.items("ma_start") if v > 0.5}
        # the post-solve report: one "Apparaat: <name>" section per machine, in order m
        sections: list[tuple[str, list[str]]] = []
        for line in rc.log_text.splitlines():
            if "Apparaat: " in line:
                sections.append((line.split("Apparaat: ", 1)[1].strip(), []))
            elif sections:
                sections[-1][1].append(line)
        bad = [
            f"{name} (m{m})"
            for m, (name, lines) in enumerate(sections)
            if m in planned and any("Niet ingepland" in line for line in lines)
        ]
        if bad:
            return self._fail(f"planned by the solver, reported as 'Niet ingepland': {', '.join(bad)}")
        return self._ok()


UNEXPECTED_ERROR_LINE = "Onverwachte fout"
BOILER_TRIGGER_LINE = "Boiler opwarmen zou zijn geactiveerd"
BOILER_PLANNED_LINE = "Boiler opwarmen ingepland vanaf"


class NoUnexpectedError(Invariant):
    """day_ahead.py wraps the whole post-solve HA output (boiler, grid,
    battery, EV, machines, heat pump) in one try/except that logs
    "Onverwachte fout" and carries on. A solve can then look fine while
    nothing after the failing line reaches HA. Any such line is a bug."""

    name = "no_unexpected_error"

    def check(self, rc):
        bad = [line.strip() for line in rc.log_text.splitlines() if UNEXPECTED_ERROR_LINE in line]
        if bad:
            return self._fail("; ".join(bad[:3]))
        return self._ok()


def boiler_containers(mv) -> tuple[str | None, str | None]:
    """(start, heat) container names of the boiler model in this solve.
    The multi-start model (PR #1082) names them boiler_start/boiler_heat;
    the single-start model before it named them boiler_st/boiler_on."""
    if mv is None:
        return None, None
    if mv.has("boiler_start"):
        return "boiler_start", "boiler_heat"
    if mv.has("boiler_st"):
        return "boiler_st", "boiler_on"
    return None, None


def boiler_start_intervals(mv) -> list[int]:
    start, _heat = boiler_containers(mv)
    if start is None:
        return []
    return sorted(u for (u,), v in mv.items(start) if v is not None and v > 0.5)


class BoilerCycleConsistent(Invariant):
    """Every heating cycle of the multi-start boiler model follows the
    physical rules day_ahead.py means to encode:

    - a start after interval 0 happens at or below heating_allowed_below
      (interval 0 is exempt: instant start may force it there);
    - a heating interval that is not the last one of its cycle runs at full
      power (the real boiler cannot modulate);
    - the last interval of a cycle (boiler_finish) ends at the upper bound
      of boiler_temp at that boundary: the setpoint, or, while the tank is
      still above its setpoint, the temperature it has cooled to.

    Only runs on the multi-start model (boiler_finish present)."""

    name = "boiler_cycle_consistent"

    def check(self, rc):
        mv = rc.mv
        if mv is None or not mv.has("boiler_finish"):
            return self._ok("no multi-start boiler in this model")
        tol = 1e-3
        bad = []
        # the heating limit the model used, after day_ahead.py capped or
        # raised it; it is only a constant in a constraint, so it comes
        # from the registry's scalar locals, not from a Var
        scalars = getattr(rc.registry, "scalars", None) or {}
        limit = scalars.get("boiler_stook_grens")
        for (u,), started in mv.items("boiler_start"):
            if started > 0.5 and u > 0 and limit is not None:
                t = mv.value("boiler_temp", u)
                if t > limit + tol:
                    bad.append(f"start at u{u} with temp {t:.2f} > heating limit {limit}")
        for (u,), heat in mv.items("boiler_heat"):
            if heat <= 0.5:
                continue
            finish = mv.value("boiler_finish", u) > 0.5
            c_b = mv.value("c_b", u)
            if finish:
                t_end = mv.value("boiler_temp", u + 1)
                target = mv.var("boiler_temp", u + 1).ub
                if abs(t_end - target) > tol:
                    bad.append(f"cycle finishes at u{u} with temp {t_end:.2f}, target {target}")
            else:
                full = mv.var("c_b", u).ub
                if c_b < full - tol:
                    bad.append(f"u{u} heats at {c_b:.3f} kWh, not full power {full:.3f}")
        if bad:
            return self._fail("; ".join(bad[:6]))
        return self._ok()


class BoilerTriggerReported(Invariant):
    """The post-solve output agrees with the boiler plan. day_ahead.py
    triggers the boiler in HA exactly when c_b[0] > 1e-4 (in a debug run it
    logs BOILER_TRIGGER_LINE instead), and it logs BOILER_PLANNED_LINE when
    the plan has a start. A plan the output does not report never reaches HA."""

    name = "boiler_trigger_reported"

    def check(self, rc):
        mv = rc.mv
        start, _heat = boiler_containers(mv)
        if start is None:
            return self._ok("no boiler plan in this model")
        bad = []
        heats_now = mv.value("c_b", 0) > 1e-4
        triggered = BOILER_TRIGGER_LINE in rc.log_text
        if heats_now != triggered:
            bad.append(f"c_b[0] > 0 is {heats_now} but trigger line logged is {triggered}")
        if boiler_start_intervals(mv) and BOILER_PLANNED_LINE not in rc.log_text:
            bad.append(f"plan has a start but {BOILER_PLANNED_LINE!r} is not in the log")
        if bad:
            return self._fail("; ".join(bad))
        return self._ok()


TIER_A_INVARIANTS: list[Invariant] = [
    Solved(),
    NoSimultaneousChargeDischarge(),
    Sos2Adjacent(),
    VarBoundsRespected(),
    SocWithinLimits(),
    EvSingleRealStagePerInterval(),
    EvChargeNonNegative(),
    PlannedMachinesReported(),
    NoUnexpectedError(),
    BoilerCycleConsistent(),
    BoilerTriggerReported(),
]


def run_tier_a(rc: ResultContext) -> list[CheckResult]:
    """Run Solved first. If it fails, stop there: the other invariants read
    solution values, and var.x is None when the solve found no solution, so
    they would raise instead of reporting the INFEASIBLE result."""
    solved, *rest = TIER_A_INVARIANTS
    first = solved.check(rc)
    if not first.ok:
        return [first]
    return [first] + [inv.check(rc) for inv in rest]


# --- Setup checks --------------------------------------------------------

_SETUP_CHECKS: dict[str, Callable[[CaseContext], CheckResult | None | list[CheckResult]]] = {}


def setup_check(name: str) -> Callable[[Callable], Callable]:
    def register(fn: Callable) -> Callable:
        _SETUP_CHECKS[name] = fn
        return fn

    return register


@setup_check("overrides_were_read")
def _check_overrides_were_read(ctx: CaseContext) -> CheckResult | None:
    """Runs when the scenario's states (literal or EV-derived) is not
    empty: fails if an override names an entity the solve never read
    through get_state. This is the SETUP_MISMATCH class of bug, for
    example an override aimed at an entity that's unconfigured for this
    EV; see case 5.1."""
    names = set(ctx.requested_states)
    if not names:
        return None
    unread = sorted(names - ctx.reads)
    if unread:
        return CheckResult(
            "overrides_were_read", False,
            f"override(s) named an entity the solve never read (SETUP_MISMATCH): {unread}",
        )
    return CheckResult("overrides_were_read", True)


@setup_check("setup_echo_matches")
def _check_setup_echo(ctx: CaseContext) -> CheckResult | None:
    """Runs when the scenario has an ev block: diff the log's own setup
    echo against what was requested, plus each car's capacity sanity
    check. Both are ported from test_ev_harness_v6's SETUP_MISMATCH
    path."""
    if ctx.expanded_ev is None or ctx.parsed_target is None:
        return None
    from .parsing import check_capacity, verify_setup_echo

    mismatches = verify_setup_echo(ctx.expanded_ev.resolved_target, ctx.parsed_target.setup_echo)
    note = check_capacity(ctx.expanded_ev.target_capacity_kwh, ctx.parsed_target.setup_echo,
                           label=ctx.expanded_ev.target_name)
    if note:
        mismatches.append(note)
    if ctx.parsed_other is not None and ctx.expanded_ev.other_name:
        note2 = check_capacity(ctx.expanded_ev.other_capacity_kwh, ctx.parsed_other.setup_echo,
                                label=ctx.expanded_ev.other_name)
        if note2:
            mismatches.append(note2)
    if mismatches:
        return CheckResult("setup_echo_matches", False, "; ".join(mismatches))
    return CheckResult("setup_echo_matches", True)


@setup_check("no_duty_slivers")
def _check_duty_slivers(ctx: CaseContext) -> list[CheckResult]:
    """Runs when the scenario has an ev block: no real charge stage, on
    either car, runs below the minimum duty cycle. Mirrors
    test_ev_harness_v6.run_case's unconditional per-case sliver check,
    with one correction: when day_ahead.py's own min-duty feasibility
    guard fired for that car ("minimale schakelduur ... niet toegepast":
    energy_needed is below one switching action, so the constraint was
    never added to the model), a sub-minimum factor is the legitimate
    cheapest dispatch, not a violation of a constraint that isn't there.
    v6's blanket check never had to draw this distinction, because its own
    tuning happened not to produce a sliver on the one case (7.5) where
    the guard fires. This config's smaller EV battery does produce one,
    which is what surfaced the gap."""
    out: list[CheckResult] = []
    from .parsing import EV_MIN_DUTY_S, NOMINAL_MIN_DUTY

    for label, parsed in (("target", ctx.parsed_target), ("other", ctx.parsed_other)):
        if parsed is None or not parsed.duty_slivers or parsed.min_duty_guard_fired:
            continue
        detail = ", ".join(f"{uur} stage {k} factor {f:.4f}" for uur, k, f in parsed.duty_slivers)
        out.append(CheckResult(
            f"no_duty_slivers[{label}]", False,
            f"DUTY SLIVER below minimum duty {NOMINAL_MIN_DUTY:.4f} ({EV_MIN_DUTY_S:.0f}s) at: {detail}",
        ))
    return out


def run_setup_checks(ctx: CaseContext) -> list[CheckResult]:
    """Every registered setup check whose precondition holds, in
    registration order. An author cannot skip one by leaving a key out of
    expect: they take no expect key at all."""
    results: list[CheckResult] = []
    for fn in _SETUP_CHECKS.values():
        out = fn(ctx)
        if out is None:
            continue
        if isinstance(out, list):
            results.extend(out)
        else:
            results.append(out)
    return results


# --- Tier B, case checks ---------------------------------------------------


@dataclass
class CaseContext:
    """What a setup check or a case check sees, built once per solved
    scenario by runner.run_scenario and handed to every setup check and
    every expect key's handler."""

    mv: Any  # ModelView | None, reused from the Tier A ResultContext
    scenario_id: str
    start: dt.datetime
    horizon_hours: int
    # start time and length in hours of every interval u (vocabulary.model_grid)
    grid: list[dt.datetime]
    row_hours: list[float]
    objective: float | None
    max_gap: float
    reads: set[str]
    requested_states: dict[str, Any]
    config: dict[str, Any] = field(default_factory=dict)
    log_text: str = ""  # the solve's Python log, for log_contains/log_not_contains
    expanded_ev: Any | None = None  # ev.ExpandedEv
    parsed_target: Any | None = None  # parsing.ParsedEvRun
    parsed_other: Any | None = None  # parsing.ParsedEvRun


_CASE_CHECKS: dict[str, Callable[[Any, CaseContext], CheckResult]] = {}


def case_check(key: str) -> Callable[[Callable], Callable]:
    def register(fn: Callable) -> Callable:
        _CASE_CHECKS[key] = fn
        return fn

    return register


def _ev_check(name: str, got, expected, extra: str = "") -> CheckResult:
    ok = got == expected
    detail = f"expected {expected!r}, got {got!r}" + (f" — {extra}" if extra else "")
    return CheckResult(name, ok, "" if ok else detail)


@case_check("scheduled")
def _check_scheduled(value: bool, ctx: CaseContext) -> CheckResult:
    got = ctx.parsed_target.scheduled if ctx.parsed_target else None
    return _ev_check("scheduled", got, value)


@case_check("other_scheduled")
def _check_other_scheduled(value: bool, ctx: CaseContext) -> CheckResult:
    got = ctx.parsed_other.scheduled if ctx.parsed_other else None
    return _ev_check("other_scheduled", got, value)


@case_check("reason_contains")
def _check_reason_contains(value: str, ctx: CaseContext) -> CheckResult:
    reason = ctx.parsed_target.reason if ctx.parsed_target else None
    ok = bool(reason) and value in reason
    detail = "" if ok else f"expected reason containing {value!r}, got {reason!r}"
    return CheckResult("reason_contains", ok, detail)


@case_check("partial_at_least")
def _check_partial_at_least(value: int, ctx: CaseContext) -> CheckResult:
    got = ctx.parsed_target.partial_stops if ctx.parsed_target else None
    ok = got is not None and got >= value
    detail = "" if ok else (
        f"expected at least {value} partial interval(s), got {got} — this is a "
        f"NEGATIVE test (asserts no duty slivers), so without a partial "
        f"interval it passes while testing nothing"
    )
    return CheckResult("partial_at_least", ok, detail)


@case_check("min_duty_guard")
def _check_min_duty_guard(value: bool, ctx: CaseContext) -> CheckResult:
    got = ctx.parsed_target.min_duty_guard_fired if ctx.parsed_target else None
    return _ev_check("min_duty_guard", got, value)


@case_check("wished_level_clipped")
def _check_wished_level_clipped(value: bool, ctx: CaseContext) -> CheckResult:
    got = ctx.parsed_target.wished_level_clipped if ctx.parsed_target else None
    return _ev_check("wished_level_clipped", got, value)




def _window_range(ctx: CaseContext, params: dict) -> range:
    from .vocabulary import window_indices

    return window_indices(ctx.start, ctx.grid, params["start"], params["end"], params.get("date"))


def _battery_flow_kwh(ctx: CaseContext, container: str, window: range) -> float:
    mv = ctx.mv
    if mv is None or not mv.has(container):
        return 0.0
    return sum(v * ctx.row_hours[u] for (_b, u), v in mv.items(container) if u in window)


@case_check("battery_charges_during")
def _check_battery_charges_during(value: dict, ctx: CaseContext) -> CheckResult:
    window = _window_range(ctx, value)
    kwh = _battery_flow_kwh(ctx, "dc_to_bat", window)
    ok = kwh >= value["min_kwh"]
    detail = "" if ok else f"{kwh:.3f} kWh charged in {value['start']}-{value['end']}, wanted >= {value['min_kwh']}"
    return CheckResult("battery_charges_during", ok, detail)


@case_check("battery_discharges_during")
def _check_battery_discharges_during(value: dict, ctx: CaseContext) -> CheckResult:
    window = _window_range(ctx, value)
    kwh = _battery_flow_kwh(ctx, "dc_from_bat", window)
    ok = kwh >= value["min_kwh"]
    detail = "" if ok else f"{kwh:.3f} kWh discharged in {value['start']}-{value['end']}, wanted >= {value['min_kwh']}"
    return CheckResult("battery_discharges_during", ok, detail)


@case_check("battery_flat_during")
def _check_battery_flat_during(value: dict, ctx: CaseContext) -> CheckResult:
    window = _window_range(ctx, value)
    kwh = (_battery_flow_kwh(ctx, "dc_to_bat", window)
           + _battery_flow_kwh(ctx, "dc_from_bat", window))
    ok = kwh <= value["max_kwh"]
    detail = "" if ok else f"{kwh:.3f} kWh of battery activity in {value['start']}-{value['end']}, wanted <= {value['max_kwh']}"
    return CheckResult("battery_flat_during", ok, detail)


def _grid_kwh(ctx: CaseContext, container: str, window: range) -> float:
    # c_l / c_t are already kWh per interval (bounded by max_power * hour_fraction)
    mv = ctx.mv
    if mv is None or not mv.has(container):
        return 0.0
    return sum(v for (u,), v in mv.items(container) if u in window)


@case_check("grid_import_at_most")
def _check_grid_import_at_most(value: dict, ctx: CaseContext) -> CheckResult:
    window = _window_range(ctx, value)
    kwh = _grid_kwh(ctx, "c_l", window)
    ok = kwh <= value["max_kwh"]
    detail = "" if ok else f"{kwh:.3f} kWh imported in {value['start']}-{value['end']}, wanted <= {value['max_kwh']}"
    return CheckResult("grid_import_at_most", ok, detail)


@case_check("grid_export_during")
def _check_grid_export_during(value: dict, ctx: CaseContext) -> CheckResult:
    window = _window_range(ctx, value)
    kwh = _grid_kwh(ctx, "c_t", window)
    ok = kwh >= value["min_kwh"]
    detail = "" if ok else f"{kwh:.3f} kWh exported in {value['start']}-{value['end']}, wanted >= {value['min_kwh']}"
    return CheckResult("grid_export_during", ok, detail)


@case_check("no_cross_battery_charge_discharge")
def _check_no_cross_battery_charge_discharge(value: bool, ctx: CaseContext) -> CheckResult:
    """No interval has one battery charging on the AC side while a
    different battery discharges on the AC side. Unlike
    NoSimultaneousChargeDischarge (Tier A, per-battery, backed by the real
    ac_to_dc_on[b][u] + ac_from_dc_on[b][u] <= 1 MILP constraint), nothing
    in the model forbids this across batteries. Round-tripping one
    battery's charge into another's discharge is only ever sub-optimal
    (AC/DC conversion losses, cycle cost), never infeasible. So this is a
    Tier B case check, opt-in per multi-battery scenario, not a structural
    invariant.

    Reads the AC flows (ac_to_dc / ac_from_dc), not the on/off binaries:
    nothing forces ac_to_dc_on[b][u] to 0 when no energy flows, so a solver
    may leave it at 1 with a zero flow (HiGHS does), which is not charging."""
    name = "no_cross_battery_charge_discharge"
    if not value:
        return CheckResult(name, True, "explicitly unchecked")
    mv = ctx.mv
    if mv is None or not (mv.has("ac_to_dc") and mv.has("ac_from_dc")):
        return CheckResult(name, True, "no AC-coupled battery in this model")
    charging: dict[int, set[int]] = {}
    for (b, u), flow in mv.items("ac_to_dc"):
        if flow > 1e-6:
            charging.setdefault(u, set()).add(b)
    discharging: dict[int, set[int]] = {}
    for (b, u), flow in mv.items("ac_from_dc"):
        if flow > 1e-6:
            discharging.setdefault(u, set()).add(b)
    bad = [
        f"u{u}: charging b{sorted(charging[u])}, discharging b{sorted(discharging[u])}"
        for u in sorted(charging)
        if u in discharging
    ]
    if bad:
        return CheckResult(name, False, f"cross-battery charge/discharge at: {'; '.join(bad[:6])}")
    return CheckResult(name, True)


@case_check("heatpump_runs")
def _check_heatpump_runs(value: dict, ctx: CaseContext) -> CheckResult:
    window = _window_range(ctx, value)
    mv = ctx.mv
    if mv is None or not mv.has("p_hp"):
        # No heat demand at all (heat_needed <= 0, day_ahead.py:2229) means
        # the model never allocates p_hp: a legitimate "didn't run", not a
        # missing-model error. Only fail this branch when the scenario
        # actually expected it to run.
        ok = not value.get("runs", True)
        return CheckResult("heatpump_runs", ok, "" if ok else "no heat pump in this model")
    watts = sum(v for (_s, u), v in mv.items("p_hp") if u in window)
    ran = watts > 1.0
    expected = bool(value.get("runs", True))
    ok = ran == expected
    detail = "" if ok else f"heat pump power in {value['start']}-{value['end']} sums to {watts:.1f} W, expected runs={expected}"
    return CheckResult("heatpump_runs", ok, detail)


def _resolve_machine_index(spec: Any, config: dict[str, Any]) -> tuple[int | None, list[str]]:
    """spec is the scenario's expect.machine_runs_in_window.machine,
    normally a name matching config["machines"][*]["name"] (for example
    "wasmachine"), case-insensitively. A numeric index is also accepted as
    an escape hatch. Returns (index_or_None, configured_names)."""
    machines = config.get("machines") or []
    names = [str(m.get("name", "")) for m in machines]
    spec_str = str(spec)
    for i, name in enumerate(names):
        if name.lower() == spec_str.lower():
            return i, names
    try:
        idx = int(spec)
    except (TypeError, ValueError):
        return None, names
    return (idx if 0 <= idx < len(machines) else None), names


@case_check("machine_runs_in_window")
def _check_machine_runs_in_window(value: dict, ctx: CaseContext) -> CheckResult:
    window = _window_range(ctx, value)
    mv = ctx.mv
    if mv is None or not mv.has("c_ma_u"):
        return CheckResult("machine_runs_in_window", False, "no machine in this model")
    m_idx, names = _resolve_machine_index(value["machine"], ctx.config)
    if m_idx is None:
        return CheckResult(
            "machine_runs_in_window", False,
            f"unknown machine {value['machine']!r}; configured machines: {names}",
        )
    ran = any(
        v > 1e-6 for (m, u), v in mv.items("c_ma_u") if m == m_idx and u in window
    )
    ok = ran == bool(value.get("runs", True))
    detail = "" if ok else (
        f"machine {value['machine']!r} (index {m_idx}) runs in "
        f"{value['start']}-{value['end']}: {ran}, expected {value.get('runs', True)}"
    )
    return CheckResult("machine_runs_in_window", ok, detail)


@case_check("machine_energy_kwh")
def _check_machine_energy_kwh(value: dict, ctx: CaseContext) -> CheckResult:
    """Check kWh from a zero-based interval, with zero elsewhere.
    In isolated scenarios the machine can also be the only net grid load.
    """
    name = "machine_energy_kwh"
    m, names = _resolve_machine_index(value["machine"], ctx.config)
    mv = ctx.mv
    if m is None or mv is None or not mv.has("c_ma_u"):
        return CheckResult(name, False, f"machine {value['machine']!r} missing, configured: {names}")
    first, values = value["first"], value["values"]
    expected = [0.0] * len(ctx.grid)
    if not 0 <= first <= len(expected) - len(values):
        return CheckResult(name, False, "expected profile outside horizon")
    expected[first:first + len(values)] = values
    for u, target in enumerate(expected):
        actual = {"machine": mv.value("c_ma_u", m, u)}
        if value.get("match_net_grid"):
            actual["net grid"] = mv.value("c_l", u) - mv.value("c_t", u)
        for source, kwh in actual.items():
            if not math.isclose(kwh, target, abs_tol=1e-6):
                return CheckResult(name, False, f"{source} interval {u}: {kwh} kWh, expected {target}")
    return CheckResult(name, True)


@case_check("boiler_starts")
def _check_boiler_starts(value: dict, ctx: CaseContext) -> CheckResult:
    """Number of boiler heating cycles that start in the window lies in
    [min, max]. Either bound may be left out. Without start/end the window
    is the whole horizon, also on a horizon that does not start at 00:00.
    A model without a boiler plan (boiler absent or disabled) counts as
    zero starts."""
    starts = boiler_start_intervals(ctx.mv)
    if "start" in value:
        window = _window_range(ctx, value)
        starts = [u for u in starts if u in window]
        where = f"{value['start']}-{value['end']}"
    else:
        where = "the whole horizon"
    lo = value.get("min", 0)
    hi = value.get("max")
    ok = len(starts) >= lo and (hi is None or len(starts) <= hi)
    times = ", ".join(ctx.grid[u].strftime("%d %H:%M") for u in starts) or "none"
    detail = "" if ok else (
        f"{len(starts)} start(s) in {where} ({times}), expected min={lo} max={hi}"
    )
    return CheckResult("boiler_starts", ok, detail)


@case_check("boiler_heatpump_exclusive")
def _check_boiler_heatpump_exclusive(value: bool, ctx: CaseContext) -> CheckResult:
    """With boiler_heated_by_heatpump the heat pump heats either the boiler
    or the house in an interval, never both: no interval has the boiler
    heating and heat pump consumption (c_hp) above zero."""
    mv = ctx.mv
    _start, heat = boiler_containers(mv)
    if heat is None or not mv.has("c_hp"):
        return CheckResult("boiler_heatpump_exclusive", False, "no boiler plan or no heat pump in this model")
    both = [
        u for (u,), h in mv.items(heat)
        if h > 0.5 and mv.value("c_hp", u) > 1e-4
    ]
    ok = (not both) == bool(value)
    detail = "" if ok else (
        f"boiler and heat pump both run at "
        f"{', '.join(ctx.grid[u].strftime('%d %H:%M') for u in both[:6]) or 'no interval'}"
    )
    return CheckResult("boiler_heatpump_exclusive", ok, detail)


def _as_list(value: Any) -> list[str]:
    return [value] if isinstance(value, str) else list(value)


@case_check("log_contains")
def _check_log_contains(value: str | list[str], ctx: CaseContext) -> CheckResult:
    missing = [s for s in _as_list(value) if s not in ctx.log_text]
    return CheckResult("log_contains", not missing, f"not in log: {missing}" if missing else "")


@case_check("log_not_contains")
def _check_log_not_contains(value: str | list[str], ctx: CaseContext) -> CheckResult:
    found = [
        line.strip()
        for s in _as_list(value)
        for line in ctx.log_text.splitlines()
        if s in line
    ]
    return CheckResult("log_not_contains", not found, f"found in log: {found[:3]}" if found else "")


@case_check("objective_within_baseline")
def _check_objective_within_baseline(value: bool, ctx: CaseContext) -> CheckResult:
    from . import baseline

    if not value:
        return CheckResult("objective_within_baseline", True, "explicitly unchecked")
    status, detail = baseline.check_tier_c(ctx.scenario_id, ctx.objective, tolerance=ctx.max_gap)
    ok = status != baseline.STATUS_FAIL
    return CheckResult("objective_within_baseline", ok, f"{status}: {detail}")


def run_case_checks(expect: dict[str, Any], ctx: CaseContext) -> list[CheckResult]:
    """Every non-solved key in expect, dispatched by name."""
    results: list[CheckResult] = []
    for key, value in expect.items():
        if key == "solved":
            continue
        handler = _CASE_CHECKS.get(key)
        if handler is None:
            results.append(CheckResult(key, False, f"no case check registered for {key!r}"))
            continue
        results.append(handler(value, ctx))
    return results
