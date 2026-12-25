"""Optional historical AC measurements, independent of the meter brand."""

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from .base import EntityId
from .phase import Phase


class DirectionalEnergy(BaseModel):
    """Two nonnegative measurements forming signed import minus export."""

    entity_import: EntityId = Field(
        description="Nonnegative import energy or power sensor",
        json_schema_extra={"x-ui-widget-filter": "sensor"},
    )
    entity_export: EntityId = Field(
        description="Nonnegative export energy or power sensor",
        json_schema_extra={"x-ui-widget-filter": "sensor"},
    )
    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="after")
    def distinct_entities(self):
        if self.entity_import == self.entity_export:
            raise ValueError("Import and export sensors must differ")
        return self


# A single sensor or two directional sensors. Units come from HA statistics.
HistoricalSignal = EntityId | DirectionalEnergy


def signal_entities(signal: HistoricalSignal) -> tuple[EntityId, ...]:
    if isinstance(signal, DirectionalEnergy):
        return signal.entity_import, signal.entity_export
    return (signal,)


def validate_phase_entities(phases: dict[Phase, HistoricalSignal]) -> None:
    entities = [entity for signal in phases.values()
                for entity in signal_entities(signal)]
    if len(entities) != len(set(entities)):
        raise ValueError("Historical phase sensors must be distinct")


class HistoricalMeasurement(BaseModel):
    """Exactly one measurement representation for a physical AC device."""

    total: HistoricalSignal | None = Field(
        default=None,
        description="Total AC energy or power measurement",
        json_schema_extra={"x-help": "Use one total sensor only when the historical "
                           "phase allocation is known. Consumption and standalone "
                           "PV production sensors are positive magnitudes; bidirectional "
                           "AC flows use positive import and negative export."},
    )
    per_phase: dict[Phase, HistoricalSignal] | None = Field(
        default=None, min_length=1, max_length=3,
        description="AC measurements by phase",
        json_schema_extra={"x-help": "For chargers the keys denote local charger "
                           "terminals, mapped to grid phases by phase_mapping. "
                           "For other devices the keys denote physical grid phases. "
                           "Missing phases are not assumed to be zero."},
    )
    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="after")
    def one_representation(self):
        if (self.total is None) == (self.per_phase is None):
            raise ValueError("Configure exactly one of total or per_phase")
        if self.per_phase is not None:
            validate_phase_entities(self.per_phase)
        return self


class GridPhaseHistory(BaseModel):
    """Historical signed active power/energy at the grid connection."""

    per_phase: dict[Phase, HistoricalSignal] = Field(
        min_length=1, max_length=3,
        description="Grid measurements by physical phase",
        json_schema_extra={"x-help": "Positive import, negative export. Use a "
                           "signed power sensor or separate nonnegative import and "
                           "export sensors for each measured phase."},
    )
    history_start: AwareDatetime | None = Field(
        default=None,
        description="Earliest valid instant for the current phase configuration",
        json_schema_extra={"x-help": "Optional ISO 8601 timestamp with timezone "
                           "offset. Exclude history before changes to wiring, "
                           "metering or physical devices. Only complete subsequent "
                           "hours can be used."},
    )
    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="after")
    def distinct_entities(self):
        validate_phase_entities(self.per_phase)
        return self
