# Phase-aware configuration

Phase-aware planning is optional. Existing configurations without `chargers`,
`charger_groups` or `grid.phase_limits` retain the existing planning behavior.
See [SETTINGS.md](../SETTINGS.md) for all configuration fields and their defaults.

The optimizer plans nominal AC currents from forecasts and scheduled device
power. It is not a real-time load balancer or electrical protection system.
Only explicitly mapped devices are included in the per-phase grid balance.
The ordinary total grid power constraint and energy balance remain in effect.

By default `grid.max_power` remains the total limit. Enable
`grid.phase_limits.auto_max_power` to use the sum of the three nominal
currents multiplied by 230 V (3 × 25 A gives 17.25 kW). This overrides
the manual limit, including any lower contractual cap. The manual value
is retained for switching back. Reserves apply separately on each phase.
Without usable phase history, allow for unmodeled household loads in
the reserve.

For a new history start, the form can calculate the UTC offset using
`dao.time_zone` on the selected date. Existing offsets are preserved.
If the zone is unavailable or the local time is ambiguous, select a valid
local time or enter the intended offset explicitly.

## Using the examples

Each numbered example is a **partial JSON configuration**, not a complete
`options.json`. Merge the relevant fields into your existing configuration.
For `electric_vehicle`, `machines`, `solar`, `battery` and machine `programs`,
apply the illustrated fields to the corresponding existing item, retaining its
other required fields and any other devices or programs. The examples use
positional entries to illustrate this; select the actual device by name in your
installation. Do not paste duplicate JSON keys or replace an entire device list
with an incomplete fragment. The examples use JSON syntax. For YAML files, retain the same keys and nesting.

All currents are in amperes per physical phase; powers use DAO's existing units.
Phase arrays are ordered L1, L2, L3 unless explained otherwise. Example ratings,
phase assignments and reserves are illustrative, not installation recommendations.

## 1. Single charger

The charger ID also labels the charger in the configuration form.
DAO only schedules EVs assigned to a physical charger when they are
at home and plugged in. It reassesses availability on the next run.
Unmapped EVs retain their existing forecast behavior.

A physical charger is configured separately from its EV. Add `charger` to the
existing EV entry, using the same ID as the charger. Keep the existing EV
charging stages, phase count, charging entities and scheduling settings.
DAO applies the charger current limit to each active terminal. This limit
also works without grid phase limits or a shared charger group.

DAO uses the configured charging current directly for phase and group limits.
To estimate active AC power, it assumes 230 V per phase and a power factor of 1.
At 16 A this gives 3.68 kW on one phase or 11.04 kW on three phases. DAO then
multiplies AC power by the charging stage's efficiency to estimate battery
power. Actual AC power can vary with voltage and power factor.

```json
{
  "chargers": [
    {"id": "driveway", "max_current": 16}
  ],
  "electric_vehicle": [
    {"charger": "driveway"}
  ]
}
```

A physical charger may be assigned to only one configured EV. The phase-aware
optimizer minimizes charging shortfalls before optimizing cost. A target that
cannot be reached within the configured constraints is not a guarantee of full
charging. Direct charging with a mapped charger respects the same limits and
has priority over scheduled charging.

## 2. Two chargers with a shared charging limit

This example adds a shared current limit independently of the optional grid
phase limits. Assign each charger to one configured EV. The two chargers share
25 A per physical phase: if one charges at 16 A, the other may use at most 9 A
on the same phase, subject to its own configured charging stages. A group
contains only its chargers; it does not represent every device connected to
the main grid connection. Different groups can have independent limits.

```json
{
  "charger_groups": [
    {"name": "shared", "max_current_per_phase": [25, 25, 25]}
  ],
  "chargers": [
    {"id": "driveway", "max_current": 16, "group": "shared"},
    {"id": "garage", "max_current": 16, "group": "shared"}
  ],
  "electric_vehicle": [
    {"charger": "driveway"},
    {"charger": "garage"}
  ]
}
```

## 3. Charger wiring and phase rotation

For a physically single-phase charger use one grid phase, for example
`{"id": "shed", "max_current": 16, "phase_mapping": ["L2"]}`.
The only local terminal is L1, wired to grid L2. Leave `single_phase_terminal`
at L1. Even a three-phase EV is planned at 3.68 kW at 16 A and 230 V
before losses. This assumes the EV supports single-phase charging.
The mapping describes fixed wiring and does not switch phases during charging.
Omitting the mapping retains the three-phase default.

