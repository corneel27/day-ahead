"""
Meteo forecast configuration models.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .base import SecretStr


class MeteoConfig(BaseModel):
    """Meteo forecast configuration."""

    history_source: Literal["knmi", "openmeteo"] | None = Field(
        default="knmi",
        description="Source for historical weather data (defaults to KNMI)",
    )

    source: Literal["meteoserver", "openmeteo"] = Field(
        default="meteoserver",
        description="Source for meteo forecast data",
        json_schema_extra={
            "x-ui-group": "Meteo",
            "x-ui-section": "Meteo",
            "x-help": "Choose Open-Meteo for keyless forecasts or supply an API key for Meteoserver.",
            "x-docs-url": "https://meteoserver.nl/",
            "x-order": 1,
        },
    )
    api_key: SecretStr | None = Field(
        default=None,
        alias="api-key",
        description="Meteoserver API key (can use !secret)",
        json_schema_extra={
            "x-ui-group": "Meteo",
            "x-ui-section": "Meteo",
            "x-help": "Meteoserver API access key. Get from Meteoserver.nl account. Use !secret for security. Required when source is meteoserver.",
            "x-validation-hint": "Use !secret for API keys",
            "x-docs-url": "https://meteoserver.nl/",
            "x-order": 2,
            "x-ui-rules": {
                "effect": "SHOW",
                "condition": {
                    "scope": "#/properties/source",
                    "schema": {"enum": ["meteoserver"]},
                },
            },
        },
    )
    model: Literal["harmonie", "gfs"] | None = Field(
        default="harmonie",
        description="Meteoserver model",
        json_schema_extra={
            "x-ui-group": "Meteo",
            "x-ui-section": "Meteo",
            "x-help": "Meteoserver forecast model. 'harmonie' for high-resolution short-term model (up to 48 hours) or 'gfs' for global forecast model.",
            "x-order": 3,
            "x-ui-rules": {
                "effect": "SHOW",
                "condition": {
                    "scope": "#/properties/source",
                    "schema": {"enum": ["meteoserver"]},
                },
            },
        },
    )
    attempts: int | None = Field(
        default=2,
        alias="attemps",
        ge=1,
        description="Number of meteoserver fetch attempts",
        json_schema_extra={
            "x-ui-group": "Meteo",
            "x-ui-section": "Meteo",
            "x-order": 4,
            "x-ui-rules": {
                "effect": "SHOW",
                "condition": {
                    "scope": "#/properties/source",
                    "schema": {"enum": ["meteoserver"]},
                },
            },
        },
    )

    model_config = ConfigDict(
        extra="allow",
        populate_by_name=True,
        loc_by_alias=False,
        json_schema_extra={
            "x-ui-group": "Meteo",
            "x-icon": "weather-partly-cloudy",
            "x-order": 5,
            "x-help": """# Meteo Forecast Settings

Configure the weather forecast data provider used by solar predictions, heating degree-day calculations, and optimization.

## Sources

- **meteoserver**: Meteoserver.nl service (requires API key, supports Harmonie & GFS models)
- **openmeteo**: Open-Meteo forecast service (no API key required)

## Meteoserver Configuration
When using `meteoserver`:
- `api_key`: Store your key in `secrets.yaml` and reference it with `!secret meteoserver-key`.
- `model`: Choose between `harmonie` (high-accuracy Dutch/regional) or `gfs` (global).
- `attemps`: Number of retry attempts upon failure.
""",
            "x-docs-url": "https://github.com/corneel27/day-ahead/wiki/Meteo",
        },
    )

    @model_validator(mode="before")
    @classmethod
    def _normalize_legacy_fields(cls, data):
        if not isinstance(data, dict):
            return data
        res = dict(data)
        # Migrate meteoserver-key / meteoserver_key to api_key
        for k in ("meteoserver_key", "meteoserver-key", "api-key"):
            if k in res:
                val = res.pop(k)
                if "api_key" not in res:
                    res["api_key"] = val
        # Migrate meteoserver-model / meteoserver_model to model
        for k in ("meteoserver_model", "meteoserver-model"):
            if k in res:
                val = res.pop(k)
                if "model" not in res:
                    res["model"] = val
        # Migrate meteoserver-attempts / meteoserver_attempts / meteoserver_attemps to attempts
        for k in ("meteoserver_attempts", "meteoserver-attempts", "meteoserver_attemps"):
            if k in res:
                val = res.pop(k)
                if "attempts" not in res and "attemps" not in res:
                    res["attempts"] = val
        return res

    @property
    def meteoserver_key(self) -> SecretStr | None:
        return self.api_key

    @meteoserver_key.setter
    def meteoserver_key(self, value: SecretStr | None) -> None:
        self.api_key = value

    @property
    def meteoserver_model(self) -> Literal["harmonie", "gfs"] | None:
        return self.model

    @meteoserver_model.setter
    def meteoserver_model(self, value: Literal["harmonie", "gfs"] | None) -> None:
        self.model = value

    @property
    def meteoserver_attempts(self) -> int | None:
        return self.attempts

    @meteoserver_attempts.setter
    def meteoserver_attempts(self, value: int | None) -> None:
        self.attempts = value

    @property
    def attemps(self) -> int | None:
        return self.attempts

    @attemps.setter
    def attemps(self, value: int | None) -> None:
        self.attempts = value


# Legacy alias
WeatherConfig = MeteoConfig
