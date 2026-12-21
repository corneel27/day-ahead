"""
Solar configuration models.
"""

import math
from datetime import date
from typing import Any, Generic, TypeVar

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    PastDate,
    field_validator,
    model_validator,
)

from ..base import EntityId
from ..phase import PhaseConnection
from ..historical_measurement import HistoricalMeasurement


class _SolarStringBase(BaseModel):
    """Configuration for a single solar panel string."""

    tilt: float = Field(
        ge=0,
        le=90,
        description="Panel tilt angle in degrees (0=horizontal, 90=vertical)",
        json_schema_extra={
            "x-help": "Angle of the solar panels relative to horizontal. 0° = flat/horizontal, 30-35° = optimal for Netherlands, 90° = vertical mounting.",
            "x-unit": "degrees",
            "x-ui-step": 1,
            "x-validation-hint": "Must be between 0 and 90 degrees",
        },
    )
    capacity: float = Field(
        gt=0,
        description="Installed capacity in kWp",
        json_schema_extra={
            "x-help": "Peak power capacity of this panel string in kilowatt-peak (kWp). Check panel specifications and sum all panels in this string.",
            "x-unit": "kWp",
            "x-ui-step": 0.1,
        },
    )
    max_power: float | None = Field(
        default=None,
        alias="max power",
        description="Maximum output power cap in kW (MPPT limit)",
        json_schema_extra={
            "x-help": "Limit the string output to this value in kW. Use when your MPPT maximum power is less than the total panel capacity.",
            "x-unit": "kW",
            "x-ui-step": 0.1,
        },
    )
    yield_factor: float = Field(
        alias="yield",
        gt=0,
        description="Conversion factor from panel irradiation to string energy production",
        json_schema_extra={
            "x-help": (
                "Energy this string produces in kWh per J/cm² of irradiation on its panels. "
                "The factor includes the string's installed capacity and system losses."
            ),
            "x-unit": "kWh/(J/cm²)",
            "x-ui-step": 0.0001,
        },
    )

    model_config = ConfigDict(
        extra="allow",
        populate_by_name=True,
        loc_by_alias=False,
        json_schema_extra={
            "x-help": "Configuration for a single string of solar panels with the same tilt and direction. Use multiple strings for panels facing different directions.",
        },
    )


class LegacySolarString(_SolarStringBase):
    """Solar panel string through configuration version 2."""

    orientation: float = Field(
        ge=-180,
        le=180,
        description="Panel orientation in degrees (0=south, 90=west, -90=east)",
    )


_AZIMUTH_DESCRIPTION = "Panel azimuth clockwise from north (0°/360° north, 90° east, 180° south, 270° west)"


class SolarString(_SolarStringBase):
    """Configuration for a single solar panel string."""

    azimuth: float = Field(
        ge=0,
        le=360,
        description=_AZIMUTH_DESCRIPTION,
        json_schema_extra={
            "x-unit": "degrees",
            "x-ui-step": 1,
        },
    )


_String = TypeVar("_String", bound=_SolarStringBase)