For a three-phase charger, the three entries in `phase_mapping` identify the
physical grid phases at terminals L1, L2 and L3. Each grid phase must
appear exactly once. With the default `single_phase_terminal` of `L1`, the
first charger below uses grid L2 for single-phase charging. The second charger
uses grid L3 because its configured terminal is L2. A three-phase EV uses all
three grid phases. Set the terminal override only when the hardware uses that
terminal. Dynamic phase selection and switching are not modeled.

```json
{
  "chargers": [
    {"id": "driveway", "max_current": 16, "phase_mapping": ["L2", "L3", "L1"]},
    {"id": "garage", "max_current": 16, "phase_mapping": ["L2", "L3", "L1"], "single_phase_terminal": "L2"}
  ],
  "electric_vehicle": [
    {"charger": "driveway"},
    {"charger": "garage"}
  ]
}
```

Without a mapping the default is `["L1", "L2", "L3"]`. Verify the actual wiring
rather than inferring it from a device name or assumed phase rotation.

## 4. Single-phase grid connection

A 1 x 32 A connection on grid L1 can use zero capacity on the other two phases.
The existing `max_power` limit is in kW. The reserve reduces the modeled limit
in both import and export directions, here to 28 A on L1. Set `phase_mapping` to
`["L1"]` for the single-phase charger shown below. The grid limits alone
do not change the charger wiring or the EV's phase count. Charger group limits, if used, must have
positive entries even on unused phases; the grid phase limit can be zero.

```json
{
  "grid": {
    "max_power": 7.36,
    "phase_limits": {
      "max_current_per_phase": [32, 0, 0],
      "reserve_current_per_phase": [4, 0, 0]
    }
  },
  "chargers": [
    {"id": "driveway", "max_current": 16, "phase_mapping": ["L1"]}
  ],
  "electric_vehicle": [
    {"charger": "driveway"}
  ]
}
```

## 5. Three-phase grid connection

The main grid connection has a symmetric import/export limit on each phase.
In this example a 3 A reserve gives a planning limit of 22 A on each phase.
General household baseload and devices without a phase mapping are not
allocated to individual phases automatically; choose a reserve appropriate to
the installation. It is not a guarantee against unexpected loads or production.
The shared charger limit, if configured, applies in addition to the grid limit.

```json
{
  "grid": {
    "max_power": 17.25,
    "phase_limits": {
      "max_current_per_phase": [25, 25, 25],
      "reserve_current_per_phase": [3, 3, 3]
    }
  },
  "chargers": [
    {"id": "driveway", "max_current": 16, "phase_mapping": ["L2", "L3", "L1"]},
    {"id": "garage", "max_current": 16}
  ],
  "electric_vehicle": [
    {"charger": "driveway"},
    {"charger": "garage"}
  ]
}
```

## 6. Appliances and heating

For enabled appliances, boilers and heat pumps, add `phase_connection` to the
existing configuration. A machine program uses its existing 15-minute power
profile in watts. If the active peak is not well described by that profile,
`peak_power_w` can optionally reserve a higher import current throughout the
program without changing energy consumption or cost estimates. Do not add a
positive peak to an empty (off) program. The sample below illustrates an
existing 30-degree program, not a measured profile for a particular appliance.
The boiler and heat pump use DAO's existing electrical power settings. For a
shared heat pump serving both DHW and space heating, specify its connection
under `heating` to include space heating. The boiler inherits this connection
for DHW if its own mapping is omitted. If both mappings are present, they must
be identical. Do not model two physical connections for one shared heat pump.
The JSON example below describes separate heating devices, not a shared heat pump.

```json
{
  "grid": {
    "phase_limits": {"max_current_per_phase": [25, 25, 25]}
  },
  "machines": [
    {
      "phase_connection": {"phases": ["L1"]},
      "programs": [
        {"name": "uit", "power": []},
        {"name": "kleur 30 graden", "power": [2000, 1500, 500, 400, 200, 300], "peak_power_w": 2200}
      ]
    }
  ],
  "boiler": {"phase_connection": {"phases": ["L2"]}},
  "heating": {"phase_connection": {"phases": ["L1", "L2", "L3"]}}
}
```

