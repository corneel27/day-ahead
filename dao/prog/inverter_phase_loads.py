"""AC-side phase flows of PV and battery inverters, excluding internal DC flows."""
import math

from mip import BINARY, CONTINUOUS


def register_ac_pv(balance, connection, energy, hour_fraction):
    for u, (kwh, hours) in enumerate(zip(energy, hour_fraction, strict=True)):
        if not math.isfinite(hours) or hours <= 0:
            raise ValueError("Invalid PV interval duration")
        power = kwh / hours
        balance.add_generation(connection, u, power, power)


def inverter_power_range(model, power, active, minimum_kw):
    """Use the setpoint continuously, or a zero-to-minimum-power pulse.

    DAO may pulse at its minimum power instead of running continuously at a
    smaller setpoint. Model that possibility without assuming a pulse is
    available to compensate an opposite-direction flow for a whole interval.
    """
    if not math.isfinite(minimum_kw) or minimum_kw < 0:
        raise ValueError("Invalid inverter minimum power")
    if minimum_kw == 0:
        return power, power
    if power.ub <= 0:
        return 0, 0
    pulse = model.add_var(var_type=BINARY)
    continuous = model.add_var(var_type=CONTINUOUS, lb=0, ub=power.ub)
    model += pulse <= active
    model += continuous <= power.ub * (1 - pulse)
    model += continuous >= minimum_kw * (active - pulse)
    model += power >= continuous
    model += power <= continuous + minimum_kw * pulse
    # The existing inverter activity binary bounds actual AC power as well.
    model += power <= power.ub * active
    return continuous, continuous + minimum_kw * pulse


def register_battery(model, balance, battery, charge, discharge, charge_on, discharge_on):
    minimum_kw = (battery.minimum_power or 0) / 1000
    for u, (c, d, con, don) in enumerate(zip(charge, discharge, charge_on, discharge_on, strict=True)):
        c_min, c_max = inverter_power_range(model, c, con, minimum_kw)
        d_min, d_max = inverter_power_range(model, d, don, minimum_kw)
        balance.add_power(battery.phase_connection, u, c_max, c_min)
        balance.add_generation(battery.phase_connection, u, d_min, d_max)
