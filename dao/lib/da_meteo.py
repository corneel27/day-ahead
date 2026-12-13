import datetime
import json
import logging
import math

import ephem
import knmi
import matplotlib.pyplot as plt
import openmeteo_requests
import pandas as pd
import pytz
from requests import RequestException, get
from sqlalchemy import Table, and_, func, select

from dao.lib.da_graph import GraphBuilder
from dao.lib.db_manager import DBmanagerObj
from dao.prog.config.models.devices.solar import SolarConfig, SolarString
from dao.prog.utils import HTTP_TIMEOUT

# Stookgrens in oC waarbij geen graaddagen meer worden gerekend (fallback)
DEFAULT_DEGREE_DAYS_BASE_TEMP = 16.0


# noinspection PyUnresolvedReferences
class Meteo:
    def __init__(
        self,
        config,
        db_da: DBmanagerObj,
        latitude: float,
        longitude: float,
        secrets: dict = None,
    ):
        self.config = config
        self.db_da = db_da
        meteo_cfg = config.meteo
        self.meteo_forecast_source = meteo_cfg.source
        self.meteo_source = meteo_cfg.source
        if self.meteo_forecast_source == "meteoserver":
            key = meteo_cfg.api_key
            self.meteoserver_key = key.resolve(secrets or {}) if key is not None else None
            self.meteoserver_model = meteo_cfg.model
            self.meteoserver_attempts = meteo_cfg.attempts
        self.latitude = latitude
        self.longitude = longitude
        self.timezone = pytz.timezone(config.time_zone)
        self.solar = config.solar
        self.bat = config.battery
        self.graphics_style = config.dao.graphics.style

    @staticmethod
    def makerefmoment(moment):
        """
        :param moment: timestamp in utc
        :return: zelfde moment in 1972 in utc timestamp
        """
        mom = datetime.datetime.fromtimestamp(moment)
        date_ref = datetime.datetime(1972, mom.month, mom.day, mom.hour, 30, 0)
        return datetime.datetime.timestamp(date_ref)

    @staticmethod
    def direct_radiation_factor(
        hcol: float, acol: float, hzon: float, azon: float
    ) -> float:
        """
        berekent de omrekenfacor van directe zon straling op het collectorvlak
        alle parameters in radialen
        :param hcol: helling van de collector: 0 = horizontaal, 0.5 pi verticaal
        :param acol: azimuth van de collector: 0 = zuid, -0,5 pi = oost, +0,5 pi = west
        :param hzon: hoogte van de zon, 0 = horizontaal, 0.5 pi verticaal
        :param azon: azimuth van de zon 0 = zuid, -0,5 pi = oost, +0,5 pi = west
        :return: de omrekenfactor
        """
        if hzon <= 0:
            return 0
        else:
            return max(
                0.0,
                (
                    math.cos(hcol) * math.sin(hzon)
                    + math.sin(hcol) * math.cos(hzon) * math.cos(acol - azon)
                ),
            ) / math.sin(hzon)

    def sun_position(self, utc_time):
        """
        Berekent postie van de zon op tijdstip 'time' op coordinaten noorderbreedte en oosterlengte
        :param utc_time: timestamp in utc seconds
        :return: een array met positie van de zon hoogte(h) (elevatie) en azimuth(A) in radialen
        """
        # param nb: latitude: noorderbreed in graden
        # param ol: longitude: oosterlengte in graden
        """
        # oude methode

        jd = (float(utc_time) / 86400.0) + 2440587.5
        delta_j = jd - 2451545  # J - J2000
        m_deg = (357.5291 + 0.98560028 * delta_j) % 360  # in graden
        m_rad = math.radians(m_deg)  # in radialen
        c_aarde = 1.9148 * math.sin(m_rad) + 0.02 * math.sin(2 * m_rad) + \
            0.0003 * math.sin(3 * m_rad)  # in graden
        c_aarde = math.degrees(c_aarde)
        lamda_zon_deg = (m_deg + 102.9372 + c_aarde + 180) % 360  # in graden
        lamda_zon_rad = math.radians(lamda_zon_deg)

        alfa_zon = lamda_zon_deg - 2.468 * math.sin(2 * lamda_zon_rad) + 0.053 * math.sin(
            4 * lamda_zon_rad) - 0.0014 * math.sin(6 * lamda_zon_rad)  # in graden
        delta_zon = 22.8008 * math.sin(lamda_zon_rad) + 0.5999 * pow(math.sin(lamda_zon_rad), 3) 
                    + 0.0493 * pow(math.sin(lamda_zon_rad), 5)
        delta_zon_rad = math.radians(delta_zon)
        noorder_breedte = self.latitude
        ooster_lengte = self.longitude
        # wester_lengte_rad = math.radians(-ooster_lengte)
        noorder_breedte_rad = math.radians(noorder_breedte)

        theta = 280.16 + 360.9856235 * delta_j + ooster_lengte
        theta_deg = theta % 360
        # theta_rad = math.radians(theta_deg)

        h_deg = theta_deg - alfa_zon
        h_rad = math.radians(h_deg)

        # hoogte boven horizon
        h_rad = math.asin(math.sin(noorder_breedte_rad) * math.sin(delta_zon_rad)
                          + math.cos(noorder_breedte_rad) * math.cos(delta_zon_rad) * 
                          math.cos(h_rad))
        a_rad = math.atan2(math.sin(h_rad),
                           math.cos(h_rad) * math.sin(noorder_breedte_rad) - 
                           math.tan(delta_zon_rad) * math.cos(noorder_breedte_rad))  
                           # links of rechts van zuid
        result = {'h': h_rad, 'A': a_rad}

        # tot hier oude methode
        """
        # vanaf hier nieuwe methode
        """
   
        Declinatie en uurhoek
        De in de afbeelding over deklinatie en uurhoek getekende hoeken zoals u en d leggen 
        de stralingsrichting vast. 
        Op iedere datum geldt: d = constant. Deze constante kan op de n- de dag van het jaar 
        met grote nauwkeurigheid 
        worden berekend met behulp van formule 1:
        d = 23,44° sin {360°(284 + n)/365} (1)
        Eveneens op iedere datum geldt, dat:
        u = t x 15° (2)
        met t gelijk aan de tijd in uren volgens Z.T. Met gehulp van (1) en (2) kan nu de 
        stralingsrichting worden 
        gevonden op ieder gewenst tijdstip op iedere gewenste datum.

        Azimut en zonshoogte
        De stralingsrichting is ook vast te leggen met behulp van de hoeken a en h. Zie de figuur 
        over Azimut en  
        zonshoogte. In appendix A is afgeleid, hoe deze hoeken kunnen worden geschreven als functie 
        van de zojuist 
        genoemde hoeken u en d. Het blijkt handiger om h te schrijven als functie van u en d en 
        om a te schrijven als 
        functie van u, d en h. Gevonden wordt:
        h = arcsin (sin ф sin d – cos ф cos d cos u) (3)
        a = arcsin { (cos d sin u) / cos h } (4)
        De hoek ф is gelijk aan de breedtegraad van de plaats op aarde, waar a en h moeten 
        worden bepaald. 
        De waarden, die a en h aannemen, zijn nu dus plaatsafhankelijk. 
        """
        """
        dt = datetime.datetime.fromtimestamp(utc_time)
        dt_start = datetime.datetime(dt.year,1,1)
        dif = dt - dt_start
        n = dif.days
        d = math.radians(23.44 *  math.sin(math.radians(360*(284 + n) / 365))) # declinatie 
        in radialen
        dtz = datetime.datetime.fromtimestamp(utc_time, tz=pytz.utc)
        t = dtz.hour
        u = t * math.radians(15) #uurhoek in radialen
        br = math.radians(self.latitude) # breedtegraad
        h = math.asin(math.sin(br) * math.sin(d) - math.cos(br) * math.cos(d) * math.cos(u))
        a = math.asin((math.cos(d) * math.sin(u)) / math.cos(h))
        h_degrees = math.degrees(h)
        a_degrees = math.degrees(a)
        result = {'d': math.degrees(d), 'u': math.degrees(u), 'h': h, 'A': a}
        """

        observer = ephem.Observer()
        observer.lat = math.radians(self.latitude)  # breedtegraad
        observer.lon = math.radians(self.longitude)
        dtz = datetime.datetime.fromtimestamp(utc_time, tz=pytz.utc)
        observer.date = dtz.strftime("%Y-%m-%d %H:%M:%S.%f")  # '2023-09-19 12:00:00'
        sun = ephem.Sun(observer)
        result = {"h": sun.alt * 1.0, "A": (sun.az + math.pi) % (2 * math.pi)}
        return result

    def get_dif_rad_factor(self, utc_time):
        # een half uur verder voor berekenen van gem zonpositie in dat uur.
        cor_utc_time = float(utc_time) + 1800
        # 52 graden noorderbreedte, 5 graden oosterlengte
        sunpos = self.sun_position(cor_utc_time)
        sun_h = sunpos["h"]  # hoogte boven horizon in rad
        if sun_h > 0:
            # maximale theoretische straling op hor vlak
            value = 360 * 1.37 * math.sin(sun_h)
        else:
            value = 0.0
        return value

    @staticmethod
    def is_aws(station: int):
        """
        station :code van een knmi station
        :return: boolean
        """
        """ 
        start = datetime.date.today() - datetime.timedelta(days=4)
        knmi_df = knmi.get_hour_data_dataframe(
            [station],
            start=start,
            end=start,
            variables=["Q", "T"],
        )
        result = len(knmi_df) > 0 and not knmi_df.isnull().values.any()
        """
        # onderstaande lijst is gegenereerd met prof/tst.py/generate_list_knmi-aws.py
        # beter bij iedere nieuwe versie autoamtisch checken en vernieuwen op github
        list_aws = [
            215,
            235,
            240,
            249,
            251,
            257,
            260,
            267,
            269,
            270,
            273,
            275,
            277,
            278,
            279,
            280,
            283,
            286,
            290,
            310,
            319,
            323,
            330,
            344,
            348,
            350,
            356,
            370,
            375,
            377,
            380,
        ]
        return station in list_aws

    @staticmethod
    def afstand_km(lat1, long1, lat2, long2):
        """
        berekent de afstand in km tussen locatie 1 en locatie 2
        :param lat1: latitude locatie 1
        :param long1: longitude locatie 1
        :param lat2: latitude locatie 2
        :param long2: longitude locatie 2
        :return:
        """
        lat1, long1, lat2, long2 = map(math.radians, (lat1, long1, lat2, long2))
        dlat = lat2 - lat1
        dlong = long2 - long1
        a = math.sin(dlat / 2)**2 + math.cos(lat1) * math.cos(lat2) * (math.sin(dlong / 2))**2
        c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
        return 6371 * c

    def which_station(self, _latitude:float|None = None, _longitude: float|None = None) -> str:
        """
        berekent welk weerstation het dichtst bij is
        :param latitude:
        :param longitude:
        :return: code weerstation
        """
        stations = knmi.stations
        distance = None
        result = None
        latitude = _latitude if _latitude else self.latitude
        longitude = _longitude if _longitude else self.longitude
        for key in stations:
            if self.is_aws(key):
                station = stations[key]
                afstand = self.afstand_km(latitude, longitude, station.latitude, station.longitude)
                """
                afstand = (latitude - station.latitude) ** 2 + (
                    longitude - station.longitude
                ) ** 2
                """
                if result is None or afstand < distance:
                    distance = afstand
                    result = key
        return str(result)

    def solar_rad(
        self, utc_time: float, radiation: float, h_col: float, a_col: float
    ) -> float:
        """
        :param utc_time: utc tijd in sec
        :param radiation: globale straling in J/cm²
        :param h_col: hoogte van de collector in radialen
        :param a_col: azimuth van de collector in radialen
        :return: de straling (direct en diffuus) in J/cm² op het vlak van de collector
        """
        if radiation <= 0:
            q_tot = 0
        elif radiation <= 5:
            q_tot = radiation
        else:
            sun_pos = self.sun_position(utc_time)
            dir_rad_factor = min(
                2.0,
                self.direct_radiation_factor(h_col, a_col, sun_pos["h"], sun_pos["A"]),
            )

            # maximale straling op horz.vlak
            q_oz = self.get_dif_rad_factor(utc_time)

            if q_oz > 0:
                k_t = max(0.2, min(0.8, radiation / q_oz))
                q_dif0 = radiation * (1 - 1.12 * k_t)
            else:
                q_dif0 = radiation

            q_dir0 = radiation - q_dif0

            coshcol = math.cos(h_col)
            q_difc = q_dif0 * (1 + coshcol + 0.2 * (1 - coshcol)) / 2
            q_dirc = q_dir0 * dir_rad_factor
            q_tot = q_difc + q_dirc
        return q_tot

    """
    def solar_rad_df(self, global_rad):
        '''
        argumemten
            global_rad: df met tijden en globale straling (time, gr)
        berekent netto instraling op collector in J/cm2
        retouneert dataframe met (time, solar_rad)
        '''
        # tilt: helling t.o.v. plat vlak in graden
        # azimuth: kompasrichting in graden vanaf het noorden
        # zoekt de eerste de beste pv installatie op
        solar = None
        if len(self.solar) > 0:
            solar = self.solar[0]
            if solar.strings:
                solar = solar.strings[0]
        else:
            for b in range(len(self.bat)):
                if self.bat[b].solar:
                    solar = self.bat[b].solar[0]
                    if solar.strings:
                        solar = solar.strings[0]
                    break
        if solar is None:
            tilt = 45
            azimuth = 180
        else:
            tilt = solar.tilt
            azimuth = solar.azimuth
        tilt = min(90, max(0, tilt))
        hcol = math.radians(tilt)
        acol = math.radians(azimuth - 180)
        global_rad["solar_rad"] = ""  # new column empty
        # make sure indexes pair with number of rows
        global_rad = global_rad.reset_index()
        for row in global_rad.itertuples():
            utc_time = row.tijd
            radiation = float(row.gr)
            q_tot = self.solar_rad(int(utc_time) - 3600, radiation, hcol, acol)
            global_rad.loc[(global_rad.tijd == utc_time), "solar_rad"] = q_tot
        return global_rad
    """

    def make_graph_meteo(self, df, file=None, show=False):
        df["uur"] = df.tijd_nl.apply(lambda x: x[11:13])
        meteo_options = {
            "title": f"Opgehaalde meteodata vanaf {df['tijd_nl'].iloc[0]}",
            "style": self.graphics_style,
            "graphs": [
                {
                    "vaxis": [{"title": "J/cm2"}, {"title": "°C"}],
                    "align_zeros": "True",
                    "series": [
                        {
                            "column": "gr",
                            "name": "Globale straling",
                            "type": "stacked",
                            "color": "blue",
                            "width": 0.8,
                        },
                        {
                            "column": "temp",
                            "name": "Temperatuur",
                            "type": "line",
                            "color": "green",
                            "vaxis": "right",
                        },
                    ],
                }
            ],
            "haxis": {"values": "uur", "title": "uur"},
        }

        gb = GraphBuilder()
        plot = gb.build(df, meteo_options, show=show)
        if file is not None:
            plot.savefig(file)
        """
        plt.figure(figsize=(15, 10))
        df["gr"] = pd.to_numeric(df["gr"])
        x_axis = np.arange(len(df["tijd_nl"].values))
        plt.bar(x_axis - 0.1, df["gr"].values, width=0.7, label="global rad")
        # plt.bar(x_axis + 0.1, df["solar_rad"].values, width=0.2, label="netto rad")
        plt.xticks(x_axis + 0.1, df["tijd_nl"].values, rotation=45)
        if file is not None:
            plt.savefig(file)
        if show:
            plt.show()
        plt.close("all")
        return
        """

    def get_from_openmeteo(self,
                           history:bool=False,
                           start:datetime.datetime|None = None,
                           end:datetime.datetime|None = None) -> pd.DataFrame:
        """
        :param history: boolean, default false if history get measured values
        :param start: if history: start date
        :param end: if history: end date
        :return: dataframe with catched values
        """
        openmeteo = openmeteo_requests.Client()
        if history:
            url = "https://archive-api.open-meteo.com/v1/archive"
        else:
            url = "https://api.open-meteo.com/v1/forecast"

        parameters = {
            "latitude": self.latitude,
            "longitude": self.longitude,
            "hourly": ["temperature_2m", "precipitation", "wind_speed_10m", "shortwave_radiation"],
            "wind_speed_unit": "ms",
        }
        if history:
            now = datetime.datetime.now()
            if start is None:
                start = datetime.datetime(now.year-3, now.month, now.day)
            start = start.strftime("%Y-%m-%d")
            if end is None:
                end = datetime.datetime(now.year, now.month, now.day)
            end = end.strftime("%Y-%m-%d")
            parameters["start_date"] = start
            parameters["end_date"] = end
        responses = openmeteo.weather_api(url, params = parameters)
        # Process first and only location.
        response = responses[0]
        logging.debug(f"Timezone verschil met GMT+0: {response.UtcOffsetSeconds()}s")
        hourly = response.Hourly()
        hourly_temperature_2m = hourly.Variables(0).ValuesAsNumpy()
        hourly_precipitation = hourly.Variables(1).ValuesAsNumpy()
        hourly_wind_speed_10m = hourly.Variables(2).ValuesAsNumpy()
        hourly_shortwave_radiation = hourly.Variables(3).ValuesAsNumpy()
        hourly_data = {
            "time": pd.date_range(
                start=pd.to_datetime(hourly.Time(), unit="s", utc=True),
                end=pd.to_datetime(hourly.TimeEnd(), unit="s", utc=True),
                freq=pd.Timedelta(seconds=hourly.Interval()),
                inclusive="left"
            )
        }
        # temperature and wind are instantaneous values at the given time;
        # precipitation and radiation are totals/means over the preceding hour,
        # so the value at time t + 1h belongs to the hour starting at t
        hourly_data["temp"] = hourly_temperature_2m
        hourly_data["winds"] = hourly_wind_speed_10m
        hourly_data["neersl"] = hourly_precipitation
        # omrekenen van W/m2 -> J/cm2
        hourly_data["gr"] = hourly_shortwave_radiation * 0.36
        hourly_df = pd.DataFrame(data = hourly_data)
        hourly_df[["neersl", "gr"]] = hourly_df[["neersl", "gr"]].shift(-1)
        hourly_df = hourly_df.iloc[:-1]
        hourly_df['time'] = pd.to_datetime(hourly_df['time'], unit="s", utc=True)
        hourly_df['tijd'] = hourly_df['time'].dt.tz_convert(self.timezone)
        hourly_df["tijd_nl"] = hourly_df["tijd"].apply(lambda x: x.strftime("%Y-%m-%d %H:%M"))
        hourly_df["tijd"] = hourly_df["tijd"].astype(int)
        hourly_df["tijd"] = hourly_df["tijd"]/1000000
        hourly_df["tijd"] = hourly_df["tijd"].astype(int)
        hourly_df = hourly_df.set_index("tijd")
        logging.info(f"\nHourly data from Openmeteo\n{hourly_df.to_string()}")
        return hourly_df

    def get_from_meteoserver(self, model: str) -> pd.DataFrame:
        parameters = (
            "?lat="
            + str(self.latitude)
            + "&long="
            + str(self.longitude)
            + "&key="
            + self.meteoserver_key
        )
        count = 0
        data = {}
        if model == "harmonie":
            url = "https://data.meteoserver.nl/api/uurverwachting.php"
        else:
            url = "https://data.meteoserver.nl/api/uurverwachting_gfs.php"
        while count <= self.meteoserver_attempts:
            try:
                resp = get(url + parameters, timeout=HTTP_TIMEOUT)
            except RequestException as ex:
                logging.info(f"Meteoserver niet bereikbaar: {ex}")
                count += 1
                continue
            logging.debug(resp.text)
            json_object = {}
            try:
                json_object = json.loads(resp.text)
            except Exception as ex:
                logging.info(ex)
            if "data" in json_object:
                data = json_object["data"]
                break
            count += 1

        if count > self.meteoserver_attempts:
            return pd.DataFrame()

        df = pd.DataFrame.from_records(data)
        df1 = df[["tijd", "tijd_nl", "gr", "temp", "winds", "neersl"]]
        df1["tijd"] = df1["tijd"].astype(int)
        df1 = df1[df1["tijd"].diff().fillna(0) <= 3600]
        df1 = df1.set_index("tijd")
        logging.info(f"Meteodata model {model}")
        logging.info(
            f"Aantal uitgevoerde ophaalpogingen: {count + 1} van maximaal: {self.meteoserver_attempts}"
        )
        logging.info(f"Aantal records: {len(df1)}")
        logging.info(f"Data van Meteoserver met {model}: \n{df1.to_string(index=True)}")
        return df1

    def get_meteo_data(self, show_graph=False):
        if self.meteo_forecast_source == "meteoserver":
            df1 = self.get_from_meteoserver(self.meteoserver_model)
        else:
            df1 = self.get_from_openmeteo()
        df_db = pd.DataFrame(columns=["time", "code", "value"])
        count = len(df1)
        if count == 0:
            if self.meteo_forecast_source == "meteoserver":
                logging.error(f"No {self.meteoserver_model}-data recieved from meteoserver")
            else:
                logging.error("No data recieved from openmeteo")
        else:
            df1 = df1.reset_index()  # make sure indexes pair with number of rows
            for row in df1.itertuples():
                df_db.loc[df_db.shape[0]] = [
                    str(int(row.tijd)),
                    "gr",
                    float(row.gr),
                ]
                df_db.loc[df_db.shape[0]] = [
                    str(int(row.tijd)),
                    "temp",
                    float(row.temp),
                ]
                # winds
                df_db.loc[df_db.shape[0]] = [
                    str(int(row.tijd)),
                    "winds",
                    float(row.winds),
                ]
                # neersl
                df_db.loc[df_db.shape[0]] = [
                    str(int(row.tijd)),
                    "neersl",
                    float(row.neersl),
                ]

        """
        df2 = pd.DataFrame()
        if count < 96:
            df2 = self.get_from_meteoserver("gfs")
            len_df2 = len(df2)
            if len_df2 == 0:
                logging.error("No gfs-data recieved from meteoserver")
            else:
                for row in df2[count:].itertuples():
                    df_db.loc[df_db.shape[0]] = [
                        str(int(row.tijd)),
                        "gr",
                        float(row.gr),
                    ]
                    df_db.loc[df_db.shape[0]] = [
                        str(int(row.tijd)),
                        "temp",
                        float(row.temp),
                    ]
                    df_db.loc[df_db.shape[0]] = [
                        str(int(row.tijd)),
                        "solar_rad",
                        float(row.solar_rad),
                    ]
                    count += 1
                    if count >= 96:
                        break
        """
        df_tostring = df_db
        df_tostring["tijd"] = df_tostring["time"].apply(
            lambda x: datetime.datetime.fromtimestamp(int(x)).strftime("%Y-%m-%d %H:%M")
        )
        logging.debug(f"Meteo data records \n{df_tostring.to_string(index=False)}")
        self.db_da.savedata(df_db, tablename="prognoses")
        """
        if len(df1) > 0:
            if len(df2) > len(df1):
                df_gr = pd.concat([df1, df2[len(df1):96]])
            else:
                df_gr = df1
        else:
            df_gr = df2[:96]
        """
        df_gr = df1
        if len(df_gr) > 0:
            style = self.graphics_style
            plt.style.use(style)
            self.make_graph_meteo(
                df_gr,
                file="../data/images/meteo_"
                + datetime.datetime.now().strftime("%Y-%m-%d__%H-%M")
                + ".png",
                show=show_graph,
            )

        """
        url = "https://api.forecast.solar/estimate/watthours/"+str(self.latitude)+"/"
                +str(self.longitude)+"/45/5/5.5"
        resp = get(url)
        
        print (resp.text)
        json_object = json.loads(resp.text)
        data = json_object["result"]
        df_db = pd.DataFrame(columns = ['time', 'time_str', 'code', 'value'])
        last_hour = -1
        last_value = 0
        last_day = -1
        last_datetime_obj = None
        for time_str, pv_w in data.items():
            datetime_obj = dt.datetime.strptime(time_str, "%Y-%m-%d %H:%M:%S")
            hour = datetime_obj.hour
            if hour == last_hour:
                hour = hour + 1
            day = datetime_obj.day
            if (day != last_day): # or (last_hour < hour-1):
                if last_day == -1:
                    for h in range(last_hour+1, hour):
                        time_h = dt.datetime(datetime_obj.year, datetime_obj.month, 
                        datetime_obj.day, h,0,0 )
                        time_utc = dt.datetime.timestamp(time_h) - 3600
                        df_db.loc[df_db.shape[0]] = [str(int(time_utc)), 
                        time_h.strftime("%Y-%m-%d %H:%M"), 'pv', 0]
                else:
                    for h in range(last_hour + 1, 24):
                        time_h = dt.datetime(last_datetime_obj.year,last_datetime_obj.month,
                        last_datetime_obj.day,h,0,0)
                        time_utc = dt.datetime.timestamp(time_h) - 3600
                        df_db.loc[df_db.shape[0]] = [str(int(time_utc)), 
                        time_h.strftime("%Y-%m-%d %H:%M"), 'pv', 0]
                    for h in range(0, hour):
                        time_h = dt.datetime(datetime_obj.year, datetime_obj.month, 
                        datetime_obj.day, h, 0, 0)
                        time_utc = dt.datetime.timestamp(time_h) - 3600
                        df_db.loc[df_db.shape[0]] = [str(int(time_utc)), 
                        time_h.strftime("%Y-%m-%d %H:%M"), 'pv', 0]
                    last_value = 0
            time_h = dt.datetime(datetime_obj.year, datetime_obj.month, d
            atetime_obj.day, hour, 0, 0)
            time_utc = dt.datetime.timestamp(time_h) -3600
            df_db.loc[df_db.shape[0]] = [str(int(time_utc)), time_h.strftime("%Y-%m-%d %H:%M"), 
            'pv', pv_w - last_value]
            last_hour = hour
            last_value = pv_w
            last_day = day
            last_datetime_obj = datetime_obj
        for h in range(last_hour + 1, 24):
            time_h = dt.datetime(last_datetime_obj.year, last_datetime_obj.month, 
            last_datetime_obj.day, h, 0, 0)
            time_utc = dt.datetime.timestamp(time_h) - 3600
            df_db.loc[df_db.shape[0]] = [str(int(time_utc)), 
            time_h.strftime("%Y-%m-%d %H:%M"), 'pv', 0]

        print(df_db)

        graphs.make_graph_meteo(df_db, file = "../data/images/meteo" + 
                                              datetime.datetime.now().strftime("%H%M") + 
                                             ".png", show=show_graph)
                               
        del df_db["time_str"]
        print(df_db)
        self.db_da.savedata(df_db)
        """

    def get_avg_temperature(self, date: datetime.datetime = None) -> float:
        """
        Berekent de gemiddelde buitentemperatuur over 24 uur vanaf het begin van de dag
        :param date: de datum waarvoor de berekening wordt gevraagd
        als None: vandaag
        :return: de gemiddelde temperatuur in oC
        """
        if date is None:
            date = datetime.datetime.combine(
                datetime.datetime.today(), datetime.datetime.min.time()
            )
        date_utc = int(date.timestamp())

        # Reflect existing tables from the database
        values_table = Table(
            "prognoses", self.db_da.metadata, autoload_with=self.db_da.engine
        )
        variabel_table = Table(
            "variabel", self.db_da.metadata, autoload_with=self.db_da.engine
        )

        # Construct the inner query
        inner_query = (
            select(
                values_table.c.time,
                values_table.c.value,
                self.db_da.from_unixtime(values_table.c.time).label("begin"),
            )
            .where(
                and_(
                    variabel_table.c.code == "temp",
                    values_table.c.variabel == variabel_table.c.id,
                    values_table.c.time >= date_utc,
                )
            )
            .order_by(values_table.c.time.asc())
            .limit(24)
            .alias("t1")
        )

        # Construct the outer query
        outer_query = select(func.avg(inner_query.c.value).label("avg_temp"))

        # Execute the query and fetch the result
        with self.db_da.engine.connect() as connection:
            result = connection.execute(outer_query)
            avg_temp = result.scalar()
        """
        sql_avg_temp = (
            "SELECT AVG(t1.`value`) avg_temp FROM "
            "(SELECT `time`, `value`,  from_unixtime(`time`) 'begin' "
            "FROM `values` , `variabel` "
            "WHERE `variabel`.`code` = 'temp' 
                AND `values`.`variabel` = `variabel`.`id` 
                AND time >= " + str(date_utc) + " "
            "ORDER BY `time` ASC LIMIT 24) t1 "
        )
        data = self.db_da.run_select_query(sql_avg_temp)
        avg_temp = float(data['avg_temp'].values[0])
        """
        return avg_temp

    def calc_graaddagen(
        self,
        date: datetime.datetime = None,
        avg_temp: float | None = None,
        weighted: bool = False,
        base_temp: float = DEFAULT_DEGREE_DAYS_BASE_TEMP,
    ) -> float:
        """
        Berekent graaddagen met een instelbare temperatuurgrens (stookgrens)
        :param date: de datum waarvoor de berekening wordt gevraagd
                    als None: vandaag
        :param avg_temp: de gemiddelde temperatuur, default None
        :param weighted: boolean, gewogen als true, default false
        :param base_temp: de stookgrens in oC: vanaf deze gemiddelde
                    temperatuur zijn er geen graaddagen, default 16 oC
        :return: berekende eventueel gewogen graaddagen
        """
        if date is None:
            date = datetime.datetime.combine(
                datetime.datetime.today(), datetime.datetime.min.time()
            )
        if avg_temp is None:
            avg_temp = self.get_avg_temperature(date)
        weight_factor = 1
        if weighted:
            mon = date.month
            if mon <= 2 or mon >= 11:
                weight_factor = 1.1
            elif 4 <= mon <= 9:
                weight_factor = 0.8
        if avg_temp >= base_temp:
            result = 0
        else:
            result = weight_factor * (base_temp - avg_temp)
        return result

    def calc_solar_rad(
        self, solar_opt: SolarConfig | SolarString, utc_time: int, global_rad: float
    ) -> float:
        """
        :param solar_opt: definitie van paneel met
            tilt: helling t.o.v. plat vlak in graden, 0 = vlak (horizontaal), 90 = verticaal
            azimuth: kompasrichting in graden, 0 = noord, 90 = oost, 180 = zuid, 270 = west
        :param utc_time: utc tijd in seconden
        :param global_rad: globale straling in J/cm²
        :return: alle straling op paneel J/cm²
        """
        tilt = solar_opt.tilt
        tilt = min(90, max(0, tilt))
        hcol = math.radians(tilt)
        # solar_rad uses angles relative to south.
        acol = math.radians(solar_opt.azimuth - 180)
        q_tot = self.solar_rad(float(utc_time), global_rad, hcol, acol)
        return q_tot

