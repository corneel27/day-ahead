"""Select physical historical corrections matching phase-modeled devices."""

from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime

from dao.prog.config.models.historical_measurement import (
    GridPhaseHistory,
    HistoricalMeasurement,
)
from dao.prog.config.models.phase import PHASES, PhaseConnection
from dao.prog.heating_phase_loads import boiler_connection
from dao.prog.historical_measurements import read_measurements
from dao.prog.historical_phases import (
    Flow,
    charger_phase_energy,
    device_phase_energy,
    grid_phase_energy,
)
from dao.prog.phase_baseload import calculate_phase_residual


@dataclass(frozen=True)
class HistoricalCorrection:
    measurement: HistoricalMeasurement
    flow: Flow
    connection: PhaseConnection | None = None
    charger: object | None = None


@dataclass(frozen=True)
class PhaseHistoryPlan:
    grid: GridPhaseHistory
    corrections: dict[str, HistoricalCorrection]

    @property
    def phases(self):
        return tuple(p for p in PHASES if p in self.grid.per_phase)


def select_phase_history(
    config, *, charger_ids: Collection[str], machine_indices: Collection[int],
    hp_enabled: bool, boiler_enabled: bool,
) -> PhaseHistoryPlan | None:
    """Use actual modeled charger IDs, machine indices and heating flags.

    Callers must supply the same runtime selection used by the phase model.
    AC PV and batteries are modeled whenever their connection is configured.
    Never drop a required correction just because its measurement is missing.
    """
    grid = config.grid.phase_history
    if grid is None or config.grid.phase_limits is None:
        return None
    corrections = {}

    def add(owner, measurement, flow, connection=None, charger=None):
        if connection is not None and not set(connection.phases) & set(grid.per_phase):
            return
        if measurement is None:
            raise ValueError(f"Missing historical measurement for {owner}")
        if charger is not None and len(charger.phase_mapping) > 1 and measurement.per_phase is None:
            raise ValueError(f"Per-phase history required for {owner}")
        corrections[owner] = HistoricalCorrection(measurement, flow, connection, charger)

    chargers = {c.id: c for c in config.chargers}
    assigned = {ev.charger for ev in config.electric_vehicle}
    if not set(charger_ids) <= chargers.keys() or not set(charger_ids) <= assigned:
        raise ValueError("Unknown or unassigned modeled charger")
    for key in sorted(set(charger_ids)):
        charger = chargers[key]
        if not set(charger.phase_mapping).intersection(grid.per_phase):
            continue
        add(f"charger:{key}", charger.historical_measurement, "load", charger=charger)

    for category, devices, flow in (
        ("solar", config.solar, "generation"), ("battery", config.battery, "net"),
    ):
        for i, device in enumerate(devices):
            if category == "battery" and any(
                s.historical_measurement is not None or s.phase_connection is not None
                for s in device.solar
            ):
                raise ValueError("DC PV must use the battery inverter's AC measurement")
            if device.phase_connection is not None:
                add(f"{category}:{i}", device.historical_measurement, flow,
                    device.phase_connection)

    for i in sorted(set(machine_indices)):
        if not 0 <= i < len(config.machines):
            raise ValueError("Unknown modeled machine index")
        machine = config.machines[i]
        if machine.phase_connection is None:
            raise ValueError("Modeled machine has no phase connection")
        add(f"machine:{i}", machine.historical_measurement, "load", machine.phase_connection)

    hp, boiler = config.heating, config.boiler
    hp_present = hp is not None and hp.heater_present
    boiler_present = boiler is not None and boiler.boiler_present
    hp_connection = getattr(hp, "phase_connection", None)
    dhw_connection = None
    shared = boiler_present and boiler.boiler_heated_by_heatpump
    if boiler_present and boiler_enabled:
        dhw_connection = boiler_connection(boiler.phase_connection, hp_connection, shared)
    hp_modeled = hp_present and hp_enabled and hp_connection is not None
    dhw_modeled = dhw_connection is not None
    if shared and (hp_modeled or dhw_modeled):
        connection = hp_connection if hp_modeled else dhw_connection
        if set(connection.phases) & set(grid.per_phase):
            if (hp_present and not hp_modeled) or not dhw_modeled:
                raise ValueError("Shared heat pump history requires both configured modes to be phase-modeled")
            readings = [m for m in (getattr(hp, "historical_measurement", None),
                                    boiler.historical_measurement) if m is not None]
            if len(readings) != 1:
                raise ValueError("Configure exactly one historical measurement for shared heat pump and boiler")
            add("heating:shared", readings[0], "load", connection)
    else:
        if hp_modeled:
            add("heating", hp.historical_measurement, "load", hp_connection)
        if dhw_modeled:
            add("boiler", boiler.historical_measurement, "load", dhw_connection)
    return PhaseHistoryPlan(grid, corrections)


def read_phase_residual(db_ha, plan: PhaseHistoryPlan, start: datetime, end: datetime):
    """Read one batch and subtract only the selected physical AC flows."""
    measurements = {"grid": plan.grid}
    measurements.update({key: c.measurement for key, c in plan.corrections.items()})
    raw = read_measurements(db_ha, measurements, start, end)
    flows = {}
    for key, correction in plan.corrections.items():
        try:
            if correction.charger is not None:
                flows[key] = charger_phase_energy(raw[key], correction.charger)
            else:
                flows[key] = device_phase_energy(raw[key], correction.measurement,
                                                 correction.connection, flow=correction.flow)
        except ValueError as ex:
            raise ValueError(f"{key}: {ex}") from ex
    return calculate_phase_residual(grid_phase_energy(raw["grid"]), flows,
                                    phases=plan.phases, history_start=plan.grid.history_start)
