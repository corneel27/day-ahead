"""
Migration from configuration v2 to v3.
"""

import logging
import types
from dataclasses import dataclass
from typing import Annotated, Any, Union, get_args, get_origin
from urllib.parse import urlsplit

from pydantic import BaseModel, Field, TypeAdapter, ValidationError
from pydantic.fields import FieldInfo

from ..models.devices.battery import BatteryPowerWindow
from ..versions.v2 import ConfigurationV2

logger = logging.getLogger(__name__)

IgnoredSettings = list[tuple[tuple[str, ...], dict[str, Any]]]
_hour_limits = TypeAdapter(dict[Annotated[int, Field(ge=0, le=23)], Annotated[int, Field(ge=0)]])
_legacy_orientation = TypeAdapter(Annotated[float, Field(ge=-180, le=360)])


@dataclass(frozen=True)
class UnresolvedKeyCollision:
    """Original entries awaiting classification by the v3 schema."""

    entries: dict[str, Any]


def normalize_config_keys(
    obj: Any,
    annotation: Any = ConfigurationV2,
    *,
    prefer_v2_keys: bool = False,
    ignored_settings: IgnoredSettings | None = None,
    path: tuple[str, ...] = (),
) -> Any:
    """Use field names for known settings and underscores for extension keys.

    Resolve aliases before validation so an old alias cannot shadow a later edit.
    During v2 migration, keep the spelling that v2 used for a known setting.
    During YAML migration, defer unknown collisions to the v3 schema.
    """
    if isinstance(obj, list):
        if get_origin(annotation) is Annotated:
            annotation = get_args(annotation)[0]
        args = get_args(annotation)
        item_type = args[0] if get_origin(annotation) is list and args else None
        return [
            normalize_config_keys(
                item, item_type, prefer_v2_keys=prefer_v2_keys,
                ignored_settings=ignored_settings, path=path + (str(index),),
            )
            for index, item in enumerate(obj)
        ]
    if not isinstance(obj, dict):
        return obj

    fields = {}
    models = []
    discriminator = None
    open_mapping = False

    def collect_fields(branch):
        nonlocal discriminator, open_mapping
        if get_origin(branch) is Annotated:
            inner, *metadata = get_args(branch)
            for item in metadata:
                if isinstance(item, FieldInfo) and isinstance(item.discriminator, str):
                    discriminator = item.discriminator
            collect_fields(inner)
        elif get_origin(branch) in (Union, types.UnionType):
            for member in get_args(branch):
                collect_fields(member)
        elif get_origin(branch) is dict:
            open_mapping = True
        elif isinstance(branch, type) and issubclass(branch, BaseModel):
            fields.update(branch.model_fields)
            models.append(branch)

    collect_fields(annotation)
    active_fields = fields
    if prefer_v2_keys and discriminator is not None:
        # V2 picks the union branch by field name first, then validates
        # the selected branch by alias first. Both keys must agree.
        tag_alias = fields[discriminator].validation_alias
        tag = obj.get(discriminator, obj.get(tag_alias))
        if discriminator in obj and tag_alias in obj and tag != obj[tag_alias]:
            raise ValueError(f"Configuration keys collide after normalization: {discriminator}")
        active_fields = next(
            (model.model_fields for model in models
             if tag in get_args(model.model_fields[discriminator].annotation)),
            {},
        )

    aliases = {}
    fields_by_key = {}
    preferred_keys = {}
    for name, field in fields.items():
        canonical_name = "from" if field.serialization_alias == "from" else name
        fields_by_key[canonical_name] = field
        aliases[name] = canonical_name
        if isinstance(field.alias, str):
            aliases[field.alias.replace(" ", "_")] = canonical_name
            aliases[field.alias] = canonical_name
        if prefer_v2_keys and name in active_fields:
            alias = active_fields[name].validation_alias
            if isinstance(alias, str) and alias in obj:
                preferred_keys[canonical_name] = alias
            elif name in obj:
                preferred_keys[canonical_name] = name

    source_keys = {}
    for key, value in obj.items():
        new_key = key.replace(" ", "_") if isinstance(key, str) else key
        new_key = aliases.get(new_key, new_key)
        if preferred_keys.get(new_key, key) != key:
            if ignored_settings is not None:
                ignored_settings.append((path, {key: value}))
            continue
        source_keys.setdefault(new_key, []).append(key)

    new_dict = {}
    for new_key, keys in source_keys.items():
        field = fields_by_key.get(new_key)
        if len(keys) > 1:
            if ignored_settings is None or field is not None or open_mapping:
                raise ValueError(f"Configuration keys collide after normalization: {new_key}")
            new_dict[new_key] = UnresolvedKeyCollision({key: obj[key] for key in keys})
            continue
        key = keys[0]
        new_dict[new_key] = normalize_config_keys(
            obj[key], field.annotation if field else None, prefer_v2_keys=prefer_v2_keys,
            ignored_settings=ignored_settings, path=path + (str(key),),
        )
    return new_dict


