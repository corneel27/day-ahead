"""
Pricing configuration models.
"""

from datetime import date
from typing import Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_serializer,
    model_validator,
)

from .base import EntityId, SecretStr


class PricePrediction(BaseModel):
    extension: int | None = Field (
        default=0,
        ge=0,
        description="The amount of hours the planninghorizon is extended beyond the horizon of the regular day ahead prices",
        json_schema_extra={
            "x-unit": "h",
            "x-ui-section": "Prices",
        },
    )
    source: Literal["epexpredictor", "energypriceforecast_eu", "dap","jeroen_nl"] | None = Field (
        default="dap",
        description="The name of the supplier of prediction data, now there is support for epexpredictor, dap and energypriceforecast_eu",
        json_schema_extra={
            "x-ui-section": "Prices",
        },
    )
    api: str | None = Field (
        default="https://raw.githubusercontent.com/corneel27/day-ahead-prediction/main/dap/data/prediction.json",
        description="The url of the supplier of prediction data, with which DAO can get the prediction data ",
        json_schema_extra={
            "x-help": "The url of the supplier to get the prediction data"
                      "for Epexpredictor: https://epexpredictor.batzill.com/prices?region=<region>&hours=<hours>"
                      "for energypriceforecast.eu: https://api.energypriceforecast.eu/api/v1/dao/prices?country=<region>&hours=<hours>"
                      "for da_prediction: https://raw.githubusercontent.com/corneel27/day-ahead-prediction/main/dap/data/prediction.json"
                      "for jeroen_nl: https://jeroen.nl/api/dynamische-energieprijzen/v2/?key=<key>&period=voorspelling&type=json",
            "x-ui-section": "Prices",
        },
    )
    api_key: SecretStr | None = Field(
        default=None,
        description="api key for request of predicted prices (can use !secret)",
        json_schema_extra={
            "x-help": "API key for several sources of predicted prices, like jeroen_nl.",
            "x-ui-section": "Prices",
            "x-validation-hint": "Required for jeroen_nl, use !secret",
            "x-docs-url": "https://jeroen.nl/account/data/stroomprijzen",
            "x-ui-rules": {
                "effect": "SHOW",
                "condition": {
                    "scope": "#/properties/source_day_ahead_prediction",
                    "schema": {"const": "jeroen_nl"},
                },
            },
        },
    )


class HADataSensor(BaseModel):
    ha_entity: EntityId | None = Field(
        default="sensor.epex_spot_data_market_price",
        description="HA sensor where data are available as attribute",
        json_schema_extra={
            "x-help": "Home Assistant sensor with data.",
            "x-ui-section": "Prices",
            "x-ui-widget-filter": "sensor",
        },
    )
    ha_attribute: str | None = Field(
        default="data",
        description="The name of attribute in the HA sensor where a list of data are available."
                    "Every item in de list contain at least a datetime field and a value field",
        json_schema_extra={
            "x-help": "Home Assistant sensor the name of the attribute with the data. ",
            "x-ui-section": "Prices",
            "x-ui-widget-filter": "sensor",
        },
    )
    ha_datetime_field: str | None = Field(
        default="start_time",
        description="The name of datetime field in the list item",
        json_schema_extra={
            "x-help": "Home Assistant sensor the name/key of the datetime-field in the list-item. ",
            "x-ui-section": "Prices",
            "x-ui-widget-filter": "sensor",
        },
    )
    ha_value_field: str | None = Field(
        default="price_per_kwh",
        description="The name of value field in the list item",
        json_schema_extra={
            "x-help": "Home Assistant sensor the name/key of the value-field in the list-item. ",
            "x-ui-section": "Prices",
            "x-ui-widget-filter": "sensor",
        },
    )


