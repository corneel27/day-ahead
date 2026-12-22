"""
Met het programma Day Ahead Optimizer kun je je energieverbruik en energiekosten optimaliseren als
je gebruik maakt van dynamische prijzen.
Zie verder: DOCS.md
"""

import ctypes
import datetime as dt
import logging
import math
import os
import sys
import tempfile
import time
from contextlib import contextmanager

import pandas as pd
from mip import BINARY, CONTINUOUS, HIGHS, INTEGER, Model, xsum
from pandas.core.dtypes.inference import is_number
from utils import (
    calc_adjustment_heatcurve,
    calc_uur_index,
    convert_timestr,
    interpolate,
)

from dao.prog.charger_group_limits import add_charger_group_limits
from dao.prog.config.models.base import cop_temperature_factor
from dao.prog.config.models.devices.battery import BatteryConfig
from dao.prog.da_base import HA_API_ERRORS, DaBase, try_ha_write
from dao.prog.da_report import Report
from dao.prog.ev_schedule import (
    available_ev_interval_hours,
    ev_stop_time,
    format_ev_charge_schedule,
)
from dao.prog.heating_phase_loads import (
    boiler_connection,
    register_fixed_heating,
    register_modulating_heating,
)
from dao.prog.inverter_phase_loads import register_ac_pv, register_battery
from dao.prog.machine_phase_loads import register_machine_load
from dao.prog.phase_history_runtime import apply_historical_profile
from dao.prog.phase_limits import PhaseCurrentBalance
from dao.prog.solver_priorities import solve_priorities

_libc = ctypes.CDLL(None)


def _boiler_heating_intervals(temperature, setpoint, spec_heat, cop, power, hour_fraction):
    """Estimate the intervals needed to heat the boiler, including startup energy."""
    heat = max(0.0, spec_heat * (setpoint - temperature) / 3600)
    energy = 0.1 + heat / cop
    return math.ceil((energy * 1000 / power) / hour_fraction)


def _boiler_has_start(start, end, temperatures, setpoint, spec_heat, cop, power, fractions):
    """Check for a start in the half-open window using the scheduler's horizon cutoff."""
    horizon = len(temperatures)
    for u in range(start + 1):
        intervals = _boiler_heating_intervals(
            temperatures[u], setpoint, spec_heat, cop, power, fractions[max(u, 1)]
        )
        if u + intervals >= horizon:
            end = min(end, u)
            break
    return start < end


@contextmanager
def _capture_native_stdout():
    """Redirects the OS-level stdout file descriptor (fd 1) for the
    duration of a solve. The solver (HiGHS) writes its progress lines via
    native C-level stdio, never through Python's `logging` module, so they
    normally land on the console (or wherever fd 1 points) but never in the
    log file. Plain `contextlib.redirect_stdout` would not catch this, since
    it only reassigns Python's `sys.stdout` object and native stdio bypasses
    that entirely. `fflush(NULL)` is called before restoring the fd so the
    solver's own buffered output isn't left sitting unflushed past the point
    we read it back.

    The key is still "cbc_log" (the solver used to be CBC): da_debug and the
    scenario reports read it under that name from saved result files.
    """
    stdout_fd = 1
    saved_fd = os.dup(stdout_fd)
    tmp = tempfile.TemporaryFile(mode="w+b")
    _libc.fflush(None)
    os.dup2(tmp.fileno(), stdout_fd)
    result = {"cbc_log": ""}
    try:
        yield result
    finally:
        _libc.fflush(None)
        os.dup2(saved_fd, stdout_fd)
        os.close(saved_fd)
        tmp.seek(0)
        result["cbc_log"] = tmp.read().decode(errors="replace")
        tmp.close()


def _log_native_output(text: str) -> None:
    """Feeds captured solver stdout output through logging.info, line by
    line, so it ends up in the log file (and console, via the stream
    handler) instead of only on raw stdout."""
    for line in text.splitlines():
        if line.strip():
            logging.info(line)


def _link_pwl(model, w, exact=True, gate=1):
    """Kies één stuk van een stuksgewijs lineaire curve, zonder SOS2.

        w heeft één gewicht (0..1) per breekpunt. Het werkpunt is een mengsel van
        twee naast elkaar liggende breekpunten. Die regel "alleen buren" deed eerst
        een SOS2-set, maar daarmee zette CBC al zijn heuristieken uit (Cbc0036I),
        en HiGHS kent geen SOS2. Deze functie doet hetzelfde met een paar
        aan/uit-schakelaars.

        Voorbeeld met 5 breekpunten, dus 4 stukken en 2 schakelaars:

            breekpunt:      1 ---- 2 ---- 3 ---- 4 ---- 5
            stuk:              A      B      C      D
            y2 (bits[1]):      0      0      1      1      0 = links, 1 = rechts
            y1 (bits[0]):      0      1      1      0      0 = buiten, 1 = binnen

        Elke schakelaar verbiedt de breekpunten die niet bij zijn keuze horen:

            y2 = 0: punt 4 en 5 verboden      y2 = 1: punt 1 en 2 verboden
            y1 = 0: punt 3 verboden           y1 = 1: punt 1 en 5 verboden

        Bij elke stand blijven precies de twee eindpunten van één stuk over.
        Voorbeeld: y1 = 1 en y2 = 0 laten alleen punt 2 en 3 over (stuk B).

        De nummering van de stukken (00, 01, 11, 10) is een Gray-code: buurstukken
        verschillen in één schakelaar. K stukken vragen ceil(log2(K)) schakelaars,
        bijvoorbeeld 4 schakelaars voor 12 stukken.

        Bron: Vielma & Nemhauser (2011), Mathematical Programming 128:49-72.
        Gratis uitleg: Huchette & Vielma, arXiv:1708.00050, par. 3.1. Het voorbeeld
        hierboven is hun vergelijking (3).

        exact=True:  de gewichten tellen op tot gate (werkpunt op de curve).
        exact=False: de gewichten tellen op tot hoogstens gate (huidig ontladen:
                    een deel van het interval op de curve, de rest uit).
        gate:        1, of een binaire variabele (warmtepomp: hp_on).
        """
    n = len(w)
    k_seg = n - 1
    if exact:
        model += xsum(w) == gate
    else:
        model += xsum(w) <= gate
    if k_seg <= 1:
        return
    n_bits = math.ceil(math.log2(k_seg))
    gray = [j ^ (j >> 1) for j in range(k_seg)]  # code van segment j (tussen breekpunt j en j+1)
    bits = [model.add_var(var_type=BINARY) for _ in range(n_bits)]
    for bit in range(n_bits):
        ones, zeros = [], []
        for k in range(n):
            segs = [j for j in (k - 1, k) if 0 <= j < k_seg]  # segmenten naast breekpunt k
            vals = {(gray[j] >> bit) & 1 for j in segs}
            if vals == {1}:
                ones.append(w[k])
            elif vals == {0}:
                zeros.append(w[k])
        if ones:
            model += xsum(ones) <= bits[bit]
        if zeros:
            model += xsum(zeros) <= 1 - bits[bit]


def _bar(ax, x, height, width=0.8, bottom=None, align="center", label=None, *, color):
    """Draw the same bars as ``ax.bar()``, but as one PolyCollection.

    Uses only public matplotlib API. ``color`` is required because taking the
    next colour from the axes' property cycle has no public API.
    """
    import matplotlib as mpl
    import numpy as np
    from matplotlib.collections import PolyCollection

    ax.xaxis.update_units(x)
    xs = np.asarray(ax.convert_xunits(x), dtype=float)
    n = len(xs)
    h = np.broadcast_to(np.asarray(height, dtype=float), (n,))
    w = np.broadcast_to(np.asarray(width, dtype=float), (n,))
    b = np.broadcast_to(np.asarray(0.0 if bottom is None else bottom, dtype=float), (n,))
    left = xs if align == "edge" else xs - w / 2
    verts = np.stack(
        [
            np.column_stack([left, b]),
            np.column_stack([left, b + h]),
            np.column_stack([left + w, b + h]),
            np.column_stack([left + w, b]),
        ],
        axis=1,
    )
    rc = mpl.rcParams
    coll = PolyCollection(
        verts,
        facecolors=color,
        edgecolors=rc["patch.edgecolor"] if rc["patch.force_edgecolor"] else "none",
        linewidths=rc["patch.linewidth"],
        antialiaseds=rc["patch.antialiased"],
        label=label if label is not None else "_nolegend_",
    )
    # like bar(): no autoscale margin below the bars' bottoms
    coll.sticky_edges.y[:] = np.unique(b).tolist()
    ax.add_collection(coll, autolim=True)
    ax.autoscale_view()
    return coll