# The schema generation workflow runs on Python 3.11.
class _SolarConfigBase(BaseModel, Generic[_String]):  # noqa: UP046
    """Solar panel configuration."""

    historical_measurement: HistoricalMeasurement | None = Field(
        default=None,
        description="Optional historical AC measurement",
        json_schema_extra={
            "x-ui-section": "Phase Connection",
            "x-help": "Historical device measurements for calculated phase baseload. "
                      "Use either a total sensor with known phase allocation or "
                      "individual phase sensors. Configure only physical AC flows; "
                      "do not include internal DC flows or overlapping meters.",
        },
    )

    phase_connection: PhaseConnection | None = Field(
        default=None,
        description='Optional physical AC connection for phase planning',
        json_schema_extra={
            'x-ui-section': 'Phase Connection',
            'x-help': 'Configure the physical AC connection of this AC-coupled solar installation. Existing solar forecasts are used. For DC-coupled solar nested under a battery, configure only the battery inverter AC connection; this solar field is not used for a separate phase flow. Without a mapping, the device is not individually included in the grid phase balance.',
        },
    )

    name: str = Field(
        description="Solar installation name/identifier",
        json_schema_extra={
            "x-help": "Unique name for this solar installation. Use descriptive names like 'Roof South' or 'Garage East' for multiple installations.",
        },
    )
    entity_pv_switch: EntityId | None = Field(
        default=None,
        alias="entity pv switch",
        description="HA entity to enable/disable this solar installation",
        json_schema_extra={
            "x-help": "Used to enable or disable this solar installation in the optimization. Useful for maintenance or testing.",
            "x-ui-widget-filter": "switch,input_boolean",
        },
    )

    # Option 1: Single installation (flat config)
    tilt: float | None = Field(
        default=None,
        ge=0,
        le=90,
        description="Panel tilt (for single installation)",
        json_schema_extra={
            "x-help": "Panel tilt angle for simple configuration. Use this OR 'strings', not both. Leave empty if using strings configuration.",
            "x-unit": "degrees",
            "x-ui-step": 1,
        },
    )
    capacity: float | None = Field(
        default=None,
        gt=0,
        description="Installed capacity (for single installation)",
        json_schema_extra={
            "x-help": "Total capacity for simple configuration. Use this OR 'strings', not both. Leave empty if using strings configuration.",
            "x-unit": "kWp",
            "x-ui-step": 0.01,
        },
    )
    yield_factor: float | None = Field(
        default=None,
        alias="yield",
        gt=0,
        description="Conversion factor from panel irradiation to installation energy production",
        json_schema_extra={
            "x-help": (
                "Energy the installation produces in kWh per J/cm² of irradiation on its panels. "
                "The factor includes the total installed capacity and system losses. "
                "Set a factor on each string when using strings and leave this empty."
            ),
            "x-unit": "kWh/(J/cm²)",
            "x-ui-step": 0.0001,
        },
    )

    # Option 2: Multiple strings
    strings: list[_String] = Field(
        default_factory=list,
        description="Multiple panel strings with different configurations",
        json_schema_extra={
            "x-help": "Use strings for panels with different directions or tilts. For a single installation with no strings, enter the panel settings directly on the installation.",
        },
    )

    # ML prediction
    ml_prediction: bool = Field(
        default=False,
        description="Use ML model to predict solar production for this installation",
        json_schema_extra={
            "x-help": "Enable machine-learning-based solar production forecasting for this installation. Requires the predictor add-on to be set up and trained.",
        },
    )
    ml_training_start_date: PastDate | None = Field(
        default=date(2000, 1, 1),
        description="If configured the ml-traning of the solar model will be trained with the data since the start date",
        json_schema_extra={
            "x-help": "The ml-training will be restricted to the data since the start date with a maximum of three year",
        },
    )
    entities_sensors: list[EntityId] = Field(
        default_factory=list,
        alias="entities sensors",
        description="HA sensor entities for measuring actual solar production",
        json_schema_extra={
            "x-help": "Home Assistant sensor entity (or list of entities) measuring actual solar production. Used for reporting and ML model training.",
            "x-ui-widget-filter": "sensor",
        },
    )
    max_power: float | None = Field(
        default=None,
        alias="max power",
        description="Maximum output power cap in kW (MPPT limit)",
        json_schema_extra={
            "x-help": "Limit the installation output to this value in kW. Use when your inverter/MPPT maximum power is less than the total panel capacity.",
            "x-unit": "kW",
            "x-ui-step": 0.1,
        },
    )

    model_config = ConfigDict(
        extra="allow",
        populate_by_name=True,
        loc_by_alias=False,
        json_schema_extra={
            "x-ui-group": "Energy",
            "x-icon": "solar-panel",
            "x-order": 2,
            "x-help": """# Solar Panel Configuration

Configure your solar panel installations for accurate production forecasting.

## Configuration Options

### Simple Configuration
For panels all facing the same direction, use the flat config:
- **tilt**: Panel angle (0-90°)
- **Direction**: Compass direction the panels face
- **capacity**: Total capacity in kWp
- **yield_factor**: Energy produced per unit of panel irradiation, in kWh/(J/cm²)

### Advanced Configuration (Multiple Strings)
For panels facing different directions, use the 'strings' configuration:
- Each string can have a different tilt and direction
- Allows accurate modeling of complex installations
- Example: Panels on both south and east-facing roofs

## Tips
- Use strings configuration for multi-directional installations
- Estimate the yield factor by dividing annual production in kWh by annual irradiation on the panels in J/cm². For example, 5,100 kWh divided by 400,000 J/cm² gives 0.01275 kWh/(J/cm²).
- To calibrate the factor, multiply it by measured production divided by DAO-predicted production over the same periods without output clipping or curtailment.
""",
            "x-docs-url": "https://github.com/corneel27/day-ahead/wiki/Solar-Configuration",
        },
    )

    @field_validator("entities_sensors", mode="before")
    @classmethod
    def coerce_entities_to_list(cls, v: Any) -> list[str]:
        """Allow a single entity ID string to be given without wrapping it in a list."""
        if v is None:
            return []
        if isinstance(v, str):
            return [v]
        return v

    def _validate_config_completeness(self, direction: float | None, field: str) -> None:
        """Ensure either flat config or strings are provided."""
        has_flat = all(
            [
                self.tilt is not None,
                direction is not None,
                self.capacity is not None,
                self.yield_factor is not None,
            ]
        )
        has_strings = bool(self.strings)

        if not has_flat and not has_strings:
            raise ValueError(
                "Solar configuration must provide either all flat fields "
                f"(tilt, {field}, capacity, yield) or strings list"
            )

        if has_flat and has_strings:
            raise ValueError(
                "Solar configuration cannot have both flat fields and strings. "
                "Use either flat config OR strings, not both."
            )

    @property
    def is_multi_string(self) -> bool:
        """Check if this is a multi-string configuration."""
        return self.strings is not None and len(self.strings) > 0

    @property
    def total_capacity(self) -> float:
        """Calculate total capacity across all strings."""
        if self.is_multi_string:
            return sum(s.capacity for s in self.strings)
        return self.capacity or 0.0

    @property
    def effective_tilt(self) -> float:
        """Capacity-weighted average tilt across all strings, or flat tilt. Defaults to 45."""
        if self.is_multi_string:
            total = self.total_capacity
            if total > 0:
                return sum(s.tilt * s.capacity for s in self.strings) / total
        return self.tilt if self.tilt is not None else 45.0