class TariffRates(BaseModel):
    """Tariff rates for electricity consumption or production."""

    tax: float = Field(
        default=0.0,
        description="Energy tax (euro/kWh ex VAT)",
        json_schema_extra={
            "x-help": "Government energy tax per kWh (excluding VAT).",
            "x-unit": "€/kWh",
            "x-ui-section": "Taxes",
            "x-validation-hint": "Float value (ex VAT)",
        },
    )
    supplier_surcharge: float = Field(
        default=0.0,
        description="Supplier surcharge/costs (euro/kWh ex VAT)",
        json_schema_extra={
            "x-help": "Supplier markup/surcharge per kWh (excluding VAT). Negative if supplier pays you for feed-in, positive if cost.",
            "x-unit": "€/kWh",
            "x-ui-section": "Cost",
            "x-validation-hint": "Float value (ex VAT)",
        },
    )
    vat_percentage: float = Field(
        default=21.0,
        ge=0.0,
        le=100.0,
        description="VAT percentage (%)",
        json_schema_extra={
            "x-help": "VAT percentage applied to (market price * multiplier + tax + supplier surcharge). E.g. 21.0.",
            "x-unit": "%",
            "x-ui-section": "Taxes",
            "x-validation-hint": "Float between 0 and 100",
        },
    )
    multiplier: float = Field(
        default=1.0,
        description="Multiplier for day-ahead market price",
        json_schema_extra={
            "x-help": "Multiplier applied to day-ahead spot price. Default is 1.0. Used for example in Belgium for production price calculation.",
            "x-unit": "-",
            "x-ui-section": "Cost",
            "x-validation-hint": "Float value, default 1.0",
        },
    )

    model_config = ConfigDict(
        extra="allow",
        populate_by_name=True,
        loc_by_alias=False,
        json_schema_extra={
            "x-ui-group": "Pricing",
            "x-icon": "currency-eur",
        },
    )


class PriceTariff(BaseModel):
    """Tariff period definition with consumption and production rates."""

    from_date: date = Field(
        alias="from",
        serialization_alias="from",
        description="Effective start date for this tariff period (YYYY-MM-DD)",
        json_schema_extra={
            "x-help": "Start date for this tariff period. Format: YYYY-MM-DD. Tariffs apply from this date until the next period starts.",
            "x-ui-section": "Prices",
            "x-validation-hint": "Must be YYYY-MM-DD format",
        },
    )
    consumption: TariffRates = Field(
        default_factory=TariffRates,
        description="Tariff rates for electricity consumption",
        json_schema_extra={
            "x-help": "Tariff components for consumption: energy tax, supplier surcharge, VAT percentage, and price multiplier.",
            "x-ui-section": "Prices",
        },
    )
    production: TariffRates = Field(
        default_factory=TariffRates,
        description="Tariff rates for electricity production (feed-in)",
        json_schema_extra={
            "x-help": "Tariff components for production (feed-in): energy tax, supplier surcharge, VAT percentage, and price multiplier.",
            "x-ui-section": "Prices",
        },
    )

    model_config = ConfigDict(
        extra="allow",
        populate_by_name=True,
        loc_by_alias=False,
        json_schema_extra={
            "x-ui-group": "Pricing",
            "x-icon": "currency-eur",
        },
    )

    @property
    def from_(self) -> date:
        return self.from_date

    @classmethod
    def model_json_schema(cls, *args, **kwargs):
        schema = super().model_json_schema(*args, **kwargs)
        if "from_date" in schema["properties"]:
            schema["properties"]["from"] = schema["properties"].pop("from_date")
            schema["required"] = ["from" if key == "from_date" else key for key in schema["required"]]
        return schema

    @model_validator(mode="before")
    @classmethod
    def canonical_date_key(cls, data):
        if isinstance(data, dict) and "from_date" in data:
            data = dict(data)
            value = data.pop("from_date")
            if "from" in data and data["from"] != value:
                raise ValueError("Tariff from conflicts with from_date")
            data["from"] = value
        return data

    @model_serializer(mode="wrap")
    def serialize_tariff(self, handler):
        data = handler(self)
        if isinstance(data, dict) and "from_date" in data:
            data["from"] = data.pop("from_date")
        return data


