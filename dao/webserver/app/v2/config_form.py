"""Build and parse the server-rendered v2 configuration form."""

from __future__ import annotations

import json
import types
from collections import defaultdict
from datetime import date, datetime
from enum import Enum
from typing import Annotated, Any, Literal, Union, get_args, get_origin

import yaml
from jinja2.utils import htmlsafe_json_dumps
from pydantic import BaseModel

from dao.prog.config.models.base import EntityId, FlexEnum, FlexValue
from dao.prog.config.models.database import DatabaseConfig, HADatabaseConfig
from dao.prog.config.models.historical_measurement import (
    GridPhaseHistory,
    HistoricalMeasurement,
)
from dao.prog.config.models.phase import GridPhaseLimits, PhaseConnection

_UI_GROUP_ALIASES = {
    "Energy": "Grid",
    "Reporting": "Reporting & Stats",
    "Weather": "Meteo",
}
_UI_GROUP_ORDER = [
    "Home Assistant",
    "DAO",
    "Grid",
    "Pricing",
    "Meteo",
    "Baseload",
    "Optimization",
    "Batteries",
    "Solar Panels",
    "Boiler",
    "Heating",
    "EV",
    "Machines",
    "Reporting & Stats",
    "Scheduler",
]

# Setup order is UI-only: model declaration order and saved configuration stay
# independent. Unlisted fields retain their model order after the listed ones.
_MODEL_FIELD_ORDER = {
    "BoilerEnabled": ("boiler_present", "entity_actual_temp", "entity_setpoint", "entity_hysterese", "heating_allowed_below", "volume", "cooling_rate", "boiler_heated_by_heatpump", "cop", "elec_power", "entity_enabled", "activate_service", "activate_entity", "switch_entity", "entity_instant_start"),
    "HeatingEnabled": ("heater_present", "entity_hp_enabled", "adjustment", "entity_hp_switch", "entity_adjust_heating_curve", "adjustment_factor", "stages", "cop_temperature_curve", "min_run_length", "degree_days_base_temperature", "degree_days_factor", "entity_avg_outside_temp", "entity_hp_heat_demand", "entity_heat_produced", "entity_hp_power", "entity_hp_cop"),
    "EVConfig": ("name", "capacity", "entity_position", "entity_actual_level", "entity_plugged_in", "charge_three_phase", "charge_switch", "entity_set_charging_ampere", "charge_stages", "entity_instant_start", "entity_instant_level", "charge_scheduler", "entity_stop_charging", "entity_charging_schedule", "switch_cost", "low_soc_cost"),
    "BatteryConfig": ("name", "capacity", "entity_actual_level", "lower_limit", "upper_limit", "optimal_lower_level", "penalty_low_soc", "entity_min_soc_end_opt", "entity_max_soc_end_opt", "charge_stages", "discharge_stages", "minimum_power", "reduce_power_low_soc", "reduce_power_high_soc", "reduced_hours", "dc_to_bat_max_power", "dc_to_bat_efficiency", "bat_to_dc_max_power", "bat_to_dc_efficiency", "cycle_cost", "entity_set_power_feedin", "entity_set_operating_mode", "entity_set_operating_mode_on", "entity_set_operating_mode_off", "entity_stop_inverter", "entity_from_battery", "entity_from_pv", "entity_from_ac", "entity_calculated_soc", "entity_battery_next_action", "solar"),
    "SolarConfig": ("name", "capacity", "max_power", "tilt", "azimuth", "yield_factor", "strings", "entity_pv_switch", "entities_sensors", "ml_prediction", "ml_training_start_date"),
    "SolarString": ("tilt", "azimuth", "capacity", "max_power", "yield_factor"),
    "MachineConfig": ("name", "entity_selected_program", "programs", "entity_start_window", "entity_end_window", "entity_calculated_start", "entity_calculated_end", "entity_instant_start"),
    "PricingConfig": ("source_day_ahead", "entsoe_api_key", "ha_epex_spot", "tariffs", "last_invoice", "tax_refund", "prediction"),
    "PricePrediction": ("source", "extension", "api", "api_key"),
    "ReportConfig": ("entities_grid_consumption", "entities_grid_production", "entities_solar_production_ac", "entities_solar_production_dc", "entities_battery_consumption", "entities_battery_production", "entities_ev_consumption", "entities_wp_consumption", "entities_boiler_consumption", "entities_machine_consumption", "co2_intensity_sensor", "sensors"),
}
_MODEL_FIELD_ORDER["BatteryConfigV3"] = _MODEL_FIELD_ORDER["BatteryConfig"]


