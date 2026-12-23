"""
Grid configuration models.
"""


from pydantic import BaseModel, ConfigDict, Field

from .base import EntityId
from .historical_measurement import GridPhaseHistory
from .phase import GridPhaseLimits


class GridConfig(BaseModel):
    """Electrical grid connection configuration."""

    max_power: float = Field(
        default=17,
        gt=0,
        description='Maximum total grid power in kW',
        json_schema_extra={
            'x-help': 'Existing limit on total modeled grid import and export power. Typical residential nominal capacities: 1 x 32 A = 7.36 kW; 3 x 25 A = 17.25 kW; 3 x 35 A = 24.15 kW. This does not independently limit individual phase currents. Configure phase_limits for that purpose. Neither planning constraint replaces real-time load balancing or electrical protection.',
            'x-unit': 'kW',
            'x-ui-step': 0.1,
            'x-validation-hint': 'Must be greater than 0; choose for the installed grid connection',
            'x-ui-section': 'Power Configuration',
        },
    )

    @property
    def effective_max_power(self) -> float:
        """Keep the manual limit as a fallback when automatic mode is disabled."""
        if self.phase_limits and self.phase_limits.auto_max_power:
            return sum(self.phase_limits.max_current_per_phase) * 0.230
        return self.max_power

    phase_history: GridPhaseHistory | None = Field(
        default=None,
        description="Optional historical measurements of physical grid phases",
        json_schema_extra={
            "x-ui-section": "Phase Connection",
            "x-help": "Historical net AC measurements by grid phase. Optional "
                      "history_start excludes measurements from earlier wiring or "
                      "metering configurations. Leave unset for existing planning.",
        },
    )

    phase_limits: GridPhaseLimits | None = Field(
        default=None,
        description='Optional per-phase import and export current limits',
        json_schema_extra={
            'x-help': 'Enable phase-aware grid planning for mapped AC devices. Uses existing production forecasts and scheduled power. Reserve current for unmodeled loads and generation. Omitting this setting preserves the existing total grid power planning; separately configured charger/group limits still apply. Planning only, not electrical protection.',
            'x-ui-section': 'Power Configuration',
        },
    )

    entity_balance_switch: EntityId | None = Field(
        default=None,
        alias="entity balance switch",
        description="HA entity for grid balancing switch",
        json_schema_extra={
            "x-help": "Used to enable/disable grid balancing mode. "
            "Used for frequency regulation participation or grid services.",
            "x-ui-widget-filter": "switch,input_boolean",
        },
    )
    entity_grid_setpoint: EntityId | None = Field(
        default=None,
        alias="entity grid setpoint",
        description="HA entity for the grid setpoint",
        json_schema_extra={
            "x-help": "Used to save the average calculated power on "
            "the grid-point. Can be used for XOM-regulation.",
        },
    )

    model_config = ConfigDict(
        extra="allow",
        populate_by_name=True,
        loc_by_alias=False,
        json_schema_extra={
            "x-ui-group": "Energy",
            "x-icon": "transmission-tower",
            "x-order": 12,
            "x-help": """# Grid Connection Configuration

Define electrical grid connection limits to prevent overload.

## Maximum Grid Power

Based on your main fuse/circuit breaker:
- **1-phase 32A**: 7.4 kW (32A × 230V)
- **3-phase 25A**: 17.3 kW (25A × 230V × 3)
- **3-phase 35A**: 24.2 kW (35A × 230V × 3)

## Why This Matters

The optimizer constrains modeled total grid power and coordinates high-power devices (EV, heat pump, boiler).
Optional phase limits add constraints for mapped devices on individual phases.
Forecast and scheduling constraints do not guarantee actual current limits or replace electrical protection.

## Tips

- Check your electrical panel for fuse/breaker rating
- Account for baseload when calculating available power
- System will prioritize loads within this constraint
- Consider upgrade if frequently hitting limits
""",
        },
    )
