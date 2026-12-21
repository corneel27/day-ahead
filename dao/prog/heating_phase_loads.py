"""Register DAO's electrical heating power in the per-phase current balance."""

import math


def boiler_connection(own, heatpump, shared):
    """Use the physical heat pump connection for DHW, if configured."""
    if not shared:
        return own
    if own is not None and heatpump is not None and own != heatpump:
        raise ValueError("Shared boiler and heat pump phase connections differ")
    return heatpump if heatpump is not None else own


def register_fixed_heating(balance, connection, active, nominal_kw, full=None):
    """Use active power for import; use only continuous power for export offset."""
    if not math.isfinite(nominal_kw) or nominal_kw < 0:
        raise ValueError("Heating electrical power must be finite and nonnegative")
    for u, on in enumerate(active):
        minimum = nominal_kw * full[u] if full is not None else 0
        balance.add_power(connection, u, nominal_kw * on, minimum)


def register_modulating_heating(balance, connection, power_kw):
    """Register the modeled electrical setpoint, not the thermal output."""
    for u, power in enumerate(power_kw):
        balance.add_power(connection, u, power, power)