def _ordered_fields(model_name: str, fields: dict) -> list:
    priority = {name: index for index, name in enumerate(_MODEL_FIELD_ORDER.get(model_name, ()))}
    return sorted(fields, key=lambda name: priority.get(name, len(priority)))


def _order_model_schema(schema: dict, model_name: str) -> dict:
    def reorder(node: dict, name: str) -> None:
        properties = node.get("properties")
        if isinstance(properties, dict):
            node["properties"] = {key: properties[key] for key in _ordered_fields(name, properties)}

    reorder(schema, model_name)
    for name, definition in schema.get("$defs", {}).items():
        reorder(definition, name)
    return schema

_V3_ROOT_GROUPS = {
    "homeassistant": "Home Assistant",
    "dao": "DAO",
    "baseload": "Baseload",
    "meteo": "Meteo",
    "weather": "Meteo",
    "optimize": "Optimization",
    "grid": "Grid",
    "battery": "Batteries",
    "solar": "Solar Panels",
    "boiler": "Boiler",
    "heating": "Heating",
    "electric_vehicle": "EV",
    "chargers": "EV",
    "charger_groups": "EV",
    "machines": "Machines",
    "report": "Reporting & Stats",
    "scheduler": "Scheduler",
}


def _ui_group(name: str) -> str:
    """Map model-level groups to the main configuration sections."""
    return _UI_GROUP_ALIASES.get(name, name)


def _unwrap_optional(annotation: Any) -> tuple[Any, bool]:
    """Return the non-None type and whether None is an allowed value."""
    if get_origin(annotation) is Annotated:
        inner, opt = _unwrap_optional(get_args(annotation)[0])
        return inner, opt
    origin = get_origin(annotation)
    if origin in (Union, types.UnionType):
        candidates = [part for part in get_args(annotation) if part is not type(None)]
        if len(candidates) == 1:
            return _unwrap_optional(candidates[0])[0], True
        if len(candidates) < len(get_args(annotation)):
            return Union[tuple(candidates)], True  # noqa: UP007
    return annotation, False


def _is_model(annotation: Any) -> bool:
    try:
        return isinstance(annotation, type) and issubclass(annotation, BaseModel)
    except TypeError:
        return False


def _is_entity_id(annotation: Any) -> bool:
    """Recognize the dedicated HA entity type after optional types are unwrapped."""
    if get_origin(annotation) is Annotated:
        for meta in getattr(annotation, "__metadata__", ()):
            if (
                hasattr(meta, "json_schema_extra")
                and isinstance(meta.json_schema_extra, dict)
                and meta.json_schema_extra.get("x-ui-widget") == "entity-picker"
            ):
                return True
    try:
        return isinstance(annotation, type) and issubclass(annotation, EntityId)
    except TypeError:
        return False


def _json_value(value: Any) -> Any:
    """Convert Pydantic defaults and date-like values to JSON-compatible values."""
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json", by_alias=True)
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    return value


def _field_value(name: str, field: Any, values: dict[str, Any]) -> tuple[Any, bool]:
    """Read a value by name or alias and record whether it was supplied."""
    alias = field.alias or field.serialization_alias or field.validation_alias
    keys = (name, alias.replace(" ", "_"), alias) if isinstance(alias, str) else (name,)
    for key in keys:
        if key in values:
            value = values[key]
            return (value.model_dump(mode="json") if isinstance(value, BaseModel) else value), True

    default = field.get_default(call_default_factory=True)
    if isinstance(default, BaseModel):
        return default.model_dump(mode="json"), False
    annotation, _ = _unwrap_optional(field.annotation)
    if _is_model(annotation) and not issubclass(annotation, FlexValue):
        return {}, False
    if field.is_required():
        return None, False
    return _json_value(default), False


