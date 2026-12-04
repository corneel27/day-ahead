"""
Database configuration models.
"""

from __future__ import annotations

from typing import ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .base import SecretStr

_SERVER_DEFAULTS = {
    "server": {"mysql": "core-mariadb"},
    "port": {"mysql": 3306, "postgresql": 5432},
}


def _apply_database_defaults(config: HADatabaseConfig | DatabaseConfig) -> None:
    """Apply the same engine defaults the configuration form displays."""
    defaults = {}
    for field, by_engine in config.defaults_by_field.items():
        other = config.default_requires_empty.get(field)
        if (
            config.engine in by_engine
            and getattr(config, field) is None
            and (other is None or getattr(config, other) is None)
        ):
            defaults[field] = by_engine[config.engine]
    for field, value in defaults.items():
        setattr(config, field, value)

    if config.engine in ("mysql", "postgresql"):
        for field in ("server", "username", "password"):
            if getattr(config, field) is None:
                raise ValueError(f"'{field}' is required when engine is '{config.engine}'")


class HADatabaseConfig(BaseModel):
    """Home Assistant database connection configuration."""

    defaults_by_field: ClassVar[dict[str, dict[str, str | int]]] = {
        **_SERVER_DEFAULTS,
        "username": {"mysql": "homeassistant"},
        "db_path": {"sqlite": "/homeassistant"},
        "database": {"sqlite": "home-assistant_v2.db", "mysql": "homeassistant", "postgresql": "homeassistant"},
    }
    default_requires_empty: ClassVar[dict[str, str]] = {}

    engine: Literal["mysql", "sqlite", "postgresql"] = Field(
        default="sqlite",
        description="Database engine type",
        json_schema_extra={
            "x-help": "Database engine where Home Assistant stores history data. Most HA installations use SQLite, but MySQL/MariaDB and PostgreSQL are also supported.",
            "x-ui-section": "Homeassistant DB",
        },
    )
    server: str | None = Field(
        default=None,
        description="Database server hostname",
        json_schema_extra={
            "x-help": "Hostname or IP address of the database server. MySQL defaults to 'core-mariadb'. PostgreSQL requires a hostname. SQLite uses a local file.",
            "x-ui-section": "Homeassistant DB",
            "x-ui-rules": {
                "effect": "SHOW",
                "condition": {
                    "scope": "#/properties/engine",
                    "schema": {"enum": ["mysql", "postgresql"]},
                },
            },
        },
    )
    port: int | None = Field(
        default=None,
        ge=1,
        le=65535,
        description="Database port",
        json_schema_extra={
            "x-help": "Database server port. If not specified, defaults to 3306 for MySQL or 5432 for PostgreSQL. Not used for SQLite.",
            "x-unit": "port",
            "x-ui-section": "Homeassistant DB",
            "x-ui-rules": {
                "effect": "SHOW",
                "condition": {
                    "scope": "#/properties/engine",
                    "schema": {"enum": ["mysql", "postgresql"]},
                },
            },
        },
    )
    db_path: str | None = Field(
        default=None,
        description="Database path for SQLite",
        json_schema_extra={
            "x-ui-section": "Homeassistant DB",
            "x-ui-rules": {
                "effect": "HIDE",
                "condition": {
                    "scope": "#/properties/engine",
                    "schema": {"enum": ["mysql", "postgresql"]},
                },
            },
        },
    )
    database: str | None = Field(
        default=None,
        description="Database name",
        json_schema_extra={
            "x-help": "SQLite filename or server database name. Defaults to 'home-assistant_v2.db' for SQLite and 'homeassistant' for MySQL/PostgreSQL.",
            "x-ui-section": "Homeassistant DB",
        },
    )
    username: str | None = Field(
        default=None,
        description="Database username",
        json_schema_extra={
            "x-help": "Username for database authentication. MySQL defaults to 'homeassistant'. PostgreSQL requires a username.",
            "x-ui-section": "Homeassistant DB",
            "x-ui-rules": {
                "effect": "SHOW",
                "condition": {
                    "scope": "#/properties/engine",
                    "schema": {"enum": ["mysql", "postgresql"]},
                },
            },
        },
    )
    password: SecretStr | None = Field(
        default=None,
        description="Database password (can use !secret)",
        json_schema_extra={
            "x-help": "Database password. Use secrets.yaml with '!secret password_key' pattern for security. Never store passwords directly in config.",
            "x-ui-section": "Homeassistant DB",
            "x-validation-hint": "Use !secret for passwords",
            "x-ui-rules": {
                "effect": "SHOW",
                "condition": {
                    "scope": "#/properties/engine",
                    "schema": {"enum": ["mysql", "postgresql"]},
                },
            },
        },
    )

    model_config = ConfigDict(
        extra="allow",  # Preserve unknown keys
        populate_by_name=True,
        loc_by_alias=False,
        json_schema_extra={
            "x-help": "Home Assistant database connection for reading historical sensor data (prices, solar, baseload).",
            "x-ui-group": "Integration",
            "title": "Home Assistant Database",
            "if": {
                "required": ["engine"],
                "properties": {"engine": {"const": "postgresql"}},
            },
            "then": {"required": ["server", "username"]},
        },
    )

    @model_validator(mode="after")
    def validate_engine_requirements(self) -> HADatabaseConfig:
        """Validate engine-specific requirements and set defaults."""
        _apply_database_defaults(self)
        return self


