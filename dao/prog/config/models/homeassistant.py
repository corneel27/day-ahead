"""
Home Assistant connection configuration models.
"""

import os
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .base import SecretStr
from .database import HADatabaseConfig

SUPERVISOR_ORIGIN = "http://supervisor"


class HomeAssistantAccessTokenError(ValueError):
    """The Home Assistant connection has no usable access token."""


class HomeAssistantConfigV3(BaseModel):
    """Home Assistant connection expressed as an HTTP origin."""

    address: str = Field(default=SUPERVISOR_ORIGIN, description="Home Assistant address (scheme://host:port)", json_schema_extra={"x-ui-section": "Homeassistant", "x-help": "For example http://homeassistant.local:8123."})
    hasstoken: SecretStr | None = Field(default=None, alias="token", description="Home Assistant access token (can use !secret). Required for custom addresses.", json_schema_extra={"x-ui-section": "Homeassistant"})
    db: HADatabaseConfig = Field(default_factory=HADatabaseConfig, description="Home Assistant database connection")
    model_config = ConfigDict(extra="allow", populate_by_name=True, loc_by_alias=False, json_schema_extra={"x-ui-group": "HASS", "x-icon": "home-assistant", "x-order": 20})

    @field_validator("address")
    @classmethod
    def validate_address(cls, value: str) -> str:
        try:
            parts = urlsplit(value)
            port = parts.port
            if (parts.scheme not in ("http", "https") or not parts.hostname
                    or parts.username is not None or parts.password is not None
                    or parts.path not in ("", "/") or parts.query or parts.fragment
                    or any(c.isspace() for c in value) or port == 0):
                raise ValueError
        except ValueError as exc:
            raise ValueError("Address must be an http or https URL with a valid host and port") from exc
        host = parts.hostname
        if ":" in host:
            host = f"[{host}]"
        suffix = f":{port}" if port and port != (80 if parts.scheme == "http" else 443) else ""
        return f"{parts.scheme}://{host}{suffix}"

    def resolve_connection(self, secrets: dict[str, str]) -> tuple[str, str]:
        """Return the hassapi base URL and the credential for that origin."""
        supervisor = self.address == SUPERVISOR_ORIGIN
        configured = self.hasstoken
        if not configured:
            if not supervisor:
                raise HomeAssistantAccessTokenError("A custom Home Assistant address requires an explicit access token.")
            token = os.environ.get("SUPERVISOR_TOKEN")
        elif configured.is_secret_reference():
            token = secrets.get(configured.get_secret_key())
        else:
            token = configured
        if not isinstance(token, str) or not token.strip():
            raise HomeAssistantAccessTokenError("Home Assistant access token is not configured or its secret is missing.")
        return self.address + ("/core/" if supervisor else "/"), token


class HomeAssistantConfig(BaseModel):
    """Home Assistant connection configuration."""

    ip_address: str = Field(
        default="supervisor",
        alias="host",
        description="Home Assistant IP address (auto-detected if not set)",
        json_schema_extra={
            "x-help": "Home Assistant IP address or hostname. Usually auto-detected when running as HA add-on. Set manually only if auto-detection fails. Examples: '192.168.1.100', 'homeassistant.local'.",
            "x-ui-section": "Homeassistant",
        },
    )

    ip_port: int | None = Field(
        default=None,
        alias="ip port",
        description="Home Assistant port (default: 8123)",
        json_schema_extra={
            "x-help": "Home Assistant web interface port. Default is 8123. Change only if using custom port. Usually auto-detected when running as add-on.",
            "x-unit": "port",
            "x-ui-section": "Homeassistant",
            "x-validation-hint": "Default 8123, change if custom",
        },
    )
    hasstoken: SecretStr | None = Field(
        default=None,
        description="Home Assistant long-lived access token (can use !secret)",
        alias="token",
        json_schema_extra={
            "x-help": "Long-lived access token for HA API. Usually auto-provided when running as add-on. Create manually: Profile → Security → Long-Lived Access Tokens. Use !secret for security.",
            "x-ui-section": "Homeassistant",
            "x-validation-hint": "Auto-provided as add-on, use !secret if manual",
        },
    )
    protocol_api: Literal["http", "https"] = Field(
        default="http",
        alias="protocol api",
        description="API protocol",
        json_schema_extra={
            "x-help": "Protocol for Home Assistant API. 'http' for local access, 'https' for SSL/TLS. Usually auto-detected. Set manually only if needed.",
            "x-ui-section": "Homeassistant",
        },
    )

    model_config = ConfigDict(
        extra="allow",
        populate_by_name=True,
        loc_by_alias=False,
        json_schema_extra={
            "x-ui-group": "HASS",
            "x-icon": "home-assistant",
            "x-order": 20,
            "x-help": """# Home Assistant Connection

Configure connection to Home Assistant for API access.

## Auto-Detection (Recommended)

When running as Home Assistant add-on:
- ✅ IP address auto-detected
- ✅ Port auto-detected
- ✅ Access token auto-provided
- ✅ Protocol auto-detected

**Leave all fields empty for automatic configuration.**

## Manual Configuration

Only needed if:
- Running outside Home Assistant
- Auto-detection fails
- Using custom HA setup

### Long-Lived Access Token

1. In Home Assistant: Profile → Security
2. Scroll to "Long-Lived Access Tokens"
3. Click "Create Token"
4. Name it "Day Ahead Optimizer"
5. Copy token immediately (shown once!)
6. Store in secrets.yaml:
   ```yaml
   ha_api_token: "your_token_here"
   ```
7. Reference in config:
   ```yaml
   token: '!secret ha_api_token'
   ```

## Troubleshooting

- **Connection refused**: Check IP/port
- **Unauthorized**: Token invalid or expired
- **SSL errors**: Check protocol setting
- **Timeout**: Network connectivity issues

## Tips

- Prefer auto-detection when possible
- Always use !secret for tokens
- Test connection from dashboard
- Check HA logs if issues persist
""",
            "x-docs-url": "https://github.com/corneel27/day-ahead/wiki/Home-Assistant-Integration",
        },
    )