def _database_placeholder(
    model: type[DatabaseConfig] | type[HADatabaseConfig],
    name: str,
    values: dict[str, Any],
    path: tuple[str, ...],
) -> tuple[str, dict[str, Any] | None]:
    by_engine = model.defaults_by_field.get(name)
    if not by_engine:
        return "[Not set]", None

    engine, _ = _field_value("engine", model.model_fields["engine"], values)
    needs_empty = model.default_requires_empty.get(name)
    default = by_engine.get(engine) if isinstance(engine, str) else None
    if needs_empty and values.get(needs_empty) not in (None, ""):
        default = None
    return (
        f"[Not set, defaults to:] {default}" if default is not None else "[Not set]",
        {
            "by_engine": by_engine,
            "engine_path": path + ("engine",),
            "requires_empty": path + (needs_empty,) if needs_empty else None,
        },
    )


def _default_text(value: Any) -> str | None:
    if isinstance(value, (str, int, float)):
        return str(value) if value != "" else "Empty"
    return None


def _default_option(choices: list[Any], optional: bool) -> str:
    values = {str(_json_value(choice)) for choice in choices}
    option = "default" if optional else ""
    while option in values:
        option += "_"
    return option


def _kind(annotation: Any) -> tuple[str, list[Any]]:
    """Map a model annotation to a small set of HTML control types."""
    annotation, _ = _unwrap_optional(annotation)
    origin = get_origin(annotation)
    if origin in (Union, types.UnionType) and any(
        get_origin(branch) in (list, dict, tuple, set) for branch in get_args(annotation)
    ):
        return "json", []
    if origin is Literal:
        if all(type(value) is bool for value in get_args(annotation)):
            return "boolean", []
        return "choice", list(get_args(annotation))
    try:
        if isinstance(annotation, type) and issubclass(annotation, Enum):
            return "choice", [choice.value for choice in annotation]
    except TypeError:
        pass
    if annotation is bool:
        return "boolean", []
    if annotation in (int, float):
        return "number", []
    if annotation is date:
        return "date", []
    if annotation is datetime:
        return "datetime", []
    if _is_model(annotation):
        return "json", []
    if origin is dict and len(get_args(annotation)) == 2:
        key_type, value_type = get_args(annotation)
        if key_type is str and value_type in (int, float):
            return "date_dict", []
    if (
        origin is list
        and get_args(annotation)
        and _is_model(get_args(annotation)[0])
    ):
        return "model_list", []
    if origin in (list, dict, tuple, set) or annotation in (list, dict, tuple, set):
        return "json", []
    return "text", []


def _model_ui_metadata(model: type[BaseModel]) -> dict[str, Any]:
    extra = model.model_config.get("json_schema_extra")
    return extra if isinstance(extra, dict) else {}


def _rule_for(field_extra: dict[str, Any], parent_python_path: tuple[str, ...]) -> dict[str, Any] | None:
    """Expand a model-relative x-ui-rules scope to this form's full field path."""
    rule = field_extra.get("x-ui-rules")
    if not isinstance(rule, dict):
        return None
    condition = rule.get("condition", {})
    scope = condition.get("scope") if isinstance(condition, dict) else None
    if not isinstance(scope, str) or not scope.startswith("#/properties/"):
        return None
    scope_path = tuple(
        part
        for part in scope.removeprefix("#/properties/").split("/properties/")
        if part
    )
    return {
        "effect": rule.get("effect", "SHOW"),
        "scope": parent_python_path + scope_path,
        "schema": condition.get("schema", {}),
    }


