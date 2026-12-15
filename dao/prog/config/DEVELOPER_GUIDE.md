# Day Ahead Optimizer - Pydantic Configuration Developer Guide

- **Last updated** 2026-12-15
- **Configuration version** V3
- **Pydantic version** 2.x ([project dependencies](../../requirements.txt))

This guide explains how to maintain and extend the Pydantic-based configuration system.

---

## Table of Contents

1. [Overview](#overview)
2. [JSON Schema Extensions](#json-schema-extensions)
3. [Making a Key Required/Optional](#making-a-key-requiredoptional)
4. [Modifying Default Values](#modifying-default-values)
5. [Extending an Existing Model](#extending-an-existing-model)
6. [Validators](#validators)
7. [Working with EntityId](#working-with-entityid)
8. [Working with Secrets (SecretStr)](#working-with-secrets-secretstr)
9. [Working with Dynamic Values (FlexValue)](#working-with-dynamic-values-flexvalue)
10. [Creating a New Model](#creating-a-new-model)
11. [Migration Workflows](#migration-workflows)
12. [Testing Requirements](#testing-requirements)
13. [Common Pitfalls](#common-pitfalls)
14. [Summary Checklist](#summary-checklist)
15. [Automated Documentation](#automated-documentation)

---

## Overview

### Models and file format

[ConfigurationV3](versions/v3.py) defines the root configuration independently of the older root models. Reusable sections live under [models/](models/), with device models under [models/devices/](models/devices/). The starter and full examples are [options_start.yaml](../../data/options_start.yaml) and [options_example.yaml](../../data/options_example.yaml). The generated [settings reference](../../../SETTINGS.md) and [JSON schema](../../../config_schema.json) describe the V3 keys.

V3 uses snake_case keys and groups related settings. The migration handles these common changes.

| Legacy setting | V3 setting |
| --- | --- |
| `database da`, `database ha` | `dao.db`, `homeassistant.db` |
| `time_zone`, `country`, `logging level` | `dao.time_zone`, `dao.country`, `dao.log_level` |
| `dashboard.port`, `history.save_days` | `dao.dashboard_port`, `dao.keep_history_days` |
| `graphics`, `graphical backend` | `dao.graphics`, `dao.graphics.backend` |
| `homeassistant.protocol api`, `ip address`, `ip port` | `homeassistant.address` as an HTTP(S) origin |
| Flat Meteoserver settings or `weather` section | `meteo`, including `source`, `history_source`, `api_key`, `model`, and `attempts` |
| Root `interval`, `strategy`, `max gap`, `consumption weight` | `optimize.interval`, `optimize.strategy`, `optimize.max_gap`, `optimize.consumption_weight` |
| Baseload list and calculation settings | `baseload.fixed`, `baseload.calc`, `baseload.calc_period_days` |
| Separate date-indexed pricing components | Dated entries in `prices.tariffs` with `from`, `consumption`, and `production` |
| `electric vehicle` | `electric_vehicle` |

`battery[].reduced_hours` is a list of daily windows with inclusive `from`, exclusive `till`, and `power` in watts. Times use 24-hour HHMM, with `2400` for end of day. A window can cross midnight, and the lowest limit applies to any optimization interval that overlaps multiple windows. Migration merges adjacent legacy hours with identical limits. Solar `orientation` becomes clockwise `azimuth` from north using `(orientation + 180) % 360`, including battery-connected panels and individual strings.

V3 normalization accepts legacy spellings for compatibility. Quote secret references in YAML, for example `password: '!secret database_password'`. Use canonical field names for new settings, examples, and form paths. The root serializer and schema use field names even when requested with `by_alias=True`. A tariff's Python field `from_date` and a battery window's `from_time` appear as `from` on disk.

### Loading, migration, and dashboard saves

- [ConfigurationLoader](loader.py) is the runtime entry point. For standard filenames it prefers `options.yaml`, then `options.yml`, then `options.json`. It selects the secrets file independently in the same suffix order. An explicitly named fixture such as `options_example.yaml` is read by that name.
- `ConfigurationLoader.load_and_validate()` can write files. It upgrades unversioned configurations through V0, V1, V2, and V3, backing up the source as `options_unversioned.<ext>` or `options_vN.<ext>`. A legacy YAML file is replaced after validation. A JSON input, including V3 JSON, produces a YAML sibling and leaves the JSON in place. If the selected secrets file is JSON, migration also writes a YAML copy.
- Migration writes unsupported model fields and shadowed V2 values as comments. Conflicting values for supported settings can abort migration. Ordinary V3 validation follows each model's extra-field policy. `ConfigurationLoader.save()` merges top-level data with the loaded options and retains the migration comments when rewriting YAML.
- The add-on runs migrations and validation through [check_config.py](../check_config.py) before starting the scheduler and again when options or secrets change. For read-only validation of an existing V3 file, use `load_v3_configuration(path)`. It requires an explicit integer `config_version: 3`.
- **Admin → Config** validates and saves the submitted V3 text. **Admin → Config UI (beta)** validates the current V3 file, redirects to the raw editor when the file needs repair, and applies form changes with a comment-preserving YAML writer. The form writer checks the rendered values before replacing the file. **Admin → Secrets** edits the selected secrets file separately.

For a migration check from the repository root, copy your fixture and any corresponding secrets into a disposable directory before running the startup check. The following example validates the bundled V3 YAML.

```bash
config_test_dir="$(mktemp -d)"
cp dao/data/options_example.yaml "$config_test_dir/options.yaml"
python -m dao.prog.check_config "$config_test_dir/options.yaml"
```

---

## JSON Schema Extensions

The configuration system uses **JSON Schema extensions** (custom `x-*` fields) to provide rich metadata for documentation generation, UI hints, and better developer experience. All extensions follow the JSON Schema specification for custom properties.

### Why Use Extensions?

- **📄 Better Documentation**: Generate comprehensive SETTINGS.md with examples, tips, and detailed help
- **🎨 UI Hints**: Guide UI developers on widget types and entity filters
- **🔍 Validation Help**: Provide clear validation messages and hints
- **📊 Organization**: Categorize and order fields logically
- **🔗 External Links**: Link to detailed wiki documentation

### Available Extensions

#### Field-Level Extensions

These go in `json_schema_extra` dict within `Field()`:

| Extension | Type | Purpose | Example |
|-----------|------|---------|---------|
| `x-help` | `str` | Detailed help text with markdown, examples, and tips | See example below |
| `x-unit` | `str` | Physical unit of measurement | `"kWh"`, `"W"`, `"%"`, `"degrees"` |
| `x-ui-step` | `int` or `float` | Positive increment for numeric form controls. Users can enter values at any precision the field type supports. | `0.1` for battery capacity in kWh |
| `x-validation-hint` | `str` | Explain validation constraints | `"Must be > 0, typically 40-100 kWh"` |
| `x-ui-widget` | `str` | Special editor supported by the form | `"schedule-table"`, `"object-table"` |
| `x-ui-widget-filter` | `str` | Comma-separated domains for the HA entity picker | `"number,input_number,sensor"` |
| `x-ui-rules` | `dict` | Conditional form visibility | See [MeteoConfig](models/meteo.py) |
| `x-ui-group` | `str` | Group override for fields in the form | `"Optimization"` |
| `x-order` | `int` | Field sort order in the form | `1`, `2`, `3` |
| `x-docs-url` | `str` | External documentation URL | `"https://github.com/.../wiki/Battery"` |

#### Model-Level Extensions

These go in `ConfigDict` `json_schema_extra`:

| Extension | Type | Purpose | Example |
|-----------|------|---------|---------|
| `x-ui-group` | `str` | TOC section grouping | `"Energy"`, `"Devices"`, `"Integration"` |
| `x-icon` | `str` | Icon identifier (mapped to emoji) | `"battery-charging"`, `"solar-panel"`, `"car-electric"` |
| `x-order` | `int` | Sort order within group | `1`, `2`, `3`, ... |
| `x-help` | `str` | Detailed model help (markdown) | Multi-line markdown with examples |
| `x-docs-url` | `str` | External documentation URL | `"https://github.com/.../wiki/Battery-Configuration"` |

### Complete Example: Field with Extensions

```python
from pydantic import BaseModel, Field

class BatteryConfig(BaseModel):
    capacity: float = Field(
        gt=0,
        description="Battery capacity in kWh",  # ✅ REQUIRED - shown in tables
        json_schema_extra={
            # Detailed help with examples and tips
            "x-help": """Total usable battery capacity in kilowatt-hours.

**Finding Your Capacity:**
- Check battery specifications (often less than advertised)
- Look for "usable capacity" or "effective capacity"
- Example: Tesla Powerwall 2 = 13.5 kWh usable

**Tips:**
- Use usable capacity, not total capacity
- Account for manufacturer SOC limits
- Multiple batteries: sum their capacities

**Common Values:**
- Home batteries: 5-15 kWh
- Large systems: 20-50 kWh
- Tesla Powerwall 2: 13.5 kWh
- LG RESU 10H: 9.8 kWh""",

            # Physical unit
            "x-unit": "kWh",

            # Validation explanation
            "x-validation-hint": "Must be > 0, typically 5-50 kWh for home systems",

            # External documentation
            "x-docs-url": "https://meteoserver.nl/"
        }
    )
```

### Complete Example: Model with Extensions

```python
from pydantic import BaseModel, Field, ConfigDict

class BatteryConfig(BaseModel):
    """Battery configuration for optimization."""

    name: str = Field(description="Battery identifier")
    capacity: float = Field(gt=0, description="Battery capacity in kWh")
    # ... more fields ...

    model_config = ConfigDict(
        extra='allow',
        populate_by_name=True,
        loc_by_alias=False,
        json_schema_extra={
            # TOC section grouping
            'x-ui-group': 'Energy',

            # Icon identifier (mapped to 🔋 emoji)
            'x-icon': 'battery-charging',

            # Sort order (1 = first in group)
            'x-order': 1,

            # Detailed model-level help
            'x-help': '''# Battery Configuration

Configure your home battery storage system for optimal energy management.

## Key Settings
- **Capacity**: Total storage capacity in kWh
- **SOC Limits**: Upper and lower charge limits
- **Power Stages**: Charging/discharging efficiency curves
- **Control Entities**: Home Assistant entities

## Optimization Strategy
The optimizer decides when to charge/discharge based on:
- Electricity prices (charge when cheap, discharge when expensive)
- Solar production forecasts
- Battery efficiency and degradation costs
- SOC limits and constraints

## Tips
- Set upper_limit to the maximum state of charge you want the optimizer to use
- Configure charge/discharge stages for accurate optimization
- Model battery degradation costs with cycle_cost
- Use optimal_lower_level for cost optimization''',

            # External documentation
            'x-docs-url': 'https://meteoserver.nl/'
        }
    )
```

### Form Layout and Conditional Fields

The form groups fields using `x-ui-group` and `x-order`. The [form builder](../../webserver/app/v2/config_form.py) also defines the setup order of several sections and models. Ordinary controls are inferred from the field type. Use a supported `x-ui-widget` for a special editor.

Use `x-ui-rules` to show a field when a related setting matches a condition. This example follows the rule for `meteo.api_key`.

```python
{
    "x-ui-rules": {
        "effect": "SHOW",
        "condition": {
            "scope": "#/properties/source",
            "schema": {"enum": ["meteoserver"]},
        },
    },
}
```

The scope is relative to the containing model. For mutually exclusive data shapes, use a Pydantic discriminated union with a `Literal` field for each branch. The `boiler` and `heating` settings provide examples. Test both branches when changing a discriminator.

### UI Groups

Use `x-ui-group` to organize models into logical documentation sections. The form has its own group order and maps some models into sections based on their V3 paths.

| Group | Purpose | Examples |
|-------|---------|----------|
| `"Energy"` | Grid, battery storage, and solar generation | GridConfig, BatteryConfigV3, SolarConfig |
| `"Devices"` | Controllable appliances and vehicles | MachineConfig, EVConfig |
| `"Heating"` | Space heating and hot water | HeatingEnabled, BoilerEnabled |
| `"Integration"` | Databases and external integrations | DatabaseConfig, HADatabaseConfig, TibberConfig |
| `"Pricing"` | Price data sources | PricingConfig |
| `"DAO"` | Core DAO settings | DaoConfig |
| `"Reporting"` | Reporting and visualization | ReportConfig, GraphicsConfig |
| `"Notifications"` | Notification settings | NotificationsConfig |
| `"Scheduler"` | Scheduled tasks | SchedulerConfig |
| `"HASS"` | Home Assistant connection | HomeAssistantConfigV3 |

See the table of contents in the [generated settings reference](../../../SETTINGS.md) for the full list.

### Icon Identifiers

Use `x-icon` with these identifiers (mapped to emojis in documentation):

| Identifier | Emoji | Used For |
|------------|-------|----------|
| `"battery-charging"` | 🔋 | Battery systems |
| `"solar-panel"` | ☀️ | Solar panels |
| `"car-electric"` | 🚗 | Electric vehicles |
| `"heat-pump"` | 🌡️ | Heating systems |
| `"water-boiler"` | 💧 | Boiler/DHW |
| `"washing-machine"` | 🧺 | Appliances/machines |
| `"database"` | 💾 | Databases |
| `"chart-line"` | 📈 | Graphics/charts |
| `"chart-bar"` | 📉 | Reports |
| `"bell"` | 🔔 | Notifications |
| `"clock-outline"` | 🕐 | Scheduler/time |
| `"home-assistant"` | 🏠 | Home Assistant |
| `"lightning-bolt"` | ⚡ | Grid/power/Tibber |
| `"database-clock"` | ⏰ | History tracking |
| `"view-dashboard"` | 📊 | Dashboard UI |
| `"currency-eur"` | 💰 | Pricing |

### Writing Good Help Text

The `x-help` field supports full Markdown and should include:

1. **Clear Explanation**: What the field does
2. **Examples**: Concrete values or configurations
3. **Tips**: Best practices and gotchas
4. **Common Values**: Typical ranges
5. **Troubleshooting**: Common issues

**Example Template:**
```python
"x-help": """Brief one-line summary.

**What It Does:**
Clear explanation of the field's purpose and behavior.

**Examples:**
- Example 1: Description
- Example 2: Description

**Common Values:**
- Typical case 1: 10-20
- Typical case 2: 50-100

**Tips:**
- Tip 1 for best results
- Tip 2 to avoid issues

**Related:**
See also: field1, field2"""
```

### Validation Hints

Use `x-validation-hint` to explain constraints in human terms:

```python
# Instead of just: ge=0, le=100
"x-validation-hint": "0-100%, protects battery from deep discharge"

# Instead of just: gt=0
"x-validation-hint": "Must be > 0, typically 5-15 kWh for home systems"

# For enums:
"x-validation-hint": "Options: 'mysql', 'postgresql', 'sqlite'"

# For patterns:
"x-validation-hint": "Format: HHMM (e.g., '0430', 'xx00' for every hour)"
```

### Best Practices

1. **Always add extensions to new fields**:
   - Add `x-unit` where applicable
   - Recommended: Add `x-help` for complex fields
   - Optional: `x-ui-widget`, `x-ui-widget-filter` for UI hints

2. **Be consistent**:
   - Use standard unit abbreviations (kWh, W, %, °C, etc.)
   - Follow existing patterns for help text structure

3. **Keep help text focused**:
   - Don't duplicate what's in the description
   - Add value with examples and tips
   - Link to external docs for deep dives

4. **Test generated documentation**:
   ```bash
   python scripts/generate_docs.py
   # Check SETTINGS.md for formatting
   ```

5. **Update ICON_MAP** if adding new icons:
   - Edit `scripts/generate_docs.py`
   - Add mapping: `"your-icon-id": "🔥"`

### Migration Considerations

Changes to descriptions, help, icons, and layout typically need only a documentation regeneration. Some extensions are consumed in code. For example, `DAOConfigBaseModel` can read `x-enum-values` during validation, and the form uses `x-ui-rules` to control visibility. When changing metadata consumed by validation or form handling, test the affected configurations and check whether their meaning has changed.

---

## Making a Key Required/Optional

### Quick Reference for Migrations

| Change | Example | Compatibility check |
|--------|---------|---------------------|
| Add a defaulted field | `field: str = Field(default="x")` | Load an old file that omits the field and verify that the default preserves behavior. |
| Add a nullable field with a default | `field: str \| None = None` | Omission and explicit null both remain valid. |
| Add a required field | `field: str = Field(description="...")` | Supply a value for old files in a migration. |
| Remove a default | `Field(default="x")` becomes `Field(...)` | Migrate files that omit the field. |
| Remove null from a type | `str \| None` becomes `str` | Check files that explicitly set null, even if the field has a default. |
| Change a default | `default="old"` becomes `default="new"` | Evaluate the effect on existing files that omit the field. |

### Switching from Optional to Required

Adding a field without a default requires a migration for existing files. This example uses a hypothetical battery setting and a future V4 schema.

#### Step 1: Update the Model

```python
from pydantic import Field

from dao.prog.config.models.devices.battery import BatteryConfigV3


class BatteryConfigV4(BatteryConfigV3):
    efficiency: float = Field(ge=0.0, le=1.0, description="Battery efficiency rating")
```

If omission should remain valid for new files, use a default such as `Field(default=0.95, ge=0.0, le=1.0, description="Battery efficiency rating")`. That default applies to missing values. If an earlier version accepts explicit null, handle that input separately.

#### Step 2: Create Migration for Existing Files

```python
# dao/prog/config/migrations/v3_to_v4.py
from copy import deepcopy


def migrate_v3_to_v4(old_config: dict) -> dict:
    """Supply an efficiency for batteries that omitted it or set it to null."""
    new_config = deepcopy(old_config)

    for battery in new_config.get("battery", []):
        if battery.get("efficiency") is None:
            battery["efficiency"] = 0.95

    new_config["config_version"] = 4
    return new_config
```

#### Step 3: Update the Version Model

Define `ConfigurationV4` with `config_version: Literal[4] = 4`, and declare its battery list with the new model.

```python
battery: list[BatteryConfigV4] = Field(
    default_factory=list,
    description="Battery configurations",
)
```

#### Step 4: Register the Model and Migration

Add `(3, 4): migrate_v3_to_v4` to `MIGRATIONS` and `4: ConfigurationV4` to `VERSION_MODELS`. See [Migration Workflows](#migration-workflows) for the other entry points to update.

#### Step 5: Test

```python
# dao/tests/config/test_migrations.py
from dao.prog.config.migrations.v3_to_v4 import migrate_v3_to_v4


def test_v3_to_v4_adds_efficiency():
    old_config = {
        "config_version": 3,
        "battery": [{}, {"efficiency": None}, {"efficiency": 0.9}],
    }

    new_config = migrate_v3_to_v4(old_config)

    assert new_config["config_version"] == 4
    assert new_config["battery"] == [
        {"efficiency": 0.95},
        {"efficiency": 0.95},
        {"efficiency": 0.9},
    ]
    assert "efficiency" not in old_config["battery"][0]
```

### Switching from Required to Optional

Making a field omittable keeps existing explicit values valid. Check callers before making `None` a possible result.

```python
from pydantic import BaseModel, Field


class BatteryExample(BaseModel):
    # Before: efficiency: float = Field(description="Efficiency rating")
    efficiency: float | None = Field(default=None, description="Efficiency rating")
```

In Pydantic 2, the `| None` annotation permits null and the default permits omission. Use a numeric default when callers need a number even if the user leaves the field out.

---

## Modifying Default Values

### Safe Default Changes (Non-Breaking)

A new default affects every file that omits the field. For example, a new optional display preference can keep the existing appearance when omitted.

```python
from pydantic import BaseModel, Field


class GraphicsExample(BaseModel):
    show_grid_lines: bool = Field(
        default=True,
        description="Show grid lines on charts",
    )
```

### Breaking Default Changes

A different optimization interval affects existing files that rely on the V3 hourly default. The following examples show two ways to preserve that behavior.

#### Option 1: Keep the Old Default

```python
from typing import Literal

from pydantic import BaseModel, Field


class OptimizeExample(BaseModel):
    interval: Literal["1hour", "15min"] = Field(
        default="1hour",
        description="Optimization interval. Use 15min for quarter-hour calculations.",
    )
```

Set `optimize.interval: 15min` explicitly in an example for quarter-hour optimization.

#### Option 2: Materialize the Old Default During Migration

If a future V4 were to default to `15min`, carry forward the old effective value when migrating V3 files.

```python
# Alternate example for dao/prog/config/migrations/v3_to_v4.py
from copy import deepcopy


def migrate_v3_to_v4(old_config: dict) -> dict:
    new_config = deepcopy(old_config)
    new_config.setdefault("optimize", {}).setdefault("interval", "1hour")
    new_config["config_version"] = 4
    return new_config
```

---

## Extending an Existing Model

### Adding a New Optional Field

Add a defaulted field directly to the owning V3 model when omission preserves existing behavior. Check whether older versions share that class before changing it.

```python
# dao/prog/config/models/devices/battery.py, inside BatteryConfigV3
temperature_sensor: EntityId | None = Field(
    default=None,
    description="Home Assistant entity ID for the battery temperature sensor",
    json_schema_extra={"x-ui-widget-filter": "sensor"},
)
```

Test both omitted and explicit values. Run `python scripts/generate_docs.py` and commit the regenerated `SETTINGS.md` and `config_schema.json` with the model changes.

### Adding a New Required Field

**⚠️ BREAKING CHANGE** - Requires new version + migration (see [Making a Key Required](#switching-from-optional-to-required))

### Adding Validation

See the [Validators](#validators) section for `field_validator` (single field) and `model_validator` (cross-field) patterns.

### Adding Computed Fields

Use a normal property for derived values read only by Python callers. Use `@computed_field` when the derived value belongs in serialized output. The settings generator uses serialization mode, so review the generated schema and round-trip behavior before using a computed field on a persisted model.

```python
from pydantic import BaseModel, Field, computed_field


class BatteryExample(BaseModel):
    capacity: float = Field(gt=0, description="Capacity in kWh")

    @computed_field(description="Capacity in watt-hours")
    @property
    def capacity_wh(self) -> float:
        """Capacity in Watt-hours."""
        return self.capacity * 1000
```

---

## Validators

### Built-in Field constraints

**Prefer built-in constraints over custom validators whenever possible.** Built-in constraints are translated into schema keywords such as `minimum` and `maxLength`. The form can use those keywords. Describe custom rules in help text or a validation hint so users can see them before saving.

Before writing a custom validator, check whether a built-in `Field` constraint is enough:

| Constraint | Types | Meaning |
|---|---|---|
| `gt=x` / `ge=x` | numeric | greater than / greater than or equal to |
| `lt=x` / `le=x` | numeric | less than / less than or equal to |
| `multiple_of=x` | numeric | value must be a multiple of `x` |
| `min_length=n` / `max_length=n` | `str`, `list` | length bounds |
| `pattern="regex"` | `str` | value must match regex |

```python
capacity: float = Field(gt=0, le=1000, description="Capacity in kWh")
name: str = Field(min_length=1, max_length=50, description="Battery name")
```

Full reference: [Pydantic field constraints docs](https://docs.pydantic.dev/latest/concepts/fields/#field-constraints)

---

### `field_validator` — Single-field validation

Use `@field_validator` when a constraint applies to a **single field** and cannot be expressed with `Field(gt=, le=, ...)` alone.

- Must be a `@classmethod`
- Return the field value, optionally transformed, or raise `ValueError`.
- `mode='before'` receives the raw value. The default `mode='after'` receives the parsed value.

```python
from pydantic import BaseModel, Field, field_validator

class BatteryConfig(BaseModel):
    capacity: float = Field(gt=0, description="Capacity in kWh")

    @field_validator('capacity')
    @classmethod
    def validate_capacity(cls, v: float) -> float:
        if v > 1000:
            raise ValueError("Capacity > 1000 kWh is unreasonably large")
        return v  # return the (possibly transformed) value
```

### `model_validator` — Cross-field validation

Use `@model_validator` when a constraint involves **two or more fields**, or when you need to mutate the constructed model (e.g. prepend a sentinel entry to a list).

- `mode='after'` receives the constructed model as `self`. Return it after validation.
- `mode='before'` receives the raw input `dict`; useful for pre-processing before field parsing

```python
from pydantic import BaseModel, Field, model_validator
from typing import Literal

class HeatingEnabled(BaseModel):
    adjustment: Literal["on/off", "power", "heating curve"] = Field(
        default="power", description="Method used to control the heat pump"
    )
    stages: list[float] = Field(default_factory=list, description="Power stages in watts")

    @model_validator(mode='after')
    def validate_stages(self) -> 'HeatingEnabled':
        if len(self.stages) == 0 and self.adjustment in ('power', 'heating curve'):
            raise ValueError(f"At least one stage required when adjustment is '{self.adjustment}'")
        return self
```

### When to use which

| Situation | Use |
|-----------|-----|
| Validate or transform one field | `field_validator` |
| Constraint across two or more fields | `model_validator(mode='after')` |
| Pre-process raw input before field parsing | `model_validator(mode='before')` |
| Mutate a field (e.g. prepend a sentinel to a list) | `model_validator(mode='after')` |

> **Note on imports**: only import what you use — if only `model_validator` is needed, don't import `field_validator`.

---

## Working with EntityId

Use `EntityId` (defined in `dao/prog/config/models/base.py`) for **any field that holds a Home Assistant entity ID** — sensors, switches, input numbers, etc. Never type such fields as plain `str`.

`EntityId` subclasses `str` so it works everywhere a plain string is expected (f-strings, HA API calls) without any callsite changes.

### Why Use the Configuration Type?

A plain `str` field accepts any string, including typos like `"sensor_battery_soc"` (missing the dot). `EntityId` validates the `domain.object_id` format at parse time — bad configs fail loudly rather than silently producing wrong results at runtime.

The form recognizes the `EntityId` type and renders an entity picker. Use `x-ui-widget-filter` to narrow the suggestions by domain.

### Field Declaration

```python
from pydantic import BaseModel, Field

from dao.prog.config.models.base import EntityId

class BatteryConfig(BaseModel):
    entity_actual_level: EntityId | None = Field(
        default=None,
        description="HA sensor for current battery SOC (%)",
        json_schema_extra={
            "x-ui-widget-filter": "sensor",
        },
    )
    entity_switch: EntityId | None = Field(
        default=None,
        description="HA switch to control battery charge/discharge",
        json_schema_extra={
            "x-ui-widget-filter": "switch",
        },
    )
```

### Validation

`EntityId` accepts strings matching `domain.object_id` where the domain starts with a letter. Run the check through Pydantic validation, for example with `TypeAdapter`. Direct construction of the string subclass bypasses validation.

```python
from pydantic import TypeAdapter, ValidationError

from dao.prog.config.models.base import EntityId


adapter = TypeAdapter(EntityId)
assert adapter.validate_python("sensor.battery_soc") == "sensor.battery_soc"
assert adapter.validate_python("input_number.target") == "input_number.target"

for invalid in ("battery_soc", "0.45"):
    try:
        adapter.validate_python(invalid)
    except ValidationError:
        pass
    else:
        raise AssertionError(f"Expected validation to reject {invalid!r}")
```

---

## Working with Secrets (SecretStr)

Use `SecretStr` (defined in `dao/prog/config/models/base.py`) for **any field that holds a credential** — API tokens, database passwords, or long-lived access tokens. Never type such fields as plain `str`.

### Why Use the Configuration Type?

A plain `str` field accepts `"!secret key_name"` as a literal string — it is never looked up in `secrets.yaml`. `SecretStr` parses the `!secret` prefix and performs the lookup at runtime.

### Field Declaration

```python
from pydantic import BaseModel, Field

from dao.prog.config.models.base import SecretStr

class MyServiceConfig(BaseModel):
    model_config = {"extra": "allow"}

    api_key: SecretStr = Field(
        description="API key for My Service (use !secret for security)",
        json_schema_extra={
            "x-help": "Store in secrets.yaml. Use: !secret my_service_api_key",
        },
    )
    password: SecretStr | None = Field(
        default=None,
        description="Password (optional, use !secret)",
    )
```

Use `SecretStr` for both literals and references. In YAML, quote the reference such as `api_key: '!secret my_key'` and store the matching value in `secrets.yaml`.

| Config value | Stored string | `resolve()` returns |
|---|---|---|
| `"!secret my_key"` | `"!secret my_key"` | The value for `my_key`, or the key name if it is missing |
| `"plain_text_value"` | `"plain_text_value"` | The literal string |

Calls that require a credential can enforce stricter behavior. For example, `HomeAssistantConfigV3.resolve_connection()` detects a missing token secret and reports an error.

### Resolving at the Call Site

Call `.resolve(loader.secrets)` (or the appropriate `secrets` dict) wherever you need the actual value. Never store the resolved value long-term — always resolve on demand.

```python
# ✅ GOOD
api_key: str = config.my_service.api_key.resolve(loader.secrets)

# ❌ BAD - don't guard with isinstance; SecretStr always has resolve()
if isinstance(config.my_service.api_key, SecretStr):
    api_key = config.my_service.api_key.resolve(loader.secrets)
```

For `SecretStr | None` fields, check for `None` first:

```python
password: str | None = (
    config.my_service.password.resolve(loader.secrets)
    if config.my_service.password is not None
    else None
)
```

### Serialization

A model dump preserves the stored string. It includes literal credentials when the configuration supplies them directly. Resolve references on demand and avoid logging full dumps of real configurations.

---

## Working with Dynamic Values (FlexValue)

Use a `FlexValue` typed subclass for **any field that can be either a static/literal value or a live Home Assistant entity ID**. This allows users to hardcode a number in their config *or* point to a HA sensor that supplies the value at runtime.

### Typed subclasses

Always use a typed subclass rather than `FlexValue` directly. The subclass determines the type returned by `resolve()` without requiring a type argument at the call site:

| Class | Resolves to | Notes |
|---|---|---|
| `FlexFloat` | `float` | Numeric fields — SOC, power, temperature |
| `FlexInt` | `int` | Integer fields — percentages, counts. Float literals are truncated |
| `FlexBool` | `bool` | Boolean fields. HA states `"on"`, `"true"`, `"1"` all resolve to `True` |
| `FlexStr` | `str` | String fields — mode selectors, text sensors |
| `FlexEnum` | `str` | Like `FlexStr`, but validates literal values against an allowed set |

### How it works

`FlexValue` detects whether `value` looks like an entity ID (`domain.anything` pattern, domain starting with a letter). If so, `.resolve()` calls the provided HA state getter. Otherwise the stored literal is returned.

| Config value | Treated as | `resolve()` returns |
|---|---|---|
| `20` | Literal integer | `20` (cast to target type) |
| `0.5` | Literal float | `0.5` |
| `"sensor.battery_soc"` | HA entity ID | Live HA state, cast to target type |
| `"input_number.cooling_rate"` | HA entity ID | Live HA state, cast to target type |

**Note:** Numeric strings like `"0.45"` are *not* treated as entity IDs — the domain must start with a letter.

### Field Declaration

Do **not** use `float | FlexFloat` or bare `FlexValue`. Use just the typed subclass — bare literals are wrapped automatically via `parse_from_literal`.

```python
from pydantic import BaseModel, Field

from dao.prog.config.models.base import FlexFloat

class MyDeviceConfig(BaseModel):
    model_config = {"extra": "allow"}

    max_power: FlexFloat = Field(
        description="Max power in watts (can be HA entity)",
        json_schema_extra={
            "x-help": "Integer watts, or HA entity ID (e.g. sensor.inverter_max_power).",
            "x-unit": "W",
            "x-ui-widget-filter": "sensor,input_number",
        },
    )
    penalty: FlexFloat | None = Field(
        default=None,
        description="Penalty cost per unit (can be HA entity)",
    )
```

For fields with a sensible default, wrap the default in the typed subclass:

```python
    degree_days_factor: FlexFloat = Field(
        default=FlexFloat(value=1.0),
        description="Degree days factor (can be HA entity)",
    )
```

### Resolving at the Call Site

Pass a callable `(entity_id: str) -> str` as the only argument. In `DaBase` and `DaCalc`, a state getter can be `lambda eid: self.get_state(eid).state`. Define it once per method and reuse.

Note: Unlike the old API, **no type argument** is passed — the type is encoded in the subclass:

```python
ha_getter = lambda eid: self.get_state(eid).state

# Required field — type inferred from FlexFloat subclass
max_power: float = config.my_device.max_power.resolve(ha_getter)

# Optional field — guard for None first
penalty_field = config.my_device.penalty
penalty: float = penalty_field.resolve(ha_getter) if penalty_field is not None else 0.0
```

### FlexEnum — validated string choices

Use `FlexEnum` when a field has a fixed set of allowed values *or* a HA entity ID.
Declare the allowed values once in the field default. The default value is required to provide the allowed set for validation and documentation.

```python
from pydantic import Field

from dao.prog.config.models.base import DAOConfigBaseModel, FlexEnum

class OptimizeExample(DAOConfigBaseModel):
    strategy: FlexEnum = Field(
        default=FlexEnum(
            value="minimize cost",
            enum_values=["minimize cost", "minimize consumption"],
        ),
        description="Optimization strategy",
    )
```

Models that inherit from `DAOConfigBaseModel` can populate choices from the `FlexEnum` default or from explicit `x-enum-values` metadata. Verify that the containing model applies those choices to input and test how the runtime caller handles entity-backed values. In V3, the `optimize.strategy` form gets its choices from the field default.

### Testing

In tests where you know the value is literal, pass a no-op getter that asserts it is never called:

```python
from dao.prog.config.models.base import FlexFloat


def no_ha_calls(entity_id: str) -> str:
    raise AssertionError(f"Unexpected HA lookup: {entity_id}")


assert FlexFloat(value=1000).resolve(no_ha_calls) == 1000.0
assert FlexFloat(value="input_number.power_limit").resolve(lambda entity_id: "750") == 750.0
```

---

## Creating a New Model

### Step 1: Define the Model

Give each public field a description so the generator can document it.

```python
# dao/prog/config/models/heat_pump.py
from pydantic import BaseModel, Field

from dao.prog.config.models.base import EntityId

class HeatPumpConfig(BaseModel):
    """Heat pump configuration."""

    model_config = {"extra": "allow"}  # Preserve unknown keys

    # ✅ REQUIRED: All fields must have description
    name: str = Field(description="Heat pump name")
    cop: float = Field(
        default=3.0,
        ge=1.0,
        le=10.0,
        description="Coefficient of Performance (COP) rating"
    )
    max_power: float = Field(
        gt=0,
        description="Maximum power output in kW"
    )
    entity_id: EntityId = Field(
        description="Home Assistant entity ID for heat pump control"
    )

    # Optional features - still need descriptions!
    temperature_sensor: EntityId | None = Field(
        default=None,
        description="Optional temperature sensor entity ID for monitoring"
    )
```

**Documentation Validation**:
- Every field needs `Field(description="...")`
- Descriptions should be clear and meaningful
- Build will fail if any field lacks description
- Run `python scripts/generate_docs.py` to validate locally

### Step 2: Add to Root Configuration

For this example, add the import and field to [ConfigurationV3](versions/v3.py). The optional section can be omitted from existing files.

```python
# Add the import in dao/prog/config/versions/v3.py
from ..models.heat_pump import HeatPumpConfig
```

```python
# Add the field inside ConfigurationV3
heat_pump: list[HeatPumpConfig] | None = Field(
    default=None,
    description="Heat pump configurations",
)
```

Wire the new section into its consumer and check how the configuration form presents it.

### Step 3: Add Tests

```python
# dao/tests/config/test_heat_pump.py
import pytest
from pydantic import ValidationError

from dao.prog.config.models.heat_pump import HeatPumpConfig

def test_heat_pump_basic():
    hp = HeatPumpConfig(
        name="Main HP",
        cop=3.5,
        max_power=5.0,
        entity_id="climate.heat_pump"
    )
    assert hp.name == "Main HP"
    assert hp.cop == 3.5

def test_heat_pump_cop_validation():
    with pytest.raises(ValidationError) as error:
        HeatPumpConfig(
            name="Bad HP",
            cop=0.5,  # Invalid COP
            max_power=5.0,
            entity_id="climate.heat_pump"
        )
    assert error.value.errors()[0]["loc"] == ("cop",)
    assert error.value.errors()[0]["type"] == "greater_than_equal"
```

### Step 4: Regenerate Documentation

Run the generator locally and commit the generated files with your model change.

```bash
python scripts/generate_docs.py
git diff -- SETTINGS.md config_schema.json
```

The JSON schema includes constraints and model metadata. The settings reference uses it to list field types, required status, defaults, descriptions, and model help. The [CI workflow](../../../.github/workflows/check-model-docs.yml) regenerates both files to check for drift and can comment on a pull request when the checked-in files are out of date.

---

## Migration Workflows

### Creating a New Version

Start with the current V3 model. The V4 filenames and symbols below illustrate a future change.

1. Add `dao/prog/config/versions/v4.py` with a root model for the new version. Keep V3 and its compatibility behavior available.

   ```python
   from typing import Literal

   from ..models.base import DAOConfigBaseModel


   class ConfigurationV4(DAOConfigBaseModel):
       config_version: Literal[4] = 4
       # Declare the remaining fields and version-specific behavior here.
   ```

2. Apply the schema changes. If a nested model is shared across versions, give the new version its own subclass or model when changing behavior needed by an older version.
3. Add a migration for the adjacent version pair. Start with `migrate_v3_to_v4()` in the [required field example](#step-2-create-migration-for-existing-files). Transform a copy, preserve explicit user choices where possible, and set the target `config_version`.
4. Register the new entry in [migrations/migrator.py](migrations/migrator.py), alongside the existing chain.

   ```python
   from .v3_to_v4 import migrate_v3_to_v4

   MIGRATIONS = {
       (-1, 0): migrate_unversioned_to_v0,
       (0, 1): migrate_v0_to_v1,
       (1, 2): migrate_v1_to_v2,
       (2, 3): migrate_v2_to_v3,
       (3, 4): migrate_v3_to_v4,
   }
   ```

5. Register the model in [loader.py](loader.py). `CURRENT_VERSION` comes from the registry.

   ```python
   from .versions.v4 import ConfigurationV4

   VERSION_MODELS = {
       0: ConfigurationV0,
       1: ConfigurationV1,
       2: ConfigurationV2,
       3: ConfigurationV3,
       4: ConfigurationV4,
   }
   CURRENT_VERSION = max(VERSION_MODELS)
   ```

6. Update version-specific loading and normalization, the startup check, the dashboard readers and form, the schema generator, and the starter and example YAML files. Today these paths use V3 explicitly.
7. Test the direct upgrade from the previous version, the full migration chain, and the saved file. Run the new root model against the migrated result and check that reload produces the expected values. Test backups and unchanged source files on validation failures.

### Backward Compatibility Promise

Older files use the migration chain automatically when loaded by `ConfigurationLoader`. Preserve the meaning of supported settings during migration. The loader backs up the source and reports validation errors when migration cannot produce a valid configuration.

A direct test can cover a real transformation without writing files.

```python
from dao.prog.config.migrations.v2_to_v3 import migrate_v2_to_v3
from dao.prog.config.versions.v3 import ConfigurationV3


def test_v2_to_v3_moves_location():
    old_config = {
        "config_version": 2,
        "time_zone": "Europe/Amsterdam",
        "country": "NL",
        "prices": {"tariffs": [{"from": "2025-01-01"}]},
    }

    migrated = migrate_v2_to_v3(old_config)
    config = ConfigurationV3.model_validate(migrated)

    assert config.config_version == 3
    assert config.dao.time_zone == "Europe/Amsterdam"
    assert config.dao.country == "NL"
    assert old_config["time_zone"] == "Europe/Amsterdam"
```

---

## Testing Requirements

### Model Tests

Test valid input, invalid input, defaults, and any extra-field behavior the model promises. This example uses a V3 battery with only its required settings.

```python
import pytest
from pydantic import ValidationError

from dao.prog.config.models.devices.battery import BatteryConfigV3


@pytest.fixture
def battery_options():
    stages = [{"power": 0, "efficiency": 1}, {"power": 1000, "efficiency": 0.95}]
    return {
        "name": "Test Battery",
        "capacity": 10.0,
        "entity_actual_level": "sensor.battery_soc",
        "charge_stages": stages,
        "discharge_stages": stages,
        "dc_to_bat_efficiency": 0.95,
        "bat_to_dc_efficiency": 0.95,
        "cycle_cost": 0.05,
    }


def test_battery_basic(battery_options):
    battery = BatteryConfigV3.model_validate(battery_options)
    assert battery.name == "Test Battery"
    assert battery.capacity == 10.0


def test_battery_validation(battery_options):
    battery_options["capacity"] = -5.0
    with pytest.raises(ValidationError, match="capacity"):
        BatteryConfigV3.model_validate(battery_options)


def test_battery_optional_fields(battery_options):
    battery = BatteryConfigV3.model_validate(battery_options)
    assert battery.reduced_hours == []


def test_battery_extra_fields_preserved(battery_options):
    battery_options["custom_field"] = "custom_value"
    battery = BatteryConfigV3.model_validate(battery_options)
    assert battery.model_extra["custom_field"] == "custom_value"
```

### Integration Tests

Copy the bundled configuration to a temporary directory when testing the startup loader. Loading can create a backup or rewrite the file if it needs migration.

```python
from pathlib import Path
from shutil import copyfile

from dao.prog.config.loader import ConfigurationLoader
from dao.prog.config.versions.v3 import ConfigurationV3


def test_load_example_config(tmp_path):
    options = tmp_path / "options.yaml"
    copyfile(Path("dao/data/options_example.yaml"), options)
    config = ConfigurationLoader(options).load_and_validate()

    assert isinstance(config, ConfigurationV3)
    assert config.config_version == 3
    assert config.battery
```

### Migration Tests

Use the registry to exercise the full chain. Assert the migrated value as well as the version.

```python
from dao.prog.config.loader import CURRENT_VERSION
from dao.prog.config.migrations.migrator import migrate_config
from dao.prog.config.versions.v3 import ConfigurationV3


def test_all_migrations():
    old_config = {
        "database da": {"engine": "sqlite"},
        "prices": {"tariffs": [{"from": "2025-01-01"}]},
    }

    result = migrate_config(old_config, target_version=CURRENT_VERSION)
    config = ConfigurationV3.model_validate(result)

    assert config.config_version == CURRENT_VERSION
    assert config.dao.db.engine == "sqlite"
```

### Running the Tests

Run the focused suite from the repository root in the [development environment](../../../DEVELOP.md).

```bash
python -m pytest -c pytest-dev.ini dao/tests/config dao/tests/webserver/test_config_ui.py
```

The [configuration tests](../../tests/config/) include model, migration, and round-trip examples. Run the [dashboard configuration tests](../../tests/webserver/test_config_ui.py) for changes to form rendering, submission, and saved YAML.

---

## Common Pitfalls

### 1. Losing Unknown Fields

Pydantic's default extra-field policy ignores unknown keys. Where the configuration model supports extensions, preserve them with `extra="allow"`. Follow the owning model's policy. For example, the root model allows extra values, while `BatteryPowerWindow` rejects invalid keys.

```python
from pydantic import BaseModel, ConfigDict, Field


class BatteryExample(BaseModel):
    model_config = ConfigDict(extra="allow")

    name: str = Field(description="Battery name")
    capacity: float = Field(gt=0, description="Battery capacity in kWh")
```

### 2. Making Fields Required Without Migration

Check whether existing configuration files provide the field. Supply a compatible default if omission should remain valid. If the new schema requires an explicit value, supply it in a [migration](#switching-from-optional-to-required).

```python
from pydantic import BaseModel, Field


class BatteryExample(BaseModel):
    efficiency: float = Field(
        default=0.95, ge=0.0, le=1.0, description="Battery efficiency rating"
    )
```

### 3. Changing Field Types Without Migration

Changing a type can invalidate older inputs. Normalize legacy input before validation when the accepted formats have a clear conversion. V3's battery-hour conversion is one example. The following example illustrates a small single-field conversion.

```python
from typing import Literal

from pydantic import BaseModel, Field, field_validator


class OptimizeExample(BaseModel):
    interval: Literal["1hour", "15min"] = Field(
        default="1hour",
        description="Optimization interval",
    )

    @field_validator("interval", mode="before")
    @classmethod
    def normalize_legacy_interval(cls, value):
        if type(value) is int:
            return {60: "1hour", 15: "15min"}.get(value, value)
        return value
```

### 4. Using Collection Defaults

Use `default_factory` for mutable collections and nested models. It makes per-instance construction explicit. Pydantic also copies ordinary unhashable defaults such as lists.

```python
from pydantic import BaseModel, Field

from dao.prog.config.models.devices.battery import BatteryConfigV3


class ConfigurationExample(BaseModel):
    battery: list[BatteryConfigV3] = Field(
        default_factory=list,
        description="Battery configurations",
    )
```

### 5. Forgetting to Register a New Version

Adding a version module alone leaves `CURRENT_VERSION` at the highest existing registry entry. Register the root model in `VERSION_MODELS` and the adjacent step in `MIGRATIONS`. See [Creating a New Version](#creating-a-new-version) for the version-specific entry points.

---

## Summary Checklist

### Adding Optional or Defaulted Field

- [ ] Add the field with a description and a compatible default.
- [ ] Add tests for new field
- [ ] Regenerate docs: `python scripts/generate_docs.py`
- [ ] Check that omission preserves the behavior of existing files.

### Adding Truly Required Field (no default)

- [ ] Create new version (vN+1)
- [ ] Add field WITHOUT default: `field: Type = Field(description="...")`
- [ ] Create migration to add field to old configs
- [ ] Register the new model in `VERSION_MODELS` and check version-specific readers.
- [ ] Register migration in `migrations/migrator.py`
- [ ] Add migration tests
- [ ] Regenerate docs: `python scripts/generate_docs.py`

### Changing Defaults

- [ ] Assess if breaking or non-breaking
- [ ] Use a new version and migration when existing files would otherwise change meaning.
- [ ] Update Field description if needed
- [ ] Test both old and new configs
- [ ] Regenerate docs: `python scripts/generate_docs.py`

### Creating New Model

- [ ] Create model file in `dao/prog/config/models/`
- [ ] Add comprehensive docstring to the model class
- [ ] Add Field descriptions for all fields
- [ ] Set `model_config = {"extra": "allow"}` if needed
- [ ] Add to the owning model, such as the root `ConfigurationV3`, and wire up the consumer.
- [ ] Write comprehensive tests
- [ ] Regenerate docs: `python scripts/generate_docs.py`

---

## Automated Documentation

Developers generate `SETTINGS.md` and `config_schema.json` locally by running:

```bash
python scripts/generate_docs.py
git diff SETTINGS.md config_schema.json
```

Update descriptions and help text in the models and commit the regenerated files. The [Check Model Documentation workflow](../../../.github/workflows/check-model-docs.yml) fails if regeneration produces a diff.

---

See the [repository developer guide](../../../DEVELOP.md) for environment setup and the wider test suite.
