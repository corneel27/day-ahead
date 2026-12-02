import datetime
import logging
import sys
from pathlib import Path

import pandas as pd
import tzlocal
from sqlalchemy import (
    BigInteger,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Table,
    UniqueConstraint,
    and_,
    delete,
    desc,
    func,
    insert,
    inspect,
    literal,
    literal_column,
    select,
    text,
    update,
)
from utils import version_number
from version import __version__

from dao.lib.db_connections import make_db_da

#  sys.path.append("../")
from dao.prog.config.loader import ConfigurationLoader


class CheckDB:
    def __init__(self, file_name: str | None = None):
        # super().__init__(file_name)
        self.file_name = file_name
        logging.basicConfig(
            level=logging.INFO,
            format="%(asctime)s %(levelname)s: %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )
        try:
            loader = ConfigurationLoader(Path(self.file_name))
            self.config = loader.load_and_validate()
            self.secrets = loader.secrets
        except Exception as e:
            print(f"Error loading configuration: {e}")
            sys.exit(1)
        self.version = __version__
        self.last_version = None
        self.db_da = make_db_da(self.config, self.secrets, check_create=True)
        self.engine = self.db_da.engine

    def upsert_variabel(self, variabel_table, record):
        select_variabel = select(variabel_table.c.id).where(
            variabel_table.c.id == record[0]
        )
        with self.engine.connect() as connection:
            variabel_result = connection.execute(select_variabel).first()
        if variabel_result:
            query = (
                update(variabel_table)
                .where(variabel_table.c.id == record[0])
                .values(code=record[1], name=record[2], dim=record[3])
            )
        else:
            query = insert(variabel_table).values(
                id=record[0], code=record[1], name=record[2], dim=record[3]
            )
        with self.engine.connect() as connection:
            connection.execute(query)
            connection.commit()

    def add_variabel(self, variabel_table, record, aggregate: str):
        """
        Voegt een variabele toe, of werkt hem bij als zijn code al bestaat. Is
        het id van record al van een andere code, dan krijgt de variabele het
        hoogste id plus een, zodat de rijen van die andere code bij hun eigen variabele
        blijven. Is de naam, die uniek moet zijn, al van een andere code, dan
        krijgt de variabele de naam met de code erachter, bijvoorbeeld
        "Bekende lasten (kl)", en is ook die bezet "Bekende lasten (kl 2)"
        enzovoort. Op PostgreSQL wordt na een zelf gekozen id de sequence van id
        bijgezet.
        :param variabel_table: de tabel "variabel"
        :param record: [id, code, naam, dimensie]
        :param aggregate: "sum" of "avg"
        """
        var_id, code, name, dim = record
        with self.engine.begin() as connection:
            by_code = connection.execute(
                select(variabel_table.c.id).where(variabel_table.c.code == code)
            ).first()
            by_id = connection.execute(
                select(variabel_table.c.code).where(variabel_table.c.id == var_id)
            ).first()
            other_names = set(
                connection.execute(
                    select(variabel_table.c.name).where(variabel_table.c.code != code)
                ).scalars()
            )
            base_name = name
            n = 1
            while name in other_names:
                suffix = code if n == 1 else f"{code} {n}"
                name = f"{base_name} ({suffix})"
                n += 1
            values = {"code": code, "name": name, "dim": dim, "aggregate": aggregate}
            if by_code is not None:
                connection.execute(
                    update(variabel_table)
                    .where(variabel_table.c.id == by_code.id)
                    .values(**values)
                )
            elif by_id is None:
                connection.execute(insert(variabel_table).values(id=var_id, **values))
            else:
                free_id = connection.execute(
                    select(func.max(variabel_table.c.id))
                ).scalar()
                connection.execute(
                    insert(variabel_table).values(id=free_id + 1, **values)
                )
                if connection.dialect.name == "postgresql":
                    # de sequence van id voorbij het expliciet gekozen id zetten
                    connection.execute(
                        text(
                            "SELECT setval(pg_get_serial_sequence('variabel', 'id'), "
                            "(SELECT MAX(id) FROM variabel))"
                        )
                    )

    def get_all_var_data(
        self,
        tablename: str,
        column_name: str,
    ):
        """
        Retourneert een dataframe
        :param tablename: de naam van de tabel "prognoses" of "values"
        :param column_name: de code van het veld
        :return:
        """

        variabel_table = Table(
            "variabel", self.db_da.metadata, autoload_with=self.engine
        )
        values_table = Table(tablename, self.db_da.metadata, autoload_with=self.engine)
        query = select(
            values_table.c.time.label("time"),
            literal_column("'" + column_name + "'").label("code"),
            values_table.c.value.label("value"),
        ).where(
            and_(
                variabel_table.c.code == column_name,
                values_table.c.variabel == variabel_table.c.id,
            )
        )
        query = query.order_by("time")

        with self.engine.connect() as connection:
            df = pd.read_sql(query, connection)
        return df

    def delete_all_var_data(
        self,
        tablename: str,
        variabel_id: int,
    ):
        values_table = Table(tablename, self.db_da.metadata, autoload_with=self.engine)
        delete_stmt = delete(values_table).where(
            values_table.c.variabel == variabel_id,
        )
        with self.engine.connect() as connection:
            connection.execute(delete_stmt)
            connection.commit()

    def move_meteodata_to_prognoses(self):
        variabelen = [
            [4, "gr", "Globale straling", "J/cm2"],
            [5, "temp", "Temperatuur", "°C"],
            [6, "solar_rad", "PV radiation", "J/cm2"],
            [23, "winds", "Windsnelheid", "m/s"],
            [24, "neersl", "Neerslag", "mm"],
        ]
        for var in variabelen:
            # get the data from "values"
            if var[0] != 6:
                df_data = self.get_all_var_data("values", var[1])
                # save the data in "prognose"
                df_data["time"] = df_data["time"].astype(str)
                self.db_da.savedata(df_data, "prognoses")
            # delete the data from "values"
            self.delete_all_var_data("values", var[0])
            print(f"Moved {var[2]} data")

    def update_db_da(self):
        # Defining the Engine
        # Create the Metadata Object
        metadata = self.db_da.metadata
        # Define the version table
        version_table = Table(
            "version",
            metadata,
            Column("id", Integer, primary_key=True, autoincrement=True),
            Column("moment", DateTime, unique=True),
            Column("value", String(20), unique=True),
        )
        # Create the version table (if not exists)
        metadata.create_all(self.engine)
        l_version = 470

        query = select(version_table.c.moment, version_table.c.value).order_by(
            desc(version_table.c.moment)
        )
        with self.engine.connect() as connection:
            rows = pd.read_sql(query, connection)
        if len(rows) >= 1:
            self.last_version = rows.iloc[0]["value"]
            l_version = version_number(self.last_version)
        n_version = version_number(self.version)

        variabel_tabel = Table(
            "variabel",
            metadata,
            Column("id", Integer, primary_key=True, autoincrement=True),
            Column("code", String(10), unique=True, nullable=False),
            Column("name", String(50), unique=True, nullable=False),
            Column("dim", String(10), nullable=False),
            Column("aggregate", String(3), nullable=False, default="avg"),
            sqlite_autoincrement=True,  # Ensure SQLite uses AUTOINCREMENT
        )

        if l_version <= 472:
            # check variabel
            # Create the variabel table (if not exists)
            variabel_tabel.create(self.engine)
            records = [
                [1, "cons", "Verbruik", "kWh"],
                [2, "prod", "Productie", "kWh"],
                [3, "da", "Tarief", "euro/kWh"],
                [4, "gr", "Globale straling", "J/cm2"],
                [5, "temp", "Temperatuur", "°C"],
                [6, "solar_rad", "PV radiation", "J/cm2"],
                [7, "cost", "cost", "euro"],
                [8, "profit", "profit", "euro"],
                [9, "bat_in", "Batterij in", "kWh"],
                [10, "bat_out", "Batterij uit", "kWh"],
                [11, "base", "Basislast", "kWh"],
                [12, "boil", "Boiler", "kWh"],
                [13, "wp", "Warmtepomp", "kWh"],
                [14, "ev", "Elektrische auto", "kWh"],
                [15, "pv_ac", "Zonne energie AC", "kWh"],
                [16, "soc", "SoC", "%"],
                [17, "pv_dc", "Zonne energie DC", "kWh"],
            ]

            for i in range(len(records)):
                record = records[i]
                self.upsert_variabel(variabel_tabel, record)

            print('Table "variabel" met inhoud gecreeerd.')

            # table "values" maken
            values_tabel = Table(
                "values",
                metadata,
                Column("id", Integer, primary_key=True, autoincrement=True),
                Column(
                    "variabel",
                    Integer,
                    ForeignKey("variabel.id", ondelete="CASCADE"),
                    nullable=False,
                ),
                Column("time", BigInteger, nullable=False),
                Column("value", Float),
                UniqueConstraint("variabel", "time"),
                sqlite_autoincrement=True,  # Ensure SQLite uses AUTOINCREMENT
            )
            values_tabel.create(self.engine)

            print('Table "values" gecreeerd.')
            prognoses_tabel = Table(
                "prognoses",
                metadata,
                Column("id", Integer, primary_key=True, autoincrement=True),
                Column(
                    "variabel",
                    Integer,
                    ForeignKey("variabel.id", ondelete="CASCADE"),
                    nullable=False,
                ),
                Column("time", BigInteger, nullable=False),
                Column("value", Float),
                UniqueConstraint("variabel", "time"),
                sqlite_autoincrement=True,  # Ensure SQLite uses AUTOINCREMENT
            )
            prognoses_tabel.create(self.engine)
            print('Table "prognoses" gecreeerd.')

        if l_version < 20240307:
            record = [18, "mach", "Apparatuur", "kWh"]
            self.upsert_variabel(variabel_tabel, record)
            print('Table "variabel" geupdated.')

        if l_version < 20240805:
            records_2024_8_5 = [
                [16, "soc", "SoC", "%"],
                [19, "soc_0", "SoC 1", "%"],
                [20, "soc_1", "SoC 2", "%"],
                [21, "soc_2", "SoC 3", "%"],
                [22, "soc_3", "SoC 4", "%"],
            ]
            for i in range(len(records_2024_8_5)):
                record = records_2024_8_5[i]
                self.upsert_variabel(variabel_tabel, record)
            print('Table "variabel" geupdated.')

        if l_version < 20251005:
            record_2025_10_5 = [23, "winds", "Windsnelheid", "m/s"]
            self.upsert_variabel(variabel_tabel, record_2025_10_5)
            print('Table "variabel" geupdated met windsnelheid.')

        if l_version < 20251202:
            record_2025_12_2 = [24, "neersl", "Neerslag", "mm"]
            self.upsert_variabel(variabel_tabel, record_2025_12_2)
            print('Table "variabel" geupdated met neerslag.')
            print('Meteo-data verhuizen van "values" naar "prognoses"')
            self.move_meteodata_to_prognoses()

        """
        if l_version < 20250700:
            # update variabel with records voor calculated pv_ac, pv_dc and corr. factors
            records_2025_7_0 = [
                [23, "pv_ac_0", "Zonne energie AC 1", "kWh"],
                [24, "pv_ac_1", "Zonne energie AC 2", "kWh"],
                [25, "pv_ac_2", "Zonne energie AC 3", "kWh"],
                [26, "pv_ac_3", "Zonne energie AC 4", "kWh"],
                [27, "pv_ac_4", "Zonne energie AC 5", "kWh"],
                [28, "pv_ac_5", "Zonne energie AC 6", "kWh"],
                [29, "pv_ac_6", "Zonne energie AC 7", "kWh"],
                [30, "pv_ac_7", "Zonne energie AC 8", "kWh"],
                [31, "pv_ac_8", "Zonne energie AC 9", "kWh"],
                [32, "pv_ac_9", "Zonne energie AC 10", "kWh"],

                [33, "pv_dc_0", "Zonne energie DC 1", "kWh"],
                [34, "pv_dc_1", "Zonne energie DC 2", "kWh"],
                [35, "pv_dc_2", "Zonne energie DC 3", "kWh"],
                [36, "pv_dc_3", "Zonne energie DC 4", "kWh"],
                [37, "pv_dc_4", "Zonne energie DC 5", "kWh"],
                [38, "pv_dc_5", "Zonne energie DC 6", "kWh"],
                [39, "pv_dc_6", "Zonne energie DC 7", "kWh"],
                [40, "pv_dc_7", "Zonne energie DC 8", "kWh"],
                [41, "pv_dc_8", "Zonne energie DC 9", "kWh"],
                [42, "pv_dc_9", "Zonne energie DC 10", "kWh"],

                [43, "cf_ac_0", "Correctie factor AC 1", "-"],
                [44, "cf_ac_1", "Correctie factor AC 2", "-"],
                [45, "cf_ac_2", "Correctie factor AC 3", "-"],
                [46, "cf_ac_3", "Correctie factor AC 4", "-"],
                [47, "cf_ac_4", "Correctie factor AC 5", "-"],
                [48, "cf_ac_5", "Correctie factor AC 6", "-"],
                [49, "cf_ac_6", "Correctie factor AC 7", "-"],
                [50, "cf_ac_7", "Correctie factor AC 8", "-"],
                [51, "cf_ac_8", "Correctie factor AC 9", "-"],
                [52, "cf_ac_9", "Correctie factor AC 10", "-"],

                [53, "cf_dc_0", "Correctie factor DC 1", "-"],
                [54, "cf_dc_1", "Correctie factor DC 2", "-"],
                [55, "cf_dc_2", "Correctie factor DC 3", "-"],
                [56, "cf_dc_3", "Correctie factor DC 4", "-"],
                [57, "cf_dc_4", "Correctie factor DC 5", "-"],
                [58, "cf_dc_5", "Correctie factor DC 6", "-"],
                [59, "cf_dc_6", "Correctie factor DC 7", "-"],
                [60, "cf_dc_7", "Correctie factor DC 8", "-"],
                [61, "cf_dc_8", "Correctie factor DC 9", "-"],
                [62, "cf_dc_9", "Correctie factor DC 10", "-"],
            ]
            for i in range(len(records_2025_7_0)):
                record = records_2025_7_0[i]
                self.upsert_variabel(variabel_tabel, record)
            print('Table "variabel" geupdated.')
        """

        # Create aggregate column if it does not exist
        if self.ensure_column('variabel', 'aggregate', 'VARCHAR(3) NOT NULL', 'avg'):
            with self.engine.begin() as connection:
                qagg = self.engine.dialect.identifier_preparer.quote('aggregate')
                connection.execute(
                    text(
                        f"""
                        UPDATE variabel
                        SET {qagg} = CASE
                            WHEN dim IN ('kWh', 'euro', 'mm') THEN 'sum'
                            ELSE 'avg'
                        END
                        """
                    )
                )
                print('Defaults for "aggregate" set on table "variabel"')

        if l_version < 20261200:
            # opgeslagen prognose van de lasten uit "known_loads";
            # na het aanmaken van de kolom "aggregate" hierboven
            self.add_variabel(variabel_tabel, [63, "kl", "Bekende lasten", "kWh"], "sum")
            print('Table "variabel" geupdated met bekende lasten.')

        # Voeg indexen toe op kolom `time` in de values en prognoses tabel, indien niet bestaand
        self.ensure_time_indexes()

        # timezone in postgresql could be wrong, check and report
        if self.db_da.db_dialect == "postgresql":
            with self.db_da.engine.connect() as con:
                timezone = tzlocal.get_localzone_name()
                statement = text("SHOW TIMEZONE;")
                result = con.execute(statement)
                row = result.first()
                tz_db = row[0]
                if tz_db != timezone:
                    print(
                        f'De timezone van de database "day_ahead" is "{tz_db}" en wijkt af van local timezone: {timezone}'
                    )
                    print("Update de timezone (zie DOCS.md)")

        if l_version < n_version:
            # update version number database
            moment = datetime.datetime.fromtimestamp(
                round(datetime.datetime.now().timestamp())
            )
            insert_query = insert(version_table).values(
                moment=moment, value=self.version
            )
            with self.engine.connect() as connection:
                connection.execute(insert_query)
                connection.commit()

    def ensure_time_indexes(self) -> None:
        indexes = (
            ("prognoses", "ix_prognoses_time"),
            ("values", "ix_values_time"),
        )

        with self.engine.begin() as connection:
            inspector = inspect(connection)

            for table_name, index_name in indexes:
                existing_indexes = inspector.get_indexes(table_name)

                has_time_index = any(
                    index.get("column_names") == ["time"]
                    for index in existing_indexes
                )

                if not has_time_index:
                    table = Table(
                        table_name,
                        self.db_da.metadata,
                        autoload_with=connection,
                        extend_existing=True,
                    )

                    index = Index(
                        index_name,
                        table.c.time,
                    )

                    index.create(
                        bind=connection,
                        checkfirst=True,
                    )
                    print(
                        f"Index '{index_name}' toegevoegd aan tabel '{table_name}'."
                    )

    def ensure_column(self, table_name: str, column_name: str, type: String, default: String = None) -> bool:
        """
        Create a column on a table if it does not exist
        :return: Boolean indicating whether the column was created
        """
        inspector = inspect(self.engine)
        columns = [column["name"] for column in inspector.get_columns(table_name)]
        has_column = column_name in columns

        if not has_column:
            with self.engine.begin() as connection:
                quoted_table = self.engine.dialect.identifier_preparer.quote(table_name)
                quoted_column = self.engine.dialect.identifier_preparer.quote(column_name)

                if default is not None:
                    quoted_default = literal(default).compile(
                        dialect=self.engine.dialect,
                        compile_kwargs={"literal_binds": True},
                    )
                    default_expr = f'DEFAULT {quoted_default}'
                else:
                    default_expr = ''

                connection.execute(
                    text(
                        f'ALTER TABLE {quoted_table} '
                        f'ADD COLUMN {quoted_column} {type} {default_expr}'
                    )
                )

            print(f'Kolom "{column_name}" toegevoegd aan tabel "{table_name}"    ')

            return True

        return False


def main():
    checkdb = CheckDB("../data/options.json")
    checkdb.update_db_da()


if __name__ == "__main__":
    main()