def _collect_fields(
    model: type[BaseModel],
    values: dict[str, Any],
    *,
    path: tuple[Any, ...] = (),
    python_path: tuple[str, ...] = (),
    inherited_group: str = "General",
    root_group: str | None = None,
    from_default: bool = False,
    subsection_help: str | None = None,
    section_help: str | None = None,
) -> list[dict[str, Any]]:
    """Flatten nested model fields while keeping JSON containers intact."""
    fields: list[dict[str, Any]] = []
    model_meta = _model_ui_metadata(model)
    model_group = _ui_group(model_meta.get("x-ui-group", inherited_group))
    database_model = model if issubclass(model, (DatabaseConfig, HADatabaseConfig)) else None
    if database_model and from_default:
        # A parent model's default factory can already have filled these fields.
        values = {}

    for name in _ordered_fields(model.__name__, model.model_fields):
        field = model.model_fields[name]
        if name == "config_version":
            continue  # Version is managed by the migration layer.

        value, supplied = _field_value(name, field, values)
        annotation, optional = _unwrap_optional(field.annotation)
        extra = field.json_schema_extra if isinstance(field.json_schema_extra, dict) else {}
        if get_origin(field.annotation) is Annotated:
            for meta in getattr(field.annotation, "__metadata__", ()):
                if hasattr(meta, "json_schema_extra") and isinstance(meta.json_schema_extra, dict):
                    extra = {**meta.json_schema_extra, **extra}
        nested_group = root_group or _ui_group(extra.get("x-ui-group", model_group))
        if not path:
            nested_group = _V3_ROOT_GROUPS.get(name, nested_group)
        group_order = model_meta.get("x-order", 999)
        item_schema = None
        table_model_list = False

        if (
            get_origin(annotation) is list
            and get_args(annotation)
            and _is_model(get_args(annotation)[0])
        ):
            item_model = get_args(annotation)[0]
            item_meta = _model_ui_metadata(item_model)
            nested_group = root_group or (_V3_ROOT_GROUPS.get(name) if not path else None) or _ui_group(item_meta.get("x-ui-group", nested_group))
            group_order = item_meta.get("x-order", group_order)
            item_schema = _order_model_schema(item_model.model_json_schema(by_alias=False), item_model.__name__)
            properties = item_schema.get("properties", {})
            table_model_list = 0 < len(properties) <= 3 and all(
                prop.get("type") in {"string", "number", "integer", "boolean"}
                for prop in properties.values()
            )

        target_model = annotation
        if get_origin(annotation) in (Union, types.UnionType):
            branches = [arg for arg in get_args(annotation) if arg not in (type(None), None)]
            if branches and all(_is_model(b) for b in branches):
                active_branch = branches[0]
                # Keep the enabled boiler fields editable while it is off, so
                # it can be configured and enabled in the same submission.
                if isinstance(value, dict) and path + (name,) != ("boiler",):
                    for b in branches:
                        disc_key = next((k for k, f in b.model_fields.items() if getattr(f.annotation, "__args__", ()) == (True,) or f.annotation is Literal[True]), None)
                        if disc_key and (value.get(disc_key) is True or value.get(disc_key.replace("_", " ")) is True):
                            active_branch = b
                            break
                target_model = active_branch

        # Keep optional phase settings together. Flattening creates invalid
        # empty measurements and phase lists on an unchanged form submission.
        phase_object = optional and annotation in (
            GridPhaseHistory, GridPhaseLimits, HistoricalMeasurement, PhaseConnection,
        )
        if phase_object and not supplied:
            value = None
        if not phase_object and _is_model(target_model) and not issubclass(target_model, FlexValue):
            model_values = value if isinstance(value, dict) else {}
            if path + (name,) == ("boiler",) and value is None:
                model_values = {"boiler_present": False}
            model_help = extra.get("x-help") or _model_ui_metadata(target_model).get("x-help")
            fields.extend(
                _collect_fields(
                    target_model,
                    model_values,
                    path=path + (name,),
                    python_path=python_path + (name,),
                    inherited_group=nested_group,
                    root_group=root_group or (_V3_ROOT_GROUPS.get(name) if not path else None),
                    from_default=from_default or not supplied,
                    subsection_help=model_help,
                    section_help=section_help if path else model_help,
                )
            )
            continue

        kind, choices = _kind(field.annotation)
        if path == ("report",) and name.startswith("entities_") and get_origin(annotation) is list:
            kind = "entity_list"
        if path == ("report",) and name == "co2_intensity_sensor":
            kind = "text"
            co2_existing = value if isinstance(value, list) and len(value) > 1 else []
            if isinstance(value, list):
                co2_multiple = len(value) > 1
                value = value[0] if len(value) == 1 else None
            else:
                co2_multiple = False
        else:
            co2_multiple = False
            co2_existing = []
        if path + (name,) == ("baseload", "fixed"):
            kind = "hourly_baseload"
        if extra.get("x-ui-widget") == "schedule-table":
            kind = "schedule_list"
        if _is_model(annotation) and issubclass(annotation, FlexValue):
            kind = "flex"
            if issubclass(annotation, FlexEnum):
                default = field.get_default(call_default_factory=True)
                choices = extra.get("x-enum-values") or getattr(default, "enum_values", None) or []
        if value is not None and isinstance(value, (BaseModel, date, datetime)):
            value = _json_value(value)

        omit_if_empty = phase_object
        placeholder = extra.get("x-placeholder")
        placeholder_rule = None
        configured = supplied and not from_default
        default = None
        if kind in ("text", "number", "flex", "choice"):
            default = _json_value(field.get_default(call_default_factory=not field.default_factory_takes_validated_data))
        default_text = _default_text(default)
        default_option = None
        use_default_option = False
        blank_numeric = value == "" and (
            kind == "number"
            or (kind == "flex" and getattr(annotation, "_resolve_type", None) in (int, float))
        )
        if database_model and optional and not field.is_required() and kind in ("text", "number"):
            omit_if_empty = True
            placeholder, placeholder_rule = _database_placeholder(database_model, name, values, python_path)
        elif kind in ("choice", "flex") and any(default == _json_value(choice) for choice in choices):
            default_option = _default_option(choices, optional)
            use_default_option = value is None or (not configured and value == default)
        elif (
            kind in ("text", "number", "flex")
            and not choices
            and (not (optional and configured) or blank_numeric)
            and type(default) in (str, int, float)
            and value is not None
            and (value != "" or default == "" or blank_numeric)
        ):
            placeholder = placeholder or f"[Not set, defaults to:] {default_text}"
            omit_if_empty = True
            # Keep any value that differs from the field default, including defaults
            # supplied by a parent model's factory.
            if not configured and value == default:
                value = None

        constraints = {}
        for metadata in field.metadata:
            for constraint in ("ge", "le", "gt", "lt", "multiple_of", "min_length"):
                bound = getattr(metadata, constraint, None)
                if bound is not None:
                    constraints[constraint] = bound
        for constraint in ("ge", "le", "gt", "lt", "multiple_of"):
            if f"x-{constraint}" in extra:
                constraints[constraint] = extra[f"x-{constraint}"]

        label_source = field.alias if isinstance(field.alias, str) else name
        label = label_source.replace("_", " ").replace("-", " ").strip().capitalize()
        subsection = " / ".join(
            "Database" if part == "db" else part.replace("_", " ").capitalize()
            for part in path[1:]
        )
        list_help = (
            extra.get("x-help") or (item_schema or {}).get("x-help")
            if kind == "model_list" else None
        )
        fields.append(
            {
                "name": name,
                "label": label,
                "subsection": subsection,
                "subsection_help": subsection_help,
                "section_help": section_help if path else list_help,
                "list_help": list_help,
                "path": path + (name,),
                "path_key": json.dumps(path + (name,), ensure_ascii=False),
                "python_path": json.dumps(python_path + (name,), ensure_ascii=False, separators=(",", ":")),
                "kind": kind,
                "flex_type": getattr(getattr(annotation, "_resolve_type", None), "__name__", ""),
                "flex_is_entity": FlexValue.is_entity_id(value) if kind == "flex" else False,
                "co2_multiple": co2_multiple,
                "co2_existing": co2_existing,
                "item_schema": item_schema,
                "table_model_list": table_model_list,
                "item_schema_json": htmlsafe_json_dumps(item_schema, sort_keys=False),
                "choices": choices,
                "required": field.is_required(),
                "optional": optional,
                "optional_object": optional and get_origin(annotation) is dict,
                "value": value,
                "value_json": json.dumps(value, indent=2, ensure_ascii=False) if value is not None else "",
                "help": extra.get("x-help") or field.description,
                "description": field.description,
                "unit": extra.get("x-unit"),
                "stepsize": extra.get("x-ui-step"),
                "hint": extra.get("x-validation-hint"),
                "placeholder": placeholder,
                "placeholder_rule": placeholder_rule,
                "omit_if_empty": omit_if_empty,
                "default_option": default_option,
                "default_text": default_text,
                "default_value": default if default_option is not None else None,
                "use_default_option": use_default_option,
                "constraints": constraints,
                "widget_filter": extra.get("x-ui-widget-filter", ""),
                "entity_picker": bool(
                    extra.get("x-ui-widget-filter")
                    or _is_entity_id(annotation)
                    or kind == "flex"
                ),
                "docs_url": extra.get("x-docs-url"),
                "group": nested_group,
                "group_order": group_order,
                "order": extra.get("x-order", 999),
                "rule": _rule_for(extra, python_path),
                "annotation": annotation,
                "summary": _field_summary(value),
            }
        )
    return fields