def migrate_legacy_tariffs(data: dict[str, Any]) -> dict[str, Any]:
    """Convert legacy date-indexed tariff dictionaries into structured tariff list."""
    legacy_keys = (
        "energy_taxes_consumption", "energy taxes consumption",
        "energy_taxes_production", "energy taxes production",
        "cost_supplier_consumption", "cost supplier consumption",
        "cost_supplier_production", "cost supplier production",
        "vat_consumption", "vat consumption",
        "vat_production", "vat production",
        "multiplier_consumption", "multiplier consumption",
        "multiplier_production", "multiplier production",
    )
    if "tariffs" in data or not any(k in data for k in legacy_keys):
        return data

    def get_dict(k1: str, k2: str, default: dict | None = None) -> dict[str, float]:
        val = data.get(k1, data.get(k2, default))
        if isinstance(val, dict):
            return {str(k): float(v) for k, v in val.items()}
        return default or {}

    etc = get_dict("energy_taxes_consumption", "energy taxes consumption")
    etp = get_dict("energy_taxes_production", "energy taxes production")
    csc = get_dict("cost_supplier_consumption", "cost supplier consumption")
    csp = get_dict("cost_supplier_production", "cost supplier production")
    vc = get_dict("vat_consumption", "vat consumption")
    vp = get_dict("vat_production", "vat production")
    mc = get_dict("multiplier_consumption", "multiplier consumption")
    mp = get_dict("multiplier_production", "multiplier production")

    all_dates: set[str] = set()
    for d_dict in (etc, etp, csc, csp, vc, vp, mc, mp):
        all_dates.update(d_dict.keys())

    def value_at(values: dict[str, float], day: str, default: float) -> float:
        # A component may start later than the first tariff period.  Do not
        # apply a future value to an earlier period, and do not rely on the
        # input dictionaries being in chronological order.
        eligible = (date for date in values if date <= day)
        latest = max(eligible, default=None)
        return values[latest] if latest is not None else default

    sorted_dates = sorted(all_dates)
    tariffs = []
    for d in sorted_dates:
        tariffs.append({
            "from": d,
            "consumption": {
                "tax": value_at(etc, d, 0.0),
                "supplier_surcharge": value_at(csc, d, 0.0),
                "vat_percentage": value_at(vc, d, 21.0),
                "multiplier": value_at(mc, d, 1.0),
            },
            "production": {
                "tax": value_at(etp if etp else etc, d, 0.0),
                "supplier_surcharge": value_at(csp, d, 0.0),
                "vat_percentage": value_at(vp if vp else vc, d, 21.0),
                "multiplier": value_at(mp, d, 1.0),
            },
        })

    result = dict(data)
    for k in legacy_keys:
        result.pop(k, None)
    result["tariffs"] = tariffs
    return result


