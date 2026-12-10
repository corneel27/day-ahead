"""
Configuration loader with support for versioning, migration, and unknown key preservation.
"""

import fcntl
import json
import logging
import os
import re
import shutil
import stat
import tempfile
from contextlib import contextmanager
from io import StringIO
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ValidationError

from .migrations.migrator import migrate_config
from .migrations.v2_to_v3 import (
    IgnoredSettings,
    UnresolvedKeyCollision,
    normalize_v3_config,
)
from .versions.v0 import ConfigurationV0

# Uncomment when creating v1:
from .versions.v1 import ConfigurationV1
from .versions.v2 import ConfigurationV2
from .versions.v3 import ConfigurationV3

logger = logging.getLogger(__name__)


class ConfigValidationError(ValueError):
    """Raised when configuration fails Pydantic validation, with a human-readable message."""

    def __init__(self, error: ValidationError) -> None:
        lines = ["Configuration validation failed:"]
        for err in error.errors():
            path = " → ".join(str(p) for p in err["loc"])
            lines.append(f"  • {path}: {err['msg']}")
        super().__init__("\n".join(lines))


# Version models registry: maps version number -> Pydantic model class
VERSION_MODELS: dict[int, type[BaseModel]] = {
    0: ConfigurationV0,
    1: ConfigurationV1,
    2: ConfigurationV2,
    3: ConfigurationV3,
}

# Derive current version from registry
CURRENT_VERSION = max(VERSION_MODELS.keys())


class ConfigurationYAMLLoader(yaml.SafeLoader):
    """Keep implicit dates and leading-zero HHMM times as strings."""

    def resolve(self, kind, value, implicit):
        # PyYAML normally applies implicit numeric tags before path resolvers.
        if (
            kind is yaml.ScalarNode
            and implicit[0]
            and self.resolver_exact_paths[-1].get(kind) == self.DEFAULT_SCALAR_TAG
            and re.fullmatch(r"0[0-7]{3}", value)
        ):
            return self.DEFAULT_SCALAR_TAG
        return super().resolve(kind, value, implicit)


class ConfigurationYAMLDumper(yaml.SafeDumper):
    """Indent sequence items under their parent mapping key."""

    def increase_indent(self, flow=False, indentless=False):
        return super().increase_indent(flow, False)


ConfigurationYAMLLoader.yaml_implicit_resolvers = {
    key: [(tag, regexp) for tag, regexp in resolvers if tag != "tag:yaml.org,2002:timestamp"]
    for key, resolvers in yaml.SafeLoader.yaml_implicit_resolvers.items()
}

ConfigurationYAMLLoader.add_path_resolver(
    ConfigurationYAMLLoader.DEFAULT_SCALAR_TAG, ["scheduler", "schedule", (list, None), "time"], str,
)
for windows_key in ("reduced_hours", "reduced hours"):
    for time_key in ("from", "from_time", "till"):
        ConfigurationYAMLLoader.add_path_resolver(
            ConfigurationYAMLLoader.DEFAULT_SCALAR_TAG,
            ["battery", (list, None), windows_key, (list, None), time_key],
            str,
        )


def _standard_file_path(path: Path, stem: str) -> Path:
    suffixes = (".yaml", ".yml", ".json")
    if path.stem != stem or path.suffix not in suffixes:
        return path
    for suffix in suffixes:
        candidate = path.with_suffix(suffix)
        if candidate.exists():
            return candidate
    return path.with_suffix(".yaml")


def configuration_path(path: Path) -> Path:
    """Resolve the standard options file, preferring YAML to legacy JSON."""
    return _standard_file_path(path, "options")


def secrets_file_path(path: Path) -> Path:
    """Resolve the standard secrets file, preferring YAML to legacy JSON."""
    return _standard_file_path(path, "secrets")


def read_configuration(file, path: Path) -> dict[str, Any]:
    if path.suffix.lower() in (".yaml", ".yml"):
        loader = ConfigurationYAMLLoader(file)
        try:
            data = loader.get_single_data()
        finally:
            loader.dispose()
    else:
        data = json.load(file)
    if not isinstance(data, dict):
        raise ValueError("The configuration root must be a mapping.")
    return data