def _field_summary(value: Any) -> str:
    """Return a compact read-only value for accordion overviews."""
    if value is None:
        return "Not set"
    if isinstance(value, bool):
        return "True" if value else "False"
    if isinstance(value, (list, dict)):
        count = len(value)
        return f"{count} configured" if isinstance(value, list) else f"{count} entries"
    if isinstance(value, (BaseModel, date, datetime)):
        value = _json_value(value)
    text = str(value)
    return text if len(text) <= 100 else text[:97] + "..."


def build_form_sections(model: type[BaseModel], values: dict[str, Any]) -> list[dict[str, Any]]:
    """Return ordered UI groups from Pydantic field and model metadata."""
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for field in _collect_fields(model, values):
        grouped[field["group"]].append(field)

    sections = [
        {"name": group, "fields": fields}
        for group, fields in sorted(
            grouped.items(),
            key=lambda item:  _UI_GROUP_ORDER.index(item[0]) if item[0] in _UI_GROUP_ORDER else len(_UI_GROUP_ORDER)+1
        )
    ]
    for group_index, section in enumerate(sections):
        section["id"] = f"config-group-{group_index}"
        section["help"] = "\n\n".join(dict.fromkeys(
            field["section_help"] for field in section["fields"] if field["section_help"]
        ))
        section["modal_id"] = f"config-group-modal-{group_index}"
        section["has_schedules"] = any(
            field["kind"] == "schedule_list" for field in section["fields"]
        )
        section["has_modal_fields"] = any(
            field["kind"] not in {"model_list", "schedule_list"}
            for field in section["fields"]
        )
        for field_index, field in enumerate(section["fields"]):
            field["id"] = f"config-{group_index}-{field_index}"
            field["step"] = "1" if field["annotation"] is int else "any"
    return sections