def _normalize_battery_reduced_hours(batteries: list[Any]) -> None:
    """Convert hourly limits to windows and normalize existing window keys."""
    for index, battery in enumerate(batteries):
        if not isinstance(battery, dict) or "reduced_hours" not in battery:
            continue
        limits = battery["reduced_hours"]
        if isinstance(limits, list):
            battery["reduced_hours"] = normalize_config_keys(limits, list[BatteryPowerWindow])
            continue
        try:
            hours = _hour_limits.validate_python({} if limits is None else limits)
        except ValidationError as exc:
            raise ValueError(
                f"Battery {index + 1} reduced_hours requires hours from 0 to 23 and nonnegative power in watts"
            ) from exc

        windows: list[dict[str, int]] = []
        for hour, power in sorted(hours.items()):
            start = hour * 100
            end = start + 100
            if windows and windows[-1]["power"] == power and windows[-1]["till"] == start:
                windows[-1]["till"] = end
            else:
                windows.append({"from": start, "till": end, "power": power})
        battery["reduced_hours"] = windows


def _convert_orientation(panel: dict[str, Any]) -> None:
    if "orientation" not in panel:
        return
    orientation = panel.pop("orientation")
    if orientation is None:
        return
    try:
        degrees = _legacy_orientation.validate_python(orientation)
    except ValidationError as exc:
        raise ValueError("Solar orientation must be a number from -180 to 360 degrees") from exc

    azimuth = (degrees + 180) % 360
    current = panel.get("azimuth")
    if current is None:
        panel["azimuth"] = azimuth
    elif current != azimuth and not (current == 360 and azimuth == 0):
        raise ValueError("Solar azimuth conflicts with legacy orientation")


def _normalize_solar_azimuths(installations: Any) -> None:
    if not isinstance(installations, list):
        return
    for installation in installations:
        if not isinstance(installation, dict):
            continue
        _convert_orientation(installation)
        strings = installation.get("strings")
        if isinstance(strings, list):
            for string in strings:
                if isinstance(string, dict):
                    _convert_orientation(string)


def migrate_v2_to_v3(
    config: dict[str, Any], *, ignored_settings: IgnoredSettings | None = None
) -> dict[str, Any]:
    """
    Migrate from v2 to v3.

    Changes in v3:
    - Force underscore in config keys: replace spaces with underscores in all dictionary keys.
    - Move the database settings into their respective sections.
    - Convert legacy battery hour-to-power mappings to daily time windows.
    - Convert solar orientation to clockwise azimuth from north.
    - Set config_version to 3.

    Args:
        config: Version 2 configuration
        ignored_settings: Optional collector for shadowed keys and their original locations

    Returns:
        Version 3 configuration
    """
    migrated = normalize_v3_config(config, prefer_v2_keys=True, ignored_settings=ignored_settings)
    migrated["config_version"] = 3
    logger.info("Migrated configuration from v2 to v3 (spaces in keys replaced with underscores)")
    return migrated