def read_v3_configuration(stream, path: Path) -> dict[str, Any]:
    """Read the editor's on-disk format without upgrading the file."""
    options = read_configuration(stream, path)
    version = options.get("config_version")
    if type(version) is not int or version != 3:
        found = repr(version) if "config_version" in options else "no config_version"
        raise ValueError(f"{path.name} requires configuration version 3. Found {found}.")
    return options


def load_v3_configuration(path: Path) -> ConfigurationV3:
    """Read settings for the dashboard without triggering a startup migration."""
    path = configuration_path(path)
    try:
        with path.open(encoding="utf-8") as file:
            return ConfigurationV3.model_validate(read_v3_configuration(file, path))
    except ValidationError as exc:
        raise ConfigValidationError(exc) from exc
    except yaml.YAMLError as exc:
        raise ValueError(f"{path.name} contains invalid YAML.") from exc


def write_configuration(data: dict[str, Any], file, path: Path) -> None:
    if path.suffix.lower() in (".yaml", ".yml"):
        yaml.dump(data, file, Dumper=ConfigurationYAMLDumper, allow_unicode=True, sort_keys=False)
    else:
        json.dump(data, file, indent=2, ensure_ascii=False, allow_nan=False)


def preserve_configuration_metadata(file, source_stat: os.stat_result) -> None:
    """Apply the source options file's metadata before replacing it."""
    file.flush()
    fd = file.fileno()
    if os.geteuid() == 0:
        os.fchown(fd, source_stat.st_uid, source_stat.st_gid)
    os.fchmod(fd, stat.S_IMODE(source_stat.st_mode))


@contextmanager
def configuration_lock(path: Path):
    """Lock a stable sibling while resolving and replacing configuration files."""
    lock_path = path.with_name(f".{path.stem}.lock")
    with lock_path.open("a") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        yield


@contextmanager
def atomic_configuration_writer(path: Path, source_stat: os.stat_result | None = None):
    """Replace the file only after the complete document has been written."""
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as file:
            temporary_path = Path(file.name)
            yield file
            if source_stat is not None:
                preserve_configuration_metadata(file, source_stat)
        os.replace(temporary_path, path)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def write_secrets_file(path: Path, content: str) -> None:
    """Atomically replace the local secrets file with owner-only permissions."""
    with atomic_configuration_writer(path) as file:
        file.write(content)


def _restore_colliding_keys(value):
    """Restore original keys inside an unsupported section before commenting it out."""
    if isinstance(value, dict):
        restored = {}
        for key, item in value.items():
            if isinstance(item, UnresolvedKeyCollision):
                restored.update(item.entries)
            else:
                restored[key] = _restore_colliding_keys(item)
        return restored
    if isinstance(value, list):
        return [_restore_colliding_keys(item) for item in value]
    return value


def _split_unsupported(value, schema, definitions, path=()):
    """Separate unknown model properties while retaining open-ended mappings."""
    if "$ref" in schema:
        schema = definitions[schema["$ref"].rsplit("/", 1)[-1]]
    branches = schema.get("anyOf", []) + schema.get("oneOf", [])
    if branches:
        resolved = [definitions[b["$ref"].rsplit("/", 1)[-1]] if "$ref" in b else b for b in branches]
        if isinstance(value, dict):
            candidates = [b for b in resolved if "properties" in b or b.get("type") == "object"]
            if candidates:
                schema = max(candidates, key=lambda b: len(set(value) & set(b.get("properties", {}))))
        elif isinstance(value, list):
            schema = next((b for b in resolved if b.get("type") == "array"), schema)
    comments = []
    if isinstance(value, dict):
        properties = schema.get("properties")
        if properties is None:
            child_schema = schema.get("additionalProperties", {})
            child_schema = child_schema if isinstance(child_schema, dict) else {}
            properties = {key: child_schema for key in value}
        result = {}
        for key, item in value.items():
            if isinstance(item, UnresolvedKeyCollision):
                if key in properties:
                    raise ValueError(f"Configuration keys collide after normalization: {key}")
                comments.append((path, item.entries))
            elif key not in properties:
                comments.append((path, {key: _restore_colliding_keys(item)}))
            else:
                result[key], nested = _split_unsupported(item, properties[key], definitions, path + (str(key),))
                comments.extend(nested)
        return result, comments
    if isinstance(value, list):
        result = []
        for index, item in enumerate(value):
            cleaned, nested = _split_unsupported(item, schema.get("items", {}), definitions, path + (str(index),))
            result.append(cleaned)
            comments.extend(nested)
        return result, comments
    return value, comments