def _parse_value(raw: str, field: dict[str, Any]) -> Any:
    """Convert one submitted control value; Pydantic handles final validation."""
    if field["kind"] in {"json", "entity_list", "model_list", "schedule_list"}:
        stripped = raw.strip()
        if not stripped:
            if field["optional"]:
                return None
            return {} if get_origin(field.get("annotation")) is dict else []
        if stripped.lower() in {"null", "none"} and field["optional"]:
            return None
        try:
            return json.loads(raw)
        except Exception:
            try:
                return yaml.safe_load(raw)
            except Exception:
                return json.loads(raw)
    if field["kind"] == "boolean":
        if not raw and field["optional"]:
            return None
        if raw.lower() in {"true", "false"}:
            return raw.lower() == "true"
        if raw in {"on", "1"}:
            return True
        if raw in {"off", "0"}:
            return False
        if field["entity_picker"]:
            return raw
        return False
    if field["kind"] == "choice":
        if all(isinstance(c, bool) for c in field["choices"]):
            if raw.lower() in {"true", "false"}:
                return raw.lower() == "true"
            if raw in {"on", "1"}:
                return True
            if raw in {"off", "0"}:
                return False
        elif all(isinstance(c, int) for c in field["choices"]):
            try:
                return int(raw)
            except ValueError:
                pass
        elif all(isinstance(c, float) for c in field["choices"]):
            try:
                return float(raw)
            except ValueError:
                pass
    if field["kind"] == "number" and raw:
        annotation = field["annotation"]
        try:
            return int(raw) if annotation is int else float(raw)
        except ValueError:
            if field["entity_picker"]:
                return raw  # Some numeric settings also accept a HA entity ID.
            raise
    if field["kind"] == "flex" and raw:
        target = getattr(field["annotation"], "_resolve_type", str)
        if target is bool and raw.lower() in {"true", "false"}:
            return raw.lower() == "true"
        if target is int:
            try:
                return int(raw)
            except ValueError:
                pass  # Entity IDs are valid flex values too.
        if target is float:
            try:
                return float(raw)
            except ValueError:
                pass  # Entity IDs are valid flex values too.
    if raw == "" and field["optional"]:
        return None
    return raw