class DatabaseConfig(BaseModel):
    """
    Day Ahead database configuration (database da).

    Can be either SQLite, MySQL/MariaDB, or PostgreSQL.
    """

    defaults_by_field: ClassVar[dict[str, dict[str, str | int]]] = {
        **_SERVER_DEFAULTS,
        "username": {"mysql": "day_ahead"},
        "db_path": {"sqlite": "../data"},
        "database": {"sqlite": "day_ahead.db", "mysql": "day_ahead", "postgresql": "day_ahead"},
    }
    default_requires_empty: ClassVar[dict[str, str]] = {"db_path": "database"}

    engine: Literal["sqlite", "mysql", "postgresql"] = Field(
        default="sqlite",
        description="Database engine type",
        json_schema_extra={
            "x-help": "Database engine for Day Ahead optimizer data. SQLite is simplest (no server needed), MySQL/PostgreSQL for advanced setups or shared databases.",
            "x-ui-section": "DAO Database",
        },
    )

    # SQLite fields
    db_path: str | None = Field(
        default=None,
        description="Database path for SQLite (e.g., '../data')",
        json_schema_extra={
            "x-help": "Directory for the SQLite database file, relative to the add-on root. DAO uses '../data' when both the directory and database name are left empty.",
            "x-ui-section": "DAO Database",
            "x-ui-rules": {
                "effect": "SHOW",
                "condition": {
                    "scope": "#/properties/engine",
                    "schema": {"enum": ["sqlite"]},
                },
            },
        },
    )
    database: str | None = Field(
        default=None,
        description="Database filename for SQLite or database name for MySQL",
        json_schema_extra={
            "x-help": "SQLite filename or server database name. Defaults to 'day_ahead.db' for SQLite and 'day_ahead' for MySQL/PostgreSQL.",
            "x-ui-section": "DAO Database",
            "x-validation-hint": "Filename for SQLite, database name for MySQL/PostgreSQL",
        },
    )

    # MySQL fields
    server: str | None = Field(
        default=None,
        description="Database server hostname",
        json_schema_extra={
            "x-help": "Hostname or IP address of the database server. MySQL defaults to 'core-mariadb'. PostgreSQL requires a hostname.",
            "x-ui-section": "DAO Database",
            "x-ui-rules": {
                "effect": "SHOW",
                "condition": {
                    "scope": "#/properties/engine",
                    "schema": {"enum": ["mysql", "postgresql"]},
                },
            },
        },
    )
    port: int | None = Field(
        default=None,
        ge=1,
        le=65535,
        description="MySQL/PostgreSQL server port",
        json_schema_extra={
            "x-help": "Database server port. Defaults to 3306 for MySQL and 5432 for PostgreSQL.",
            "x-ui-section": "DAO Database",
            "x-validation-hint": "1-65535",
            "x-ui-rules": {
                "effect": "SHOW",
                "condition": {
                    "scope": "#/properties/engine",
                    "schema": {"enum": ["mysql", "postgresql"]},
                },
            },
        },
    )
    username: str | None = Field(
        default=None,
        description="MySQL/PostgreSQL username",
        json_schema_extra={
            "x-help": "Username for database authentication. MySQL defaults to 'day_ahead'. PostgreSQL requires a username.",
            "x-ui-section": "DAO Database",
            "x-ui-rules": {
                "effect": "SHOW",
                "condition": {
                    "scope": "#/properties/engine",
                    "schema": {"enum": ["mysql", "postgresql"]},
                },
            },
        },
    )
    password: SecretStr | None = Field(
        default=None,
        description="MySQL password (can use !secret)",
        json_schema_extra={
            "x-help": "Database password. Use secrets.yaml with '!secret password_key' for security. Never store passwords directly in config.",
            "x-ui-section": "DAO Database",
            "x-validation-hint": "Use !secret for passwords",
            "x-ui-rules": {
                "effect": "SHOW",
                "condition": {
                    "scope": "#/properties/engine",
                    "schema": {"enum": ["mysql", "postgresql"]},
                },
            },
        },
    )
    time_zone: str | None = Field(
        default=None,
        alias="time_zone",
        description="Database timezone",
        json_schema_extra={
            "x-help": "Timezone for database timestamps. Examples: 'Europe/Amsterdam', 'UTC'. Usually not needed if database and system timezones match.",
            "x-ui-section": "DAO Database",
        },
    )

    model_config = ConfigDict(
        extra="allow",
        populate_by_name=True,
        loc_by_alias=False,
        json_schema_extra={
            "x-ui-group": "Integration",
            "x-icon": "database",
            "x-order": 10,
            "x-help": """# Day Ahead Database Configuration

Database for storing Day Ahead optimizer calculations, schedules, and results.

## Engine Options

### SQLite (Recommended for most users)
- **Pros**: No server setup, simple, included with Home Assistant
- **Cons**: Single-user, not suitable for multiple HA instances
- **Config**: Leave both the path and filename empty to use `../data/day_ahead.db`

### MySQL/MariaDB
- **Pros**: Multi-user, robust, good performance
- **Cons**: Requires separate database server
- **Config**: server, port, username, password, database name

### PostgreSQL
- **Pros**: Advanced features, excellent for large datasets
- **Cons**: Requires separate database server, more complex
- **Config**: server, port, username, password, database name

## Security

**Never store passwords in options.yaml!**

Use secrets.yaml:
```yaml
db_password: actual_password_here
```

Then in options.yaml:
```yaml
password: '!secret db_password'
```

## Tips

- SQLite for single HA instance (simplest)
- MySQL for shared database or multiple instances
- Use strong passwords for server-based databases
- Ensure database is backed up (contains optimization history)
- Check database size periodically (can grow with history)
""",
            "x-docs-url": "https://github.com/corneel27/day-ahead/wiki/Database-Configuration",
        },
    )

    @model_validator(mode="after")
    def validate_engine_requirements(self) -> DatabaseConfig:
        """Validate engine-specific requirements and set defaults."""
        _apply_database_defaults(self)
        return self