`line_to_neutral` is the default connection type; power is divided equally
among the listed phases unless `power_fractions` is supplied in the same order.
For a single 400 V phase-to-phase load use `connection: "line_to_line"` with
exactly two phases and no power fractions. Optional `power_factor` defaults to
1. Non-unity power factor and phase-to-phase loads use conservative current
magnitude bounds; this is not a full AC phasor or neutral-current model.

## 7. AC-coupled solar and battery inverter

The existing solar forecast and battery schedule are used directly. Only
production on the same phase can compensate modeled consumption on that phase
in the grid balance. Charger group constraints remain charging-only limits.
A partially active load is not assumed to offset generation throughout an
interval. Likewise a pulsing battery is not assumed to provide continuous
compensation. The example maps one AC solar installation and the battery
inverter, retaining all other existing settings.

```json
{
  "grid": {
    "phase_limits": {"max_current_per_phase": [25, 25, 25], "reserve_current_per_phase": [3, 3, 3]}
  },
  "solar": [
    {"phase_connection": {"phases": ["L2"]}}
  ],
  "battery": [
    {"phase_connection": {"phases": ["L1", "L2", "L3"]}}
  ]
}
```

If a scheduled export exceeds a phase limit, the optimizer must find another
feasible plan. It can reduce controllable inverter export and may switch off
controllable AC PV where the original DAO model permits it. Uncontrollable
production that makes the constraints infeasible may prevent a plan. The
forecast is not an instantaneous measurement.

## 8. Hybrid inverter with DC-coupled solar

Configure the AC-side phase connection on the existing battery/inverter entry.
Keep its existing DC solar installations under `battery[].solar`; do not move
them to the top-level AC `solar` list or separately assign them a phase
connection. The inverter's AC power already accounts for the DC flows. The
same AC mapping is used for charging and discharging.

```json
{
  "grid": {
    "phase_limits": {"max_current_per_phase": [25, 25, 25]}
  },
  "battery": [
    {"phase_connection": {"phases": ["L1", "L2", "L3"]}}
  ]
}
```

## Checking a configuration

Check the complete V3 configuration with the DAO loader in an isolated development directory. Verify that phase assignments survive a save and reload.

## Historical phase baseload

Historical phase baseload is optional. Configure both
`grid.phase_limits` and `grid.phase_history` to enable it.

The following partial configuration uses three signed grid power sensors:

```json
{
  "grid": {
    "phase_limits": {
      "max_current_per_phase": [25, 25, 25]
    },
    "phase_history": {
      "per_phase": {
        "L1": "sensor.grid_power_l1",
        "L2": "sensor.grid_power_l2",
        "L3": "sensor.grid_power_l3"
      }
    }
  }
}
```

The sensors must measure actual AC energy or active power.
Positive grid values indicate import, negative values indicate export.
Separate directional measurements can be configured using
`entity_import` and `entity_export`.

Configure `historical_measurement` on each separately phase-modeled
physical device whose energy flow affects the measured phases.
Use either `total` or `per_phase`, not both.

- Single-phase devices can use a total measurement.
- Multi-phase totals require explicit fixed power fractions.
- Three-phase chargers require per-terminal measurements, translated using
  `phase_mapping`. A single-phase charger accepts `total` or local terminal
  `L1`. Both refer to its sole physical grid phase.
- Standalone PV production measurements are positive magnitudes,
  unless separate directional measurements are configured.
- Bidirectional battery and hybrid inverter measurements use
  positive AC import and negative AC export.
- DC-coupled PV is included through the inverter AC measurement.
- Shared heat pump and hot water production require one physical
  measurement covering both modeled modes.

Do not configure overlapping physical measurements. Distinct entity
IDs do not guarantee distinct energy flows.

The historical reader uses Home Assistant long-term statistics.
Power measurements in W or kW and cumulative energy measurements
in Wh, kWh or MWh are normalized to hourly kWh in UTC.
Cumulative energy requires valid consecutive statistics sums.
Missing observations are not replaced with zero.

The optional `grid.phase_history.history_start` accepts an ISO 8601
timestamp with a timezone offset. Set it after changes in physical
wiring, metering or device configuration. Only complete subsequent
hours are included.