def apply_form_values(
    values: dict[str, Any], sections: list[dict[str, Any]], form: Any
) -> dict[str, Any]:
    """Apply submitted values by aliased path, preserving unrendered config keys."""
    fields = {
        field["path_key"]: field
        for section in sections
        for field in section["fields"]
    }
    result = json.loads(json.dumps(values))
    for path_key, field in fields.items():
        if field["kind"] == "hourly_baseload":
            if path_key + "::present" not in form:
                continue
            raw_values = [form.get(f"{path_key}::hour:{hour}", "").strip() for hour in range(24)]
            if not any(raw_values):
                value = None
            else:
                try:
                    value = [float(raw) for raw in raw_values]
                except ValueError as error:
                    raise ValueError("Fixed baseload: enter a number for each of the 24 hours") from error
            result.setdefault("baseload", {})["fixed"] = value
            continue
        if field["kind"] == "date_dict":
            indices = sorted(
                {
                    int(key[len(path_key) + 7 :])
                    for key in form
                    if key.startswith(path_key + "::date:")
                }
            )
            if not indices and path_key + "::present" not in form:
                continue
            entries = {}
            value_type = get_args(field["annotation"])[1]
            for index in indices:
                date_key = form.get(f"{path_key}::date:{index}", "").strip()
                raw_value = form.get(f"{path_key}::value:{index}", "").strip()
                if not date_key and not raw_value:
                    continue
                if not date_key or not raw_value:
                    raise ValueError(f"{field['label']}: each row needs both a date and value")
                if date_key in entries:
                    raise ValueError(f"{field['label']}: duplicate date {date_key}")
                try:
                    entries[date_key] = int(raw_value) if value_type is int else float(raw_value)
                except ValueError as error:
                    raise ValueError(f"{field['label']}: invalid value for {date_key}") from error
            path = json.loads(path_key)
            target = result
            for part in path[:-1]:
                if not isinstance(target.get(part), dict):
                    target[part] = {}
                target = target[part]
            target[path[-1]] = entries
            continue
        if path_key not in form:
            continue  # Rule-hidden inputs are disabled and retain their old values.
        path = json.loads(path_key)
        target = result
        for part in path[:-1]:
            if not isinstance(target.get(part), dict):
                target[part] = {}
            target = target[part]
        use_default_option = (
            field["default_option"] is None
            and field["kind"] == "choice"
            and not field["required"]
            and not field["optional"]
        )
        if form[path_key] == field["default_option"] or (
            form[path_key] == "" and (field["omit_if_empty"] or use_default_option)
        ):
            target.pop(path[-1], None)
            continue
        try:
            target[path[-1]] = _parse_value(form[path_key], field)
        except (json.JSONDecodeError, TypeError, ValueError) as error:
            raise ValueError(f"{field['label']}: {error}") from error
    return result