class DaCalc(DaBase):
    def __init__(self, file_name=None):
        super().__init__(file_name=file_name)
        if self.config is None:
            return
        self.interval_name = "uur" if self.interval == "1hour" else "kwartier"
        self.steps_day = 24 if self.interval == "1hour" else 96
        self.keep_history_days = self.config.dao.keep_history_days
        self.boiler_options = self.config.boiler
        self.battery_options = self.config.battery
        self.prices_options = self.config.prices
        self.ev_options = self.config.electric_vehicle
        self.heating_options = self.config.heating
        self.use_calc_baseload = self.config.baseload.calc
        self.hp_present = False
        self.hp_enabled = False
        self.hp_adjustment = None
        self.hp_heat_demand = "eco"
        self.boiler_present = False
        self.boiler_enabled = False
        self.grid_max_power = self.config.grid.max_power
        self.grid = self.config.grid
        self.machines = self.config.machines
        # self.start_logging()

    def calc_optimum(
        self,
        _start_dt: dt.datetime | None = None,
        _start_soc: float | None = None,
        _start_ev_soc: float | None = None,
    ):
        # _start_dt = dt.datetime(year=2026, month=5, day=24, hour=11, minute=0)
        # _start_soc = 78.0
        # _start_ev_soc = 67.0
        if _start_dt is not None or _start_soc is not None or _start_ev_soc is not None:
            self.debug = True
        logging.info(f"Debug = {self.debug}")
        if _start_dt is None:
            start_dt = dt.datetime.now()
        else:
            start_dt = _start_dt
        # om te testen met afwijkende startdatum/tijd
        # start_dt = dt.datetime(2025, 9, 16, 13, minute=30)
        start_ts = int(start_dt.timestamp())
        modulo = start_ts % self.interval_s
        if modulo >= (self.interval_s - 60):
            start_ts = start_ts + self.interval_s - modulo
        start_dt = dt.datetime.fromtimestamp(start_ts)
        start_hour = int(3600 * math.floor(start_ts / 3600))
        start_interval_ts = int(
            self.interval_s * math.floor(start_ts / self.interval_s)
        )
        start_interval_dt = dt.datetime.fromtimestamp(start_interval_ts)
        # loopt af van 1 (starts_ds == start_interval) naar
        # 0 (start_interval is bijna bij begin volgend interval)
        interval_fraction_first_interval = (
            1 - (start_ts - start_interval_ts) / self.interval_s
        )
        hour_fraction_first_interval = (
            self.interval_s / 3600 - (start_ts - start_interval_ts) / 3600
        )
        if self.log_level == logging.DEBUG:
            logging.debug("Memory used/free:")
            with open("/proc/meminfo") as file:
                for line in file:
                    if "Mem" in line:
                        print(line, end="")

        report = Report(self.file_name)
        start = dt.datetime.fromtimestamp(start_hour)
        horizon_extension = self.config.prices.prediction.extension
        fixed_price_data = report.get_price_data(
            dt.datetime.fromtimestamp(start_hour), end=None, interval=self.interval,
            extension=0
        )
        hours_fixed_price_data = int(len(fixed_price_data) * self.interval_s/3600)
        if hours_fixed_price_data <= 5:
            logging.error(f"Er zijn voor {hours_fixed_price_data} uur day-ahead tarieven "
                          f"in de database, berekening wordt gestopt")
            return False
        if hours_fixed_price_data <=10:
            logging.warning(f"Er zijn voor {hours_fixed_price_data} uur day-ahead tarieven "
                          f"in de database")
        if horizon_extension > 0:
            start_prediction_dt = fixed_price_data["time"].iloc[-1] + dt.timedelta(seconds=self.interval_s)
            start_prediction_dt = start_prediction_dt.to_pydatetime()
            start_prediction_ts = start_prediction_dt.timestamp()
            pred_price_data = report.get_price_data(
                start_prediction_dt, end=None, interval="1hour",
                extension=horizon_extension
            )
            horizon_extension = len(pred_price_data)
            if horizon_extension > 0:
                price_data = pd.concat([fixed_price_data, pred_price_data])
            else:
                logging.warning("Er zijn geen prijsvoorspellingen in de database, zijn ze wel opgehaald?")
                price_data = fixed_price_data
        else:
            price_data = fixed_price_data

        end_prog = price_data["time"].iloc[-1]
        if self.interval == "15min" and horizon_extension == 0:
            num_quaters = round((end_prog - start).total_seconds() / 900)
            if len(price_data) < num_quaters - 5:
                logging.error(
                    "Er ontbreken kwartierwaarden van de day-ahead tarieven, "
                    "de berekening wordt afgebroken"
                )
                return False

        while price_data.iloc[0]["time"] < start_interval_dt:
            price_data = price_data.iloc[1:]
        price_data.index = pd.to_datetime(price_data["time"])
        end_fixed_dt = (fixed_price_data.iloc[-1]["time"] + dt.timedelta(seconds=self.interval_s))
        end_fixed_dt = end_fixed_dt.to_pydatetime()
        end_fixed_ts = end_fixed_dt.timestamp()
        fixed_prog_data = self.db_da.get_prognose_data(
            start=start_hour, end=end_fixed_ts, interval=self.interval
        )
        if fixed_prog_data is None or len(fixed_prog_data) == 0:
            logging.error("Er ontbreken meteo waarden, de berekening wordt afgebroken")
            return False
        if horizon_extension > 0:
            end_prediction_dt = (pred_price_data.iloc[-1]["time"] + dt.timedelta(seconds=3600)).to_pydatetime()
            end_prediction_ts = end_prediction_dt.timestamp()
            pred_prog_data = self.db_da.get_prognose_data(
                start=start_prediction_ts, end=end_prediction_ts, interval="1hour"
            )
            prog_data = pd.concat([fixed_prog_data, pred_prog_data])
        else:
            prog_data = fixed_prog_data

        prog_data.index = pd.to_datetime(prog_data["tijd"])
        while len(prog_data) > 0 and prog_data.iloc[0]["tijd"] < start_interval_dt:
            prog_data = prog_data.iloc[1:]
        u_data = len(prog_data)
        u_prices = len(price_data)
        if self.interval == "15min":
            u_prices = u_prices / 4
        if u_data <= 2 or u_prices <= 2:
            logging.error(
                "Er ontbreken voor een aantal uur gegevens "
                "(meteo en/of dynamische prijzen) "
                "er kan niet worden gerekend"
            )
            self.notify(
                "Er ontbreken voor een aantal uur gegevens; er kan niet worden gerekend"
            )
            return False
        if u_data <= 8 or u_prices <= 8:
            logging.warning(
                "Er ontbreken voor een aantal uur meteogegevens "
                "(en/of dynamische prijzen)\n"
                "controleer of alle gegevens zijn opgehaald"
            )
            self.notify("Er ontbreken voor een aantal uur gegevens")

        self.notify("DAO calc gestart")

        prog_data = prog_data.reset_index(drop=True)
        price_data = price_data.reset_index(drop=True)
        prog_data["da_ex"] = price_data["da_ex"]
        prog_data["da_cons"] = price_data["da_cons"]
        prog_data["da_prod"] = price_data["da_prod"]
        logging.debug(f"Prognose data:\n{prog_data.to_string()}")
        pd.options.display.float_format = "{:.3f}".format

        pl = []  # prijs levering day_ahead
        pt = []  # prijs teruglevering day_ahead
        p_spot = []  # prijs op de spot markt
        pl_avg = []  # prijs levering day_ahead gemiddeld
        uur = []  # datum_tijd van het betreffende uur
        temp_out = []  # voorspelde buitentemperatuur per interval (meteo)
        # prog_data = prog_data.reset_index()
        # make sure indexes pair with number of rows
        for row in prog_data.itertuples():
            if math.isnan(row.da_ex):
                break
            uur.append(row.tijd)
            temp_out.append(row.temp)
            p_spot.append(row.da_ex)
            pl.append(row.da_cons)
            pt.append(row.da_prod)

        B = len(self.battery_options)
        U = len(pl)

        # base load
        if self.use_calc_baseload:
            logging.info("Zelf berekende baseload")
            # de dag van de berekening, niet de klok: de run van 00:00 start
            # een paar seconden eerder en hoort al bij de nieuwe dag
            weekday = start_dt.weekday()
            base_cons = self.get_calculated_baseload(weekday)
            if len(fixed_price_data) > self.steps_day:
                # volgende dag ophalen
                weekday = (weekday + 1) % 7
                base_cons = base_cons + self.get_calculated_baseload(weekday)
        else:
            logging.info("Baseload uit instellingen")
            base_cons = self.config.baseload.fixed
            if len(fixed_price_data) > self.steps_day:
                base_cons = base_cons + base_cons
        if self.interval == "15min":
            start = dt.datetime(
                year=start_dt.year, month=start_dt.month, day=start_dt.day
            )
            base_tijd = [
                start + dt.timedelta(hours=i) for i in range(len(base_cons))
            ]
            base_cons_df = pd.DataFrame({"tijd": base_tijd, "base_cons": base_cons})
            base_cons_df = interpolate(base_cons_df, "base_cons", quantity=True)
            base_cons = base_cons_df["base_cons"].tolist()
        if horizon_extension > 0:
            num_hours = len(pred_price_data)
            count = 0
            while count < num_hours:
                if self.use_calc_baseload:
                    weekday = (weekday + 1) % 7
                    base_cons += self.get_calculated_baseload(weekday)
                else:
                    base_cons += self.config.baseload.fixed
                count += 24

        # 0.015 kWh/J/cm² productie van mijn panelen per J/cm²
        solar_prod = []
        entity_pv_ac_switch = []
        max_solar_power = []
        pv_ac_varcode = []
        solar_ml_prediction = []
        solar_num = len(self.solar)
        for s in range(solar_num):
            if s <= 9:
                pv_ac_varcode.append("pv_ac_" + str(s))
            solar_prod.append([])
            entity = self.solar[s].entity_pv_switch
            if entity == "":
                entity = None
            entity_pv_ac_switch.append(entity)
            max_solar_power.append(self.solar[s].max_power)
            prediction = self.solar[s].ml_prediction
            solar_ml_prediction.append(prediction)
        time_first_interval = prog_data["tijd"].iloc[0]
        if self.interval == "1hour":
            first_interval_nr = int(time_first_interval.hour)
        else:
            first_interval_nr = time_first_interval.hour * 4 + round(
                time_first_interval.minute / 15
            )
        b_l = base_cons[first_interval_nr:]
        uur = []  # hulparray met uren
        tijd = []
        ts = []
        global_rad = []  # globale straling per uur
        pv_org_ac = []  # opwekking zonnepanelen[]
        pv_org_dc = []
        hour_fraction = []
        interval_fraction = []
        first_interval = True

        """
        solar_predictor = SolarPredictor()
        start_hour_dt = dt.datetime.fromtimestamp(start_hour)
        for s in range(solar_num):
            if solar_ml_prediction[s]:
                solar_name = self.solar[s].name.replace(" ", "_")
                solar_prog = solar_predictor.predict_solar_device(
                    self.solar[s], start_hour_dt, end_prog
                )
                solar_prog["tijd"] = pd.to_datetime(solar_prog["date_time"])
                if self.interval == "15min":
                    solar_prog = interpolate(solar_prog, "prediction", quantity=True)
                while (
                    solar_prog["tijd"].iloc[0].tz_localize(None)
                    < prog_data["tijd"].iloc[0]
                ):
                    solar_prog = solar_prog.iloc[1:]
                solar_prog.reset_index(drop=True, inplace=True)
                prog_data[solar_name] = solar_prog["prediction"]
        for b in range(B):
            for s in range(len(self.battery_options[b].solar)):
                solar_option = self.battery_options[b].solar[s]
                if solar_option.ml_prediction:
                    solar_name = solar_option.name.replace(" ", "_")
                    solar_prog = solar_predictor.predict_solar_device(
                        solar_option, start_hour_dt, end_prog
                    )
                    solar_prog["tijd"] = pd.to_datetime(solar_prog["date_time"])
                    if self.interval == "15min":
                        solar_prog = interpolate(
                            solar_prog, "prediction", quantity=True
                        )
                    while (
                        solar_prog["tijd"].iloc[0].tz_localize(None)
                        < prog_data["tijd"].iloc[0]
                    ):
                        solar_prog = solar_prog.iloc[1:]
                    solar_prog.reset_index(drop=True, inplace=True)
                    prog_data[solar_name] = solar_prog["prediction"]
        """

        # nieuwe universele methode
        end = prog_data["tijd"].iloc[-1]
        if self.interval == "1hour" or horizon_extension > 0:
            end += dt.timedelta(hours=1)
        else:
            end += dt.timedelta(minutes=15)
        for s in range(solar_num):
            if horizon_extension > 0:
                solar_prog = self.calc_solar_predictions(
                    self.solar[s], start_interval_dt, start_prediction_dt, self.interval
                )
                solar_prog_pred = self.calc_solar_predictions(
                    self.solar[s], start_prediction_dt, end, "1hour"
                )
                solar_prog= pd.concat([solar_prog, solar_prog_pred])
                solar_prog = solar_prog.reset_index(drop=True)
            else:
                solar_prog = self.calc_solar_predictions(
                    self.solar[s], start_interval_dt, end, self.interval
                )
            solar_name = self.solar[s].name.replace(" ", "_").replace("-", "_")
            prog_data[solar_name] = solar_prog["prediction"]
        for b in range(B):
            for s in range(len(self.battery_options[b].solar)):
                solar_option = self.battery_options[b].solar[s]
                if horizon_extension > 0:
                    solar_prog = self.calc_solar_predictions(
                        solar_option, start_interval_dt, start_prediction_dt, self.interval
                    )
                    solar_prog_pred = self.calc_solar_predictions(
                        solar_option, start_prediction_dt, end, "1hour"
                    )
                    solar_prog= pd.concat([solar_prog, solar_prog_pred])
                    solar_prog = solar_prog.reset_index(drop=True)
                else:
                    solar_prog = self.calc_solar_predictions(
                        solar_option, start_interval_dt, end, self.interval
                    )
                solar_name = solar_option.name.replace(" ", "_").replace("-", "_")
                prog_data[solar_name] = solar_prog["prediction"]

        # prog_data = prog_data.reset_index()
        # make sure indexes pair with number of rows
        for row in prog_data.itertuples():
            if math.isnan(row.da_ex):
                break
            dtime = row.tijd
            hour = dtime.strftime("%H:%M")
            uur.append(hour)
            tijd.append(dtime)
            gr = row.glob_rad
            global_rad.append(gr)
            pv_total = 0
            if first_interval:
                ts.append(start_ts)
                hour_fraction.append(hour_fraction_first_interval)
                interval_fraction.append(interval_fraction_first_interval)
            else:
                ts.append(row.time)
                if horizon_extension > 0 and row.tijd>= start_prediction_dt:
                    hour_fraction.append(1)
                else:
                    hour_fraction.append(self.interval_s / 3600)
                interval_fraction.append(1)
            for s in range(solar_num):
                solar_name = self.solar[s].name.replace(" ", "_").replace("-", "_")
                prod = max(0, getattr(row, solar_name)) * interval_fraction[-1]
                solar_prod[s].append(prod)
                pv_total += prod
            pv_org_ac.append(pv_total)

            pv_total = 0
            pv_dc_varcode = []
            pv_dc_num = 0
            for b in range(B):
                for s in range(len(self.battery_options[b].solar)):
                    solar_option = self.battery_options[b].solar[s]
                    solar_name = solar_option.name.replace(" ", "_").replace("-", "_")
                    prod = max(0, getattr(row, solar_name)) * interval_fraction[-1]
                    if pv_dc_num <= 9:
                        pv_dc_varcode.append("pv_dc_" + str(pv_dc_num))
                    pv_dc_num += 1
                    pv_total += prod
            pv_org_dc.append(pv_total)
            first_interval = False

        while len(b_l) > len(uur):
            b_l = b_l[:-1]
        while len(b_l) < len(uur):
            b_l.append(b_l[-1])
        b_l[0] *= interval_fraction_first_interval
        # p_avg1 = sum(pl) / U  # max(pl) #
        sum_w_prices = 0
        sum_hf = 0
        for u in range(U):
            sum_w_prices += pl[u] * hour_fraction[u]
            sum_hf += hour_fraction[u]
        p_avg = sum_w_prices/sum_hf
        for _u in range(U):
            pl_avg.append(p_avg)

        try:
            if self.debug or self.log_level <= logging.DEBUG:
                start_df = pd.DataFrame(
                    {
                        "uur": uur,
                        "tijd": tijd,
                        "spot": p_spot,
                        "p_l": pl,
                        "p_t": pt,
                        "base": b_l,
                        "pv_ac": pv_org_ac,
                        "pv_dc": pv_org_dc,
                    }
                )
                start_df.set_index("uur")
                logging.info(f"Start waarden: \n{start_df.to_string()}")
        except Exception as ex:
            logging.warning(ex)
            logging.info("lengte prognose arrays:")
            logging.info(f"uur: {len(uur)}")
            logging.info(f"tijd: {len(tijd)}")
            logging.info(f"p_l: {len(pl)}")
            logging.info(f"p_t: {len(pt)}")
            logging.info(f"base: {len(b_l)}")
            logging.info(f"pv_ac: {len(pv_org_ac)}")
            logging.info(f"pv_dc: {len(pv_org_dc)}")

        # Name the solver explicitly to avoid trying Gurobi first
        model = Model(solver_name=HIGHS)
        # HiGHS schrijft zijn openingsregels bij de eerste add_var direct naar
        # stdout, buiten de capture rond optimize() (en voor de JSON-uitvoer
        # van da_debug): uitvoer uit tot vlak voor de solve
        highs_verbose = model.verbose
        model.verbose = 0

        ##############################################################
        #                          pv ac
        ##############################################################
        # introduce maximum power for inverter
        pv_ac = [
            [
                model.add_var(
                    var_type=CONTINUOUS,
                    lb=0,
                    ub=solar_prod[s][u],
                )
                for u in range(U)
            ]
            for s in range(solar_num)
        ]
        pv_ac_on_off = [
            [model.add_var(var_type=BINARY) for _ in range(U)] for _ in range(solar_num)
        ]

        # constraints
        for s in range(solar_num):
            for u in range(U):
                model += pv_ac[s][u] == solar_prod[s][u] * pv_ac_on_off[s][u]
                if not (self.config.grid.phase_limits is not None
                        and self.solar[s].phase_connection is not None
                        and solar_prod[s][u] > 0):
                    model += pv_ac_on_off[s][u] + solar_prod[s][u] >= 1
        for s in range(solar_num):
            if entity_pv_ac_switch[s] is None:
                for u in range(U):
                    model += pv_ac_on_off[s][u] == 1

        ##############################################################
        #                          accu / batterij
        ##############################################################
        # accu capaciteit
        # 2 batterijen 50V 280Ah
        one_soc = []
        kwh_cycle_cost = []
        start_soc = []
        lower_limit = []
        upper_limit = []
        opt_low_level = []
        penalty_low_soc = []
        # pv_dc = []  # pv bruto productie per batterij per uur
        # pv_dc_hour_sum = []
        # pv_from_dc_hour_sum = []
        #   de som van pv_dc productie geleverd aan ac per uur
        # eff_ac_to_dc = []
        # eff_dc_to_ac = []
        eff_dc_to_bat = []
        eff_bat_to_dc = []
        # max_ac_to_dc = []
        # max_dc_to_ac = []

        CS = []
        DS = []
        # in kW
        max_charge_power = []
        max_discharge_power = []
        reduce_power_high_soc = []
        reduce_power_low_soc = []
        reduce_power_hours = []
        max_dc_from_bat_power = []
        max_dc_to_bat_power = []
        avg_eff_dc_to_ac = []
        pv_dc_num = []
        pv_prod_dc = []
        pv_prod_ac = []
        charge_stages = []
        discharge_stages = []
        # The first slot can already be in progress. The extended horizon uses hourly slots.
        slot_starts = [time.hour * 60 + time.minute for time in tijd]
        slot_ends = [
            minute + (self.interval_s // 60 if u == 0 else round(hour_fraction[u] * 60))
            for u, minute in enumerate(slot_starts)
        ]
        slot_starts[0] = start_dt.hour * 60 + start_dt.minute
        for b in range(B):
            pv_prod_ac.append([])
            pv_prod_dc.append([])
            # model_dump() converts BatteryStage objects to plain dicts so that
            # dict-subscript notation can be used throughout the MIP model build loop.
            # Converting to attribute access would require changing hundreds of
            # downstream ["power"] / ["efficiency"] references.
            # The zero-power sentinel is guaranteed by BatteryConfig.validate_stages_sorted.
            charge_stages.append(
                [s.model_dump() for s in self.battery_options[b].charge_stages]
            )
            discharge_stages.append(
                [s.model_dump() for s in self.battery_options[b].discharge_stages]
            )

            # noinspection PyTypeChecker
            max_charge_power.append(int(charge_stages[b][-1]["power"]) / 1000)
            # CS is aantal charge stages
            CS.append(len(charge_stages[b]))
            max_discharge_power.append(discharge_stages[b][-1]["power"] / 1000)

            # reduced power
            windows = self.battery_options[b].reduced_hours
            max_inverter_power = max(max_charge_power[b], max_discharge_power[b])
            red_power = []
            for start, end in zip(slot_starts, slot_ends, strict=True):
                limits = (window.power / 1000 for window in windows if window.overlaps(start, end))
                red_power.append(min(max_inverter_power, min(limits, default=max_inverter_power)))
            reduce_power_hours.append(red_power)
            if windows:
                if self.log_level == logging.DEBUG:
                    logging.debug(f"Reduced hours for {self.battery_options[b].name}")
                    logging.info("hour max-power(kW)")
                    for u in range(U):
                        logging.info(f"{uur[u]} {red_power[u]:6.3f}")
                else:
                    logging.info(
                        f"Reduced hours applied for {self.battery_options[b].name}"
                    )
            else:
                logging.info(
                    f"No reduced hours applied for {self.battery_options[b].name}"
                )

            _bat_to_dc_max = self.battery_options[b].bat_to_dc_max_power
            max_dc_from_bat_power.append(
                max_discharge_power[b] * 2
                if _bat_to_dc_max is None
                else _bat_to_dc_max.resolve(self.ha_getter) / 1000
            )
            _dc_to_bat_max = self.battery_options[b].dc_to_bat_max_power
            max_dc_to_bat_power.append(
                max_charge_power[b] * 2
                if _dc_to_bat_max is None
                else _dc_to_bat_max.resolve(self.ha_getter) / 1000
            )

            # reduce power low soc
            red_power_low_soc = sorted(
                self.battery_options[b].reduce_power_low_soc or [],
                key=lambda x: x.soc,
            )
            if len(red_power_low_soc) == 1:
                logging.warning(
                    "For reduced power at low soc there must be two entries, "
                    "one found."
                )
                red_power_low_soc = []
            for rpl in range(len(red_power_low_soc) - 1):
                helling = (
                    red_power_low_soc[rpl + 1].power - red_power_low_soc[rpl].power
                ) / (red_power_low_soc[rpl + 1].soc - red_power_low_soc[rpl].soc)
                red_power_low_soc[rpl]._helling = helling
                logging.info(
                    f"Reduced power applied during discharging at low soc, between "
                    f"{red_power_low_soc[rpl].soc}% and "
                    f"{red_power_low_soc[rpl + 1].soc}% power is reduced from "
                    f"{red_power_low_soc[rpl].power}W until "
                    f"{red_power_low_soc[rpl + 1].power}W"
                )
            if not red_power_low_soc:
                logging.info("No reduced power applied during discharging at low soc")
            reduce_power_low_soc.append(red_power_low_soc)

            # reduce power high soc
            red_power_high_soc = sorted(
                self.battery_options[b].reduce_power_high_soc or [],
                key=lambda x: x.soc,
            )
            if len(red_power_high_soc) == 1:
                logging.warning(
                    "For reduced power at high soc there must be two entries, "
                    "one found"
                )
                red_power_high_soc = []
            for rph in range(len(red_power_high_soc) - 1):
                helling = (
                    red_power_high_soc[rph + 1].power - red_power_high_soc[rph].power
                ) / (red_power_high_soc[rph + 1].soc - red_power_high_soc[rph].soc)
                red_power_high_soc[rph]._helling = helling
                logging.info(
                    f"Reduced power applied during charging at high soc, between "
                    f"{red_power_high_soc[rph].soc}% and "
                    f"{red_power_high_soc[rph + 1].soc}% power is reduced from "
                    f"{red_power_high_soc[rph].power}W until "
                    f"{red_power_high_soc[rph + 1].power}W"
                )
            if not red_power_high_soc:
                logging.info("No reduced power applied during charging at high soc")
            reduce_power_high_soc.append(red_power_high_soc)

            # DS is aantal discharge stages
            DS.append(len(discharge_stages[b]))
            sum_eff = 0
            for ds in range(DS[b])[1:]:
                sum_eff += discharge_stages[b][ds]["efficiency"]
            avg_eff_dc_to_ac.append(sum_eff / (DS[b] - 1))

            ac = float(self.battery_options[b].capacity)
            one_soc.append(ac / 100)  # 1% van 28 kWh = 0,28 kWh
            kwh_cycle_cost.append(self.battery_options[b].cycle_cost)
            logging.debug(f"cycle cost: {kwh_cycle_cost[b]} eur/kWh")

            eff_dc_to_bat.append(float(self.battery_options[b].dc_to_bat_efficiency))
            # fractie van 1
            eff_bat_to_dc.append(float(self.battery_options[b].bat_to_dc_efficiency))
            # fractie van 1

            lower_limit.append(self.battery_options[b].lower_limit.resolve(self.ha_getter))
            upper_limit.append(self.battery_options[b].upper_limit.resolve(self.ha_getter))
            _opt_lvl_field = self.battery_options[b].optimal_lower_level
            opt_low_lvl = float(
                _opt_lvl_field.resolve(self.ha_getter)
                if _opt_lvl_field is not None
                else lower_limit[b]
            )
            if opt_low_lvl < lower_limit[b]:
                logging.warning(
                    f"'optimal lower level' is lower defined as 'lower limit'."
                    f" 'Optimal lower level' is adjusted to "
                    f"'lower limit' ({lower_limit[b]})"
                )
                opt_low_lvl = lower_limit[b]

            opt_low_level.append(opt_low_lvl)

            # penalty in euro/%.hour
            penalty_low_soc.append(self.battery_options[b].penalty_low_soc)

            if _start_soc is None:
                try:
                    start_soc_str = ""
                    start_soc_str = self.get_state(
                        self.battery_options[b].entity_actual_level
                    ).state
                    start_soc_num = float(start_soc_str)
                    start_soc.append(start_soc_num)
                except Exception as ex:
                    logging.warning(
                        f"{ex} :"
                        f"No actual level info recieved from "
                        f"{self.battery_options[b].entity_actual_level}, "
                        f"but recieved '{start_soc_str}', "
                        f"assumed 50%"
                    )
                    start_soc.append(50)
            else:
                start_soc.append(_start_soc)
            logging.info(
                f"Startwaarde SoC {self.battery_options[b].name}: {start_soc[b]}%\n"
            )

            # pv dc mppt
            pv_dc_num.append(len(self.battery_options[b].solar))
            # pv_dc_bat = []
            for s in range(pv_dc_num[b]):
                pv_prod_dc[b].append([])
                pv_prod_ac[b].append([])
                solar_name = self.battery_options[b].solar[s].name.replace(" ", "_")
                solar_series = prog_data[solar_name]
                for u in range(U):
                    # pv_prod productie van batterij b van solar s in uur u, in kWh
                    prod_dc = max(0.0, solar_series[u]) * interval_fraction[u]
                    prod_power = prod_dc / hour_fraction[u]
                    eff = discharge_stages[b][-1]["efficiency"]
                    for ds in range(DS[b]):
                        if discharge_stages[b][ds]["power"] / 1000 > prod_power:
                            eff = discharge_stages[b][ds]["efficiency"]
                            break
                    prod_ac = prod_dc * eff
                    pv_prod_dc[b][s].append(prod_dc)
                    pv_prod_ac[b][s].append(prod_ac)

        # energie per uur, vanuit dc gezien
        # ac_to_dc = [[model.add_var(var_type=CONTINUOUS, lb=0, ub=hour_fraction[u] * \
        #                max_ac_to_dc[b]) for u in range(U)] for b in range(B) ]
        # hernoemd naar dc_from_ac
        # totaal elektra van ac naar de busbar, ieder uur

        # alle variabelen definieren alles in W tenzij aangegeven
        # mppt aan/uit eventueel bij netto prijzen onder nul
        pv_dc_on_off = [
            [
                [model.add_var(var_type=BINARY) for _ in range(U)]
                for _ in range(pv_dc_num[b])
            ]
            for b in range(B)
        ]
        pv_prod_dc_sum = [
            [
                model.add_var(var_type=CONTINUOUS, lb=0, ub=2 * max_discharge_power[b])
                for _ in range(U)
            ]
            for b in range(B)
        ]

        """
        # declaraties laden ac_to_dc met aan uit zonder sos #######################################
        #ac_to_dc: wat er gaat er vanuit ac naar de omvormer
        ac_to_dc = [[model.add_var(var_type=CONTINUOUS, lb=0, ub=max_charge_power[b])
                     for u in range(U)] for b in range(B)]
        ac_to_dc_on = [[model.add_var(var_type=BINARY) for u in range(U)] for b in range(B)]

        # elektra per vermogensklasse van ac naar de busbar, ieder uur
        ac_to_dc_st = [[[model.add_var(var_type=CONTINUOUS, lb=0,
                        ub=charge_stages[b][cs]["power"]/1000)
                        for u in range(U)] for cs in range(CS[b])] for b in range(B)]
        # vermogens klasse aan/uit
        ac_to_dc_st_on = [[[model.add_var(var_type=BINARY)
            for u in range(U)] for cs in range(CS[b])] for b in range(B)]
        # tot hier declaraties laden zonder sos ##################################################
        """
        # declaraties laden met sos ###############################################################
        ac_to_dc_samples = [
            [charge_stages[b][cs]["power"] / 1000 for cs in range(CS[b])]
            for b in range(B)
        ]
        dc_from_ac_samples = [
            [
                (
                    charge_stages[b][cs]["efficiency"]
                    * charge_stages[b][cs]["power"]
                    / 1000
                )
                for cs in range(CS[b])
            ]
            for b in range(B)
        ]
        ac_to_dc = [
            [
                model.add_var(
                    var_type=CONTINUOUS,
                    lb=0,
                    ub=min(reduce_power_hours[b][u], max_charge_power[b]),
                )
                for u in range(U)
            ]
            for b in range(B)
        ]
        ac_to_dc_on = [
            [model.add_var(var_type=BINARY) for _ in range(U)] for _ in range(B)
        ]
        ac_to_dc_w = [
            [
                [model.add_var(var_type=CONTINUOUS, lb=0, ub=1) for _ in range(CS[b])]
                for _ in range(U)
            ]
            for b in range(B)
        ]
        # declaraties laden tot hier met sos ####################################################

        """
        # vanaf hier decalaties ontladen zonder sos #############################################
        ac_from_dc = [
            [
                model.add_var(
                    var_type=CONTINUOUS,
                    lb=0,
                    ub=min(reduce_power[b][u], max_discharge_power[b]),
                )
                for u in range(U)
            ]
            for b in range(B)
        ]
        ac_from_dc_on = [
            [model.add_var(var_type=BINARY) for _ in range(U)] for _ in range(B)
        ]

        # elektra per vermogensklasse van busbar naar ac, ieder uur
        ac_from_dc_st = [
            [
                [
                    model.add_var(
                        var_type=CONTINUOUS,
                        lb=0,
                        ub=discharge_stages[b][ds]["power"] / 1000,
                    )
                    for _ in range(U)
                ]
                for ds in range(DS[b])
            ]
            for b in range(B)
        ]
        ac_from_dc_st_on = [
            [[model.add_var(var_type=BINARY) for _ in range(U)] for _ in range(DS[b])]
            for b in range(B)
        ]
        # tot hier declaraties ontladen zonder sos ###############################################
        """

        # vanaf hier declaraties ontladen met sos  ###############################################
        ac_from_dc_samples = [
            [(discharge_stages[b][ds]["power"] / 1000) for ds in range(DS[b])]
            for b in range(B)
        ]
        dc_to_ac_samples = [
            [
                (
                    discharge_stages[b][ds]["power"]
                    / (discharge_stages[b][ds]["efficiency"] * 1000)
                )
                for ds in range(DS[b])
            ]
            for b in range(B)
        ]
        ac_from_dc = [
            [
                model.add_var(
                    var_type=CONTINUOUS,
                    lb=0,
                    ub=min(reduce_power_hours[b][u], max_discharge_power[b]),
                )
                for u in range(U)
            ]
            for b in range(B)
        ]
        ac_from_dc_on = [
            [model.add_var(var_type=BINARY) for _ in range(U)] for _ in range(B)
        ]
        ac_from_dc_w = [
            [
                [model.add_var(var_type=CONTINUOUS, lb=0, ub=1) for _ in range(DS[b])]
                for _ in range(U)
            ]
            for b in range(B)
        ]
        # tot hier declaraties ontladen met sos ###############################################

        # energiebalans dc
        dc_from_ac = [
            [
                model.add_var(var_type=CONTINUOUS, lb=0, ub=max_charge_power[b])
                for _ in range(U)
            ]
            for b in range(B)
        ]
        dc_to_ac = [
            [
                model.add_var(var_type=CONTINUOUS,
                              lb=0,
                              ub=max(dc_to_ac_samples[b]) if dc_to_ac_samples[b] else 0)
                for _ in range(U)
            ]
            for b in range(B)
        ]
        dc_from_bat = [
            [
                model.add_var(var_type=CONTINUOUS, lb=0, ub=max_dc_from_bat_power[b])
                for _ in range(U)
            ]
            for b in range(B)
        ]
        dc_to_bat = [
            [
                model.add_var(var_type=CONTINUOUS, lb=0, ub=max_dc_to_bat_power[b])
                for _ in range(U)
            ]
            for b in range(B)
        ]

        # SoC
        soc = [
            [
                model.add_var(
                    var_type=CONTINUOUS,
                    lb=min(start_soc[b], lower_limit[b]),
                    ub=max(start_soc[b], upper_limit[b]),
                )
                for _ in range(U + 1)
            ]
            for b in range(B)
        ]

        soc_low = [
            [
                model.add_var(
                    var_type=CONTINUOUS,
                    lb=min(start_soc[b], lower_limit[b]),
                    ub=opt_low_level[b],
                )
                for _ in range(U + 1)
            ]
            for b in range(B)
        ]
        soc_mid = [
            [
                model.add_var(
                    var_type=CONTINUOUS,
                    lb=0,
                    ub=-opt_low_level[b] + max(start_soc[b], upper_limit[b]),
                )
                for _ in range(U + 1)
            ]
            for b in range(B)
        ]

        # alle constraints, eerst declaraties
        # laden, alles uitgedrukt in vermogen kW
        """
        # vanaf hier laden zonder sos
        # declarations
        # Binare variabele: welk interval is actief
        ac_to_dc_z = [
            [
                [
                    model.add_var(var_type=BINARY)
                    for cs in range(CS[b] - 1)
                ]
                for u in range(U)
            ]
            for b in range(B)
        ]

        # Continue variabele: positie in het actieve interval
        ac_to_dc_f = [
            [
                model.add_var(var_type=CONTINUOUS, lb=0, ub=1)
                for u in range(U)
            ]
            for b in range(B)
        ]

        for b in range(B):
            # Big-M constraints voor ieder mogelijk interval
            M_power_ac = (
                max(ac_to_dc_samples[b])
                - min(ac_to_dc_samples[b])
            )
            M_power_dc = (
                max(dc_from_ac_samples[b])
                - min(dc_from_ac_samples[b])
            )
            # overige constraints

            for u in range(U):
                # Exact 1 interval is actief
                model += (
                    xsum(
                        ac_to_dc_z[b][u][cs]
                        for cs in range(CS[b] - 1)
                    )
                    == 1
                )

                for cs in range(CS[b] - 1):

                    p0 = ac_to_dc_samples[b][cs]
                    p1 = ac_to_dc_samples[b][cs + 1]

                    q0 = dc_from_ac_samples[b][cs]
                    q1 = dc_from_ac_samples[b][cs + 1]

                    # AC power
                    model += (
                        ac_to_dc[b][u]
                        >= p0 + ac_to_dc_f[b][u] * (p1 - p0)
                        - M_power_ac * (1 - ac_to_dc_z[b][u][cs])
                    )

                    model += (
                        ac_to_dc[b][u]
                        <= p0 + ac_to_dc_f[b][u] * (p1 - p0)
                        + M_power_ac * (1 - ac_to_dc_z[b][u][cs])
                    )

                    # DC power
                    model += (
                        dc_from_ac[b][u]
                        >= q0 + ac_to_dc_f[b][u] * (q1 - q0)
                        - M_power_dc * (1 - ac_to_dc_z[b][u][cs])
                    )

                    model += (
                        dc_from_ac[b][u]
                        <= q0 + ac_to_dc_f[b][u] * (q1 - q0)
                        + M_power_dc * (1 - ac_to_dc_z[b][u][cs])
                    )
                
                # tot hier laden zonder sos #######################################
                
        """
        # vanaf hier laden met een stuksgewijs lineaire curve (_link_pwl) ##############
        for b in range(B):
            for u in range(U):
                model += (
                    xsum(
                        ac_to_dc_w[b][u][cs] * ac_to_dc_samples[b][cs]
                        for cs in range(CS[b])
                    )
                    == ac_to_dc[b][u]
                )
                model += (
                    xsum(
                        ac_to_dc_w[b][u][cs] * dc_from_ac_samples[b][cs]
                        for cs in range(CS[b])
                    )
                    == dc_from_ac[b][u]
                )
                _link_pwl(model, ac_to_dc_w[b][u], exact=True)
                # tot hier constraints laden met _link_pwl

                """
                # vanaf hier ontladen met aan/uit
                for ds in range(DS[b]):
                    model += (
                        ac_from_dc_st[b][ds][u]
                        <= discharge_stages[b][ds]["power"]
                        * ac_from_dc_st_on[b][ds][u]
                        / 1000
                    )
                for ds in range(DS[b])[1:]:
                    model += (
                        ac_from_dc_st[b][ds][u]
                        >= discharge_stages[b][ds - 1]["power"]
                        * ac_from_dc_st_on[b][ds][u]
                        / 1000
                    )

                model += ac_from_dc[b][u] == xsum(
                    ac_from_dc_st[b][ds][u] for ds in range(DS[b])
                )
                model += (xsum(ac_from_dc_st_on[b][ds][u] for ds in range(DS[b]))) <= 1
                model += dc_to_ac[b][u] == xsum(
                    ac_from_dc_st[b][ds][u] / discharge_stages[b][ds]["efficiency"]
                    for ds in range(DS[b])
                )
                #tot hier ontladen met aan/uit
                """

                # vanaf hier ontladen met _link_pwl ################################################
                model += (
                    xsum(
                        ac_from_dc_w[b][u][ds] * ac_from_dc_samples[b][ds]
                        for ds in range(DS[b])
                    )
                    == ac_from_dc[b][u]
                )
                model += (
                    xsum(
                        ac_from_dc_w[b][u][ds] * dc_to_ac_samples[b][ds]
                        for ds in range(DS[b])
                    )
                    == dc_to_ac[b][u]
                )
                _link_pwl(model, ac_from_dc_w[b][u], exact=False)
                # tot hier constraints ontladen met _link_pwl

        """
        constraints reduced charging power at low or high soc
        max_power[u] x 1000 <= max_power_0 + helling x (soc[u] – soc_0)
        max_power[u] x 1000 <= max_power_0 + helling x soc[u] – helling x soc_0
        max_power[u] x 1000 - helling x soc[u] <= max_power_0 - helling x soc_0
        
        """
        # low soc
        for b in range(B):
            red_power = reduce_power_low_soc[b]
            for rpl in range(len(red_power) - 1):
                helling = int(red_power[rpl]._helling / 2)
                for u in range(U):
                    model += (
                        dc_from_bat[b][u] * 1000
                        - helling * soc[b][u]
                        - helling * soc[b][u + 1]
                        <= red_power[rpl].power - 2 * helling * red_power[rpl].soc
                    )
        # high soc
        for b in range(B):
            red_power = reduce_power_high_soc[b]
            for rph in range(len(red_power) - 1):
                helling = int(red_power[rph]._helling / 2)
                for u in range(U):
                    model += (
                        dc_to_bat[b][u] * 1000
                        - helling * soc[b][u]
                        - helling * soc[b][u + 1]
                        <= red_power[rph].power - 2 * helling * red_power[rph].soc
                    )

        for b in range(B):
            for u in range(U + 1):
                model += soc[b][u] == soc_low[b][u] + soc_mid[b][u]
            model += soc[b][0] == start_soc[b]

            entity_min_soc_end = self.battery_options[b].entity_min_soc_end_opt
            if entity_min_soc_end is None:
                min_soc_end_opt = 0
            else:
                min_soc_end_opt = float(self.get_state(entity_min_soc_end).state)

            entity_max_soc_end = self.battery_options[b].entity_max_soc_end_opt
            if entity_max_soc_end is None:
                max_soc_end_opt = 100
            else:
                max_soc_end_opt = float(self.get_state(entity_max_soc_end).state)
            if max_soc_end_opt <= min_soc_end_opt:
                logging.error(
                    f"'max soc end opt' ({max_soc_end_opt}) moet groter zijn dan "
                    f"'min soc end opt' ({min_soc_end_opt}); "
                    f"het programma kan nu geen optimale oplossing berekenem"
                )
                return False

            model += soc[b][U] >= max(opt_low_level[b] / 2, min_soc_end_opt)
            model += soc[b][U] <= max_soc_end_opt
            for u in range(U):
                model += soc[b][u + 1] == soc[b][u] + (
                    dc_to_bat[b][u] * eff_dc_to_bat[b] * hour_fraction[u] / one_soc[b]
                ) - (
                    (dc_from_bat[b][u] * hour_fraction[u] / eff_bat_to_dc[b])
                    / one_soc[b]
                )
                # pv_prod_dc is in kWh, pv_prod_dc_sum in kW
                model += pv_prod_dc_sum[b][u] == xsum(
                    pv_prod_dc[b][s][u] * pv_dc_on_off[b][s][u] / hour_fraction[u]
                    for s in range(pv_dc_num[b])
                )

                for s in range(pv_dc_num[b]):
                    model += pv_dc_on_off[b][s][u] + pv_prod_dc[b][s][u] >= 1

                model += (
                    dc_from_ac[b][u] + dc_from_bat[b][u] + pv_prod_dc_sum[b][u]
                    == dc_to_ac[b][u] + dc_to_bat[b][u]
                )
                model += dc_from_ac[b][u] <= ac_to_dc_on[b][u] * max_charge_power[b]
                model += (
                    ac_from_dc[b][u] <= ac_from_dc_on[b][u] * max_discharge_power[b]
                )
                model += (ac_to_dc_on[b][u] + ac_from_dc_on[b][u]) <= 1
            for s in range(pv_dc_num[b]):
                entity_pv_switch = self.battery_options[b].solar[s].entity_pv_switch
                if entity_pv_switch == "":
                    entity_pv_switch = None
                if entity_pv_switch is None:
                    for u in range(U):
                        model += pv_dc_on_off[b][s][u] == 1

        #####################################
        #             boiler                #
        #####################################
        boiler_heated_by_heatpump = False
        # deze declaraties naar voren gehaald omdat er bij heat_pomp aan wordt gerefereerd
        # boiler_cooling in K/interval
        boiler_cooling = []
        # temperatuurstijging per interval met boiler_power (K/interval)
        boiler_heating_rate = []

        self.boiler_present = (
            self.boiler_options.boiler_present if self.boiler_options else False
        )
        if self.boiler_present:
            entity_boiler_enabled = self.boiler_options.entity_enabled
            if entity_boiler_enabled is None:
                self.boiler_enabled = True
            else:
                self.boiler_enabled = (
                    self.get_state(entity_boiler_enabled).state == "on"
                )
        else:
            self.boiler_enabled = False

        if not self.boiler_present or not self.boiler_enabled:
            # default values, boiler wordt niet geoptimaliseerd
            boiler_instant_start = False
            boiler_max_temp = 50
            boiler_hysterese = 10
            boiler_ondergrens = 40
            spec_heat_boiler = 200 * 4.2 + 100 * 0.5  # kJ/K
            cop_boiler = 3
            # end temp boiler
            boiler_temp = [
                model.add_var(var_type=CONTINUOUS, lb=20, ub=20) for _ in range(U + 1)
            ]
            # consumption boiler
            c_b = [model.add_var(var_type=CONTINUOUS, lb=0, ub=0) for _ in range(U)]
            logging.info(
                "Boiler niet aanwezig of staat uit, boiler wordt niet ingepland"
            )
            boiler_heated_by_heatpump = False
            boiler_end_value = model.add_var(var_type=CONTINUOUS, lb=0, ub=0)
            model += boiler_end_value == 0

        else:
            #  boiler wordt geoptimaliseerd
            entity_boiler_instant_start = self.boiler_options.entity_instant_start
            if entity_boiler_instant_start is None:
                boiler_instant_start = False
            else:
                boiler_instant_start = (
                    self.get_state(entity_boiler_instant_start).state == "on"
                )
            logging.info(
                f"Boiler direct opwarmen staat {'aan' if boiler_instant_start else 'uit'}"
            )

            # huidige boilertemperatuur [°C] ophalen uit ha
            boiler_act_temp = float(
                self.get_state(self.boiler_options.entity_actual_temp).state
            )
            logging.info(f"Boiler actuele temperatuur {boiler_act_temp} °C")

            # boiler_max_temp: max temperatuur boiler
            boiler_max_temp = float(
                self.get_state(self.boiler_options.entity_setpoint).state
            )
            if boiler_act_temp > boiler_max_temp + 1:
                logging.warning(
                    f"Je setpoint ({boiler_max_temp}) is lager de actuele "
                    f"temperatuur ({boiler_act_temp}). Het verdient aanbeveling je "
                    f"setpoint hoger in te stellen"
                )
            # boiler_max_temp = max(boiler_max_temp, boiler_act_temp)
            # logging.info(f"Boiler setpoint {boiler_max_temp} °C")

            boiler_hysterese = float(
                self.get_state(self.boiler_options.entity_hysterese).state
            )
            logging.info(f"Boiler hysterese {boiler_hysterese} K")
            # boiler_min_temp: minimale boiler temperatuur
            boiler_min_temp = boiler_max_temp - boiler_hysterese

            # cooling_rate: afkoeling boiler K/uur
            cooling_rate = self.boiler_options.cooling_rate.resolve(
                self.ha_getter
            )  # FlexFloat
            logging.info(f"Boiler cooling rate {cooling_rate} K/uur")
            for u in range(U):
                boiler_cooling.append(cooling_rate * hour_fraction[u])

            # boiler_bovengrens (FlexFloat °C) grens daaronder mag worden verwarmd
            boiler_stook_grens = self.boiler_options.heating_allowed_below.resolve(
                self.ha_getter
            )
            logging.info(f"Boiler stookgrens {boiler_stook_grens} °C")
            # maximeren op setpoint
            boiler_stook_grens = min(boiler_stook_grens, boiler_max_temp)
            # 37 °C als boiler onder ondergrens komt moet er worden verwarmd
            if boiler_stook_grens <= boiler_min_temp:
                logging.warning(f"Het programma heeft geen speelruimte tussen "
                                f"heating allowed below {boiler_stook_grens} en de boiler ondergrens"
                                f" {boiler_min_temp}"
                                f"(= setpoint {boiler_max_temp} - hysterese {boiler_hysterese}")
                boiler_stook_grens = boiler_min_temp + 1
                logging.info(f"De waarde voor heating_allowed_below is verhoogd naar "
                             f"{boiler_stook_grens}")

            # wordt boiler opgewarmd door verwarming heatpump
            boiler_heated_by_heatpump = self.boiler_options.boiler_heated_by_heatpump
            logging.info(f"Boiler wordt {'wel' if boiler_heated_by_heatpump else 'niet' } "
                         f"opgewarmd door de warmtepomp")

            # volume in  liter
            volume = self.boiler_options.volume

            # spec heat in kJ/K = 1.1 x (volume in liter * 4,2 kJ/k.liter + 100 kg boiler * 0,5 kJ/k.kg)
            boiler_spec_heat = 1.1 * (volume * 4.2 + 100 * 0.5)  # kJ/K
            # boiler_heat_cap warmtecapaciteit in kWh/K
            boiler_heat_cap = boiler_spec_heat/3600
            logging.info(f"Boiler warmtecapaciteit : {boiler_heat_cap:.3f} kWh/K")

            # cop flexfloat
            boiler_cop = self.boiler_options.cop.resolve(self.ha_getter)
            logging.info(f"Boiler cop : {boiler_cop:.3f}")

            # COP factor per interval from the forecast outdoor temperature
            # (1.0 without a cop_temperature_curve, or when the forecast is missing)
            boiler_cop_curve = self.boiler_options.cop_temperature_curve
            boiler_cop_factor = [
                1.0
                if t is None or math.isnan(t)
                else cop_temperature_factor(boiler_cop_curve, t)
                for t in temp_out
            ]
            if boiler_cop_curve:
                logging.info(
                    f"Boiler cop-factor buitentemperatuur: {min(boiler_cop_factor):.2f} - "
                    f"{max(boiler_cop_factor):.2f}"
                )

            # elektrisch vermogen in kW
            boiler_power = float(self.boiler_options.elec_power) / 1000
            logging.info(f"Boiler vermogen : {boiler_power:.3f} kW")

            # maximale elektrische energie per volledig verwarmingsinterval (kWh/interval)
            boiler_max_cons = []
            for u in range(U):
                boiler_heating_rate.append(boiler_power * boiler_cop * boiler_cop_factor[u]
                                           * hour_fraction[u]/boiler_heat_cap)
                boiler_max_cons.append(boiler_power * hour_fraction[u])

            # boiler temperatuur
            boiler_temp = [
                model.add_var(
                    lb=min(boiler_min_temp,
                           boiler_act_temp
                           + sum(boiler_heating_rate[:u])
                           - sum(boiler_cooling[:u])),
                    ub=max(boiler_max_temp,
                           boiler_act_temp
                           - sum(boiler_cooling[:u])),
                    var_type=CONTINUOUS,
                    name=f"boiler_temp_{u}"
                )
                for u in range(U + 1)
            ]
            model += boiler_temp[0] == boiler_act_temp

            # 1 = nieuwe verwarmingscyclus begint aan het begin van interval u
            boiler_start = [
                model.add_var(
                    var_type=BINARY,
                    name=f"start_{u}"
                )
                for u in range(U)
            ]

            # boiler_heat 1 = boiler verwarmt gedurende (een deel van) interval u
            boiler_heat = [
                model.add_var(
                    var_type=BINARY,
                    name=f"boiler_heat_{u}"
                )
                for u in range(U)
            ]

            # boiler_finish[u]
            # 1 = de boiler bereikt boiler_setpoint gedurende uur u
            # Dit is dus het laatste uur van een verwarmingscyclus.
            boiler_finish = [
                model.add_var(
                    var_type=BINARY,
                    name=f"boiler_finish_{u}"
                )
                for u in range(U)
            ]

            # boiler_partial[u]
            # Elektrische energie in interval u als dit het laatste,
            # gedeeltelijke verwarmingsuur is.
            # 0 <= boiler_partial <= boiler_max_cons[u]
            boiler_partial = [
                model.add_var(
                    lb=0,
                    ub=boiler_max_cons[u],
                    var_type=CONTINUOUS,
                    name=f"boiler_partial_{u}"
                )
                for u in range(U)
            ]

            # c_b[u]
            # Totale elektrische energie die de boiler in interval u gebruikt.
            # Als het een volledig verwarmingsinterval is: c_b[u] = boiler_max_cons[u]
            # Als het laatste verwarmingsuur is: c_b[u] < boiler_max_cons[u]
            # Als er niet wordt verwarmd: c_b[u] == 0
            c_b = [
                model.add_var(
                    lb=0,
                    ub=boiler_max_cons[u],
                    var_type=CONTINUOUS,
                    name=f"c_b_{u}"
                )
                for u in range(U)
            ]

            # instant start
            if boiler_instant_start:
                model += boiler_start[0] == 1

            # LOGICA VAN DE OPWARMINGSCYCLUS
            for u in range(U):
                # Een boiler_start betekent dat de boiler dit interval verwarmt
                model += boiler_heat[u] >= boiler_start[u]

                if u == 0:
                    # In het eerste interval kan alleen een start verwarming activeren
                    model += boiler_heat[u] <= boiler_start[u]

                else:
                    # Een nieuwe cyclus kan niet starten terwijl de vorige nog loopt
                    model += boiler_start[u] <= 1 - boiler_heat[u - 1]

                    # Een onafgemaakte cyclus moet doorgaan
                    model += (
                            boiler_heat[u]
                            >= boiler_heat[u - 1] - boiler_finish[u - 1]
                    )

                    # Verwarmen mag alleen bij een nieuwe start
                    # of als voortzetting van een onafgemaakte cyclus
                    model += (
                            boiler_heat[u]
                            <= boiler_start[u] + boiler_heat[u - 1] - boiler_finish[u - 1]
                    )

                # boiler_finish kan alleen als de boiler aan het verwarmen is
                model += boiler_finish[u] <= boiler_heat[u]

                # partial is alleen mogelijk in het laatste
                # verwarmingsuur.
                model += boiler_partial[u] <= boiler_max_cons[u] * boiler_finish[u]

                # normaal verwarmingsuur: boiler_heat=1, boiler_finish=0 -> c_b=boiler_max_cons
                # laatste verwarmingsuur: boiler_heat=1, boiler_finish=1 -> c_b=boiler_partial
                # niet verwarmen: boiler_heat=0 -> c_b=0
                model += (
                        c_b[u]
                        == boiler_max_cons[u] * (boiler_heat[u] - boiler_finish[u])
                        + boiler_partial[u]
                )

            # TEMPERATUUR / ENERGIEBALANS
            for u in range(U):
                # Elektrische energie c_b[u] wordt met COP omgezet in warmte.
                # boiler_temp[u+1] =
                #   boiler_temp[u]
                #   - boiler_cooling_rate[u]
                #   + c_b[u] * boiler_cop * boiler_cop_factor[u]/ boiler_heat_cap
                model += (
                        boiler_temp[u + 1]
                        == boiler_temp[u]
                        - boiler_cooling[u]
                        + c_b[u] * boiler_cop * boiler_cop_factor[u] / boiler_heat_cap
                )

            # ALS boiler_finish=1, MOET TEMPERATUUR boiler_setpoint ZIJN
            # Omdat T tussen boiler_min_temp en boiler_max_temp ligt,
            # is boiler_max_temp - boiler_min_temp voldoende als Big-M.
            M = max(boiler_max_temp, boiler_act_temp) - min(boiler_min_temp, boiler_act_temp)
            for u in range(U):
                model += (
                        boiler_temp[u + 1]
                        >= max(boiler_max_temp, boiler_act_temp - sum(boiler_cooling[:u+1]))
                        - M * (1 - boiler_finish[u])
                )
                model += (
                        boiler_temp[u + 1]
                        <= max(boiler_max_temp, boiler_act_temp - sum(boiler_cooling[:u+1]))
                        + M * (1 - boiler_finish[u])
                )

            # alleen opwarmen starten onder de stookgrens of bij instant_start
            for u in range(U):
                if not boiler_instant_start or u > 0:
                    model += (
                            boiler_temp[u] <= boiler_stook_grens + M * (1 - boiler_start[u])
                    )

            # boiler_end_value
            # gewaardeerd tegen gemiddelde elektriciteitsprijs.
            boiler_end_value = (
                    (boiler_temp[U] - boiler_temp[0])
                    * boiler_heat_cap
                    / boiler_cop
                    * p_avg
            )

        ################################################
        #             electric vehicles
        ################################################
        EV = len(self.ev_options)
        actual_soc = []
        wished_level = []
        level_margin = []
        ready_u = []
        ev_ready_dt = []
        intervals_needed = []
        max_power = []
        energy_needed = []
        ev_plugged_in = []
        ev_position = []
        #  now_dt = dt.datetime.now()
        ev_charge_stages = []
        chargers_by_id = {charger.id: charger for charger in self.config.chargers}
        ampere_factor = []
        ev_instant_charge = []
        # Phase-aware EVs may have an unmet charging target.
        ev_allow_charge_shortfall = [ev.charger is not None for ev in self.ev_options]
        ev_phase_aware_instant_charge = []
        ev_switch_cost = []
        ev_was_charging = []
        ev_low_soc_cost = []
        ev_capacity = []
        ECS = []
        for e in range(EV):
            ev_capacity.append(self.ev_options[e].capacity)
            # plugged = self.get_state(self.ev_options["entity plugged in"]).state
            try:
                plugged_in = (
                    self.get_state(self.ev_options[e].entity_plugged_in).state == "on"
                )
            except Exception as ex:
                logging.error(f"EV: entity plugged in: {ex}")
                plugged_in = False
            ev_plugged_in.append(plugged_in)
            try:
                position = self.get_state(self.ev_options[e].entity_position).state
            except Exception as ex:
                logging.error(f"EV: entity position: {ex}")
                position = "away"
            ev_position.append(position)
            try:
                soc_state = float(
                    self.get_state(self.ev_options[e].entity_actual_level).state
                )
            except Exception as ex:
                logging.error(f"EV: entity actual level: {ex}")
                soc_state = 100.0
            if _start_ev_soc is not None:
                soc_state = _start_ev_soc

            # onderstaande regel eventueel voor testen
            # soc_state = min(soc_state, 90.0)

            actual_soc.append(soc_state)
            entity_ev_instant_start = self.ev_options[e].entity_instant_start
            if entity_ev_instant_start is None:
                instant_charge = False
            else:
                instant_charge = self.get_state(entity_ev_instant_start).state == "on"
            ev_instant_charge.append(instant_charge)
            ev_phase_aware_instant_charge.append(ev_allow_charge_shortfall[e] and instant_charge)
            if instant_charge:
                entity_ev_instant_level = self.ev_options[e].entity_instant_level
                if entity_ev_instant_level is None:
                    wished_lvl = 100.0
                else:
                    wished_lvl = float(self.get_state(entity_ev_instant_level).state)
            else:
                wished_lvl = float(
                    self.get_state(
                        self.ev_options[e].charge_scheduler.entity_set_level
                    ).state
                )
            wished_level.append(wished_lvl)
            ev_switch_cost.append(self.ev_options[e].switch_cost)
            ev_low_soc_cost.append(self.ev_options[e].low_soc_cost)
            level_margin.append(
                self.ev_options[e].charge_scheduler.level_margin
                if self.ev_options[e].charge_scheduler and not ev_phase_aware_instant_charge[e]
                else 0
            )
            ready_str = self.get_state(
                self.ev_options[e].charge_scheduler.entity_ready_datetime
            ).state
            if len(ready_str) > 9:
                # dus met datum en tijd
                ready = dt.datetime.strptime(ready_str, "%Y-%m-%d %H:%M:%S")
            else:
                ready = dt.datetime.strptime(ready_str, "%H:%M:%S")
                ready = dt.datetime(
                    start_dt.year,
                    start_dt.month,
                    start_dt.day,
                    ready.hour,
                    ready.minute,
                )
                if (ready.hour == start_dt.hour and ready.minute < start_dt.minute) or (
                    ready.hour < start_dt.hour
                ):
                    ready = ready + dt.timedelta(days=1)
            hours_avail = max(0, (ready - start_dt).total_seconds() / 3600)
            if instant_charge:
                # instant charge has no real deadline, so bound hours_avail by the
                # planning horizon instead of the (possibly stale) configured ready time
                horizon_end = tijd[U - 1] + dt.timedelta(seconds=hour_fraction[U-1] * 3600)
                hours_avail = max(0, (horizon_end - start_dt).total_seconds() / 3600)
            # model_dump() is required here: after building the list, two computed
            # keys ("power" and "accu_power") are injected into each dict at runtime
            # based on ampere × voltage and efficiency.  These derived values don't
            # exist on EVChargeStage, so plain mutable dicts are necessary.
            ev_stages = [s.model_dump() for s in self.ev_options[e].charge_stages]
            if ev_stages[0]["ampere"] != 0.0:
                ev_stages = [{"ampere": 0.0, "efficiency": 1}] + ev_stages
            if instant_charge and not ev_phase_aware_instant_charge[e]:
                ev_stages = [ev_stages[0], ev_stages[-1]]
            ev_charge_stages.append(ev_stages)
            ECS.append(len(ev_charge_stages[e]))
            max_ampere = ev_charge_stages[e][-1]["ampere"]
            try:
                max_ampere = float(max_ampere)
            except ValueError:
                max_ampere = 10
            charge_three_phase = self.ev_options[e].charge_three_phase.resolve(
                self.ha_getter
            )
            ampere_f = 3 if charge_three_phase else 1
            charger_id = self.ev_options[e].charger
            if charger_id is not None:
                # Use the same physical phases for energy, power and current limits.
                ampere_f = len(chargers_by_id[charger_id].grid_phases(ampere_f))
            ampere_factor.append(ampere_f)
            max_power.append(max_ampere * ampere_f * 230 / 1000)  # vermogen in kW
            logging.info(f"Instellingen voor laden van EV: {self.ev_options[e].name}")
            logging.info(f"Direct laden is {'aan' if instant_charge else 'uit'}")
            logging.info(" Ampere  Effic. Grid kW Accu kW")
            for cs in range(ECS[e]):
                if "efficiency" not in ev_charge_stages[e][cs]:
                    ev_charge_stages[e][cs]["efficiency"] = 1
                ev_charge_stages[e][cs]["power"] = (
                    ev_charge_stages[e][cs]["ampere"] * 230 * ampere_factor[e] / 1000
                )
                ev_charge_stages[e][cs]["accu_power"] = (
                    ev_charge_stages[e][cs]["power"]
                    * ev_charge_stages[e][cs]["efficiency"]
                )
                logging.info(
                    f"{ev_charge_stages[e][cs]['ampere']:>7.2f} "
                    f"{ev_charge_stages[e][cs]['efficiency']:>7.2f} "
                    f"{ev_charge_stages[e][cs]['power']:>7.2f} "
                    f"{ev_charge_stages[e][cs]['accu_power']:>7.2f}"
                )

            """
            #test voor bug
            ev_plugged_in.append(True)
            wished_level.append(float(
                self.get_state(self.ev_options[e]["charge scheduler"]["entity set level"]).state))
            ev_position.append("home")
            actual_soc.append(40)
            max_power.append(10 * 230 / 1000)
            #tot hier
            """
            logging.info(f"Capaciteit accu: {ev_capacity[e]} kWh")
            logging.info(f"Maximaal laadvermogen: {max_power[e]} kW")
            logging.info(f"Klaar met laden op: {ready.strftime('%d-%m-%Y %H:%M:%S')}")
            logging.info(f"Huidig laadniveau: {actual_soc[e]} %")
            logging.info(f"Gewenst laadniveau:{wished_level[e]} %")
            logging.info(f"Marge voor het laden: {level_margin[e]} %")
            logging.info(f"Locatie: {ev_position[e]}")
            logging.info(f"Ingeplugged:{ev_plugged_in[e]}")
            e_needed = ev_capacity[e] * (wished_level[e] - actual_soc[e]) / 100
            max_possible = (
                max_power[e] * hours_avail * ev_charge_stages[e][-1]["efficiency"]
            )
            # Charging is also planned when the EV is away or not plugged in,
            # so the target must be capped here too. Otherwise the model must
            # deliver more energy than fits before the deadline: INFEASIBLE.
            # Compare with tijd[0], as the planning check below does: a deadline
            # between the interval start and start_dt is still planned
            # (hours_avail is 0 then).
            if not ev_allow_charge_shortfall[e] and ready > tijd[0] and e_needed > max_possible:
                logging.warning(
                    f"Er is te weinig tijd om tot {wished_level[e]}% te laden"
                )
                wished_level[e] = actual_soc[e] + max_possible * 100 / ev_capacity[e]
                logging.info(f"Bijgesteld gewenst laadniveau:{wished_level[e]:.1f} %")
                e_needed = max_possible  # ev_capacity[e] * (wished_level[e] - actual_soc[e]) / 100
            e_needed = max(0, e_needed)  # nooit minder dan 0
            energy_needed.append(e_needed)  # in kWh
            logging.info(f"Benodigde netto energie: {energy_needed[e]:.3f} kWh")
            # uitgedrukt in aantal uren; bijvoorbeeld 1,5
            time_needed = energy_needed[e] / (
                max_power[e] * ev_charge_stages[e][-1]["efficiency"]
            )
            hrs_needed = math.floor(time_needed)
            min_needed = math.ceil((time_needed - hrs_needed) * 60)
            logging.info(f"Tijd nodig om te laden: {hrs_needed}:{min_needed} uur")
            if ev_phase_aware_instant_charge[e]:
                # Shared current may reduce charging power. Do not invent a
                # deadline from the car's maximum unconstrained power.
                ready = start_dt + dt.timedelta(hours=sum(hour_fraction))
            elif instant_charge:
                ready = start_dt + dt.timedelta(
                    hours=hrs_needed, minutes=min_needed
                )
            old_switch_state = self.get_state(self.ev_options[e].charge_switch).state
            old_ampere_state = self.get_state(
                self.ev_options[e].entity_set_charging_ampere
            ).state
            # afgerond naar boven in hele uren
            int_needed = math.ceil(
                time_needed if self.interval == "1hour" else time_needed * 4
            )
            intervals_needed.append(int_needed)
            logging.info(
                f"Afgerond naar hele intervallen: {intervals_needed[e]} "
                f"{self.interval_name}"
            )
            ev_was_charging.append(
                old_switch_state == "on"
                and ev_plugged_in[e]
                and ev_position[e] == "home"
            )
            logging.info(f"Stand laden schakelaar: {old_switch_state}")
            logging.info(f"Stand aantal ampere laden: {old_ampere_state} A")
            ready_index = U
            reden = ""
            if (wished_level[e] - level_margin[e]) <= actual_soc[e]:
                reden = (
                    f" werkelijk niveau ({actual_soc[e]:.1f}%) hoger is of gelijk aan "
                    f"gewenst niveau ({wished_level[e]:.1f}% minus de marge "
                    f"{level_margin[e]}%),"
                )
            """
            if not (ev_position[e] == "home"):
                reden = reden + " auto is niet huis,"
            if not ev_plugged_in[e]:
                reden = reden + " auto is niet ingeplugd,"
            """
            if ready <= start_dt:
                reden = reden + f" opgegeven tijdstip ({ready!s}) is verouderd,"
            if not ev_phase_aware_instant_charge[e] and tijd[U - 1] < ready:
                reden = reden + (
                    f" opgegeven tijdstip ({ready!s}) ligt voorbij de "
                    f"planningshorizon ({tijd[U - 1]}),"
                )
            if (
                # ev_plugged_in[e]
                # and (ev_position[e] == "home")
                (wished_level[e] - level_margin[e] > actual_soc[e])
                and (tijd[0] < ready)
                and (
                    not ev_phase_aware_instant_charge[e]
                    or (ev_plugged_in[e] and ev_position[e] == "home")
                )
            ):
                if ev_phase_aware_instant_charge[e]:
                    ready_index = U - 1
                else:
                    for u in range(U):
                        interval_start = max(tijd[u], start_dt)
                        interval_end = interval_start + dt.timedelta(
                            hours=hour_fraction[u]
                        )
                        if interval_end >= ready:
                            ready_index = u
                            break
            if ready_index == U:
                if len(reden) > 0:
                    reden = reden[:-1] + "."
                logging.info(f"Opladen wordt niet ingepland, omdat{reden}")
            else:
                logging.info("Opladen wordt ingepland.")
            ready_u.append(ready_index)
            ev_ready_dt.append(ready)

        # charger_on = [[model.add_var(var_type=BINARY) for u in range(U)] for e in range(EV)]
        # charger_ampere = [[model.add_var(var_type=CONTINUOUS, lb=0,
        #                     ub= charge_stages[e][-1]["ampere"])
        #                     for cs in range(ECS[e])] for e in range(EV)]
        stage_consumption = [
            [
                [
                    model.add_var(var_type=CONTINUOUS, lb=0, ub=max_power[e])
                    for _ in range(U)
                ]
                for _ in range(ECS[e])
            ]
            for e in range(EV)
        ]
        stage_factor = [
            [
                [model.add_var(var_type=CONTINUOUS, lb=0, ub=1) for _ in range(U)]
                for _ in range(ECS[e])
            ]
            for e in range(EV)
        ]
        stage_on = [
            [[model.add_var(var_type=BINARY) for _ in range(U)] for _ in range(ECS[e])]
            for e in range(EV)
        ]

        # Optional, conservative phase-aware physical charger and group limits.
        # A partial charging stage reserves its selected amperage for the whole interval.
        grid_phase_limits = self.config.grid.phase_limits
        phase_balance = PhaseCurrentBalance(U) if grid_phase_limits is not None else None
        if phase_balance is not None:
            logging.info(
                "Per-phase import/export planning for mapped AC devices; "
                "unmodeled flows require reserves."
            )
            for ev in self.ev_options:
                if ev.charger is None:
                    logging.warning("EV %s has no charger mapping; not in phase current balance", ev.name)
        c_ev = [
            [
                model.add_var(var_type=CONTINUOUS, lb=0, ub=max_power[e])
                for _ in range(U)
            ]
            for e in range(EV)
        ]  # consumption charger

        p_ev = [
            [
                model.add_var(var_type=CONTINUOUS, lb=0)  # , ub=max_power[e])
                for _ in range(U)
            ]
            for _ in range(EV)
        ]  # consumption vermogen in kW

        ev_accu_in = [
            [
                model.add_var(var_type=CONTINUOUS, lb=0, ub=max_power[e])
                for _ in range(U)
            ]
            for e in range(EV)
        ]  # load battery in kWh

        ev_soc_kwh = [
            [
                model.add_var(var_type=CONTINUOUS, lb=0)
                for _ in range(U)
            ]
            for e in range(EV)
        ]  # soc in kWh na ieder interval

        ev_is_on = [
            [model.add_var(var_type=BINARY) for _ in range(U)] for _ in range(EV)
        ]

        ev_is_off = [
            [model.add_var(var_type=BINARY) for _ in range(U)] for _ in range(EV)
        ]

        ev_is_partial = [
            [model.add_var(var_type=BINARY) for _ in range(U)] for _ in range(EV)
        ]

        ev_boundary_stop = [
            [model.add_var(var_type=BINARY) for _ in range(U)] for _ in range(EV)
        ]

        ev_partial_sum = [
            model.add_var(var_type=INTEGER, lb=0) for e in range(EV)
        ]  # sum is_partial

        ev_boundary_sum = [
            model.add_var(var_type=INTEGER, lb=0) for e in range(EV)
        ]  # sum is_boundaru

        ev_start_stops_sum = [
            model.add_var(var_type=INTEGER, lb=0) for e in range(EV)
        ]  # sum of ev starts

        ev_delta_soc = [
            [model.add_var(var_type=CONTINUOUS, lb=0) for _ in range(U)]
            for _ in range(EV)
        ]  # delta soc in kWh between wished and actual

        low_soc_penalty_int = [
            [model.add_var(var_type=CONTINUOUS, lb=0) for _ in range(U)]
            for _ in range(EV)
        ]  # penalty per interval in eur

        ev_energy_slack = 0.001  # kWh
        shortfall_ev_indices = [
            e for e in range(EV)
            if ev_allow_charge_shortfall[e] and energy_needed[e] > 0 and ready_u[e] < U
        ]
        instant_ev_indices = [e for e in shortfall_ev_indices if ev_phase_aware_instant_charge[e]]
        scheduled_ev_indices = [e for e in shortfall_ev_indices if not ev_phase_aware_instant_charge[e]]
        # minimale schakelduur voor de laadpaal (seconden). Korter is niet
        # uitvoerbaar: een relais dat een paar seconden dichtvalt levert niets
        # nuttigs op, en de stoptijd wordt afgerond op hele minuten.
        ev_min_duty_s = 300.0

        for e in range(EV):
            if (energy_needed[e] > 0) and (ready_u[e] < U):
                # kleinste hoeveelheid energie die met deze minimumduur nog
                # geleverd kan worden (kWh). Is er minder nodig, dan zou de eis
                # het model onoplosbaar maken en slaan we hem over.
                min_stage_accu = min(
                    ev_charge_stages[e][cs]["accu_power"]
                    for cs in range(1, ECS[e])
                    if ev_charge_stages[e][cs]["accu_power"] > 0
                )
                min_deliverable = min_stage_accu * ev_min_duty_s / 3600
                apply_min_duty = energy_needed[e] >= min_deliverable + ev_energy_slack
                if not apply_min_duty:
                    logging.info(
                        f"EV {self.ev_options[e].name}: minimale schakelduur van "
                        f"{ev_min_duty_s:.0f} s wordt niet toegepast; er is maar "
                        f"{energy_needed[e]:.3f} kWh nodig en de kortste "
                        f"schakelactie levert al {min_deliverable:.3f} kWh."
                    )

                for u in range(ready_u[e] + 1):
                    # laden, alles uitgedrukt in vermogen kW
                    if ev_phase_aware_instant_charge[e]:
                        hr_fraction = hour_fraction[u]
                    else:
                        hr_fraction = available_ev_interval_hours(
                            tijd[u], start_dt, ev_ready_dt[e], hour_fraction[u],
                        )

                    # stage_factor is een fractie van hr_fraction, niet van een
                    # heel uur. De minimale duty verschilt dus per interval. Is
                    # het interval zelf korter dan de minimumduur, dan wordt
                    # min_duty 1: helemaal aan of helemaal uit.
                    if apply_min_duty and hr_fraction > 0:
                        min_duty = min(1.0, ev_min_duty_s / (hr_fraction * 3600))
                    else:
                        min_duty = 0.0

                    for cs in range(ECS[e]):
                        model += stage_on[e][cs][u] - stage_factor[e][cs][u] <= 0.9999
                        model += stage_on[e][cs][u] - stage_factor[e][cs][u] >= 0
                        # een echte stap staat uit, of draait minstens
                        # ev_min_duty_s seconden
                        if cs >= 1 and min_duty > 0:
                            model += (
                                stage_factor[e][cs][u] >= min_duty * stage_on[e][cs][u]
                            )

                    for cs in range(ECS[e]):
                        # daadwerkelijk ac verbruik (kWh) per stage =
                        # vermogen van de stap x oplaadfactor (0..1) x uur-fractie
                        model += (
                            stage_consumption[e][cs][u]
                            == ev_charge_stages[e][cs]["power"]
                            * stage_factor[e][cs][u]
                            * hr_fraction
                        )
                        """
                        # idem met schakelaar
                        model += (
                            stage_consumption[e][cs][u]
                            <= max_power[e] * stage_on[e][cs][u]
                        )
                        """
                    # som van alle oplaadfactoren is 1
                    model += (xsum(stage_factor[e][cs][u] for cs in range(ECS[e]))) == 1

                    # per interval mag maar een echte laadstap aan staan.
                    # een lader kan niet tegelijk op 6 A en op 10 A staan.
                    # stap 0 (0 A) doet hier niet mee: die vangt het deel van
                    # het interval op waarin niet geladen wordt. zo blijft
                    # deellading binnen een interval mogelijk.
                    model += (
                        xsum(stage_on[e][cs][u] for cs in range(ECS[e])[1:])
                    ) <= 1
                    model += c_ev[e][u] == xsum(
                        stage_consumption[e][cs][u] for cs in range(ECS[e])
                    )

                    # het vermogen per ev per uur
                    model += p_ev[e][u] == xsum(
                        ev_charge_stages[e][cs]["power"] * stage_on[e][cs][u]
                        for cs in range(ECS[e])[1:]
                    )

                    model += ev_accu_in[e][u] == xsum(
                        ev_charge_stages[e][cs]["accu_power"]
                        * hr_fraction
                        * stage_factor[e][cs][u]
                        for cs in range(ECS[e])
                    )

                    if u == 0:
                        model += (
                            ev_soc_kwh[e][u]
                            == actual_soc[e] * ev_capacity[e] / 100 + ev_accu_in[e][u]
                        )
                    else:
                        model += (
                            ev_soc_kwh[e][u] == ev_soc_kwh[e][u - 1] + ev_accu_in[e][u]
                        )
                    model += ev_delta_soc[e][u] == wished_level[e] * ev_capacity[e] / 100 - \
                             ev_soc_kwh[e][u]
                    model += low_soc_penalty_int[e][u] == ev_delta_soc[e][u] * ev_low_soc_cost[e] * \
                                 hour_fraction[u]

                eps = 0.0001
                for u in range(U)[: ready_u[e] + 1]:
                    # ev_is_off
                    # model += sf >= ev_is_off[e][u]
                    model += stage_factor[e][0][u] >= ev_is_off[e][u]
                    model += stage_factor[e][0][u] <= 1 - eps + eps * ev_is_off[e][u]

                    # ev_is_on
                    # model += sf <= 1 - ev_is_on[e][u]
                    model += stage_factor[e][0][u] <= (1 - ev_is_on[e][u])

                    # ev_is_partial
                    # model += sf >= eps * ev_is_partial[e][u]
                    model += stage_factor[e][0][u] >= eps * ev_is_partial[e][u]

                    # model += sf <= (1 - eps) * ev_is_partial[e][u] + ev_is_off[e][u]
                    model += (
                        stage_factor[e][0][u]
                        <= (1 - eps) * ev_is_partial[e][u] + ev_is_off[e][u]
                    )

                    # precies één toestand
                    model += (
                        ev_is_on[e][u] + ev_is_off[e][u] + ev_is_partial[e][u]
                    ) == 1

                    if u == ready_u[e]:
                        model += ev_boundary_stop[e][u] == ev_is_on[e][u]
                    else:
                        model += ev_boundary_stop[e][u] <= ev_is_on[e][u]
                        model += ev_boundary_stop[e][u] <= ev_is_off[e][u + 1]
                        model += ev_boundary_stop[e][u] >= (
                            ev_is_on[e][u] + ev_is_off[e][u + 1] - 1
                        )

                # zonder stop-entiteit kan de lader niet halverwege een
                # interval stoppen. interval 0 moet dan helemaal aan of
                # helemaal uit zijn. alleen interval 0 telt, want alleen dat
                # interval wordt echt naar de lader gestuurd; de rest van het
                # plan wordt later opnieuw berekend.
                can_stop = (
                    not ev_instant_charge[e] or ev_phase_aware_instant_charge[e]
                ) and (self.ev_options[e].entity_stop_charging is not None)
                if not can_stop and ev_phase_aware_instant_charge[e]:
                    # Without a stop entity, a partial first interval is only
                    # allowed to finish the target (as in legacy instant mode).
                    # Real charging may continue until the next calculation.
                    model += ev_delta_soc[e][0] <= (
                        ev_energy_slack
                        + energy_needed[e] * (1 - ev_is_partial[e][0])
                    )
                elif (not can_stop) and (ready_u[e] > 0):
                    model += ev_is_partial[e][0] == 0

                model += ev_partial_sum[e] == xsum(
                    ev_is_partial[e][u] for u in range(ready_u[e] + 1)
                )
                model += ev_boundary_sum[e] == xsum(
                    ev_boundary_stop[e][u] for u in range(ready_u[e] + 1)
                )

                stops = ev_partial_sum[e] + ev_boundary_sum[e]
                if ev_allow_charge_shortfall[e]:
                    # Zero cycles are valid when no charging fits. For a session
                    # already in progress, only a continuation at u=0 is free.
                    if ev_was_charging[e]:
                        free_cycle = 1 - ev_is_off[e][0]
                    else:
                        free_cycle = model.add_var(var_type=BINARY)
                        model += stops >= free_cycle
                        model += stops <= 2 * (ready_u[e] + 1) * free_cycle
                    model += ev_start_stops_sum[e] == 2 * (stops - free_cycle)
                else:
                    initial_interruption = 2 * ev_is_off[e][0] if ev_was_charging[e] else 0
                    model += ev_start_stops_sum[e] == 2 * (stops - 1) + initial_interruption

                # equality relaxed to a small epsilon band: energy_needed[e]
                # is computed outside the model via `hours_avail` (raw
                # timestamp subtraction), while the sum below is realized
                # inside the model via the independently-derived
                # hour_fraction[u] / hr_fraction chain. These normally agree
                # to many decimal places but are not guaranteed bit-
                # identical; pinning to an exact equality at the computed
                # ceiling (max_possible, see energy_needed[e] derivation
                # above) can turn a trivially-achievable target into a hard
                # infeasibility from float noise alone. 1 Wh (0.001 kWh) is
                # far below anything physically meaningful here.
                model += (
                    xsum(ev_accu_in[e][u] for u in range(ready_u[e] + 1))
                    <= energy_needed[e] + ev_energy_slack
                )
                if not ev_allow_charge_shortfall[e]:
                    model += (
                        xsum(ev_accu_in[e][u] for u in range(ready_u[e] + 1))
                        >= energy_needed[e] - ev_energy_slack
                    )
                for u in range(U)[ready_u[e] + 1 :]:
                    model += c_ev[e][u] == 0
                    model += p_ev[e][u] == 0
                    model += ev_accu_in[e][u] == 0
                    model += ev_is_partial[e][u] == 0
                    model += ev_boundary_stop[e][u] == 0
                    model += ev_delta_soc[e][u] == 0
                    model += low_soc_penalty_int[e][u] == 0
                    model += ev_is_off[e][u] == 1
                    model += ev_is_on[e][u] == 0
                    for cs in range(ECS[e]):
                        model += stage_on[e][cs][u] == 0

                """
                max_beschikbaar = 0
                for u in range(ready_u[e] + 1):
                    model += c_ev[e][u] <= charger_on[e][u] * hour_fraction[u] * max_power[e]
                    max_beschikbaar += hour_fraction[u] * max_power[e]
                for u in range(ready_u[e] + 1, U):
                    model += charger_on[e][u] == 0
                    model += c_ev[e][u] == 0
                model += xsum(charger_on[e][j] for j in range(ready_u[e] + 1)) == hours_needed[e]
                model += xsum(c_ev[e][u] for u in range(ready_u[e] + 1)) == 
                            min(max_beschikbaar, energy_needed[e])
                """
            else:
                model += xsum(c_ev[e][u] for u in range(U)) == 0
                for cs in range(ECS[e]):
                    for u in range(U):
                        model += stage_on[e][cs][u] == 0
                for u in range(U):
                    model += c_ev[e][u] == 0
                    model += p_ev[e][u] == 0
                    model += ev_accu_in[e][u] == 0
                    model += ev_is_partial[e][u] == 0
                    model += ev_boundary_stop[e][u] == 0
                    model += ev_is_off[e][u] == 1
                    model += ev_is_on[e][u] == 0
                model += ev_boundary_sum[e]== 0
                model += ev_partial_sum[e] == 0
                model += ev_start_stops_sum[e] == 0

        ##################################################################
        #            salderen                                            #
        ##################################################################
        # total consumption per hour: base_load plus accuload
        # inkoop + pv + accu_out = teruglevering + base_cons + accu_in + boiler+ev+ruimteverwarming
        # in code:  c_l + pv + accu_out = c_t + b_l + accu_in + hw + ev + rv
        # c_l : verbruik levering
        # c_t : verbruik teruglevering met saldering
        # c_t_notax : verbruik teruglevering zonder saldering
        # pv : opwekking zonnepanelen

        # anders geschreven c_l = c_t + ct_notax + b_l + accu_in + hw + rv - pv - accu_out
        # continue variabele c consumption in kWh/h
        # minimaal 20 kW terugleveren max 20 kW leveren (3 x 25A = 17,5 kW)
        # instelbaar maken?
        # levering
        c_l = [
            model.add_var(
                var_type=CONTINUOUS, lb=0, ub=self.grid_max_power * hour_fraction[u]
            )
            for u in range(U)
        ]
        # teruglevering
        c_t = [
            model.add_var(
                var_type=CONTINUOUS, lb=0, ub=self.grid_max_power * hour_fraction[u]
            )
            for u in range(U)
        ]
        c_l_on = [model.add_var(var_type=BINARY) for _ in range(U)]
        c_t_on = [model.add_var(var_type=BINARY) for _ in range(U)]

        # netto per uur alleen leveren of terugleveren niet tegelijk?
        for u in range(U):
            model += c_l[u] <= c_l_on[u] * self.grid_max_power * hour_fraction[u]
            model += c_t[u] <= c_t_on[u] * self.grid_max_power * hour_fraction[u]
            model += c_l_on[u] + c_t_on[u] <= 1

        #####################################
        #              heatpump             #
        #####################################
        p_hp = None
        h_hp = None
        c_hp = [
            model.add_var(var_type=CONTINUOUS, lb=0, ub=20) for _ in range(U)
        ]  # Electricity consumption per hour
        hp_on = [
            model.add_var(var_type=BINARY) for _ in range(U)
        ]  # If on the pump will run in that hour
        self.hp_present = (
            self.heating_options.heater_present if self.heating_options else False
        )
        if not self.hp_present:
            logging.info("Warmtepomp niet aanwezig - warmtepomp wordt niet ingepland")
            self.hp_enabled = False
        else:
            entity_hp_enabled = self.heating_options.entity_hp_enabled
            self.hp_enabled = (entity_hp_enabled is None) or (
                self.get_state(entity_hp_enabled).state == "on"
            )
            if not self.hp_enabled:
                logging.info("Warmtepomp staat uit - warmtepomp wordt niet ingepland")
        # de dag van de berekening, niet de klok (zie de baseload)
        calc_day = dt.datetime.combine(start_dt.date(), dt.datetime.min.time())
        if self.hp_enabled:
            # "adjustment" : keuze uit "on/off" | "power" | "heating curve", default "power"
            self.hp_adjustment = (self.heating_options.adjustment or "power").lower()
            # degree days
            base_temp = self.heating_options.degree_days_base_temperature
            logging.info(f"Stookgrens (graaddagen): {base_temp:.1f} °C")
            degree_days_today = self.meteo.calc_graaddagen(
                date=calc_day, weighted=True, base_temp=base_temp
            )
            logging.info(f"Gewogen graaddagen vandaag: {degree_days_today:.1f} K.day")
            if U > self.steps_day:
                degree_days_tomorrow = self.meteo.calc_graaddagen(
                    date=calc_day + dt.timedelta(days=1),
                    weighted=True,
                    base_temp=base_temp,
                )
                logging.info(
                    f"Gewogen graaddagen morgen: {degree_days_tomorrow:.1f} K.day"
                )
            else:
                degree_days_tomorrow = 0
            degree_days = degree_days_today + degree_days_tomorrow
            logging.info(f"Gewogen graaddagen totaal: {degree_days:.1f} K.day")

            # degree days factor kWh th / K.day
            degree_days_factor = self.heating_options.degree_days_factor.resolve(
                self.ha_getter
            )
            if degree_days_factor < 0.1:
                logging.warning(
                    f"Je graaddag factor ({degree_days_factor:.4f} kWh/K.day) "
                    f"staat heel laag ingesteld. klopt dit wel?"
                )
            else:
                logging.info(f"Degree days factor: {degree_days_factor:.1f} kWh/K.day")
            logging.info(
                f"Totaal benodigde warmte: {(degree_days * degree_days_factor):.1f} kWh"
            )

            # heat produced
            entity_heat_produced = self.heating_options.entity_heat_produced
            if entity_heat_produced is not None:
                heat_produced = float(self.get_state(entity_heat_produced).state)
            else:
                heat_produced = 0
            logging.info(f"Reeds geproduceerde warmte: {heat_produced:.1f} kWh")

            # heat needed
            heat_needed = max(0.0, (degree_days * degree_days_factor) - heat_produced)
            logging.info(f"Nog benodigde warmte: {heat_needed:.1f} kWh")
            if heat_needed <= 0:
                logging.info("Geen warmte nodig: warmtepomp wordt niet ingepland")
                self.hp_enabled = False

        if not self.hp_enabled:
            for u in range(U):
                model += c_hp[u] == 0
                model += hp_on[u] == 0
        else:
            # self.hp_enabled == True
            logging.info(f"Regeling warmtepomp: {self.hp_adjustment}")

            # heat demand: off, eco, max
            entity_hp_heat_demand = self.heating_options.entity_hp_heat_demand
            # Is er warmte vraag - zo ja, dan inplannen vanaf interval 0
            if entity_hp_heat_demand is None:
                self.hp_heat_demand = "eco"
            else:
                self.hp_heat_demand = self.get_state(entity_hp_heat_demand).state
            if self.hp_heat_demand == "on":
                self.hp_heat_demand = "max"
            logging.info(f"Actuele warmtevraag: {self.hp_heat_demand}")

            # implement min_run_length
            min_run_length = int(
                self.heating_options.min_run_length
            )  # Minimum run lengte hp in uren - 1h als niet gedefinieerd
            min_run_length = min(
                max(min_run_length, 1), 5
            )  # Alleen waarde tussen 1 en 5 uur mogelijk
            logging.info(f"Minimale runlengte {min_run_length} uur")

            # geproduceerde warmte kWh per uur
            h_hp = [
                model.add_var(var_type=CONTINUOUS, lb=0, ub=10000) for _ in range(U)
            ]

            # maximaal 48 uur vooruit plannen
            hours_avail = min(48, sum(hour_fraction))
            hp_horizon = hours_avail
            hours_boiler_direct_opwarmen = 0
            if boiler_heated_by_heatpump:
                intervals_boiler_direct_opwarmen = max(0,boiler_min_temp - boiler_act_temp) / (boiler_heating_rate[1]-boiler_cooling[1])
                if boiler_instant_start:
                    intervals_boiler_direct_opwarmen += max(0,(boiler_max_temp - max(boiler_act_temp, boiler_min_temp))) / (boiler_heating_rate[1]-boiler_cooling[1])
                hours_boiler_direct_opwarmen = intervals_boiler_direct_opwarmen * self.interval_s/3600
                boiler_heating_hours = hours_boiler_direct_opwarmen + math.ceil(boiler_cooling[1] * hours_avail / boiler_heating_rate[1])
                hours_avail -= boiler_heating_hours
            logging.info(f"Beschikbaar zijn: {hours_avail} uur")

            if self.hp_adjustment == "on/off":
                hp_hours = 0
                if heat_needed > 0:
                    logging.info("On/off warmtepomp wordt ingepland")
                    avg_temp_today = self.meteo.get_avg_temperature(calc_day)
                    logging.info(
                        f"Gem. buitentemperatuur vandaag: {avg_temp_today:.1f} °C"
                    )
                    if U > self.steps_day:
                        avg_temp_tomorrow = self.meteo.get_avg_temperature(
                            date=calc_day + dt.timedelta(days=1)
                        )
                        logging.info(
                            f"Gem. buitentemperatuur morgen: {avg_temp_tomorrow:.1f} °C"
                        )
                        avg_temp = (avg_temp_today + avg_temp_tomorrow) / 2
                    else:
                        avg_temp = avg_temp_today
                    entity_avg_temp = self.heating_options.entity_avg_outside_temp
                    if entity_avg_temp is None:
                        logging.warning(
                            "Geen entity om gem. temperatuur te exporteren"
                        )
                    else:
                        try_ha_write(self.set_value, entity_avg_temp, value=round(avg_temp, 1))
                    logging.info(
                        f"Voorspelde gemiddelde buiten temperatuur: {avg_temp:.1f} °C"
                    )

                    # Get COP and heatpump power from HA
                    entity_hp_cop = self.heating_options.entity_hp_cop
                    if entity_hp_cop is not None:
                        cop = float(self.get_state(entity_hp_cop).state)
                    else:
                        cop = 4
                    logging.info(f"COP: {cop:.1f}")
                    # Default COP if no entity from HA
                    entity_hp_power = self.heating_options.entity_hp_power
                    if entity_hp_power is not None:
                        hp_power = float(self.get_state(entity_hp_power).state)
                    else:
                        hp_power = 1.5  # Default power in kW if no entity from HA
                    if hp_power > 50:
                        logging.warning(
                            f"Het elektrisch-vermogen van de wp is te hoog: "
                            f"{hp_power:.1f} kW-e"
                            f"Voor de planning wordt uitgegaan van 1,5 kW-e"
                        )
                    else:
                        logging.info(f"Elektrisch vermogen: {hp_power:.1f} kW-e")
                    logging.info(f"Thermisch vermogen: {hp_power * cop:.1f} kW-th")

                    e_needed = heat_needed / cop
                    # Elektrical energy needed in kWh
                    hp_hours = math.ceil(e_needed / hp_power)
                    if hp_hours > hours_avail:
                        heat_needed = hours_avail * hp_power * cop
                    hp_hours = min(hp_hours, hours_avail)

                    # Number of hours the heat pump still has to run
                    if hp_hours < min_run_length:
                        # Ensure pump runs for at least min_run_length hours
                        hp_hours = min(min_run_length, hours_avail)
                    hp_hours = math.ceil(hp_hours)
                    logging.info(f"Ingepland worden: {hp_hours} uur")

                    # constraint 6 : -> consumption
                    for u in range(U):
                        model += c_hp[u] == hp_power * hp_on[u] * hour_fraction[u]
                        model += h_hp[u] == c_hp[u] * cop

                    for u in range(U):
                        model += c_hp[u] == hp_power * hp_on[u] * hour_fraction[u]
                else:
                    logging.info(
                        "Geen warmtebehoefte - warmtepomp wordt niet ingepland"
                    )
                    model += c_hp[0] == 0
                    model += hp_on[0] == 0
                model += xsum(h_hp[u] for u in range(U)) >= heat_needed
                # tot hier hp_adjustment == on/off
            else:
                # vanaf hier hp_adjustment == "power" or "heating curve"
                logging.info(
                    "Warmtepomp met power-regeling/stooklijnverschuiving wordt ingepland."
                )
                # model_dump() converts HeatingStage objects to plain dicts so that
                # dict-subscript notation can be used throughout the MIP model build loop.
                # Could be converted to attribute access (only ~8 downstream references),
                # but kept consistent with the battery stage pattern above.
                # The zero-power sentinel and sort order are guaranteed by
                # HeatingConfig.validate_stages_sorted.
                hp_stages = [s.model_dump() for s in self.heating_options.stages]
                S = len(hp_stages)
                # COP factor per interval from the forecast outdoor temperature
                # (1.0 without a cop_temperature_curve, or when the forecast is missing)
                cop_curve = self.heating_options.cop_temperature_curve
                cop_factor = [
                    1.0
                    if t is None or math.isnan(t)
                    else cop_temperature_factor(cop_curve, t)
                    for t in temp_out
                ]
                if cop_curve:
                    logging.info(
                        f"COP-factor buitentemperatuur: {min(cop_factor):.2f} - "
                        f"{max(cop_factor):.2f}"
                    )
                # p_hp[s][u]: het gevraagde vermogen in W in dat uur
                p_hp = [
                    [
                        model.add_var(
                            var_type=CONTINUOUS, lb=0, ub=hp_stages[s]["max_power"]
                        )
                        for _ in range(U)
                    ]
                    for s in range(S)
                ]

                """
                # schijven aan/uit, iedere schijf kan maar een keer in een interval
                hp_s_on = [
                    [model.add_var(var_type=BINARY) for _ in range(U)] for _ in range(S)
                ]
                """
                # hp_s_w[s][u] : weegfactor per stage s per interval u
                hp_s_w = [
                    [model.add_var(var_type=CONTINUOUS, lb=0, ub=1) for _ in range(S)]
                    for _ in range(U)
                ]

                # verbruik per interval
                for u in range(U):
                    # som van alle weegfactoren == 1
                    if boiler_heated_by_heatpump:
                        model += (
                            xsum(hp_s_w[u][s] for s in range(S)) + boiler_heat[u] == 1
                        )
                    else:
                        model += xsum(hp_s_w[u][s] for s in range(S)) == 1
                    # verbruik in kWh is totaal vermogen in W/1000
                    model += (
                        c_hp[u]
                        == (xsum(p_hp[s][u] for s in range(S)))
                        * hour_fraction[u]
                        / 1000
                    )

                # beschikbaar vermogen x aan/uit, want p_hpx[u] X hpx_on[u] kan niet
                for u in range(U):
                    for s in range(S):
                        model += p_hp[s][u] == hp_stages[s]["max_power"] * hp_s_w[u][s]
                    # _link_pwl legt ook sum(hp_s_w[u][1:]) == hp_on[u] vast
                    _link_pwl(model, hp_s_w[u][1:], exact=True, gate=hp_on[u])

                    # geproduceerde warmte = vermogen in W * COP_schijf /1000 in kWh
                    model += (
                        h_hp[u]
                        == xsum(
                            (p_hp[s][u] * hp_stages[s]["cop"] * cop_factor[u] / 1000)
                            for s in range(S)
                        )
                        * hour_fraction[u]
                    )

                # max/min te produceren warmte per interval, met de COP-factor
                # van dat interval (extensie-intervallen tellen voor een heel uur)
                nom_max_power = hp_stages[-1]["max_power"] * hp_stages[-1]["cop"] / 1000
                nom_min_power = hp_stages[1]["max_power"] * hp_stages[1]["cop"] / 1000

                max_heat_prod = sum(
                    nom_max_power * cop_factor[u] * hour_fraction[u] for u in range(U)
                ) * hours_avail/sum(hour_fraction)
                min_heat_prod = sum(
                    nom_min_power * cop_factor[u] * hour_fraction[u] for u in range(U)
                ) * hours_avail/sum(hour_fraction)
                # gemiddeld vermogen over de beschikbare uren
                if hours_avail > 0:
                    max_heat_power = max_heat_prod / hours_avail
                    min_heat_power = min_heat_prod / hours_avail
                else:
                    max_heat_power = nom_max_power
                    min_heat_power = nom_min_power
                logging.info(
                    f"Maximaal warmteproducerend vermogen: {max_heat_power:.2f} kW"
                )
                logging.info(
                    f"Minimaal warmteproducerend vermogen: {min_heat_power:.2f} kW"
                )
                logging.info(f"Aantal beschikbare uren: {hours_avail:.2f}")
                logging.info(
                    f"Maximaal te produceren hoeveelheid warmte: {max_heat_prod:.1f} kWh"
                )
                logging.info(
                    f"Minimaal te produceren hoeveelheid warmte: {min_heat_prod:.1f} kWh"
                )

                # som van alle geproduceerde warmte == benodigde warmte
                if max_heat_prod < heat_needed:
                    logging.warning(f"Er is te weinig vermogen en/of tijd beschikbaar om de "
                                    f"gevraagde warmte ({heat_needed:.1f} kWh) te produceren;"
                                    f"er wordt maximaal {max_heat_prod:.1f} kWh productie ingepland")
                heat_needed = min(heat_needed, max_heat_prod)

                hp_hours = hp_horizon
                """
                if heat_needed < min_heat_prod:
                    hp_hours = heat_needed / min_heat_power
                else:
                    hp_hours = hours_avail * 0.9
                hp_hours = math.floor(hp_hours)
                logging.info(f"Aantal in te plannen uren: {hp_hours:.1f}")
                """

                #minimaal alle benodigde warmte inplannen
                model += xsum(h_hp[u] for u in range(U)) >= heat_needed
            # tot hier alleen power en heat-curve regeling

            # vanaf hier alle hp-regelingen
            hp_plan_hours = hp_horizon
            # vanaf hier voor weer voor alle regelingen
            # als er geen warmtevraag is eerste uur geen verbruik
            if self.hp_heat_demand == "off":
                for u in range(1 if self.interval == "1hour" else 4):
                    model += c_hp[u] == 0
                    model += hp_on[u] == 0
            # als er dringende warmtevraag is eerste uur wel verbruik
            elif self.hp_heat_demand == "max":
                for u in range(1 if self.interval == "1hour" else 4):
                    model += hp_on[u] == 1

            # is de wp al aan het draaien
            run_hours = (
                -1
                if entity_heat_produced is None
                else report.get_heatpump_run_hours(entity_heat_produced)
            )
            if run_hours < 0:
                logging.info("Kan starturen wp niet bepalen")
                if run_hours == -1:
                    logging.info("geen wp-sensor(s) geconfigureerd")
                if run_hours == -2:
                    logging.info("geen data in geconfigureerde wp-sensor(s)")
                run_hours = 0

            # If the pump will start in that interval
            hp_start = [
                model.add_var(var_type=BINARY) for _ in range(U)
            ]
            # If the pump will stop in that interval
            hp_stop = [
                model.add_var(var_type=BINARY) for _ in range(U)
            ]

            # aantal ingeplande uren.
            planned_hours = 0
            # aantal uren dat moet worden doorgedraaid als hp al draait
            if run_hours > 0 and hours_boiler_direct_opwarmen <= 0 and self.hp_heat_demand != "off":
                run_hours_at_start = min_run_length - run_hours
            else:
                run_hours_at_start = 0

            for u in range(U):
                # alleen inplannen binnen de hp horizon
                if planned_hours >= hp_plan_hours:
                    model += hp_on[u] == 0
                else:
                    planned_hours += hour_fraction[u]
                    # Relatie tussen aan/uit, starten en stoppen
                    if u == 0:
                        model += (
                               hp_on[u] - (run_hours > 0) == hp_start[u] - hp_stop[u]
                        )
                    else:
                        model += (
                                hp_on[u] - hp_on[u-1] == hp_start[u] - hp_stop[u]
                        )

                    # Niet tegelijkertijd starten en stoppen
                    model += hp_start[u] + hp_stop[u] <= 1

                    # Minimale draaitijd na iedere start
                    if sum(hour_fraction[:u]) < run_hours_at_start:
                        elapsed = run_hours + sum(hour_fraction[:u])
                        model += hp_on[u] == 1
                    else:
                        elapsed = 0
                    for j in range(u, U):
                        elapsed += hour_fraction[j]
                        model += hp_on[j] >= hp_start[u]
                        if elapsed >= min_run_length:
                            break

                    # is resterende tijd lang genoeg
                    remaining_time = sum(hour_fraction[u:])
                    if remaining_time < min_run_length:
                        # Start verbieden
                        model += hp_start[u] == 0

                    # boiler en hp mogen niet tegelijk verwarmen
                    if boiler_heated_by_heatpump:
                        model += hp_on[u] + boiler_heat[u] <= 1

        ########################################################################
        # apparaten /machines
        ########################################################################
        program_selected = []  # naam geselecteerd programma
        M = len(self.machines)  # aantal geconfigureerde machines
        R = []  # aantal mogelijke runs
        RL = []  # lengte van een run = aantal stappen van een kwartier
        KW = []  # aantal kwartieren in een planningswindow
        ma_uur_kw = []  # per machine een list met beschikbare kwartieren
        ma_kw_dt = []  # per machine een list op welk tijdstip een kwartier begint
        program_index = []  # nummer in de lijst welk programma van een machine gaat draaien
        ma_name = []  # naam van de machine
        # entity voor opvragen vorig en teruggeven berekend nieuw start-tijdstip
        ma_entity_plan_start = []
        # entity voor opvragen vorig en teruggeven berekend nieuw eind-tijdstip
        ma_entity_plan_end = []
        ma_planned_start_dt = []  # start tijdstip planning window
        ma_planned_end_dt = []  # eind tijdstip planning window
        ma_instant_start = []  # direct starten
        for m in range(M):
            error = False
            ma_name.append(self.machines[m].name)
            # entities ophalen
            start_window_entity = self.machines[m].entity_start_window
            end_window_entity = self.machines[m].entity_end_window
            ma_entity_plan_start.append(self.machines[m].entity_calculated_start)
            ma_entity_plan_end.append(self.machines[m].entity_calculated_end)
            entity_machine_program = self.machines[m].entity_selected_program
            if entity_machine_program:
                try:
                    program_selected.append(
                        self.get_state(entity_machine_program).state
                    )
                except Exception as ex:
                    logging.error(f"Machines: entity_machine_program: {ex}")
            p = next(
                (
                    i
                    for i, item in enumerate(self.machines[m].programs)
                    if item.name == program_selected[m]
                ),
                0,
            )
            program_index.append(p)
            RL.append(len(self.machines[m].programs[p].power))  # aantal stappen
            entity_machine_instant_start = self.machines[m].entity_instant_start
            if entity_machine_instant_start is None:
                machine_instant_start = False
            else:
                machine_instant_start = (
                    self.get_state(entity_machine_instant_start).state == "on"
                )
            ma_instant_start.append(machine_instant_start)
            logging.info(
                f"Apparaat {self.machines[m].name} direct starten staat "
                f"{'aan' if machine_instant_start else 'uit'}"
            )

            # initialize yesterday
            planned_start_dt = dt.datetime(
                start_dt.year, start_dt.month, start_dt.day
            ) - dt.timedelta(days=1)
            planned_end_dt = planned_start_dt
            if ma_entity_plan_start[m] is None:
                if ma_entity_plan_end[m] is None:
                    error = True
                    logging.error(
                        f"Er zijn geen entities voor doorgeven van de planning gedefinieerd "
                        f"bij de instellingen van {ma_name[m]}."
                    )
                else:
                    planned_end_str = self.get_state(ma_entity_plan_end[m]).state
                    planned_end_dt = dt.datetime.strptime(
                        planned_end_str, "%Y-%m-%d %H:%M:%S"
                    )
                    planned_start_dt = planned_end_dt - dt.timedelta(minutes=RL[m] * 15)
            else:
                planned_start_str = self.get_state(ma_entity_plan_start[m]).state
                planned_start_dt = dt.datetime.strptime(
                    planned_start_str, "%Y-%m-%d %H:%M:%S"
                )
                if ma_entity_plan_end[m] is not None:
                    planned_end_str = self.get_state(ma_entity_plan_end[m]).state
                    planned_end_dt = dt.datetime.strptime(
                        planned_end_str, "%Y-%m-%d %H:%M:%S"
                    )
                else:
                    planned_end_dt = planned_start_dt + dt.timedelta(minutes=RL[m] * 15)
            ma_planned_start_dt.append(
                planned_start_dt
            )  # de planning van de vorige geslaagde run
            ma_planned_end_dt.append(planned_end_dt)
            start_opt = start_dt  # now
            # ready_ma_dt = uur[U - 1] # het laatste moment van planningshorizon
            if machine_instant_start:
                start_window_dt = start_dt
                end_window_dt = start_dt + dt.timedelta(minutes=RL[m] * 15)
            else:
                if start_window_entity is None:
                    logging.error(
                        f"De 'entity start window' is niet gedefinieerd bij de instellingen "
                        f"van {ma_name[m]}."
                    )
                    logging.error(f"Apparaat {ma_name[m]} wordt niet ingepland.")
                    error = True
                else:
                    start_window_hm = self.get_state(start_window_entity).state
                    start_window_dt = convert_timestr(start_window_hm, start_dt)
                if end_window_entity is None:
                    logging.error(
                        f"De 'entity end window' is niet gedefinieerd bij de instellingen "
                        f"van {ma_name[m]}."
                    )
                    if not error:
                        logging.error(f"Apparaat {ma_name[m]} wordt niet ingepland.")
                        error = True
                else:
                    end_window_hm = self.get_state(end_window_entity).state
                    end_window_dt = convert_timestr(end_window_hm, start_dt)
            if end_window_dt < start_window_dt:
                start_window_dt -= dt.timedelta(days=1)
            if end_window_dt < start_opt:
                start_window_dt += dt.timedelta(days=1)
                end_window_dt += dt.timedelta(days=1)
            if end_window_dt > tijd[U - 1]:
                error = True
                logging.info(
                    f"Machine {ma_name[m]} wordt niet ingepland, want "
                    f"het planning-window ligt voorbij einde optimalisering"
                )

            # ready_ma_dt += dt.timedelta(days=1)
            """
            vandaag			
            if end_gepland_dt.day != start_opt and end_pland_dt < start_opt: gisteren
               inplannen
            start_opt < start_gepland		opnieuw inplannen	
            start_opt > start_gepland			
                start_opt < end_gepland		niet inplannen
                start_opt >= end_gepland		morgen inplannen


            morgen inplannen			
            start_window + 1dag			
            end_window + 1 dag			
            inplannen	
            """
            if not error:
                inplannen = False
                # planning is voor vandaag
                if (
                    (planned_end_dt.day != start_opt.day and planned_end_dt < start_opt)
                    or
                    # begin planning is na start_opt
                    (
                        (planned_end_dt < start_opt)
                        and (start_window_dt >= planned_end_dt)
                    )
                    or (start_opt < planned_start_dt)
                ):
                    inplannen = True
                else:  # start_opt >= planned_start_dt:
                    if start_opt <= planned_end_dt:
                        error = True
                        logging.info(
                            f"Machine {ma_name[m]} wordt niet ingepland, want "
                            f"de berekende planning wordt nu uitgevoerd"
                        )
                    elif start_opt <= end_window_dt:  # dus start_opt > plannend_end
                        error = True
                        logging.info(
                            f"Machine {ma_name[m]} wordt niet ingepland, want "
                            f"in deze planning-window heeft de machine al gedraaid"
                        )
                    elif (max(start_opt, start_window_dt) < end_window_dt) and (
                        (max(start_opt, start_window_dt) - end_window_dt)
                        < dt.timedelta(minutes=(RL[m] * 15))
                    ):
                        error = True
                        logging.info(
                            f"Machine {ma_name[m]} wordt niet ingepland, want "
                            f"er is te weinig tijd tussen nu en einde planning-window "
                            f"({end_window_dt}) "
                        )
                    else:
                        if end_window_dt + dt.timedelta(days=1) > tijd[U - 1]:
                            error = True
                            logging.info(
                                f"Machine {ma_name[m]} wordt niet ingepland, want "
                                f"einde planning-window ({end_window_dt + dt.timedelta(days=1)})"
                                f"ligt voorbij de planningshorizon ({tijd[U - 1]})"
                            )
                        elif not inplannen:
                            start_window_dt += dt.timedelta(days=1)
                            end_window_dt += dt.timedelta(days=1)

                """    
                if inplannen:
                if (start_opt > planned_end_dt) or (
                    start_dt + dt.timedelta(minutes=RL[m] * 15) > planned_end_dt
                ):
                    start_ma_dt += dt.timedelta(days=1)
                    planned_end_dt += dt.timedelta(days=1)
                if start_ma_dt < start_dt:
                    start_ma_dt = start_dt
                if not error and start_ma_dt > ready_ma_dt:
                    if ready_ma_dt > start_ma_dt:
                        logging.info(f"Apparaat {ma_name[m]} wordt nog niet ingepland: de "
                                     f"planningsperiode is begonnen")
                        error = True
                    else:
                        ready_ma_dt = ready_ma_dt + dt.timedelta(days=1)
                if end > tijd[U - 1]:
                    logging.info(
                        f"Machine {ma_name[m]} wordt niet ingepland, want {ready_ma_dt} "
                        f"ligt voorbij de planningshorizon {uur[U-1]}"
                    )
                    error = True
                elif start_dt >= ready_ma_dt:
                    logging.info(
                        f"Machine {ma_name[m]} wordt niet ingepland, want {start_dt} "
                        f"ligt voorbij de einde planningswindow {ready_ma_dt}"
                    )
                    error = True
                elif planned_start_dt <= start_ma_dt <= planned_end_dt:
                    logging.info(
                        f"Machine {ma_name[m]} wordt niet ingepland, want {start_dt} "
                        f"ligt binnen de vorige planning(1): {planned_start_dt}"
                    )
                    error = True
                elif ready_ma_dt + dt.timedelta(days=1) <= tijd[U - 1]:
                    start_ma_dt += dt.timedelta(days=1)
                    ready_ma_dt += dt.timedelta(days=1)
                else:
                    logging.info(
                        f"Machine {ma_name[m]} wordt niet ingepland, want {start_dt} "
                        f"ligt voorbij begin vorige planning(2): {planned_start_dt}"
                    )
                    error = True
                """

            if error:
                kw_num = 0
            else:
                delta = end_window_dt - max(start_opt, start_window_dt)
                # aantal kwartieren in planningsperiode
                kw_num = math.ceil(delta.seconds / 900)
            KW.append(kw_num)
            if RL[m] == 0:
                logging.info(
                    f"Machine {ma_name[m]} wordt niet ingepland, "
                    f"want er is gekozen voor {program_selected[m]}"
                )
            else:
                if kw_num > 0:
                    logging.info(
                        f"Apparaat {ma_name[m]} met programma '{program_selected[m]}' "
                        f"wordt ingepland tussen "
                        f"{max(start_opt, start_window_dt).strftime('%Y-%m-%d %H:%M')} "
                        f"en {end_window_dt.strftime('%Y-%m-%d %H:%M')}."
                    )
            # het eerste tijdstip waarop de run kan beginnen
            start_ma_dt = dt.datetime.fromtimestamp(
                900 * math.floor(max(start_window_dt, start_opt).timestamp() / 900)
            )

            # ma_uur_kw: per machine per uur een lijst van kwartiernummers in het betreffende uur
            uur_kw = []
            # ma_kw_dt: per machine een lijst van kwartiertijdstippen
            kw_dt = []
            kwartier_dt = start_ma_dt
            for _u in range(U):
                uur_kw.append([])
            for kw in range(kw_num):
                # index in uur-lijst
                uur_index = calc_uur_index(kwartier_dt, tijd, self.interval)
                if uur_index < U:
                    uur_kw[uur_index].append(kw)
                kw_dt.append(kwartier_dt)
                kwartier_dt = kwartier_dt + dt.timedelta(seconds=900)
            ma_uur_kw.append(uur_kw)
            ma_kw_dt.append(kw_dt)
            # R = aantal mogelijke runs = aantal kwartieren - aantal stages + 1
            R.append(min(KW[m], KW[m] - RL[m] + 1))

        # ma_start : wanneer machine start = 1 anders = 0
        ma_start = [
            [model.add_var(var_type=BINARY) for _ in range(KW[m])] for m in range(M)
        ]

        # machine aan per kwartier per run
        # ma_on = [[[model.add_var(var_type=BINARY) for kw in range(KW[m])]
        #           for r in range(R[m])] for m in range(M)]

        # consumption per machine per kwartier
        c_ma_kw = [
            [
                model.add_var(
                    var_type=CONTINUOUS,
                    lb=0,
                    ub=math.ceil(
                        max(
                            self.machines[m].programs[program_index[m]].power,
                            default=0,
                        )
                    ),
                )
                for _ in range(KW[m])
            ]
            for m in range(M)
        ]

        # consumption per uur
        c_ma_u = [
            [model.add_var(var_type=CONTINUOUS, lb=0) for _ in range(U)]
            for _ in range(M)
        ]

        # kosten per uur
        # k_ma = [[model.add_var(var_type=CONTINUOUS) for _ in range(U)] for _ in range(M)]
        # total_cost_ma = [model.add_var(var_type=CONTINUOUS) for _ in range(M)]
        # total_cost = model.add_var(var_type=CONTINUOUS)

        #  constraints
        for m in range(M):
            # maar 1 start
            if KW[m] == 0:
                # als er geen kwartieren zijn dan geen start
                model += xsum(ma_start[m][kw] for kw in range(KW[m])) == 0
            else:
                # machine kan maar op een kwartier starten
                model += xsum(ma_start[m][kw] for kw in range(KW[m])) == 1

            # kan niet starten als je de run niet kan afmaken
            for kw in range(KW[m])[KW[m] - (RL[m] - 1) :]:
                model += ma_start[m][kw] == 0

            if self.log_level == logging.DEBUG:
                logging.debug("Per kwartier welke run en met welk vermogen")
                for kw in range(KW[m]):
                    line = (
                        f"kw: {kw} tijd: {ma_kw_dt[m][kw].strftime('%H:%M')} "
                        f"range r: {max(0, kw - RL[m] + 1)} <-> {min(kw, R[m]) + 1} r: "
                    )
                    for r in range(R[m])[max(0, kw - RL[m] + 1) : min(kw, R[m]) + 1]:
                        line += (
                            f"{r} power: "
                            f"{self.machines[m].programs[program_index[m]].power[kw - r]}"
                        )
                    logging.debug(line)

            for kw in range(KW[m]):
                model += (
                    c_ma_kw[m][kw]
                    == xsum(
                        self.machines[m].programs[program_index[m]].power[kw - r]
                        * ma_start[m][r]
                        # 4000 = omrekenen van kwartier vermogen in W naar verbruik in kWh
                        / 4000
                        # van alle mogelijke runs de kwartieren
                        for r in range(R[m])[max(0, kw - RL[m] + 1) : min(kw, R[m]) + 1]
                    )
                )
            for u in range(U):
                if len(ma_uur_kw[m][u]) == 0:
                    # er zijn geen "window" kwartieren in dit uur
                    if (
                        # het verbruik uit een eerdere planning berekenen en meenemen
                        ma_planned_start_dt[m]
                        < (tijd[u] + dt.timedelta(minutes=int(self.interval_s / 60)))
                        and ma_planned_end_dt[m] > tijd[u]
                    ):
                        c_ma_sum = 0
                        start_interval_dt = max(tijd[u], start_dt)
                        end_interval_dt = tijd[u] + dt.timedelta(
                            minutes=int(self.interval_s / 60)
                        )
                        for kw in range(RL[m]):
                            start_kw_dt = ma_planned_start_dt[m] + dt.timedelta(
                                minutes=kw * 15
                            )
                            end_kw_dt = start_kw_dt + dt.timedelta(minutes=15)
                            start_overlap_dt = max(start_interval_dt, start_kw_dt)
                            end_overlap_dt = min(end_interval_dt, end_kw_dt)
                            if start_overlap_dt < end_overlap_dt:
                                verschil = end_overlap_dt - start_overlap_dt
                                fraction = verschil.seconds / 900
                                c_ma_sum += (
                                    self.machines[m]
                                    .programs[program_index[m]]
                                    .power[kw]
                                    * fraction
                                    / 4000
                                )
                        model += c_ma_u[m][u] == c_ma_sum
                    else:
                        model += c_ma_u[m][u] == 0
                else:
                    model += c_ma_u[m][u] == xsum(
                        c_ma_kw[m][kw] for kw in ma_uur_kw[m][u]
                    )
        """
        # vermogen levering niet groter dan grid_max_power
        p_l = [model.add_var(var_type=CONTINUOUS, lb=0, ub=self.grid_max_power) for _ in range(U)]
        for u in range(U):
            model += p_l[u] == (
                    (c_l[u] - xsum(c_ev[e][u] for e in range(EV))) / hour_fraction[u]
                    + xsum(p_ev[e][u] for e in range(EV))
            )
        """
        # Only build export-side EV expressions when mapped production exists.
        full_ev_intervals = None
        if phase_balance is not None and (
            any(s.phase_connection is not None for s in self.solar)
            or any(b.phase_connection is not None for b in self.battery_options)
        ):
            full_ev_intervals = [
                [ev_is_on[e][u] if energy_needed[e] > 0 and ready_u[e] < U and (
                    u < ready_u[e] or (u == ready_u[e] and (
                        ev_phase_aware_instant_charge[e] or
                        (ev_ready_dt[e] - max(tijd[u], start_dt)).total_seconds() / 3600 >= hour_fraction[u] - 1e-8
                    ))
                ) else 0 for u in range(U)] for e in range(EV)
            ]
        phase_limit_count = add_charger_group_limits(
            model=model,
            groups=self.config.charger_groups,
            chargers=self.config.chargers,
            ev_charger_ids=[ev.charger for ev in self.ev_options],
            ampere_factors=ampere_factor,
            ev_charge_stages=ev_charge_stages,
            stage_on=stage_on,
            intervals=U,
            phase_balance=phase_balance,
            full_intervals=full_ev_intervals,
        )
        if phase_limit_count:
            logging.info("Physical charger and charger-group constraints: %d", phase_limit_count)

        phase_machine_names = []
        phase_machine_indices = []
        phase_heating_names = []
        if phase_balance is not None:
            hp_connection = getattr(self.heating_options, "phase_connection", None)
            if self.boiler_present and self.boiler_enabled:
                try:
                    dhw_connection = boiler_connection(
                        self.boiler_options.phase_connection, hp_connection,
                        boiler_heated_by_heatpump,
                    )
                except ValueError as ex:
                    logging.error("Invalid heating phase configuration: %s", ex)
                    return False
                if dhw_connection is not None:
                    register_fixed_heating(
                        phase_balance, dhw_connection, boiler_heat, boiler_power,
                        full=[boiler_heat[u] - boiler_finish[u] for u in range(U)],
                    )
                    phase_heating_names.append("boiler (heat pump)" if
                                               boiler_heated_by_heatpump else "boiler")
                    logging.info("Boiler: phase planning on %s%s",
                                 ", ".join(dhw_connection.phases),
                                 " (heat pump DHW mode)" if boiler_heated_by_heatpump else "")
            if self.hp_enabled and hp_connection is not None:
                if self.hp_adjustment == "on/off":
                    register_fixed_heating(phase_balance, hp_connection, hp_on,
                                           hp_power, full=hp_on)
                else:
                    register_modulating_heating(
                        phase_balance, hp_connection,
                        [xsum(p_hp[s][u] for s in range(S)) / 1000 for u in range(U)],
                    )
                phase_heating_names.append("heat pump")
                logging.info("Heat pump: phase planning on %s (%s)",
                             ", ".join(hp_connection.phases), self.hp_adjustment)
            # The prediction tail can contain hourly rows. Use actual row
            # boundaries instead of assuming every row is a quarter-hour.
            machine_intervals = [
                (
                    max(tijd[u], start_dt),
                    tijd[u + 1] if u + 1 < U else (
                        max(tijd[u], start_dt) + dt.timedelta(hours=hour_fraction[u])
                    ),
                )
                for u in range(U)
            ]
            for m, machine in enumerate(self.machines):
                if machine.phase_connection is None:
                    continue
                program = machine.programs[program_index[m]]
                if not program.power:
                    continue
                phase_machine_names.append(machine.name)
                phase_machine_indices.append(m)
                running = ma_planned_start_dt[m] <= start_dt < ma_planned_end_dt[m]
                register_machine_load(
                    phase_balance, machine.phase_connection, program.power,
                    program.peak_power_w, machine_intervals,
                    ((ma_kw_dt[m][r], ma_start[m][r]) for r in range(R[m])),
                    start_dt,
                    ma_planned_start_dt[m] if running else None,
                    ma_planned_end_dt[m] if running else None,
                )
                logging.info("Machine %s: phase planning on %s%s", machine.name,
                             ", ".join(machine.phase_connection.phases),
                             " (previously planned running program)" if running else "")
            for s, solar_option in enumerate(self.solar):
                if solar_option.phase_connection is None:
                    logging.warning("AC PV %s: no phase connection; excluded from phase balance", solar_option.name)
                    continue
                register_ac_pv(phase_balance, solar_option.phase_connection, pv_ac[s], hour_fraction)
                logging.info("AC PV %s: phase planning on %s", solar_option.name,
                             ",".join(solar_option.phase_connection.phases))
            for b, battery_option in enumerate(self.battery_options):
                if any(s.phase_connection is not None for s in battery_option.solar):
                    logging.error("DC PV must use the battery inverter's AC phase connection")
                    return False
                if battery_option.phase_connection is None:
                    logging.warning("Battery %s: no phase connection; excluded from phase balance", battery_option.name)
                    continue
                register_battery(model, phase_balance, battery_option,
                                 ac_to_dc[b], ac_from_dc[b], ac_to_dc_on[b], ac_from_dc_on[b])
                logging.info("Battery %s: AC phase planning on %s", battery_option.name,
                             ",".join(battery_option.phase_connection.phases))
            if self.config.grid.phase_history is not None:
                apply_historical_profile(
                    phase_balance, self.config, self.db_ha, self.time_zone, tijd,
                    charger_ids=[ev.charger for e, ev in enumerate(self.ev_options)
                                 if ev.charger is not None and len(ev_charge_stages[e]) > 1],
                    machine_indices=phase_machine_indices,
                    hp_enabled=self.hp_enabled,
                    boiler_enabled=self.boiler_present and self.boiler_enabled,
                    now=start_dt, allow_refresh=not self.debug,
                )
            grid_phase_count = phase_balance.apply(model, grid_phase_limits)
            logging.info("Grid phase planning constraints: %d", grid_phase_count)

        #####################################################
        # alle verbruiken in de totaal balans in kWh
        #####################################################
        for u in range(U):
            model += (
                c_l[u]
                == c_t[u]
                + b_l[u]
                + xsum(ac_to_dc[b][u] - ac_from_dc[b][u] for b in range(B))
                * hour_fraction[u]
                +
                # xsum(ac_to_dc[b][u] - ac_from_dc[b][u] for b in range(B)) +
                c_b[u]
                + xsum(c_ev[e][u] for e in range(EV))
                + c_hp[u]
                + xsum(c_ma_u[m][u] for m in range(M))
                - xsum(pv_ac[s][u] for s in range(solar_num))
            )

        # cost variabele
        cost = model.add_var(var_type=CONTINUOUS, lb=-1000, ub=1000)
        delivery = model.add_var(var_type=CONTINUOUS, lb=0, ub=1000)
        production = model.add_var(var_type=CONTINUOUS, lb=0, ub=1000)
        model += delivery == xsum(c_l[u] for u in range(U))
        model += production == xsum(c_t[u] for u in range(U))

        #  cycle cost per batterij
        cycle_cost = [model.add_var(var_type=CONTINUOUS, lb=0) for _ in range(B)]
        for b in range(B):
            model += cycle_cost[b] == xsum(
                (dc_to_bat[b][u] + dc_from_bat[b][u])
                * kwh_cycle_cost[b]
                * hour_fraction[u]
                for u in range(U)
            )

        #  penalty cost per batterij
        penalty_cost = [model.add_var(var_type=CONTINUOUS) for _ in range(B)]
        for b in range(B):
            model += penalty_cost[b] == xsum(
                (opt_low_level[b] - soc_low[b][u])
                * penalty_low_soc[b]
                * hour_fraction[u]
                for u in range(U)
            )

        # switch cost per ev
        switch_cost = [model.add_var(var_type=CONTINUOUS, lb=0) for _ in range(EV)]
        for e in range(EV):
            model += switch_cost[e] == ev_switch_cost[e] * ev_start_stops_sum[e]

        low_soc_penalty = [model.add_var(var_type=CONTINUOUS, lb=0) for _ in range(EV)]
        # sum of all penalty's

        for e in range(EV):
            model += low_soc_penalty[e] == xsum(low_soc_penalty_int[e][u] for u in range(U))

        if self.salderen:
            p_bat = p_avg
        else:
            p_bat = sum(pt) / U

        # alles in kWh * prijs = kosten in euro
        model += cost == (
            xsum(c_l[u] * pl[u] - c_t[u] * pt[u] for u in range(U))
            + xsum(cycle_cost[b] + penalty_cost[b] for b in range(B))
            + xsum(switch_cost[e] + low_soc_penalty[e] for e in range(EV))
            + xsum(
                (soc_mid[b][0] - soc_mid[b][U])
                * one_soc[b]
                * eff_bat_to_dc[b]
                * avg_eff_dc_to_ac[b]
                * p_bat
                for b in range(B)
            )
            # waarde energie boiler
            - boiler_end_value
        )

        #####################################################
        #        strategy optimization
        #####################################################
        # settings
        max_gap = abs(self.config.optimize.max_gap.resolve(self.ha_getter))
        max_gap = max(0.00001, min(max_gap, 1.0))  # clamp to [0.00001, 1.0]

        model.max_mip_gap_abs = max_gap
        # na 240 s geeft HiGHS de beste oplossing tot dan toe (status FEASIBLE)
        model.max_seconds = 240
        model.verbose = highs_verbose
        if self.log_level > logging.DEBUG:
            model.verbose = 1
        # HiGHS weigert -1 (0 = automatisch) en legt het aantal threads per
        # proces vast bij de eerste solve: een andere waarde daarna faalt
        model.threads = max(getattr(self, "_solver_threads", -1), 0)
        if getattr(self, "_debug_capture_vars", False):
            try:
                from da_debug import build_var_registry

                self._debug_vars = build_var_registry(locals())
            except Exception:
                logging.warning(
                    "Kon debug variabele-registry niet opbouwen", exc_info=True
                )

        if self.strategy == "minimize cost":
            strategie = "minimale kosten"
            objective = cost
        elif self.strategy == "minimize consumption":
            strategie = "minimale levering"
            # één berekening: de kosten plus een weging per kWh van het net.
            # Eerst zo min mogelijk levering; bij gelijke levering het
            # goedkoopste plan, en een overschot gaat naar de duurste uren.
            # De weging zit alleen in de doelfunctie, niet in cost, dus niet
            # in de kosten, de winst of het overzicht.
            consumption_weight = self.config.optimize.consumption_weight
            try:
                weight = float(consumption_weight.resolve(self.ha_getter))
            except (AttributeError, TypeError, ValueError):
                # entity bestaat niet, of staat op "unavailable"/"unknown"
                weight = math.nan
            if math.isnan(weight):
                logging.warning(
                    f"'consumption weight' ({consumption_weight.value}) "
                    f"is geen getal, er wordt gerekend met 10"
                )
                weight = 10.0
            elif not 0.0 <= weight <= 100.0:
                clamped = max(0.0, min(weight, 100.0))
                logging.warning(
                    f"'consumption weight' ({weight}) valt buiten 0 - 100, "
                    f"er wordt gerekend met {clamped}"
                )
                weight = clamped
            objective = cost + weight * delivery
        else:
            logging.error("Kies een strategie in options")
            # strategie = 'niet gekozen'
            return False
        logging.info(f"Strategie: {strategie}")
        if self.strategy == "minimize consumption":
            logging.info(
                f"Weging levering (alleen voor de solver, geen kosten): "
                f"{weight} euro/kWh"
            )
        logging.info(f"Maximale fout (maximal gap): {max_gap:<8.6f} euro")
        if shortfall_ev_indices:
            # Lexicographic priorities. Each solved priority is bounded before
            # optimising the next. Prices cannot buy a worse charging result.
            ev_priorities = []
            if instant_ev_indices:
                ev_priorities.extend([
                    (
                        "direct laadtekort", "kWh",
                        xsum(ev_delta_soc[e][ready_u[e]] for e in instant_ev_indices),
                    ),
                    (
                        "direct laadvertraging", "kWh*h",
                        xsum(
                            ev_delta_soc[e][u] * hour_fraction[u]
                            for e in instant_ev_indices
                            for u in range(ready_u[e] + 1)
                        ),
                    ),
                ])
            if scheduled_ev_indices:
                ev_priorities.append((
                    "gepland laadtekort", "kWh",
                    xsum(ev_delta_soc[e][ready_u[e]] for e in scheduled_ev_indices),
                ))
        else:
            ev_priorities = []

        def solve_with_logging(seconds):
            with _capture_native_stdout() as native:
                solve_status = model.optimize(max_seconds=seconds)
            if self.debug or self.log_level <= logging.DEBUG:
                _log_native_output(native["cbc_log"])
            return solve_status

        start_calc = time.perf_counter()
        outcome = solve_priorities(
            model, ev_priorities, objective, solve_with_logging,
            max_seconds=model.max_seconds,
        )
        end_calc = time.perf_counter()
        logging.info(f"Rekentijd: {end_calc - start_calc:<5.2f} sec")
        logging.info(f"Model status: {model.status}")

        if phase_balance is not None:
            try:
                phase_balance.log_diagnostics(
                    grid_phase_limits, [start_dt, *tijd[1:]],
                    solved=outcome is not None,
                )
            except Exception:
                logging.warning(
                    "Phase diagnostics unavailable", exc_info=True
                )
        if outcome is None:
            logging.warning(
                f"Geen oplossing voor: {self.strategy}, kijk naar je instellingen."
            )
            if phase_balance is not None:
                logging.warning("No phase-constrained plan found; check import/export limits and reserve")
            if phase_heating_names:
                logging.warning("No phase-constrained plan found; check heating "
                                "demand and phase current limits: %s",
                                ", ".join(phase_heating_names))
            if phase_machine_names:
                logging.warning("No phase-constrained plan found; check machine "
                                "windows, peaks and phase current limits: %s",
                                ", ".join(phase_machine_names))
            return False

        # Suppress FutureWarning messages
        # import warnings

        # warnings.simplefilter(action="ignore", category=FutureWarning)

        # solve_priorities has validated the live solver solution against
        # all constraints and bounds, including any EV priority bounds.
        if outcome.optimal:
            logging.info("Het programma heeft een optimale oplossing gevonden.")
        else:
            logging.warning("Het programma heeft een haalbare oplossing gevonden; "
                            "niet alle optimalisatieprioriteiten zijn bewezen.")
        for e in shortfall_ev_indices:
            shortfall = max(0.0, ev_delta_soc[e][ready_u[e]].x)
            planned_soc = ev_soc_kwh[e][ready_u[e]].x * 100 / ev_capacity[e]
            logging.log(
                logging.WARNING if shortfall > ev_energy_slack + 1e-6 else logging.INFO,
                "EV %s: gewenst %.2f%%, gepland %.2f%%, laadtekort %.3f kWh",
                self.ev_options[e].name, wished_level[e], planned_soc, shortfall,
            )
        old_cost_da = 0
        sum_old_cons = 0
        org_l = []
        org_t = []
        c_ev_sum = []
        c_ma_sum = []
        accu_in_sum = []
        accu_out_sum = []
        for u in range(U):
            ac_to_dc_sum = 0
            dc_to_ac_sum = 0
            for b in range(B):
                ac_to_dc_sum += ac_to_dc[b][u].x * hour_fraction[u]
                dc_to_ac_sum += ac_from_dc[b][u].x * hour_fraction[u]
            accu_in_sum.append(ac_to_dc_sum)
            accu_out_sum.append(dc_to_ac_sum)
        for u in range(U):
            ev_sum = 0
            for e in range(EV):
                ev_sum += c_ev[e][u].x
            c_ev_sum.append(ev_sum)
            ma_sum = 0
            for m in range(M):
                ma_sum += c_ma_u[m][u].x
            c_ma_sum.append(ma_sum)
        pv_ac_hour_sum = []  # totale bruto pv_dc->ac productie
        solar_hour_sum_org = []  # totale netto pv_ac productie origineel
        solar_hour_sum_opt = []  # totale netto pv_ac productie na optimalisatie
        for u in range(U):
            pv_ac_hour_sum.append(0)
            solar_hour_sum_org.append(0)
            solar_hour_sum_opt.append(0)
            for b in range(B):
                for s in range(pv_dc_num[b]):
                    pv_ac_hour_sum[u] += pv_prod_ac[b][s][u]
            for s in range(solar_num):
                solar_hour_sum_org[u] += solar_prod[s][u]  # pv_ac[s][u].x
                solar_hour_sum_opt[u] += pv_ac[s][u].x
            netto = (
                b_l[u]
                + c_b[u].x
                + c_hp[u].x
                + c_ev_sum[u]
                + c_ma_sum[u]
                - solar_hour_sum_org[u]
                - pv_ac_hour_sum[u]
            )
            sum_old_cons += netto
            if netto >= 0:
                old_cost_da += netto * pl[u]
                org_l.append(netto/hour_fraction[u])
                org_t.append(0)
            else:
                old_cost_da += netto * pt[u]
                org_l.append(0)
                org_t.append(netto/hour_fraction[u])

        # resultaten boiler
        if self.boiler_present and self.boiler_enabled:
            logging.info("Resultaten boiler:")
            logging.info(f"Begin temperatuur    : {boiler_temp[0].x:.2f} °C")
            logging.info(f"Eind temperatuur     : {boiler_temp[U].x:.2f} °C")

            boiler_total_energy = sum(c_b[u].x for u in range(U))
            boiler_total_cost = sum(
                pl[u] * c_b[u].x
                for u in range(U)
            )

            logging.info(f"Elektriciteit        : {boiler_total_energy:.3f} kWh")
            logging.info(f"Elektriciteitskosten : {boiler_total_cost:.3f} euro")
            logging.info(f"Waarde eindenergie   : {boiler_end_value.x:.3f} euro")
            logging.info(f"Netto kosten         : {boiler_total_cost - boiler_end_value.x:.3f} euro")

            logging.info(
                " uur | dag tijd | prijs | start | heat | finish | "
                "energie | kosten   | temp"
            )
            logging.info(
                "-----+----------+-------+-------+------+--------+"
                "---------+------"
            )

            for u in range(U):
                logging.info(
                    f"{u:4d} | "
                    f"{tijd[u].strftime('%d %H:%M')} | "
                    f"{pl[u]:5.3f} | "
                    f"{boiler_start[u].x:5.0f} | "
                    f"{boiler_heat[u].x:4.0f} | "
                    f"{boiler_finish[u].x:6.0f} | "
                    f"{c_b[u].x:7.3f} | "
                    f"{c_b[u].x * pl[u]:7.3f} | "
                    f"{boiler_temp[u].x:5.2f}"
                )
            logging.info(
                f"{U:4d} |          |       |       |      |        | "
                f"{boiler_total_energy:7.3f} | "
                f"{boiler_total_cost:7.3f} | "
                f"{boiler_temp[U].x:5.2f}"
            )

        # resultaten warmtepomp
        import numpy as np
        if self.hp_present and self.hp_enabled:
            logging.info("Inzet warmtepomp")
            logging.info("u   uur   tar    hp_on  heat    cons")
            for u in range(U):
                logging.info(
                    f"{u}   {uur[u]} {pl[u]:6.4f}  {round(hp_on[u].x)}"
                    f"   {h_hp[u].x:6.2f}  {c_hp[u].x:6.2f}"
                )
            if self.hp_adjustment != "on/off":
                df_hp = pd.DataFrame(columns=["uur", "tar"])
                df_hp["uur"] = uur
                df_hp["tar"] = pl
                for s in range(len(hp_stages)):
                    values = []
                    for u in range(U):
                        values.append(p_hp[s][u].x)
                    df_hp["p" + str(s)] = np.array(values, dtype=np.int32)
                heat = []
                cons = []
                for u in range(U):
                    heat.append(h_hp[u].x)
                    cons.append(c_hp[u].x)
                df_hp["heat"] = heat
                df_hp["cons"] = cons
                pd.options.display.float_format = "{:7.3f}".format
                logging.info(f"\n{df_hp.to_string(index=False)}\n")

                """
                logging.info(
                    f"u     tar     p0     p1     p2     p3     p4     p5     p6     p7   "
                    f"heat   cons"
                )
                for u in range(U):
                    logging.info(
                        f"{uur[u]} {pl[u]:6.4f} {p_hp[0][u].x:6.0f} {p_hp[1][u].x:6.0f} "
                        f"{p_hp[2][u].x:6.0f} {p_hp[3][u].x:6.0f} {p_hp[4][u].x:6.0f} "
                        f"{p_hp[5][u].x:6.0f} {p_hp[6][u].x:6.0f} {p_hp[7][u].x:6.0f} "
                        f"{h_hp[u].x:6.2f} {c_hp[u].x:6.2f}"
                     )
                """

        # overzicht per ac-accu:
        pd.options.display.float_format = "{:6.2f}".format
        df_accu = []
        for b in range(B):
            cols = [
                [
                    "uur",
                    "ac->",
                    "eff",
                    "->dc",
                    "pv->dc",
                    "dc->",
                    "eff",
                    "->bat",
                    "o_eff",
                    "SoC",
                ],
                ["", "kWh", "%", "kWh", "kWh", "kWh", "%", "kWh", "%", "%"],
            ]
            df_accu.append(pd.DataFrame(columns=cols))
            for u in range(U):
                """
                for cs in range(CS[b]):
                    if ac_to_dc_st_on[b][cs][u].x == 1:
                        c_stage = cs
                        ac_to_dc_eff =
                            ev_charge_stages[cs]["efficiency"] * 100.0
                """
                ac_to_dc_netto = (
                    ac_to_dc[b][u].x - ac_from_dc[b][u].x
                ) * hour_fraction[u]
                dc_from_ac_netto = (
                    dc_from_ac[b][u].x - dc_to_ac[b][u].x
                ) * hour_fraction[u]
                if ac_to_dc_netto > 0:
                    ac_to_dc_eff = dc_from_ac_netto * 100.0 / ac_to_dc_netto
                elif dc_from_ac_netto < 0:
                    ac_to_dc_eff = ac_to_dc_netto * 100.0 / dc_from_ac_netto
                else:
                    ac_to_dc_eff = "--"

                dc_to_bat_netto = (
                    dc_to_bat[b][u].x - dc_from_bat[b][u].x
                ) * hour_fraction[u]
                bat_from_dc_netto = (
                    dc_to_bat[b][u].x * eff_dc_to_bat[b]
                    - dc_from_bat[b][u].x / eff_bat_to_dc[b]
                ) * hour_fraction[u]
                if dc_to_bat_netto > 0:
                    dc_to_bat_eff = bat_from_dc_netto * 100.0 / dc_to_bat_netto
                elif bat_from_dc_netto < 0:
                    dc_to_bat_eff = dc_to_bat_netto * 100.0 / bat_from_dc_netto
                else:
                    dc_to_bat_eff = "--"

                pv_prod = 0
                for s in range(pv_dc_num[b]):
                    pv_prod += pv_dc_on_off[b][s][u].x * pv_prod_dc[b][s][u]

                if pv_prod > 0:
                    overall_eff = "--"
                elif (
                    ac_to_dc_netto != 0
                    and is_number(ac_to_dc_eff)
                    and is_number(dc_to_bat_eff)
                ):
                    overall_eff = ac_to_dc_eff * dc_to_bat_eff / 100
                else:
                    overall_eff = "--"

                """
                for ds in range(DS[b]):
                    if ac_from_dc_st_on[b][ds][u].x == 1:
                        d_stage = ds
                        dc_to_ac_eff = 
                            discharge_stages[ds]["efficiency"] * 100.0
                """
                if self.debug or self.log_level <= logging.DEBUG:
                    # debug laden
                    if ac_to_dc[b][u].x > 0.0:
                        logging.info(
                            f"Laad volume in uur {u} {uur[u]} "
                            f"{ac_to_dc[b][u].x * hour_fraction[u]} kWh"
                        )
                        for cs in range(CS[b]):
                            if ac_to_dc_w[b][u][cs].x > 0:
                                logging.info(
                                    f"{cs} {ac_to_dc_w[b][u][cs].x} "
                                    f"{ac_to_dc_samples[b][cs]}"
                                )

                    # debug ontladen
                    if ac_from_dc[b][u].x > 0.0:
                        logging.info(
                            f"Ontlaad volume in uur {u} {uur[u]} "
                            f"{ac_from_dc[b][u].x * hour_fraction[u]} kWh"
                        )
                        for ds in range(DS[b]):
                            if ac_from_dc_w[b][u][ds].x > 0:
                                logging.info(
                                    f"{ds} {ac_from_dc_w[b][u][ds].x} "
                                    f"{ac_from_dc_samples[b][ds]}"
                                )

                row = [
                    str(uur[u]),
                    ac_to_dc_netto,
                    ac_to_dc_eff,
                    dc_from_ac_netto,
                    pv_prod,
                    dc_to_bat_netto,
                    dc_to_bat_eff,
                    bat_from_dc_netto,
                    overall_eff,
                    soc[b][u + 1].x,
                ]
                df_accu[b].loc[df_accu[b].shape[0]] = row

            # df_accu[b].loc['total'] = df_accu[b].select_dtypes(numpy.number).sum()
            # df_accu[b] = df_accu[b].astype({"uur": int})
            # df_accu[b].set_index(["uur"])
            # df_accu[b][~df_accu[b].index.duplicated()]
            try:
                df_accu[b].loc["Total"] = df_accu[b].sum(axis=0, numeric_only=True)
                totals = True
            except Exception as ex:
                logging.info(ex)
                logging.info(
                    f"Totals of accu {self.battery_options[b].name} "
                    f"cannot be calculated"
                )
                totals = False
            if totals:
                # Kolom "uur" kan string "Totaal" krijgen door eerst naar object te casten
                df_accu[b].iloc[:, 0] = df_accu[b].iloc[:, 0].astype(object)
                df_accu[b].iloc[:, 0] = df_accu[b].iloc[:, 0].astype(object)
                df_accu[b].iloc[-1, 0] = "Totaal"
                df_accu[b].iloc[-1, 2] = np.nan  # eff (ac->dc)
                df_accu[b].iloc[-1, 6] = np.nan  # eff (dc->bat)
                df_accu[b].iloc[-1, 8] = np.nan  # o_eff
                df_accu[b].iloc[-1, 9] = np.nan  # SoC
                df_accu[b] = df_accu[b].fillna("")
            logging.info(
                f"In- en uitgaande energie per {self.interval_name} batterij "
                f"{self.battery_options[b].name}"
                f"\n{df_accu[b].to_string(index=False)}"
            )

        # soc dataframe maken
        df_soc = pd.DataFrame(columns=["tijd", "soc"])
        df_soc.index = pd.to_datetime(df_soc["tijd"])
        tijd_soc = tijd.copy()
        tijd_soc.append(tijd_soc[U - 1] + dt.timedelta(hours=1))
        if B > 0:
            for b in range(B):
                df_soc["soc_" + str(b)] = None
            for u in range(U + 1):
                row_soc = []
                for b in range(B):
                    soc_value = soc[b][u].x
                    if b == 0:
                        row_soc = [tijd_soc[u], soc_value, soc_value]
                    else:
                        row_soc += [soc_value]
                df_soc.loc[df_soc.shape[0]] = row_soc

            df_soc.index = pd.to_datetime(df_soc["tijd"])
            sum_cap = 0
            for b in range(B):
                sum_cap += one_soc[b] * 100
            for row in df_soc.itertuples():
                sum_soc = 0
                for b in range(B):
                    sum_soc += one_soc[b] * row[b + 3]
                df_soc.at[row[0], "soc"] = round(100 * sum_soc / sum_cap, 1)

            if not self.debug:
                self.save_df(tablename="prognoses", tijd=tijd_soc, df=df_soc)

        # voorspelling pv_dc opslaan.
        if B > 0:
            df_pv_dc = pd.DataFrame(columns=["tijd", "pv_dc"])
            df_pv_dc.index = pd.to_datetime(df_pv_dc["tijd"])
            tijd_pv = tijd.copy()
            for u in range(U):
                prod_pc_sum = 0
                for b in range(B):
                    prod_pc_sum += pv_prod_dc_sum[b][u].x * hour_fraction[u]
                row_pv_dc = [tijd_pv[u], prod_pc_sum]
                df_pv_dc.loc[df_pv_dc.shape[0]] = row_pv_dc
            if not self.debug:
                self.save_df(tablename="prognoses", tijd=tijd_pv, df=df_pv_dc)

        """
        # voorspellingen van pv opslaan
        df_pv_prog = pd.DataFrame(columns=["time"]+pv_ac_varcode+pv_dc_varcode)
        for u in range(U):
            if hour_fraction[u] >= 1:
                row_pv = [tijd[u]]
                for s in range(solar_num):
                    row_pv.append(pv_ac[s][u].x)
                for b in range(B):
                    for s in range(pv_dc_num[b]):
                        row_pv.append(pv_prod_dc[b][s][u].x * hour_fraction[u])
                df_pv_prog.loc[df_pv_prog.shape[0]] = row_pv_dc
        tijd_pv = tijd[:len(df_pv_prog)]
        if not self.debug:
            self.save_df(tablename="prognoses", tijd=tijd_pv, df=df_pv_prog)
        """

        # totaal overzicht
        # pd.options.display.float_format = '{:,.3f}'.format
        cols = ["uur", "bat_in", "bat_out"]
        cols = cols + [
            "cons",
            "prod",
            "base",
            "boil",
            "wp",
            "ev",
            "pv_ac",
            "cost",
            "profit",
            "b_tem",
        ]
        if M > 0:
            cols = cols + ["mach"]
        d_f = pd.DataFrame(columns=cols)
        for u in range(U):
            row = [uur[u], accu_in_sum[u], accu_out_sum[u]]
            row = row + [
                c_l[u].x,
                c_t[u].x,
                b_l[u],
                c_b[u].x,
                c_hp[u].x,
                c_ev_sum[u],
                solar_hour_sum_opt[u],
                c_l[u].x * pl[u],
                -c_t[u].x * pt[u],
                boiler_temp[u + 1].x,
            ]
            if M > 0:
                row = row + [c_ma_sum[u]]
            d_f.loc[d_f.shape[0]] = row
        if not self.debug:
            d_f_save = d_f.drop(["b_tem"], axis=1)
            save_tijd = tijd.copy()
            if interval_fraction_first_interval < 0.99:  # drop first row
                d_f_save = d_f_save.iloc[1:]
                save_tijd = save_tijd[1:]
            self.save_df(tablename="prognoses", tijd=save_tijd, df=d_f_save)
        else:
            logging.info("Berekende prognoses zijn niet opgeslagen.")

        d_f = d_f.astype({"uur": str})
        d_f.loc["total"] = d_f.iloc[:, 1:].sum()
        cost_consumption = d_f.loc["total"]["cost"]
        tariff_consumption = cost_consumption / delivery.x if delivery.x != 0 else 0.0
        profit_production = d_f.loc["total"]["profit"]
        tariff_production = (
            abs(profit_production) / production.x if production.x != 0 else 0.0
        )
        # d_f.loc['total'] = d_f.loc['total'].astype(object)

        d_f.at[d_f.index[-1], "uur"] = "Totaal"
        d_f.at[d_f.index[-1], "b_tem"] = pd.NA

        logging.info(f"Berekende prognoses: \n{d_f.to_string(index=False)}\n")
        # , formatters={'uur':'{:03d}'.format}))

        logging.info(f"Consumption            {delivery.x: 7.2f} (kWh)")
        logging.info(f"Cost consumption       {cost_consumption: 7.2f} (€)")
        logging.info(f"Tariff consumption     {tariff_consumption: 8.3f} (€/kWh)")
        logging.info(f"Production             {production.x: 7.2f} (kWh)")
        logging.info(f"Profit production      {profit_production: 7.2f} (€)")
        logging.info(f"Tariff production      {tariff_production: 8.3f} (€/kWh)\n")
        battery_storage = 0
        total_cycle_cost = 0
        total_penalty_cost = 0
        for b in range(B):
            battery_storage += (
                (soc_mid[b][0].x - soc_mid[b][U].x)
                * one_soc[b]
                * eff_bat_to_dc[b]
                * avg_eff_dc_to_ac[b]
                * p_bat
            )
            total_cycle_cost += cycle_cost[b].x
            total_penalty_cost += penalty_cost[b].x
        total_switch_cost = 0
        total_low_soc_cost =0
        for e in range(EV):
            total_switch_cost += switch_cost[e].x
            total_low_soc_cost += low_soc_penalty[e].x

        total_cost = (
            cost_consumption
            + profit_production
            + total_cycle_cost
            + total_penalty_cost
            + total_switch_cost
            + total_low_soc_cost
            + battery_storage
            - boiler_end_value.x
        )

        logging.info(
            "\nCalculation profit after optimize in €\n"
            f"Cost before optimize           {old_cost_da: 7.2f}\n"
            f"Cost consumption   {cost_consumption: 7.2f}\n"
            f"Bat cycle cost     {total_cycle_cost: 7.2f}\n"
            f"Bat penalty cost   {total_penalty_cost: 7.2f}\n"
            f"EV switch costs    {total_switch_cost: 7.2f}\n"
            f"EV low soc costs   {total_low_soc_cost: 7.2f}\n"
            f"Battery storage    {battery_storage: 7.2f}\n"
            f"Boiler storage     {boiler_end_value.x: 7.2f}\n"
            f"Profit production  {profit_production: 7.2f}\n"
            f"Total              {total_cost: 7.2f}\n"
            f"Cost after optimize            {cost.x: 7.2f}\n"
            f"Profit:                        {old_cost_da - cost.x: 7.2f}"
        )

        # doorzetten van alle settings naar HA
        if not self.debug:
            logging.info("Doorzetten van alle settings naar HA")
        else:
            logging.info(
                "Onderstaande settings worden NIET doorgezet naar HA (debug-run)"
            )

        """
        set helpers output home assistant
        boiler c_b[0].x > 0 trigger boiler
        ev     c_ev[0].x > 0 start laden auto, ==0 stop laden auto
        battery multiplus feedin from grid = accu_in[0].x - accu_out[0].x
        """

        #############################################
        # boiler
        ############################################
        if self.boiler_present and self.boiler_enabled:
            # 1e-4 kWh: een continue 0 kan als rekenruis (bv. 1e-16) terugkomen
            if float(c_b[0].x) > 1e-4:
                if self.debug:
                    logging.info("Boiler opwarmen zou zijn geactiveerd")
                else:
                    boiler_activate_entity = self.boiler_options.activate_entity
                    boiler_switch_entity = self.boiler_options.switch_entity
                    if (
                        boiler_activate_entity is None
                        and boiler_switch_entity is None
                    ):
                        logging.warning(
                            "Er zijn geen entities gedefinieerd voor het opwarmen van de boiler"
                        )
                    if boiler_activate_entity and try_ha_write(
                        self.call_service,
                        boiler_activate_entity,
                        service=self.boiler_options.activate_service,
                    ):
                        logging.info("Boiler opwarmen geactiveerd via %s", boiler_activate_entity)
                    if boiler_switch_entity and try_ha_write(self.turn_on, boiler_switch_entity):
                        logging.info("Boiler opwarmen geactiveerd via %s", boiler_switch_entity)
            else:
                logging.info("Boiler opwarmen niet geactiveerd")
            boiler_st_index = -1
            for u in range(U):
                # binair: HiGHS geeft bv. 0.9999999999999999, niet exact 1
                if boiler_start[u].x > 0.5:
                    boiler_st_index = u
                    break
            if boiler_st_index >= 0:
                j = boiler_st_index
                while j < U and (boiler_finish[j].x)< 0.5:
                    j+=1
                num_int = j - boiler_st_index +1
                boiler_start_opwarmen = tijd[boiler_st_index]
                logging.info(
                    f"Boiler opwarmen ingepland vanaf: {boiler_start_opwarmen} "
                    f"met {num_int} interval(len)"
                )

            # toe- afname waarde energie boiler kWh - euro
            boiler_opslag_el = (boiler_temp[U].x - boiler_temp[0].x) * (
                boiler_spec_heat / (3600 * boiler_cop)
            )
            boiler_opslag_fin = boiler_opslag_el * p_avg
            logging.info(
                f"Boiler temperatuur {boiler_temp[U].x:.1f} °C, "
                f" waardering: {boiler_opslag_el:.3f} kWh = {boiler_opslag_fin:.2f} euro"
            )
        ###########################################
        # grid
        ###########################################
        grid_balance = abs(c_l[0].x - c_t[0].x) <= 0.01
        balance_state = "on" if grid_balance else "off"
        if self.debug:
            logging.info(f"Grid balanceren zou zijn: {balance_state}")
        elif self.set_entity_state("entity balance switch", self.grid, balance_state):
            logging.info(f"Grid balanceren: {balance_state}")
        grid_set_point = round(1000 * (c_l[0].x - c_t[0].x) / hour_fraction[0], 0)
        logging.info(f"Grid set point: {grid_set_point} W")
        if not self.debug:
            # export the ess grid setpoint in W
            self.set_entity_value(
                "entity_grid_setpoint",
                self.grid,
                grid_set_point,
            )
        #####################################

        ###########################################
        # ev
        ##########################################
        for e in range(EV):
            if (
                (ready_u[e] < U)
                and (self.log_level <= logging.INFO)
            ):
                logging.info(
                    f"Inzet-factor laden {self.ev_options[e].name} per stop"
                )
                amps = "         ".join(
                    f"{ev_charge_stages[e][cs]['ampere']:4.1f}A"
                    for cs in range(ECS[e])
                )
                line1 = f"  uur        {amps}   cons   power     on   off  part bound    soc   delta    cost"
                logging.info(line1)

                for u in range(ready_u[e] + 1):
                    line2 = f"{uur[u]}  "
                    stages = "   ".join(
                        f"{stage_factor[e][cs][u].x:.4f}({stage_on[e][cs][u].x})"
                        for cs in range(ECS[e])
                    )
                    line2 += stages + (
                        f"  {c_ev[e][u].x:.3f}  {p_ev[e][u].x:.3f} "
                        f"   {ev_is_on[e][u].x}"
                        f"   {ev_is_off[e][u].x}"
                        f"   {ev_is_partial[e][u].x}"
                        f"   {ev_boundary_stop[e][u].x}"
                        f"   {ev_soc_kwh[e][u].x:.3f}"
                        f"   {ev_delta_soc[e][u].x:.3f}"
                        f"   {low_soc_penalty_int[e][u].x:.3f}"
                    )
                    logging.info(line2)

            start_ev_laden = stop_ev_laden = None
            for u in range(U):
                # 1e-4 kWh: een continue 0 kan als rekenruis (bv. 1e-14) terugkomen
                if c_ev[e][u].x > 1e-4:
                    if start_ev_laden is None:
                        start_ev_laden = tijd[u]
                else:
                    if start_ev_laden is not None and c_ev[e][u - 1].x > 1e-4:
                        stop_ev_laden = tijd[u]
            if start_ev_laden is not None:
                if stop_ev_laden is None:
                    stop_ev_laden = tijd[U - 1] + dt.timedelta(
                        seconds=self.interval_s
                    )
                logging.info(
                    f"{self.ev_options[e].name} wordt geladen tussen "
                    f"{start_ev_laden} en {stop_ev_laden}"
                )
            else:
                logging.info(
                    f"Laden van {self.ev_options[e].name} is niet ingepland"
                )
            logging.info(f"Aantal partial stops: {ev_partial_sum[e].x:2.0f}")
            logging.info(f"Aantal boundary stops: {ev_boundary_sum[e].x:2.0f}")
            logging.info(f"Aantal start/stops: {ev_start_stops_sum[e].x:2.0f}")
            logging.info(f"Penalty per start/stop: {ev_switch_cost[e]:4.3f}")
            logging.info(f"Totale switch kosten: {switch_cost[e].x:4.2f}")
            entity_charging_schedule = self.ev_options[e].entity_charging_schedule
            if entity_charging_schedule is not None:
                schedule_intervals = (
                    ready_u[e] + 1 if ready_u[e] < U else 0
                )
                charging_schedule = format_ev_charge_schedule(
                    timestamps=tijd[:schedule_intervals],
                    stage_energy=[
                        [stage_consumption[e][cs][u].x for cs in range(ECS[e])]
                        for u in range(schedule_intervals)
                    ],
                    stage_powers=[
                        ev_charge_stages[e][cs]["power"]
                        for cs in range(ECS[e])
                    ],
                    stage_amperes=[
                        ev_charge_stages[e][cs]["ampere"]
                        for cs in range(ECS[e])
                    ],
                    calculation_start=start_dt,
                )
                logging.info(
                    f"Laadschema {self.ev_options[e].name}: {charging_schedule}"
                )
                if self.debug:
                    logging.info(
                        f"Laadschema voor {self.ev_options[e].name} zou naar "
                        f"'{entity_charging_schedule}' zijn geschreven"
                    )
                else:
                    try_ha_write(self.set_value, entity_charging_schedule, value=charging_schedule)
            entity_charge_switch = self.ev_options[e].charge_switch
            entity_charging_ampere = self.ev_options[e].entity_set_charging_ampere
            if ev_instant_charge[e] and not ev_phase_aware_instant_charge[e]:
                entity_stop_laden = None
            else:
                entity_stop_laden = self.ev_options[e].entity_stop_charging
            old_switch_state = self._get_dispatch_state(entity_charge_switch)
            old_ampere_state = self._get_dispatch_state(entity_charging_ampere)
            new_ampere_state = 0
            new_switch_state = "off"
            new_state_stop_laden = None  # "2000-01-01 00:00:00"

            line = "  ".join(
                f"{stage_factor[e][cs][0].x:.2f}" for cs in range(ECS[e])[1:]
            )
            logging.debug(line)
            # na de exclusiviteits-constraint hoort er maar een laadstap
            # actief te zijn. we nemen de stap met het grootste aandeel,
            # niet de eerste. hele kleine waarden zijn rekenruis van de
            # solver en negeren we.
            stage_tol = 1e-4
            active_stages = [
                cs
                for cs in range(ECS[e])[1:]
                if stage_factor[e][cs][0].x > stage_tol
            ]
            if len(active_stages) > 1:
                logging.warning(
                    f"Meer dan een laadstap actief voor "
                    f"{self.ev_options[e].name}: {active_stages}. "
                    f"De stap met het grootste aandeel wordt gebruikt."
                )
            if len(active_stages) > 0:
                cs = max(
                    active_stages, key=lambda k: stage_factor[e][k][0].x
                )
                new_ampere_state = ev_charge_stages[e][cs]["ampere"]
                if new_ampere_state > 0:
                    new_switch_state = "on"
                if ev_allow_charge_shortfall[e]:
                    new_state_stop_laden = ev_stop_time(
                        start_dt, stage_consumption[e][cs][0].x,
                        ev_charge_stages[e][cs]["power"], hour_fraction[0],
                    )
                    if new_state_stop_laden and entity_stop_laden is None:
                        logging.warning(
                            "EV %s: laden eindigt binnen dit interval, maar er is "
                            "geen stop-entiteit geconfigureerd.", self.ev_options[e].name,
                        )
                        new_state_stop_laden = None
                elif entity_stop_laden is not None:
                    # Derive charging duration from planned AC energy
                    # and power, including partial intervals.
                    power_kw = ev_charge_stages[e][cs]["power"]
                    energy_kwh = stage_consumption[e][cs][0].x
                    if power_kw > 0:
                        stop_laden = start_dt + dt.timedelta(
                            hours=energy_kwh / power_kw
                        )
                        stop_laden = (
                            stop_laden + dt.timedelta(seconds=30)
                        ).replace(second=0, microsecond=0)
                        stop_laden = min(stop_laden, ev_ready_dt[e])
                        interval_end = start_dt + dt.timedelta(
                            hours=hour_fraction[0]
                        )
                        if stop_laden < interval_end:
                            new_state_stop_laden = stop_laden.strftime(
                                "%Y-%m-%d %H:%M"
                            )
            ev_name = self.ev_options[e].name
            logging.info(f"Berekeningsuitkomst voor opladen van {ev_name}:")
            logging.info(
                f"- aantal ampere {new_ampere_state}A (was {old_ampere_state}A)"
            )
            logging.info(
                f"- stand schakelaar '{new_switch_state}' (was '{old_switch_state}')"
            )
            if entity_stop_laden is not None and new_state_stop_laden is not None:
                logging.info(f"- stop laden op {new_state_stop_laden}")
            logging.info(f"- positie: {ev_position[e]}")
            logging.info(f"- ingeplugd: {ev_plugged_in[e]}")
            if float(new_ampere_state) > 0.0:
                if ev_position[e] != "home":
                    logging.warning(f"Laden van {ev_name} kan niet worden aangezet, want "
                                f"deze is niet thuis")
                if not ev_plugged_in[e]:
                    logging.warning(f"Laden van {ev_name} kan niet worden aangezet, want "
                                f"deze is niet ingeplugged")
            if ev_position[e] == "home" and ev_plugged_in[e]:
                self._dispatch_ev(
                    ev_name,
                    entity_charge_switch,
                    entity_charging_ampere,
                    old_switch_state,
                    new_ampere_state,
                    entity_stop_laden,
                    new_state_stop_laden,
                )
            else:
                logging.info(f"{ev_name} is niet thuis of niet ingeplugd")
            logging.info(
                f"Evaluatie status laden {ev_name} op "
                f""
                f"{dt.datetime.now().strftime('%Y-%m-%d %H:%M')}"
            )
            logging.info(
                "- schakelaar laden: %s", self._get_dispatch_state(entity_charge_switch)
            )
            logging.info(
                "- aantal ampere: %s", self._get_dispatch_state(entity_charging_ampere)
            )

        #######################################
        # solar
        ######################################
        for s in range(solar_num):
            if entity_pv_ac_switch[s] is not None:
                entity_pv_switch = entity_pv_ac_switch[s]
                switch_state = self._get_dispatch_state(entity_pv_switch)
                pv_name = self.solar[s].name
                # binair: HiGHS geeft bv. 0.9999999999999999, niet exact 1
                if (pv_ac_on_off[s][0].x > 0.5) or (solar_prod[s][0] == 0.0):
                    if switch_state == "off":
                        if self.debug:
                            logging.info(f"PV {pv_name} zou zijn aangezet")
                        elif try_ha_write(self.turn_on, entity_pv_switch):
                            logging.info(f"PV {pv_name} aangezet")
                else:
                    if switch_state == "on":
                        if self.debug:
                            logging.info(f"PV {pv_name} zou zijn uitgezet")
                        elif try_ha_write(self.turn_off, entity_pv_switch):
                            logging.info(f"PV {pv_name} uitgezet")

        ############################################
        # battery
        ############################################
        for b in range(B):
            # vermogen aan ac kant
            netto_vermogen_bat = int(1000 * (ac_to_dc[b][0].x - ac_from_dc[b][0].x))
            minimum_power = int(self.battery_options[b].minimum_power)
            battery_state_on_value = self.battery_options[
                b
            ].entity_set_operating_mode_on
            battery_state_off_value = self.battery_options[
                b
            ].entity_set_operating_mode_off
            bat_name = self.battery_options[b].name
            stop_inverter_id = self.battery_options[b].entity_stop_inverter
            # set start value of new_state
            new_state = battery_state_off_value if abs(netto_vermogen_bat) <= 20 else battery_state_on_value
            if abs(netto_vermogen_bat) <= 20:
                netto_vermogen_bat = 0
                new_state = battery_state_off_value
                stop_omvormer = None
            elif grid_balance:
                new_state = battery_state_on_value
                stop_omvormer = None
            elif (
                minimum_power > 0
                and abs(netto_vermogen_bat) < minimum_power
                and minimum_power <= round(reduce_power_hours[b][0] * 1000)
                    and stop_inverter_id is not None
                and (
                    len(reduce_power_low_soc[b]) == 0
                    or start_soc[b]
                    > reduce_power_low_soc[b][len(reduce_power_low_soc[b]) - 1].soc
                )
                and (
                    len(reduce_power_high_soc[b]) == 0
                    or start_soc[b] < reduce_power_high_soc[b][0].soc
                )
            ):
                new_state = battery_state_on_value
                new_ts = (
                    start_dt.timestamp()
                    + (abs(netto_vermogen_bat) / minimum_power) * self.interval_s
                )
                stop_omvormer = dt.datetime.fromtimestamp(int(new_ts))
                if netto_vermogen_bat > 0:
                    netto_vermogen_bat = minimum_power
                else:
                    netto_vermogen_bat = -minimum_power
            elif ac_to_dc[b][0].x > 0.0:  # laden met optimaal vermogen
                sum_weight_factor = 0
                sum_power = 0  # in W
                for cs in range(CS[b]):
                    wf = ac_to_dc_w[b][0][cs].x
                    if wf > 0:
                        sum_weight_factor += wf
                        sum_power += wf * charge_stages[b][cs]["power"]
                if sum_power > 0:
                    new_state = battery_state_on_value
                    netto_vermogen_bat = round(sum_power)
                stop_omvormer = None
            elif ac_from_dc[b][0].x > 0.0:  # ontladen met optimaal vermogen
                sum_weight_factor = 0
                sum_power = 0  # in W
                for ds in range(DS[b]):
                    wf = ac_from_dc_w[b][0][ds].x
                    if wf > 0:
                        sum_weight_factor += wf
                        sum_power += wf * discharge_stages[b][ds]["power"]
                if sum_power > 0:
                    new_state = battery_state_on_value
                    netto_vermogen_bat = -round(sum_power)
                stop_omvormer = None
            else:
                new_state = battery_state_on_value
                stop_omvormer = None
            if stop_omvormer is not None and stop_inverter_id is None:
                stop_omvormer = None
            stop_str = (
                stop_omvormer.strftime("%Y-%m-%d %H:%M") if stop_omvormer else None
            )
            df_accu[b].rename(
                columns={
                    "dc->": "to_battery",
                    "pv->dc": "from_pv",
                    "->dc": "from_ac",
                },
                inplace=True,
            )
            first_row = df_accu[b].iloc[0]
            from_battery = int(
                -first_row.to_battery.kWh * 1000 / hour_fraction_first_interval
            )
            from_pv = int(
                first_row.from_pv.kWh * 1000 / hour_fraction_first_interval
            )
            from_ac = int(
                first_row.from_ac.kWh * 1000 / hour_fraction_first_interval
            )
            calculated_soc = round(soc[b][1].x, 1)
            logging.info(f"Cycle cost {bat_name}: {cycle_cost[b].x:<0.2f} euro")
            if self.debug:
                logging.info(
                    f"Netto vermogen naar(+)/uit(-) batterij {bat_name} "
                    f"zou zijn: {netto_vermogen_bat} W"
                )
                if stop_str is not None:
                    logging.info(f"tot: {stop_str}")
            else:
                self._dispatch_battery(
                    self.battery_options[b], netto_vermogen_bat, new_state, stop_str
                )

                if self.set_entity_value(
                    "entity from battery", self.battery_options[b], from_battery
                ):
                    logging.info(f"Vermogen uit batterij: {from_battery}W")

                if self.set_entity_value(
                    "entity from pv", self.battery_options[b], from_pv
                ):
                    logging.info(f"Vermogen dat binnenkomt van pv: {from_pv}W")

                if self.set_entity_value(
                    "entity from ac", self.battery_options[b], from_ac
                ):
                    logging.info(f"Vermogen dat binnenkomt van ac: {from_ac}W")

                if self.set_entity_value(
                    "entity calculated soc", self.battery_options[b], calculated_soc
                ):
                    logging.info(f"Waarde SoC na eerste uur: {calculated_soc}%")

            for s in range(pv_dc_num[b]):
                entity_pv_switch = self.battery_options[b].solar[s].entity_pv_switch
                if entity_pv_switch == "":
                    entity_pv_switch = None
                if entity_pv_switch is not None:
                    switch_state = self._get_dispatch_state(entity_pv_switch)
                    pv_name = self.battery_options[b].solar[s].name
                    # binair: HiGHS geeft bv. 0.9999999999999999, niet exact 1
                    if pv_dc_on_off[b][s][0].x > 0.5 or pv_prod_dc[b][s][0] == 0.0:
                        if switch_state == "off":
                            if self.debug:
                                logging.info(f"PV {pv_name} zou zijn aangezet")
                            elif try_ha_write(self.turn_on, entity_pv_switch):
                                logging.info(f"PV {pv_name} aangezet")
                    else:
                        if switch_state == "on":
                            if self.debug:
                                logging.info(f"PV {pv_name} zou zijn uitgezet")
                            elif try_ha_write(self.turn_off, entity_pv_switch):
                                logging.info(f"PV {pv_name} uitgezet")

        ############################################
        # battery next action (HA standby scheduling)
        ############################################
        for b in range(B):
            entity_battery_next_action = self.battery_options[
                b
            ].entity_battery_next_action
            if entity_battery_next_action is None:
                continue
            bat_name = self.battery_options[b].name
            # same ~20W deadband as the u=0 dispatch logic above, but
            # compared against the SoC delta (kWh).
            # The threshold is converted to an energy-per-interval
            # figure (not the delta to a %) to stay clear of the
            # solver's own optimality gap noise on tiny SoC moves.
            battery_idle_threshold_w = 20
            found_u = None
            found_soc_delta_kwh = None
            for u in range(U):
                soc_delta_kwh = (soc[b][u + 1].x - soc[b][u].x) * one_soc[b]
                threshold_kwh = battery_idle_threshold_w / 1000 * hour_fraction[u]
                if abs(soc_delta_kwh) > threshold_kwh:
                    found_u = u
                    found_soc_delta_kwh = soc_delta_kwh
                    break
            if found_u is not None:
                next_action_dt = tijd[found_u]
            else:
                # no activity anywhere in the horizon: confirmed idle
                # until the end of the horizon
                next_action_dt = tijd[U - 1] + dt.timedelta(
                    seconds=self.interval_s
                )
            next_action_str = next_action_dt.strftime("%Y-%m-%d %H:%M")
            if found_u is not None:
                logging.info(
                    f"Volgende actie batterij {bat_name}: {next_action_str} "
                    f"(interval {found_u}, SoC-delta {found_soc_delta_kwh:.3f} kWh)"
                )
            else:
                logging.info(
                    f"Volgende actie batterij {bat_name}: {next_action_str} "
                    f"(einde horizon, geen activiteit gevonden)"
                )
            if self.debug:
                logging.info(
                    f"Zou zijn geschreven naar {entity_battery_next_action}: "
                    f"{next_action_str}"
                )
            else:
                try_ha_write(
                    self.call_service,
                    entity_battery_next_action,
                    service="set_datetime",
                    datetime=next_action_str,
                )

        ##################################################
        # heatpump
        ##################################################
        if self.hp_present: # and self.hp_enabled:  Also switch when hp_enabled has been disabled when required heat has been generated
            entity_hp_switch = self.heating_options.entity_hp_switch
            if entity_hp_switch is None:
                if self.hp_adjustment == "on/off":
                    logging.warning(
                        "Geen entity om warmtepomp in/uit te schakelen"
                    )
            else:
                logging.debug(f"Warmtepomp entity: {entity_hp_switch}")
                switch_state = self._get_dispatch_state(entity_hp_switch)
                # binair: HiGHS geeft bv. 0.9999999999999999, niet exact 1
                hp_should_run = hp_on[0].x > 0.5
                if hp_should_run and switch_state == "off":
                    if self.debug:
                        logging.info("Warmtepomp zou zijn ingeschakeld")
                    elif try_ha_write(self.turn_on, entity_hp_switch):
                        logging.info("Warmtepomp ingeschakeld")
                elif not hp_should_run and switch_state == "on":
                    if self.debug:
                        logging.info("Warmtepomp zou zijn uitgeschakeld")
                    elif try_ha_write(self.turn_off, entity_hp_switch):
                        logging.info("Warmtepomp uitgeschakeld")
            #  power, als entity er is altijd doorzetten
            entity_hp_power = self.heating_options.entity_hp_power
            if entity_hp_power is not None and self.hp_adjustment != "on/off":
                #  elektrisch vermogen in kW
                hp_power = c_hp[0].x / hour_fraction[0]
                if self.debug:
                    logging.info(
                        f"Elektrisch vermogen warmtepomp zou zijn ingesteld "
                        f"op {hp_power:<0.0f} kW"
                    )
                elif try_ha_write(self.set_value, entity_hp_power, value=hp_power):
                    logging.info("Elektrisch vermogen warmtepomp ingesteld op %.3f kW", hp_power)

        if self.hp_present:
            #  curve adjustment
            entity_curve_adjustment = (
                self.heating_options.entity_adjust_heating_curve
            )
            if entity_curve_adjustment is not None:
                self._dispatch_heating_curve(entity_curve_adjustment, pl[0], p_avg)

        ########################################################################
        # apparaten /machines
        ########################################################################
        for m in range(M):
            logging.info(f"Apparaat: {ma_name[m]}")
            logging.info(f"Programma: {program_selected[m]}")
            if RL[m] > 0:
                start_machine_str = ""
                for r in range(R[m]):
                    # binair: HiGHS geeft bv. 0.9999999999999999, niet exact 1
                    if ma_start[m][r].x > 0.5:
                        if ma_kw_dt[m][r] == start_dt:
                            ma_start_time = (
                                dt.datetime.now()
                                + dt.timedelta(seconds=5)
                            )
                        else:
                            ma_start_time = ma_kw_dt[m][r]
                        start_machine_str = ma_start_time.strftime("%Y-%m-%d %H:%M")
                        if ma_entity_plan_start[m] is not None:
                            if self.debug:
                                logging.info(
                                    f"Zou zijn gestart op {start_machine_str}"
                                )
                            elif try_ha_write(
                                self.call_service,
                                ma_entity_plan_start[m],
                                service="set_datetime",
                                datetime=start_machine_str,
                            ):
                                logging.info(f"Start op {start_machine_str}")
                            else:
                                continue
                        end_machine_str = (
                            ma_kw_dt[m][r + RL[m] - 1] + dt.timedelta(seconds=900)
                        ).strftime("%Y-%m-%d %H:%M")
                        if ma_entity_plan_end[m] is not None:
                            if self.debug:
                                logging.info(f"Zou klaar zijn op {end_machine_str}")
                            elif try_ha_write(
                                self.call_service,
                                ma_entity_plan_end[m],
                                service="set_datetime",
                                datetime=end_machine_str,
                            ):
                                logging.info(f"Is klaar op {end_machine_str}")
                if start_machine_str == "":
                    logging.info("Niet ingepland")

            if self.log_level == logging.DEBUG:
                logging.debug(
                    "Per kwartier het berekende verbruik en het bijbehorende tarief"
                )
                for kw in range(KW[m]):
                    logging.debug(
                        f"kwartier {kw:>2} tijd: {ma_kw_dt[m][kw].strftime('%H:%M')} "
                        f"consumption: {c_ma_kw[m][kw].x:>7.3f} "
                        f"uur: {math.floor(kw / 4)} tarief: {pl[math.floor(kw / 4)]:.4f}"
                    )
                logging.debug(
                    "Per uur het berekende verbruik, "
                    "het bijbehorende tarief en de kosten"
                )
                for u in range(U):
                    logging.debug(
                        f"uur {u:>2} tijdstip {tijd[u].strftime('%H:%M')} "
                        f"consumption: {c_ma_u[m][u].x:>7.3f} tarief: {pl[u]:.4f}"
                    )

        #############################################
        # graphs
        #############################################
        accu_in_n = []
        accu_out_p = []
        c_t_n = []
        base_n = []
        boiler_n = []
        heatpump_n = []
        mach_n = []
        ev_n = []
        c_l_p = []
        soc_b = []
        pv_p_org = []
        pv_p_opt = []
        pv_ac_p = []
        max_y = 0
        for u in range(U):
            c_t_n.append(-c_t[u].x/hour_fraction[u])
            c_l_p.append(c_l[u].x/hour_fraction[u])
            base_n.append(-b_l[u]/hour_fraction[u])
            boiler_n.append(-c_b[u].x/hour_fraction[u])
            heatpump_n.append(-c_hp[u].x/hour_fraction[u])
            ev_n.append(-c_ev_sum[u]/hour_fraction[u])
            mach_n.append(-c_ma_sum[u]/hour_fraction[u])
            pv_p_org.append(solar_hour_sum_org[u]/hour_fraction[u])
            pv_p_opt.append(solar_hour_sum_opt[u]/hour_fraction[u])
            pv_ac_p.append(pv_ac_hour_sum[u]/hour_fraction[u])
            accu_in_sum = 0
            accu_out_sum = 0
            for b in range(B):
                accu_in_sum += ac_to_dc[b][u].x
                accu_out_sum += ac_from_dc[b][u].x
            accu_in_n.append(-accu_in_sum)  # * hour_fraction[u])
            accu_out_p.append(accu_out_sum)  # * hour_fraction[u])
            max_y = max(
                max_y,
                c_l_p[u] + pv_p_org[u] + accu_out_p[u],
                (abs(c_t[u].x)
                + b_l[u]
                + c_b[u].x
                + c_hp[u].x
                + c_ev_sum[u]
                + c_ma_sum[u]
                + accu_in_sum * hour_fraction[u])/hour_fraction[u],
            )
        soc_t = []
        if B > 0:
            soc_t = list(df_soc["soc"])
            for b in range(B):
                soc_b.append(list(df_soc["soc_" + str(b)]))
            """
                if u == 0:
                    soc_p.append([])
                soc_p[b].append(soc[b][u].x)
        for b in range(B):
            soc_p[b].append(soc[b][U].x)
            """

        # grafiek 1
        import numpy as np

        from dao.lib.da_graph import GraphBuilder

        gr1_df = pd.DataFrame()
        gr1_df["index"] = np.arange(U)
        gr1_df["uur"] = uur[0:U]
        gr1_df["verbruik"] = c_l_p
        gr1_df["productie"] = c_t_n
        gr1_df["baseload"] = base_n
        gr1_df["boiler"] = boiler_n
        gr1_df["heatpump"] = heatpump_n
        gr1_df["ev"] = ev_n
        gr1_df["mach"] = mach_n
        gr1_df["pv_ac"] = pv_p_opt
        gr1_df["pv_dc"] = pv_ac_p
        gr1_df["accu_in"] = accu_in_n
        gr1_df["accu_out"] = accu_out_p
        style = self.config.dao.graphics.style
        gr1_options = {
            "title": "Prognose berekend op: " + start_dt.strftime("%Y-%m-%d %H:%M"),
            "style": style,
            "haxis": {"values": "uur", "title": "uren van de dag"},
            "graphs": [
                {
                    "vaxis": [{"title": "kW"}],
                    "series": [
                        {"column": "verbruik", "type": "stacked", "color": "#00bfff"},
                        {
                            "column": "pv_ac",
                            "title": "PV-AC",
                            "type": "stacked",
                            "color": "green",
                        },
                        {
                            "column": "accu_out",
                            "title": "Accu out",
                            "type": "stacked",
                            "color": "red",
                        },
                        {
                            "column": "baseload",
                            "title": "Overig verbr.",
                            "type": "stacked",
                            "color": "#f1a603",
                        },
                        {"column": "boiler", "type": "stacked", "color": "#e39ff6"},
                        {
                            "column": "heatpump",
                            "title": "WP",
                            "type": "stacked",
                            "color": "#a32cc4",
                        },
                        {
                            "column": "ev",
                            "title": "EV",
                            "type": "stacked",
                            "color": "yellow",
                        },
                        {
                            "column": "mach",
                            "title": "App.",
                            "type": "stacked",
                            "color": "brown",
                        },
                        {
                            "column": "productie",
                            "title": "Teruglev.",
                            "type": "stacked",
                            "color": "#0080ff",
                        },
                        {
                            "column": "accu_in",
                            "title": "Accu in",
                            "type": "stacked",
                            "color": "#ff8000",
                        },
                    ],
                }
            ],
        }

        backend = self.config.dao.graphics.backend or ""
        gb = GraphBuilder(backend)

        grid0_df = pd.DataFrame()
        grid0_df["index"] = np.arange(U)
        grid0_df["uur"] = uur[0:U]
        grid0_df["uur"] = grid0_df["uur"].str[2:]
        grid0_df["verbruik"] = org_l
        grid0_df["productie"] = org_t
        grid0_df["baseload"] = base_n
        grid0_df["boiler"] = boiler_n
        grid0_df["heatpump"] = heatpump_n
        grid0_df["ev"] = ev_n
        grid0_df["mach"] = mach_n
        grid0_df["pv_ac"] = pv_ac_p
        grid0_df["pv_dc"] = pv_p_org
        style = self.config.dao.graphics.style
        import matplotlib.lines as mlines
        import matplotlib.pyplot as plt
        from matplotlib import ticker

        plt.set_loglevel(level="warning")
        pil_logger = logging.getLogger("PIL")
        # override the logger logging level to INFO
        pil_logger.setLevel(max(logging.INFO, self.log_level))

        show_battery_balance = (
            str(self.config.dao.graphics.battery_balance).lower() == "true"
        )
        plt.style.use(style)
        uur_labels = []
        for u in range(U):
            if uur[u] == "00:00":
                s = tijd[u].strftime("%d-%m")
            else:
                s = uur[u][0:2]
            uur_labels.append(s)
        # uur_labels = [s[0:2] for s in uur]
        nrows = 3
        if show_battery_balance and B > 0:
            nrows += B
        fig, axis = plt.subplots(figsize=(8, 3 * nrows), nrows=nrows)

        # volgorde 1 pv_org 2 pv_ac 3 levering
        breedte = [
            (tijd[i + 1] - tijd[i]).total_seconds() * 0.9 / 86400
            for i in range(len(tijd) - 1)
        ]
        breedte.append(breedte[-1])
        if solar_num > 0:
            _bar(axis[0],
                tijd,
                np.array(pv_p_org),
                width=breedte,
                label="PV AC",
                color="green",
                align="edge",
            )
        # 2
        if sum(pv_ac_p) > 0:
            _bar(axis[0],
                tijd,
                np.array(pv_ac_p),
                width=breedte,
                bottom=np.array(pv_p_org),
                label="PV DC",
                color="lime",
                align="edge",
            )
        # 3
        _bar(axis[0],
            tijd,
            np.array(org_l),
            width=breedte,
            bottom=np.array(pv_p_org) + np.array(pv_ac_p),
            label="Levering",
            color="#00bfff",
            align="edge",
        )

        _bar(axis[0],
            tijd,
            np.array(base_n),
            width=breedte,
            label="Overig verbr.",
            color="#f1a603",
            align="edge"
        )
        if self.boiler_present:
            _bar(axis[0],
                tijd,
                np.array(boiler_n),
                width=breedte,
                bottom=np.array(base_n),
                label="Boiler",
                color="#e39ff6",
                align="edge",
            )
        if self.hp_present:
            _bar(axis[0],
                tijd,
                np.array(heatpump_n),
                width=breedte,
                bottom=np.array(base_n) + np.array(boiler_n),
                label="WP",
                color="#a32cc4",
                align="edge",
            )
        if EV > 0:
            _bar(axis[0],
                tijd,
                np.array(ev_n),
                width=breedte,
                bottom=np.array(base_n) + np.array(boiler_n) + np.array(heatpump_n),
                label="EV laden",
                color="yellow",
                align="edge",
            )
        if M > 0:
            _bar(axis[0],
                tijd,
                np.array(mach_n),
                width=breedte,
                bottom=np.array(base_n)
                + np.array(boiler_n)
                + np.array(heatpump_n)
                + np.array(ev_n),
                label="Apparatuur",
                color="brown",
                align="edge",
            )
        _bar(axis[0],
            tijd,
            np.array(org_t),
            width=breedte,
            bottom=np.array(base_n)
            + np.array(boiler_n)
            + np.array(heatpump_n)
            + np.array(ev_n)
            + np.array(mach_n),
            label="Teruglev.",
            color="#0080ff",
            align="edge",
        )
        axis[0].legend(loc="best", bbox_to_anchor=(1.05, 1.00))
        axis[0].set_ylabel("kW")
        ylim = math.ceil(max_y)
        axis[0].set_ylim([-ylim, ylim])

        import matplotlib.dates as mdates
        maanden = [
            "jan", "feb", "mrt", "apr", "mei", "jun",
            "jul", "aug", "sep", "okt", "nov", "dec"
        ]
        def nederlandse_datum(x, pos):
            datum = mdates.num2date(x)
            return f"{datum.day:02d} {maanden[datum.month - 1]}"

        axis[0].xaxis.set_major_locator(mdates.DayLocator())
        axis[0].xaxis.set_major_formatter(nederlandse_datum)

        if horizon_extension > 48:
            hours = [12]
        elif horizon_extension > 0:
            hours = [6, 12, 18]
        else:
            hours= [2, 4, 6, 8, 10, 12, 14, 16, 18, 20, 22]

        axis[0].xaxis.set_minor_locator(
            mdates.HourLocator(byhour=hours)
        )
        axis[0].xaxis.set_minor_formatter(
            mdates.DateFormatter("%H")
        )
        axis[0].tick_params(axis="x", which="minor", labelsize=10)
        axis[0].tick_params(axis="x", which="major", labelsize=12)

        axis[0].set_title(
            f"Berekend op: {start_dt.strftime('%d-%m-%Y %H:%M')}\nNiet geoptimaliseerd"
        )

        _bar(axis[1],
            tijd,
            np.array(pv_p_opt),
            width=breedte,
            label="PV AC",
            color="green",
            align="edge",
        )
        _bar(axis[1],
            tijd,
            np.array(accu_out_p),
            width=breedte,
            bottom=np.array(pv_p_opt),
            label="Accu uit",
            color="red",
            align="edge",
        )
        _bar(axis[1],
            tijd,
            np.array(c_l_p),
            width=breedte,
            bottom=np.array(pv_p_opt) + np.array(accu_out_p),
            label="Levering",
            color="#00bfff",
            align="edge",
        )

        # axis[1].bar(tijd, np.array(cons_n), label="Verbruik", color='yellow')
        _bar(axis[1],
            tijd, np.array(base_n), width=breedte, label="Overig verbr.", color="#f1a603", align="edge"
        )
        if self.boiler_present:
            _bar(axis[1],
                tijd,
                np.array(boiler_n),
                width=breedte,
                bottom=np.array(base_n),
                label="Boiler",
                color="#e39ff6",
                align="edge",
            )
        if self.hp_present:
            _bar(axis[1],
                tijd,
                np.array(heatpump_n),
                width=breedte,
                bottom=np.array(base_n + np.array(boiler_n)),
                label="WP",
                color="#a32cc4",
                align="edge",
            )
        if EV > 0:
            _bar(axis[1],
                tijd,
                np.array(ev_n),
                width=breedte,
                bottom=np.array(base_n) + np.array(boiler_n) + np.array(heatpump_n),
                label="EV laden",
                color="yellow",
                align="edge",
            )
        if M > 0:
            _bar(axis[1],
                tijd,
                np.array(mach_n),
                width=breedte,
                bottom=np.array(base_n)
                + np.array(boiler_n)
                + np.array(heatpump_n)
                + np.array(ev_n),
                label="Apparatuur",
                color="brown",
                align="edge",
            )
        if B > 0:
            _bar(axis[1],
                tijd,
                np.array(accu_in_n),
                width=breedte,
                bottom=np.array(base_n)
                + np.array(boiler_n)
                + np.array(heatpump_n)
                + np.array(ev_n)
                + np.array(mach_n),
                label="Accu in",
                color="#ff8000",
                align="edge",
            )
        _bar(axis[1],
            tijd,
            np.array(c_t_n),
            width=breedte,
            bottom=np.array(base_n)
            + np.array(boiler_n)
            + np.array(heatpump_n)
            + np.array(ev_n)
            + np.array(mach_n)
            + np.array(accu_in_n),
            label="Teruglev.",
            color="#0080ff",
            align="edge",
        )
        axis[1].legend(loc="best", bbox_to_anchor=(1.05, 1.00))
        axis[1].set_ylabel("kW")
        axis[1].set_ylim([-ylim, ylim])
        axis[1].xaxis.set_major_locator(mdates.DayLocator())
        axis[1].xaxis.set_major_formatter(mdates.DateFormatter("%d %b"))

        axis[1].xaxis.set_minor_locator(
            mdates.HourLocator(byhour=hours)
        )
        axis[1].xaxis.set_minor_formatter(
            mdates.DateFormatter("%H")
        )
        axis[1].tick_params(axis="x", which="minor", labelsize=10)
        axis[1].tick_params(axis="x", which="major", labelsize=12)

        axis[1].set_title(
            f"Day Ahead geoptimaliseerd\nStrategie: {strategie}"
            f" winst € {(old_cost_da - cost.x):0.2f}"
        )
        axis[1].sharex(axis[0])

        # extra tijdstip voor sync aantal uur met laatste soc-waarde
        # eenmalig, de grafieken hieronder verwachten U+1 tijdstippen
        span = tijd[U-1] - tijd[U-2]
        tijd.append(tijd[U-1] + span)
        breedte.append(breedte[-1])

        gr_no = 1
        if show_battery_balance:
            for b in range(B):
                # make graph of battery
                gr_no += 1
                ac_p = []
                ac_n = []
                pv_p = []
                bat_p = []
                bat_n = []
                for u in range(U):
                    # model += (dc_from_ac[b][u] + dc_from_bat[b][u] + pv_prod_dc_sum[b][u] ==
                    #           dc_to_ac[b][u] + dc_to_bat[b][u])
                    ac_p.append(dc_from_ac[b][u].x) # * hour_fraction[u])
                    ac_n.append(-dc_to_ac[b][u].x) # * hour_fraction[u])
                    if pv_dc_num[b] > 0:
                        pv_p.append(pv_prod_dc_sum[b][u].x) # * hour_fraction[u])
                    else:
                        pv_p.append(0)
                    bat_p.append(dc_from_bat[b][u].x) # * hour_fraction[u])
                    bat_n.append(-dc_to_bat[b][u].x) # * hour_fraction[u])
                # extra uur voor sync aantal uur met laatste soc-waarde
                ac_p.append(0)
                ac_n.append(0)
                pv_p.append(0)
                bat_p.append(0)
                bat_n.append(0)
                leg1 = _bar(axis[gr_no],
                    tijd, np.array(ac_p), width=breedte, label="AC<->", color="red", align="edge"
                )
                leg2 = _bar(axis[gr_no],
                    tijd,
                    np.array(bat_p),
                    label="BAT<->",
                    width=breedte,
                    bottom=np.array(ac_p),
                    color="blue",
                    align="edge",
                )
                if pv_dc_num[b] > 0:
                    leg3 = _bar(axis[gr_no],
                        tijd,
                        np.array(pv_p),
                        width=breedte,
                        label="PV->",
                        bottom=np.array(ac_p) + np.array(bat_p),
                        color="lime",
                        align="edge",
                    )
                else:
                    leg3 = None
                _bar(axis[gr_no], tijd, np.array(ac_n), width=breedte, color="red", align="edge")
                _bar(axis[gr_no],
                    tijd,
                    np.array(bat_n),
                    width=breedte,
                    bottom=np.array(ac_n),
                    color="blue",
                    align="edge",
                )
                # axis[gr_no].legend(loc='best', bbox_to_anchor=(1.30, 1.00))
                axis[gr_no].set_ylabel("kW")
                axis[gr_no].set_ylim([-ylim, ylim])

                axis[gr_no].xaxis.set_major_locator(mdates.DayLocator())
                axis[gr_no].xaxis.set_major_formatter(mdates.DateFormatter("%d %b"))

                axis[gr_no].xaxis.set_minor_locator(
                    mdates.HourLocator(byhour=hours)
                )
                axis[gr_no].xaxis.set_minor_formatter(
                    mdates.DateFormatter("%H")
                )
                axis[gr_no].tick_params(axis="x", which="minor", labelsize=10)
                axis[gr_no].tick_params(axis="x", which="major", labelsize=12)

                axis[gr_no].set_title(
                    f"Energiebalans per uur voor {self.battery_options[b].name}"
                )
                axis[gr_no].sharex(axis[0])
                axis_20 = axis[gr_no].twinx()
                leg4 = axis_20.plot(
                    tijd, soc_b[b], label="% SoC", linestyle="solid", color="olive"
                )[0]
                axis_20.set_ylabel("% SoC")
                axis_20.set_ylim([0, 102])
                soc_line = mlines.Line2D([], [], color="olive", label="SoC %")
                if pv_dc_num[b] > 0:
                    labels = ["AC<->", "BAT<->", "PV->", "% SoC"]
                    handles = [leg1, leg2, leg3, leg4]
                else:
                    labels = ["AC<->", "BAT<->", "% SoC"]
                    handles = [leg1, leg2, leg4]
                axis[gr_no].legend(
                    handles=handles,
                    labels=labels,
                    loc="best",
                    bbox_to_anchor=(1.35, 1.00),
                )

        gr_no += 1
        ln1 = None
        line_styles = ["solid", "dashed", "dotted"]
        if len(uur) < U + 1:
            uur.append("24:00")
            uur_labels.append("24")
        if B > 0:
            ln1 = axis[gr_no].plot(
                tijd, soc_t, label="SoC", linestyle=line_styles[0], color="olive"
            )
        axis[gr_no].xaxis.set_major_locator(mdates.DayLocator())
        axis[gr_no].xaxis.set_major_formatter(mdates.DateFormatter("%d %b"))

        axis[gr_no].xaxis.set_minor_locator(
            mdates.HourLocator(byhour=hours)
        )
        axis[gr_no].xaxis.set_minor_formatter(
            mdates.DateFormatter("%H")
        )
        axis[gr_no].tick_params(axis="x", which="minor", labelsize=10)
        axis[gr_no].tick_params(axis="x", which="major", labelsize=12)

        axis[gr_no].set_ylabel("% SoC")
        axis[gr_no].set_xlabel("uren van de dag")

        axis[gr_no].set_ylim([0, 102])
        axis[gr_no].set_title("Verloop SoC en tarieven")
        axis[gr_no].sharex(axis[0])

        _g = self.config.dao.graphics
        _gx = (_g.model_extra or {}) if _g else {}

        if _g and _g.prices_consumption is not None and "prices delivery" not in _gx:
            prices_consumption_str = str(_g.prices_consumption)
        elif "prices delivery" in _gx:
            prices_consumption_str = str(_gx["prices delivery"])
            logging.warning("Gebruik 'prices consumption' ipv `prices delivery'")
        else:
            prices_consumption_str = str(_g.prices_consumption) if _g else "True"
        prices_consumption = prices_consumption_str.lower() == "true"

        axis22 = axis[gr_no].twinx()
        if prices_consumption:
            pl.append(pl[-1])
            ln2 = axis22.step(
                tijd,
                np.array(pl),
                label="Tarief\nlevering",
                color="#00bfff",
                where="post",
            )
        else:
            ln2 = None

        if _g and _g.prices_production is not None and "prices redelivery" not in _gx:
            prices_production_str = str(_g.prices_production)
        elif "prices redelivery" in _gx:
            prices_production_str = str(_gx["prices redelivery"])
            logging.warning("Gebruik 'prices production' ipv `prices redelivery'")
        else:
            prices_production_str = str(_g.prices_production) if _g else "True"
        prices_production = prices_production_str.lower() == "true"

        if prices_production:
            pt.append(pt[-1])
            ln3 = axis22.step(
                tijd,
                np.array(pt),
                label="Tarief\nteruglev.",
                color="green",  # "#0080ff",
                where="post",
            )
        else:
            ln3 = None

        if _g is None or _g.prices_spot:
            p_spot.append(p_spot[-1])
            if horizon_extension > 0 :
                tijd_fixed = [value for value in tijd if value <= start_prediction_dt]
                p_spot_fixed = p_spot[:len(tijd_fixed)]
                ln5 = axis22.step(
                    tijd_fixed,
                    np.array(p_spot_fixed),
                    label="Spot prices",
                    color="orange",
                    where="post"
                )
                tijd_pred = [value for value in tijd if value >= start_prediction_dt]
                p_spot_pred = p_spot[-len(tijd_pred):]
                ln6 = axis22.step(
                    tijd_pred,
                    np.array(p_spot_pred),
                    label="Pred.spot",
                    color="orange",
                    where="post",
                    linestyle="dashed"
                )
            else:
                ln5 = axis22.step(
                    tijd,
                    np.array(p_spot),
                    label="Spot prijzen",
                    color="orange",
                    where="post",
                )
                ln6 = None
        else:
            ln5 = None
            ln6 = None

        if _g and _g.average_consumption is not None and "average delivery" not in _gx:
            average_consumption_str = str(_g.average_consumption)
        elif "average delivery" in _gx:
            average_consumption_str = str(_gx["average delivery"])
            logging.warning("Gebruik 'average consumption' ipv `average delivery'")
        else:
            average_consumption_str = str(_g.average_consumption) if _g else "True"
        average_consumption = average_consumption_str.lower() == "true"

        if average_consumption:
            pl_avg.append(pl_avg[-1])
            ln4 = axis22.plot(
                tijd,
                np.array(pl_avg),
                label="Tarief lev.\ngemid.",
                linestyle="dashed",
                color="#00bfff",
            )
        else:
            ln4 = None
        axis22.set_ylabel("euro/kWh")
        axis22.yaxis.set_major_formatter(ticker.FormatStrFormatter("% 1.2f"))
        bottom, top = axis22.get_ylim()
        if bottom > 0:
            axis22.set_ylim([0, top])
        lns = []
        if B > 0:
            lns += ln1
        if ln2:
            lns += ln2
        if ln3:
            lns += ln3
        if ln4:
            lns += ln4
        if ln5:
            lns += ln5
        if ln6:
            lns += ln6
        labels = [line.get_label() for line in lns]
        axis22.legend(lns, labels, loc="best", bbox_to_anchor=(1.40, 1.00))

        plt.subplots_adjust(right=0.75)
        fig.tight_layout()
        fig.savefig(
            "../data/images/calc_" + start_dt.strftime("%Y-%m-%d__%H-%M") + ".png"
        )
        plt.close("all")
        self.notify("DAO calc afgerond", self.notification_berekening)
        return True

    def _get_dispatch_state(self, entity_id: str) -> str | None:
        try:
            return self.get_state(entity_id).state
        except HA_API_ERRORS as ex:
            logging.error("Home Assistant get_state mislukt voor %s: %s", entity_id, ex)
            return None

    def _dispatch_battery(
        self,
        battery: BatteryConfig,
        power: int,
        mode: str | None,
        stop_time: str | None,
    ) -> None:
        stop_entity = battery.entity_stop_inverter
        # A running inverter can apply a new setpoint immediately.
        stop_written = stop_time is None or (
            stop_entity is not None
            and try_ha_write(
                self.call_service, stop_entity, service="set_datetime", datetime=stop_time
            )
        )
        if not stop_written or not self.set_entity_value(
            "entity set power feedin", battery, power
        ):
            off_mode = battery.entity_set_operating_mode_off
            if off_mode is not None:
                self.set_entity_option("entity set operating mode", battery, off_mode)
            return

        if self.set_entity_option("entity set operating mode", battery, mode):
            until = f" tot: {stop_time}" if stop_time is not None else ""
            logging.info(
                "Netto vermogen naar(+)/uit(-) omvormer %s: %d W%s",
                battery.name, power, until,
            )
            if stop_entity is not None and stop_time is None:
                try_ha_write(
                    self.call_service, stop_entity, service="set_datetime",
                    datetime="2000-01-01 00:00:00",
                )

    def _dispatch_ev(
        self,
        name: str,
        charge_switch: str,
        charging_ampere: str,
        switch_state: str | None,
        ampere: float,
        stop_entity: str | None,
        stop_time: str | None,
    ) -> None:
        if switch_state not in ("on", "off"):
            return
        if ampere <= 0:
            if switch_state == "on":
                if self.debug:
                    logging.info("Laden van %s zou zijn uitgezet", name)
                else:
                    try_ha_write(self.set_value, charging_ampere, value=0)
                    if try_ha_write(self.turn_off, charge_switch):
                        logging.info("Laden van %s uitgezet", name)
            return

        if self.debug:
            action = "zijn aangezet" if switch_state == "off" else "zijn doorgegaan"
            logging.info("Laden van %s zou %s met %s A", name, action, ampere)
            return
        if not try_ha_write(self.set_value, charging_ampere, value=ampere):
            return
        if stop_entity is not None and not try_ha_write(
            self.call_service, stop_entity, service="set_datetime",
            datetime=stop_time or "2000-01-01 00:00:00",
        ):
            return
        if switch_state == "off":
            if try_ha_write(self.turn_on, charge_switch):
                logging.info("Laden van %s aangezet met %s A", name, ampere)
        else:
            logging.info("Laden van %s is doorgegaan met %s A", name, ampere)

    def _dispatch_heating_curve(self, entity_id: str, price: float, average_price: float) -> None:
        state = self._get_dispatch_state(entity_id)
        if state is None:
            return
        try:
            old_adjustment = float(state)
        except ValueError:
            logging.error("Ongeldige stooklijnwaarde voor %s: %r", entity_id, state)
            return
        adjustment_factor = self.heating_options.adjustment_factor or 0.0
        adjustment = calc_adjustment_heatcurve(
            price, average_price, adjustment_factor, old_adjustment
        )
        if self.debug:
            logging.info("Aanpassing stooklijn zou zijn: %.2f", adjustment)
        elif try_ha_write(self.set_value, entity_id, value=adjustment):
            logging.info("Aanpassing stooklijn: %.2f", adjustment)

    def calc_optimum_debug(self):
        self.debug = True
        self.calc_optimum()

    def notify(self, message: str, notification_calculation: bool = False):
        """
        sent notification to HA
        :param message: the
        :param notification_calculation: send notification of starting a calculation
        :return: -
        """
        if self.notification_entity is not None and notification_calculation:
            try_ha_write(
                self.set_value,
                self.notification_entity,
                notify_on_error=False,
                value=message + " " + dt.datetime.now().strftime("%d-%m-%Y %H:%M:%S"),
            )


def main():
    """
    main function
    """
    from dao.prog.da_const import tasks

    def find_task(cmd: str) -> str | None:
        for key, task in tasks.items():
            if cmd == key or cmd in task.get("aliases", []):
                return key
        return None

    da_calc = DaCalc("../data/options.yaml")
    if da_calc.config is None:
        return

    args = sys.argv[1:]
    cmd = args[0] if args else None

    if cmd in (None, "help", "--help", "-h", "list"):
        print("Usage: day_ahead.py <task> [--debug]\n")
        print("Available tasks:")

        for key, task in tasks.items():
            aliases = task.get("aliases", [])
            alias_text = f" ({', '.join(aliases)})" if aliases else ""
            print(f"  {key + alias_text:<40} {task['name']}")

        sys.exit(0)

    if cmd == "debug":
        print("The debug flag is deprecated, use `calc --debug`")
        cmd = "calc_debug"

    task = find_task(cmd)

    if task is None:
        print(f"Unknown task: {cmd}\nUse --help to list available tasks.")
        sys.exit(1)

    da_calc.debug = "--debug" in args or cmd == "calc_debug"
    exit_code = da_calc.run_task_function(task)

    if exit_code is False:
        exit_code = 1

    da_calc.db_da.log_pool_status()

    os._exit(exit_code)

if __name__ == "__main__":
    main()