def normalize_v3_config(
    config: dict[str, Any], *, prefer_v2_keys: bool = False,
    ignored_settings: IgnoredSettings | None = None,
) -> dict[str, Any]:
    """Normalize legacy keys and values to the v3 configuration format."""
    result = normalize_config_keys(
        config, prefer_v2_keys=prefer_v2_keys, ignored_settings=ignored_settings
    )
    _normalize_solar_azimuths(result.get("solar"))
    batteries = result.get("battery")
    if isinstance(batteries, list):
        _normalize_battery_reduced_hours(batteries)
        for battery in batteries:
            if isinstance(battery, dict):
                _normalize_solar_azimuths(battery.get("solar"))
    weather = result.pop("weather", None)
    if weather is not None:
        if "meteo" in result:
            raise ValueError("meteo conflicts with legacy weather")
        result["meteo"] = weather
    meteo = result.get("meteo")
    if isinstance(meteo, dict):
        for old, new in (("meteoserver-key", "api_key"),
                         ("meteoserver_key", "api_key"),
                         ("api-key", "api_key"),
                         ("meteoserver-model", "model"),
                         ("meteoserver_model", "model"),
                         ("meteoserver-attempts", "attempts"),
                         ("meteoserver_attempts", "attempts"),
                         ("meteoserver_attemps", "attempts"),
                         ("attemps", "attempts")):
            if old in meteo:
                if new in meteo and meteo[new] != meteo[old]:
                    raise ValueError(f"meteo.{new} conflicts with {old}")
                if new not in meteo:
                    meteo[new] = meteo.pop(old)
                else:
                    meteo.pop(old)
    # V2's inherited models could serialize both spellings, including the
    # default (2) for a field the user never set. Prefer the non-default
    # spelling, or the corrected spelling when both were explicitly changed.
    if "meteoserver_attemps" in result and "meteoserver_attempts" in result:
        legacy = result.pop("meteoserver_attemps")
        if result["meteoserver_attempts"] == 2 and legacy not in (None, 2):
            result["meteoserver_attempts"] = legacy
    meteo = result.get("meteo")
    if isinstance(meteo, dict) and "meteoserver_attemps" in result and "attempts" in meteo:
        legacy = result.pop("meteoserver_attemps")
        if meteo["attempts"] == 2 and legacy not in (None, 2):
            meteo["attempts"] = legacy
    section_moves = {
        "meteo": {
            "meteo_forecast_source": "source",
            "meteo_history_source": "history_source",
            "meteoserver_key": "api_key",
            "meteoserver_model": "model",
            "meteoserver_attempts": "attempts",
            "meteoserver_attemps": "attempts",
        },
        "optimize": {
            "max_gap": "max_gap",
            "interval": "interval",
            "strategy": "strategy",
            "consumption_weight": "consumption_weight",
        },
    }
    for section, key_mapping in section_moves.items():
        for old, new in key_mapping.items():
            if old not in result:
                continue
            target = result.setdefault(section, {})
            if not isinstance(target, dict):
                raise ValueError(f"{section} settings must be an object")
            if new in target and target[new] != result[old]:
                raise ValueError(f"{section}.{new} conflicts with legacy {old}")
            if new not in target:
                target[new] = result.pop(old)
            else:
                result.pop(old)
    if "baseload" in result and not isinstance(result["baseload"], dict):
        result["baseload"] = {"fixed": result["baseload"]}
    for old, new in (("use_calc_baseload", "calc"), ("baseload_calc_periode", "calc_period_days")):
        if old in result:
            baseload = result.setdefault("baseload", {})
            if new in baseload:
                raise ValueError(f"Baseload {new} conflicts with legacy {old}")
            baseload[new] = result.pop(old)
    moves = {
        "database_da": "db",
        "logging_level": "log_level",
        "graphical_backend": "graphical_backend",
        "graphics": "graphics",
        "xgboost": "xgboost",
        "time_zone": "time_zone",
        "country": "country",
    }
    for old, new in moves.items():
        if old in result:
            dao = result.setdefault("dao", {})
            if not isinstance(dao, dict):
                raise ValueError("DAO settings must be an object")
            if new in dao:
                raise ValueError(f"DAO {new} conflicts with legacy {old}")
            dao[new] = result.pop(old)
    dao = result.get("dao")
    if isinstance(dao, dict) and "graphical_backend" in dao:
        graphics = dao.setdefault("graphics", {})
        if not isinstance(graphics, dict):
            raise ValueError("DAO graphics settings must be an object")
        graphics.setdefault("backend", dao.pop("graphical_backend"))
    for old, key, new in (("history", "save_days", "keep_history_days"), ("dashboard", "port", "dashboard_port")):
        if old not in result:
            continue
        section = result[old]
        if not isinstance(section, dict):
            raise ValueError(f"{old} settings must be an object")
        if key in section:
            dao = result.setdefault("dao", {})
            if not isinstance(dao, dict):
                raise ValueError("DAO settings must be an object")
            if new in dao:
                raise ValueError(f"DAO {new} conflicts with legacy {old}.{key}")
            dao[new] = section.pop(key)
        if not section:
            result.pop(old)
    if "database_ha" in result:
        ha = result.setdefault("homeassistant", {})
        if not isinstance(ha, dict):
            raise ValueError("Home Assistant settings must be an object")
        if "db" in ha:
            raise ValueError("Home Assistant database conflicts with legacy database_ha")
        ha["db"] = result.pop("database_ha")
    ha = result.get("homeassistant")
    if isinstance(ha, dict):
        old_keys = ("ip_address", "ip_port", "protocol_api")
        legacy_connection = any(key in ha for key in old_keys)
        if legacy_connection:
            if "address" in ha:
                raise ValueError("Home Assistant address conflicts with legacy connection fields")
            host = ha.pop("ip_address", "supervisor")
            port = ha.pop("ip_port", None)
            scheme = ha.pop("protocol_api", "http")
            if isinstance(host, str) and ":" in host and not host.startswith("["):
                host = f"[{host}]"
            ha["address"] = f"{scheme}://{host}" + (f":{port}" if port is not None else "")
        if "address" in ha:
            from ..models.homeassistant import HomeAssistantConfigV3

            if isinstance(ha["address"], str):
                ha["address"] = HomeAssistantConfigV3.validate_address(ha["address"])
                if prefer_v2_keys and legacy_connection:
                    origin = urlsplit(ha["address"])
                    token = ha.get("hasstoken")
                    token_missing = token is None or (isinstance(token, str) and not token.strip())
                    if origin.hostname == "supervisor" and origin.port is not None and token_missing:
                        raise ValueError(
                            "Cannot migrate the legacy Home Assistant Supervisor connection with "
                            f"non-default ip port {origin.port} and no access token. "
                            "Remove 'ip port' and set 'protocol api' to 'http' for Supervisor access, "
                            "or configure an explicit Home Assistant token in 'homeassistant.token' "
                            "for the direct connection."
                        )
    prices = result.get("prices")
    if isinstance(prices, dict):
        from ..models.pricing import migrate_legacy_tariffs

        result["prices"] = migrate_legacy_tariffs(prices)
    return result