class PricingConfig(BaseModel):
    """Day-ahead pricing and tariff configuration."""

    source_day_ahead: Literal["nordpool", "entsoe", "tibber", "ha"] = Field(
        default="nordpool",
        alias="source day ahead",
        description="Source for day-ahead prices",
        json_schema_extra={
            "x-help": "Data source for day-ahead electricity market prices. 'nordpool' and 'entsoe'"
                      " for European markets, 'tibber' if using Tibber integration. "
                      "'ha' for generic solutions",
            "x-ui-section": "Prices",
        },
    )
    ha_epex_spot: HADataSensor | None = Field(
        default_factory=HADataSensor,
        description="Configuration of getting pricedata from the ha-custom component 'epex spot'.",
        json_schema_extra={
            "x-help": "Configuration of getting the day ahead prices from 'epex spot'.",
            "x-ui-section": "Prices",
        },
    )
    prediction: PricePrediction | None = Field(
        default_factory=PricePrediction,
        description="Configuration of getting and using priceprediction beyond the day ahead spotprices of epex.",
        json_schema_extra={
            "x-ui-section": "Prices",
        },
    )
    entsoe_api_key: SecretStr | None = Field(
        default=None,
        alias="entsoe-api-key",
        description="ENTSO-E API key (can use !secret)",
        json_schema_extra={
            "x-help": "API key for ENTSO-E Transparency Platform. Required if source_day_ahead='entsoe'. Get free key at transparency.entsoe.eu. Use !secret for security.",
            "x-ui-section": "Prices",
            "x-validation-hint": "Required for entsoe source, use !secret",
            "x-docs-url": "https://transparency.entsoe.eu/",
            "x-ui-rules": {
                "effect": "SHOW",
                "condition": {
                    "scope": "#/properties/source_day_ahead",
                    "schema": {"const": "entsoe"},
                },
            },
        },
    )
    tariffs: list[PriceTariff] = Field(
        min_length=1,
        description="At least one dated tariff group for consumption and production",
        json_schema_extra={
            "x-help": "List of tariffs effective from specified dates. Each period contains consumption and production rates (tax, supplier surcharge, VAT, multiplier).",
            "x-validation-hint": "At least one tariff group is required.",
            "x-ui-section": "Prices",
        },
    )
    last_invoice: date | None = Field(
        default=None,
        alias="last invoice",
        description="Date of last invoice (YYYY-MM-DD)",
        json_schema_extra={
            "x-help": "Date of last electricity invoice. Used for calculating costs since last billing period. Format: YYYY-MM-DD. Update after receiving invoices.",
            "x-ui-section": "Prices",
            "x-validation-hint": "Must be YYYY-MM-DD format",
        },
    )
    tax_refund: bool = Field(
        default=True,
        alias="tax refund",
        description="Whether tax refund applies",
        json_schema_extra={
            "x-help": "Enable tax refund calculation if eligible. Some regions/users get energy tax refunds for solar production.",
            "x-ui-section": "Taxes",
        },
    )

    @field_validator("tariffs")
    @classmethod
    def sort_tariffs(cls, v: list[PriceTariff]) -> list[PriceTariff]:
        """Ensure tariffs are sorted chronologically by from date."""
        return sorted(v, key=lambda t: t.from_date)

    @model_validator(mode="before")
    @classmethod
    def migrate_legacy_tariffs_before_validation(cls, data: Any) -> Any:
        if isinstance(data, dict):
            return migrate_legacy_tariffs(data)
        return data

    @property
    def energy_taxes_consumption(self) -> dict[str, float]:
        return {str(t.from_date): t.consumption.tax for t in self.tariffs}

    @property
    def energy_taxes_production(self) -> dict[str, float]:
        return {str(t.from_date): t.production.tax for t in self.tariffs}

    @property
    def cost_supplier_consumption(self) -> dict[str, float]:
        return {str(t.from_date): t.consumption.supplier_surcharge for t in self.tariffs}

    @property
    def cost_supplier_production(self) -> dict[str, float]:
        return {str(t.from_date): t.production.supplier_surcharge for t in self.tariffs}

    @property
    def vat_consumption(self) -> dict[str, float]:
        return {str(t.from_date): t.consumption.vat_percentage for t in self.tariffs}

    @property
    def vat_production(self) -> dict[str, float]:
        return {str(t.from_date): t.production.vat_percentage for t in self.tariffs}

    @property
    def multiplier_consumption(self) -> dict[str, float]:
        return {str(t.from_date): t.consumption.multiplier for t in self.tariffs}

    @property
    def multiplier_production(self) -> dict[str, float]:
        return {str(t.from_date): t.production.multiplier for t in self.tariffs}

    model_config = ConfigDict(
        extra="allow",
        populate_by_name=True,
        loc_by_alias=False,
        json_schema_extra={
            "x-ui-group": "Pricing",
            "x-icon": "currency-eur",
            "x-order": 11,
            "x-help": """# Pricing & Tariff Configuration

Configure electricity market prices and tariff components for accurate cost optimization.

## Price Components

Total electricity cost consists of:
1. **Market price**: Day-ahead spot price (nordpool/entsoe/tibber/ha)
2. **Energy taxes**: Government energy taxes
3. **Supplier surcharge**: Your supplier's markup/fees
4. **VAT**: Value-added tax on sum of above
5. **Multiplier**: For calculation of production price in Belgium

Price = (market * multiplier + tax + supplier_surcharge) × (1 + vat / 100)

## Date-Based Tariffs

Tariffs are defined in the `tariffs` list with effective start dates:
```yaml
tariffs:
  - from: 2025-01-01
    consumption:
      tax: 0.10154
      supplier_surcharge: 0.020496
      vat_percentage: 21.0
      multiplier: 1.0
    production:
      tax: 0.10154
      supplier_surcharge: 0.020496
      vat_percentage: 21.0
      multiplier: 1.0
```

The system uses the tariff active on the optimization date.
""",
            "x-docs-url": "https://github.com/corneel27/day-ahead/wiki/Pricing-Configuration",
        },
    )


PricingConfigV3 = PricingConfig