### Profile calculation and runtime behavior

The existing baseload calculation task also calculates the optional
phase profile, using `baseload.calc_period_days` and completed local days.
The legacy total baseload calculation remains unchanged.

The profile is stored atomically in `data/baseload/phase_baseload.json`.
It contains 168 weekly values per measured phase, coverage counts,
the historical period, timezone and a measurement-plan fingerprint.

The optimizer checks the profile against the actual modeled devices,
historical period, timezone and planning horizon.

At least 50 percent of possible observations must be available for
each required weekday/hour. At least one valid date is required,
or two dates for calculation periods of 14 days or longer.
Profiles ending more than two days before the current expected
history boundary are rejected.

Normal calculations can refresh missing or incompatible profiles.
Debug calculations do not refresh or write them.

If no suitable profile is available, DAO logs a warning and falls
back to phase planning without historical baseload. The configured
phase and charger limits remain in force. An infeasible optimization
does not trigger automatic removal of an otherwise valid profile.

Historical average active energy is converted to nominal current
at 230 V. Negative residuals count against export capacity but
do not provide additional import capacity. The profiles are
forecasts, not real-time current measurements or electrical
protection. Existing physical load balancing remains necessary.

A phase profile is not necessarily equivalent to the total baseload:
devices modeled only in the scalar optimizer may remain part of
the historical phase residual.

## Implementation and regression tests

The physical wiring models are defined in `dao/prog/config/models/phase.py`
and `dao/prog/config/models/devices/charger.py`. `charger_group_limits.py`
constrains individual charger stages and simultaneous group currents.
`phase_limits.py` accumulates the modeled signed current bounds per physical
phase and interval; the machine, heating and inverter phase-load modules
register their contributions. `day_ahead.py` connects these constraints to
DAO's existing optimization model. Current bounds distinguish active power
from energy averaged over an interval, so a partially active load does not
provide guaranteed continuous compensation for export.

For EVs assigned to a physical charger, the optimization priorities are:
minimize direct-charge shortfall, then direct-charge delay, then scheduled
charging shortfall, then the existing economic/consumption objective.
Only applicable priorities are solved. The earlier objectives are bounded
with numerical tolerances; when a solve is stopped early, the best found
solution is not necessarily a proven optimum. There is no separate per-car
priority or fairness setting. Legacy EVs without a charger assignment retain
the original EV constraints.

### Solver time budget and recovery

The optimization stages share the existing 240-second solve budget.
Each solver invocation receives the remaining time rather than a new
full time allowance. Model construction and final result processing
are outside this budget. Native solver termination and validation
may cause a small overrun.

The `solver_priorities.py` module manages the sequential optimization
priorities, numerical tolerances and solution validation. A priority
with a mathematical lower bound of zero can be skipped when a
previously validated solution already achieves that bound. Its
constraint is still added before subsequent optimization stages.

Validated solutions are retained for possible recovery. Up to five
seconds of the shared budget are reserved for recovery when EV
priorities apply. Explicit warm starts are used only for recovery,
not during normal sequential optimization.

Recovery preserves the existing hard constraints and previously
achieved priority bounds. If no validated solution can be obtained,
the calculation returns without applying a new plan to Home Assistant.
Physical phase and charger limits are never automatically relaxed.

A feasible solution is not necessarily a proven optimum. DAO reports
this distinction when optimization is interrupted or recovery is used.

Configurations without applicable EV priorities retain a single
optimization stage. No additional solver configuration is required.

See [testing.md](testing.md) for the isolated regression environment and
[DEVELOP.md](../DEVELOP.md) for the official web preview. From the repository
root, with the development dependencies installed, the focused phase tests
can be run with:

```bash
export PYTHONPATH="$(pwd):$(pwd)/dao/prog"
export TZ=UTC
export MPLBACKEND=Agg
export DAO_RUN_SCENARIOS=1
python -m pytest -p no:cacheprovider -v \
  dao/tests/config/test_phase_configuration_examples.py \
  dao/tests/config/test_historical_measurement.py \
  dao/tests/prog/test_historical_energy.py \
  dao/tests/prog/test_historical_measurements.py \
  dao/tests/prog/test_historical_phases.py \
  dao/tests/prog/test_phase_baseload.py \
  dao/tests/prog/test_phase_history_plan.py \
  dao/tests/prog/test_phase_profile_store.py \
  dao/tests/prog/test_phase_history_runtime.py \
  dao/tests/prog/test_phase_history_integration.py \
  dao/tests/prog/test_solver_priorities.py \
  dao/tests/prog/test_charger_group_limits.py \
  dao/tests/prog/test_phase_limits.py \
  dao/tests/prog/test_ev_phase_scenarios.py \
  dao/tests/prog/test_machine_phase_loads.py \
  dao/tests/prog/test_heating_phase_loads.py \
  dao/tests/prog/test_inverter_phase_loads.py
python -m dao.prog.da_debug scenario-run --threads 1 --report --data-dir "$(mktemp -d)"
```

The configuration tests validate the JSON examples in this document with
DAO's actual loader. The solver tests use synthetic states and forecasts;
they do not actuate live devices. Re-run `python scripts/generate_docs.py`
after model metadata changes to keep `SETTINGS.md` and `config_schema.json`
current. Run the existing full isolated regression selection before merging.

## Limitations

The model does not detect physical wiring, measure live phase currents, select
a charger dynamically for an EV, or schedule unconfigured guest vehicles.
Retain independent real-time load balancing and electrical protection. Review
forecast errors, unmodeled devices and the configured reserve before relying
on the plan. These examples validate configuration, not the physical safety of
any particular installation.


## Historical measurement quality

Native Recorder power statistics are checked against five-minute
statistics within the retained complete short-term history window.
Hours with missing, duplicate or invalid samples are excluded.

Older hourly statistics remain usable when short-term statistics
have been purged. External statistics and databases without usable
short-term statistics retain the original hourly measurement method.

Twelve valid five-minute samples do not guarantee continuous
sensor availability throughout the hour.

Stored profiles are invalidated when the measurement policy or
relevant measurement configuration changes. After changing physical
phase connections, update `grid.phase_history.history_start` to
exclude measurements recorded under the previous wiring.

## Phase planning diagnostics

With grid phase limits enabled, DAO logs the configured phase limits,
reserved current and smallest import/export margins for each modeled
phase at INFO level.

DEBUG logging includes the minimum and maximum current envelope
for individual planning intervals and the historical phase
baseload contribution, when available.

An unavailable historical profile produces a warning and falls back
to phase planning without the historical contribution.

When optimization fails, DAO reports phase conflicts that can be
proven from the independent variable bounds. More complex conflicts
may only produce a general infeasibility warning.

Enable DEBUG logging in the DAO configuration to export the modeled
phase envelopes from a calculation log:

```sh
python3 scripts/export_phase_diagnostics.py calculation.log phase.csv
```

The CSV contains calculation numbers, phases, interval timestamps,
minimum and maximum modeled currents, and import/export margins.
Use a sequential calculation log for reliable calculation grouping.
Unmodeled phases and intervals are not reported as zero current.

These values are planning envelopes, not real-time measurements
or guaranteed electrical protection limits.

## Execution limitations

Phase-aware planning does not replace physical load balancing or
electrical protection.

Phase limits remain hard constraints. For example, fixed PV export
above a phase limit can make the entire plan infeasible if no controllable
load can absorb it. Check the logged phase, direction and interval
and review the configured limits and available controls.

An unsuccessful optimization does not automatically revoke previous
device commands. Changes to different devices are not atomic.

Scheduled charging uses the time between the actual calculation start and
the deadline, including when both occur in one interval. For immediate
charging with a mapped charger, DAO uses the full planning horizon because
shared limits can extend the time needed.

DAO derives partial charging duration from planned AC energy and active
charging power. Mapped chargers use second precision. Scheduled charging
without a charger mapping retains minute rounding, capped at the deadline.
When starting or continuing charging with a stop entity and no earlier stop
is needed, DAO resets the previous stop to `2000-01-01 00:00:00` ready for
the next calculation. A failed reset is logged and charging may proceed.
If writing a required stop fails, DAO does not switch the charger on.

Without a stop entity, charging may continue until the vehicle stops
charging or a subsequent calculation changes the charging command.
The vehicle's own charge limit may differ from DAO's requested SoC.

Actual stopping requires a correctly configured Home Assistant
automation or equivalent device control.
