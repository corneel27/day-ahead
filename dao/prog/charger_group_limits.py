"""Physical charger and shared charger-group current limits for DAO planning.

A selected charging stage reserves its active current throughout the interval.
Only full-interval charging can offset continuous export at the grid connection.
Group limits are not reduced by generation elsewhere in the installation.
"""

from mip import CONTINUOUS, xsum

from dao.prog.config.models.phase import PHASES


def add_charger_group_limits(model, groups, chargers, ev_charger_ids,
                             ampere_factors, ev_charge_stages, stage_on, intervals,
                             phase_balance=None, full_intervals=None):
    """Constrain each physical charger and each group's physical phases."""
    if not chargers:
        return 0

    by_id = {charger.id: charger for charger in chargers}
    group_limits = {group.name: group.max_current_per_phase for group in groups}
    if len(by_id) != len(chargers) or len(group_limits) != len(groups):
        raise ValueError("Duplicate charger IDs or charger group names")

    assigned = []
    for ev_index, charger_id in enumerate(ev_charger_ids):
        if charger_id is None:
            continue
        if charger_id not in by_id:
            raise ValueError(f"Unknown charger {charger_id!r} referenced by EV {ev_index}")
        charger = by_id[charger_id]
        if charger.group is not None and charger.group not in group_limits:
            raise ValueError(f"Charger {charger.id}: unknown charger group {charger.group}")
        phases = charger.grid_phases(ampere_factors[ev_index])
        assigned.append((ev_index, charger, phases))

    count = 0
    for u in range(intervals):
        group_currents = {(name, phase): [] for name in group_limits for phase in PHASES}
        for ev_index, charger, phases in assigned:
            stages = ev_charge_stages[ev_index]
            if len(stages) <= 1:
                continue
            current = xsum(stages[cs]["ampere"] * stage_on[ev_index][cs][u]
                           for cs in range(1, len(stages)))
            model += current <= charger.max_current
            count += 1

            if charger.group is not None:
                for phase in phases:
                    group_currents[charger.group, phase].append(current)

            if phase_balance is not None:
                minimum = 0
                if full_intervals is not None:
                    full = full_intervals[ev_index][u]
                    minimum = model.add_var(var_type=CONTINUOUS, lb=0, ub=charger.max_current)
                    model += minimum <= current
                    model += minimum <= charger.max_current * full
                    model += minimum >= current - charger.max_current * (1 - full)
                for phase in phases:
                    phase_balance.add_current(phase, u, current, minimum)

        for name, limits in group_limits.items():
            for i, phase in enumerate(PHASES):
                currents = group_currents[name, phase]
                if currents:
                    model += xsum(currents) <= limits[i]
                    count += 1
    return count