class PricingConfigV0(BaseModel):
    """Day-ahead pricing and tariff configuration (legacy version 0-2)."""

    source_day_ahead: Literal["nordpool", "entsoe", "tibber", "ha"] = Field(
        default="nordpool",
        alias="source day ahead",
        description="Source for day-ahead prices",
        json_schema_extra={
            "x-help": "Data source for day-ahead electricity market prices.",
            "x-ui-section": "Prices",
        },
    )
    ha_epex_spot: HADataSensor | None = Field(
        default_factory=HADataSensor,
        description="Configuration of getting pricedata from the ha-custom component 'epex spot'.",
        json_schema_extra={"x-ui-section": "Prices"},
    )
    prediction: PricePrediction | None = Field(
        default_factory=PricePrediction,
        description="Configuration of getting and using priceprediction beyond the day ahead spotprices of epex.",
        json_schema_extra={"x-ui-section": "Prices"},
    )
    entsoe_api_key: SecretStr | None = Field(
        default=None,
        alias="entsoe-api-key",
        description="ENTSO-E API key (can use !secret)",
        json_schema_extra={"x-ui-section": "Prices"},
    )
    energy_taxes_consumption: dict[str, float] = Field(
        default_factory=dict,
        alias="energy taxes consumption",
        description="Energy taxes for consumption by date (YYYY-MM-DD -> euro/kWh ex VAT)",
        json_schema_extra={"x-unit": "€/kWh", "x-ui-section": "Taxes"},
    )
    energy_taxes_production: dict[str, float] = Field(
        default_factory=dict,
        alias="energy taxes production",
        description="Energy taxes for production by date (YYYY-MM-DD -> euro/kWh ex VAT)",
        json_schema_extra={"x-unit": "€/kWh", "x-ui-section": "Taxes"},
    )
    cost_supplier_consumption: dict[str, float] = Field(
        default_factory=dict,
        alias="cost supplier consumption",
        description="Supplier costs for consumption by date (YYYY-MM-DD -> euro/kWh ex VAT)",
        json_schema_extra={"x-unit": "€/kWh", "x-ui-section": "Cost"},
    )
    cost_supplier_production: dict[str, float] = Field(
        default_factory=dict,
        alias="cost supplier production",
        description="Supplier costs for production (feed-in) by date (YYYY-MM-DD -> euro/kWh ex VAT)",
        json_schema_extra={"x-unit": "€/kWh", "x-ui-section": "Cost"},
    )
    vat_consumption: dict[str, float] = Field(
        default_factory=dict,
        alias="vat consumption",
        description="VAT percentage for consumption by date (YYYY-MM-DD -> %)",
        json_schema_extra={"x-unit": "%", "x-ui-section": "Taxes"},
    )
    vat_production: dict[str, float] = Field(
        default_factory=dict,
        alias="vat production",
        description="VAT percentage for production by date (YYYY-MM-DD -> %)",
        json_schema_extra={"x-unit": "%", "x-ui-section": "Taxes"},
    )
    multiplier_consumption: dict[str, float] | None = Field(
        default={"2000-01-01": 1.0},
        alias="multiplier consumption",
        description="Multiplier for consumption by date (YYYY-MM-DD -> x.xx)",
        json_schema_extra={"x-unit": "-", "x-ui-section": "Cost"},
    )
    multiplier_production: dict[str, float] | None = Field(
        default={"2000-01-01": 1.0},
        alias="multiplier production",
        description="Multiplier for production by date (YYYY-MM-DD -> x.xx)",
        json_schema_extra={"x-unit": "-", "x-ui-section": "Cost"},
    )
    last_invoice: date = Field(
        alias="last invoice",
        description="Date of last invoice (YYYY-MM-DD)",
        json_schema_extra={"x-ui-section": "Prices"},
    )
    tax_refund: bool = Field(
        default=True,
        alias="tax refund",
        description="Whether tax refund applies",
        json_schema_extra={"x-ui-section": "Taxes"},
    )

    @field_validator("vat_consumption", "vat_production")
    @classmethod
    def validate_vat_percentages(cls, v: dict[str, float]) -> dict[str, float]:
        for date_key, percentage in v.items():
            if not (0 <= percentage <= 100):
                raise ValueError(
                    f"VAT percentage must be between 0 and 100, got {percentage} for date {date_key}"
                )
        return v

    model_config = ConfigDict(
        extra="allow",
        populate_by_name=True,
        loc_by_alias=False,
        json_schema_extra={
            "x-ui-group": "Pricing",
            "x-icon": "currency-eur",
            "x-order": 11,
        },
    )