def test_afstand_km(meteo):
    # Amsterdam -> Rotterdam (ongeveer 57 km)
    d1 = meteo.afstand_km(52.3676, 4.9041, 51.9244, 4.4777)
    print(f"Amsterdam -> Rotterdam: {d1:.2f} km")
    assert 50 < d1 < 70

    # Parijs -> Londen (ongeveer 344 km)
    d2 = meteo.afstand_km(48.8566, 2.3522, 51.5074, -0.1278)
    print(f"Parijs -> Londen: {d2:.2f} km")
    assert 300 < d2 < 400

    # Zelfde punt -> 0
    d3 = meteo.afstand_km(52.0, 5.0, 52.0, 5.0)
    print(f"Zelfde punt: {d3:.2f} km")
    assert abs(d3) < 1e-9

    station=meteo.which_station()
    print(station)

    print("Alle tests geslaagd.")

def main():
    from dao.prog.da_base import DaBase
    dbase = DaBase("../data/options.yaml")
    meteo = dbase.meteo
    station = meteo.which_station()
    print(station)
    test_afstand_km(meteo)
    print("meteoserver gfs")
    gfs_df = meteo.get_from_meteoserver("gfs")
    print("meteoserver gfs")
    harmonie_df = meteo.get_from_meteoserver("harmonie")
    print("openmeteo")
    open_meteo_df = meteo.get_from_openmeteo()
    print('together')
    open_meteo_df.rename(columns={'gr': 'gr_opm', 'temp': 'temp_opm', 'winds': 'winds_opm'}, inplace=True)
    open_meteo_df[['temp_gfs','winds_gfs','gr_gfs']] = gfs_df[['temp','winds', 'gr']]
    open_meteo_df[['temp_har','winds_har', 'gr_har']] = harmonie_df[['temp','winds', 'gr']]
    print(open_meteo_df.to_string())


if __name__ == "__main__":
    main()