class LegacySolarConfig(_SolarConfigBase[LegacySolarString]):
    """Solar panel configuration through version 2."""

    orientation: float | None = Field(
        default=None,
        ge=-180,
        le=180,
        description="Panel orientation in degrees (0=south, 90=west, -90=east)",
    )

    @model_validator(mode="after")
    def validate_config_completeness(self) -> "LegacySolarConfig":
        self._validate_config_completeness(self.orientation, "orientation")
        return self

    @property
    def effective_orientation(self) -> float:
        """Capacity-weighted average orientation across all strings, or flat orientation. Defaults to 0."""
        if self.is_multi_string:
            total = self.total_capacity
            if total > 0:
                return sum(s.orientation * s.capacity for s in self.strings) / total
        return self.orientation if self.orientation is not None else 0.0


class SolarConfig(_SolarConfigBase[SolarString]):
    """Solar panel configuration."""

    azimuth: float | None = Field(
        default=None,
        ge=0,
        le=360,
        description=_AZIMUTH_DESCRIPTION,
        json_schema_extra={
            "x-help": f"{_AZIMUTH_DESCRIPTION}. With multiple strings, set an azimuth on each string and leave this empty.",
            "x-unit": "degrees",
            "x-ui-step": 1,
        },
    )

    @model_validator(mode="after")
    def validate_config_completeness(self) -> "SolarConfig":
        self._validate_config_completeness(self.azimuth, "azimuth")
        return self

    @property
    def effective_azimuth(self) -> float:
        """Return the capacity-weighted circular mean azimuth, with south as the fallback."""
        if self.is_multi_string:
            east = sum(string.capacity * math.sin(math.radians(string.azimuth)) for string in self.strings)
            north = sum(string.capacity * math.cos(math.radians(string.azimuth)) for string in self.strings)
            if math.hypot(east, north) > self.total_capacity * 1e-12:
                azimuth = math.degrees(math.atan2(east, north)) % 360.0
                return 0.0 if azimuth == 360.0 else azimuth
        return self.azimuth if self.azimuth is not None else 180.0
