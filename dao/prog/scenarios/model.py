"""In-memory form of a scenario JSON object.

The JSON shape maps onto Scenario one-to-one. expect stays a plain dict
here; expectations.py turns its keys into check objects at run time, so a
new assertion is one entry there and needs no change to this file.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

# The full set of supported expectation keys. The loader rejects anything
# else so a typo fails loudly at load time instead of being silently ignored.
KNOWN_EXPECT_KEYS = {
    "solved",
    "objective_within_baseline",
    "scheduled",
    "other_scheduled",
    "reason_contains",
    "partial_at_least",
    "min_duty_guard",
    "wished_level_clipped",
    "battery_charges_during",
    "battery_discharges_during",
    "battery_flat_during",
    "grid_import_at_most",
    "grid_export_during",
    "no_cross_battery_charge_discharge",
    "heatpump_runs",
    "machine_runs_in_window",
    "boiler_starts",
    "boiler_heatpump_exclusive",
    "log_contains",
    "log_not_contains",
}


@dataclass
class Scenario:
    id: str
    description: str

    # solve anchor: "YYYY-MM-DD HH:MM" (naive, on the hour). The
    # price grid and every hourly array start here.
    start: str

    # Actual calculation start relative to the price grid anchor.
    # Excludes the final minute, when DAO advances to the next interval.
    # Relative EV deadlines remain anchored to start.
    start_offset_seconds: int = 0

    # hourly €/kWh. cons length defines the fixed (day-ahead) part of the
    # horizon in hours. prod defaults to cons.
    prices_cons: list[float] = field(default_factory=list)
    prices_prod: list[float] | None = None
    # hourly €/kWh predicted beyond the fixed part (prices.predicted). Its
    # length becomes prices.prediction.extension, and day_ahead.py solves
    # these hours on an hourly grid after the 15-minute fixed part.
    prices_pred_cons: list[float] = field(default_factory=list)
    prices_pred_prod: list[float] | None = None

    # The solar, baseload and temp arrays below are hourly and cover the
    # whole horizon, fixed plus predicted hours.

    # hourly kW total house PV. Defaults to all-zero across the horizon.
    solar: list[float] | None = None

    # hourly kW baseload; flat 0.25 kW when absent.
    baseload: list[float] | None = None
    # hourly outside temperature °C; flat 6.0 when absent.
    temp: list[float] | None = None
    # heat-pump run-hours history fed to get_heatpump_run_hours(); 0 when absent.
    heatpump_hours: float = 0.0

    # entity_id -> state string (layered on base_states.json)
    states: dict[str, Any] = field(default_factory=dict)
    # dotted config path -> value (applied to the sanitised options_example config)
    config_patch: dict[str, Any] = field(default_factory=dict)

    # which committed base config to build on: "options_example" (default,
    # one EV) or "options_2ev" (adds a second EV, two-car cases only). See
    # base_config.py.
    options: str | None = None
    # EV sugar: target/other car HA-state overrides + ready-time,
    # expanded by scenarios/ev.py into states + config_patch at build
    # time. None when the scenario has no EV of interest.
    ev: dict[str, Any] | None = None

    expect: dict[str, Any] = field(default_factory=dict)

    skip: bool = False
    skip_reason: str = ""

    # provenance, filled by the loader
    source_file: str = ""

    @property
    def fixed_hours(self) -> int:
        return len(self.prices_cons)

    @property
    def predicted_hours(self) -> int:
        return len(self.prices_pred_cons)

    @property
    def horizon_hours(self) -> int:
        return self.fixed_hours + self.predicted_hours