def _migration_yaml(data, ignored_settings: IgnoredSettings):
    schema = ConfigurationV3.model_json_schema(by_alias=False)
    supported, comments = _split_unsupported(data, schema, schema.get("$defs", {}))
    text = yaml.dump(supported, Dumper=ConfigurationYAMLDumper, allow_unicode=True, sort_keys=False)
    for label, settings in (("Unsupported", comments), ("Ignored v2", ignored_settings)):
        for path, item in settings:
            location = " / ".join(path) or "root"
            location = " ".join(location.splitlines())
            text += f"\n# {label} setting at {location}:\n"
            rendered = yaml.dump(item, Dumper=ConfigurationYAMLDumper, allow_unicode=True, sort_keys=False)
            text += "".join("# " + line + "\n" for line in rendered.splitlines())
    return supported, text


def migration_comments(path: Path) -> str:
    """Keep settings emitted as comments by migration when rewriting YAML."""
    if path.suffix.lower() not in (".yaml", ".yml") or not path.exists():
        return ""
    content = path.read_text(encoding="utf-8")
    marker = re.search(r"\n# (?:Unsupported|Ignored v2) setting at ", content)
    return content[marker.start():] if marker else ""


class ConfigurationLoader:
    """
    Loads and saves configuration files with migration and unknown key preservation.

    Features:
    - Automatic version detection and migration
    - Unknown key preservation (extra='allow')
    - Secret resolution from a separate secrets file
    - Backup creation before migration
    """

    def __init__(self, config_path: Path, secrets_path: Path | None = None):
        """
        Initialize the configuration loader.

        Args:
            config_path: Path to options.yaml
            secrets_path: Path to secrets.yaml (optional, auto-detected if omitted)
        """
        self.config_path = configuration_path(config_path)
        self.secrets_path = secrets_file_path(secrets_path or config_path.parent / "secrets.yaml")
        self._raw_options: dict[str, Any] | None = None
        self._secrets: dict[str, str] | None = None

    def _load_secrets(self) -> dict[str, str]:
        """
        Load secrets from secrets.yaml.

        Returns:
            Dictionary of secret key->value pairs
        """
        if self._secrets is not None:
            return self._secrets

        if not self.secrets_path.exists():
            logger.warning("No secrets file found, secret resolution will fail")
            self._secrets = {}
            return self._secrets

        with open(self.secrets_path, encoding="utf-8") as f:
            self._secrets = read_configuration(f, self.secrets_path)

        logger.info(f"Loaded {len(self._secrets)} secrets from {self.secrets_path}")
        return self._secrets

    def _load_and_migrate(self) -> dict[str, Any]:
        """
        Load configuration and apply migrations if needed.

        Returns:
            Migrated configuration (not yet validated with Pydantic)
        """
        # Loaders created before another process migrates must resolve paths again.
        with configuration_lock(self.config_path):
            self.config_path = configuration_path(self.config_path)
            self.secrets_path = secrets_file_path(self.secrets_path)
            return self._load_and_migrate_locked()

    def _load_and_migrate_locked(self) -> dict[str, Any]:
        with self.config_path.open(encoding="utf-8") as f:

            # Load raw config
            config_data = read_configuration(f, self.config_path)

            # Store original for unknown key preservation
            self._raw_options = config_data.copy()

            # Check if migration needed
            config_version = config_data.get("config_version")

            if config_version is None or config_version < CURRENT_VERSION or (
                config_version == CURRENT_VERSION and self.config_path.suffix.lower() == ".json"
            ):
                source_stat = os.fstat(f.fileno())
                from_ver = (
                    "unversioned" if config_version is None else f"v{config_version}"
                )
                logger.info(
                    f"Configuration needs migration from {from_ver} to v{CURRENT_VERSION}"
                )

                # Save backup before migration
                backup_path = self.config_path.parent / f"options_{from_ver}{self.config_path.suffix}"
                shutil.copy2(self.config_path, backup_path)
                logger.info(f"Saved backup configuration to {backup_path}")

                ignored_settings: IgnoredSettings = []
                migrated_data = migrate_config(
                    config_data, target_version=CURRENT_VERSION, ignored_settings=ignored_settings
                )
                migrated_data = normalize_v3_config(migrated_data, ignored_settings=ignored_settings)

                # Validate and render before changing either file.
                migrated_data, rendered = _migration_yaml(migrated_data, ignored_settings)
                VERSION_MODELS[CURRENT_VERSION].model_validate(migrated_data)

                # Update raw options with migrated data for unknown key preservation
                self._raw_options = migrated_data.copy()

                target = self.config_path.with_suffix(".yaml") if self.config_path.suffix.lower() == ".json" else self.config_path
                if target != self.config_path and target.exists():
                    raise FileExistsError(f"Migration target already exists: {target}")
                temporary_path = None
                try:
                    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=target.parent, delete=False) as out:
                        temporary_path = Path(out.name)
                        out.write(rendered)
                        preserve_configuration_metadata(out, source_stat)

                    if self.secrets_path.suffix.lower() == ".json" and self.secrets_path.exists():
                        secrets_target = self.secrets_path.with_suffix(".yaml")
                        if secrets_target.exists():
                            raise FileExistsError(f"Migration target already exists: {secrets_target}")
                        with self.secrets_path.open(encoding="utf-8") as secrets_file:
                            secrets_data = read_configuration(secrets_file, self.secrets_path)
                        with StringIO() as out:
                            write_configuration(secrets_data, out, secrets_target)
                            write_secrets_file(secrets_target, out.getvalue())
                        self.secrets_path = secrets_target
                    os.replace(temporary_path, target)
                finally:
                    if temporary_path is not None:
                        temporary_path.unlink(missing_ok=True)
                self.config_path = target
                logger.info(f"Saved migrated configuration to {self.config_path}")
            else:
                logger.debug("Configuration is up to date, no migration needed")
                migrated_data = normalize_v3_config(config_data) if config_version == 3 else config_data
                self._raw_options = migrated_data.copy()

            return migrated_data

    def load_and_validate(self) -> BaseModel:
        """
        Load configuration, apply migrations, and validate with Pydantic.

        This is the recommended way to load configuration - it automatically:
        1. Detects the current version
        2. Migrates to CURRENT_VERSION if needed
        3. Validates with the appropriate Pydantic model

        Returns:
            Validated Pydantic model (type depends on CURRENT_VERSION)
        """
        # Migrate to current version if required
        migrated_data = self._load_and_migrate()

        # Ensure secrets are loaded and available via self.secrets
        self._load_secrets()

        # Get the model class for current version
        version = migrated_data.get("config_version", CURRENT_VERSION)

        if version not in VERSION_MODELS:
            raise RuntimeError(
                f"No Pydantic model defined for version {version}. "
                f"Available versions: {list(VERSION_MODELS.keys())}"
            )

        model_class = VERSION_MODELS[version]
        logger.info(f"Validating configuration with {model_class.__name__}")

        # Validate and return; wrap pydantic's ValidationError to strip the noisy
        # input_value dumps and present only field path + message to the user.
        try:
            return model_class(**migrated_data)
        except ValidationError as e:
            raise ConfigValidationError(e) from e

    def save(
        self, config_data: dict[str, Any], save_path: Path | None = None
    ) -> None:
        """
        Save configuration to disk, preserving unknown keys.

        Args:
            config_data: Configuration to save (can be Pydantic model dict or raw dict)
            save_path: Path to save to (defaults to self.config_path)
        """
        if save_path is None:
            save_path = self.config_path

        # Merge with raw options to preserve unknown keys
        if self._raw_options:
            # Start with raw options (includes unknown keys)
            merged = self._raw_options.copy()
            # Update with new values
            merged.update(config_data)
            save_data = merged
        else:
            save_data = config_data

        # Write to disk
        comments = migration_comments(save_path)
        with open(save_path, "w", encoding="utf-8") as f:
            write_configuration(save_data, f, save_path)
            f.write(comments)

        logger.info(f"Saved configuration to {save_path}")

    @property
    def secrets(self) -> dict[str, str]:
        """Get loaded secrets (lazy load)."""
        if self._secrets is None:
            self._load_secrets()
        return self._secrets
