"""Serving: Vergleichbarkeitsregel, Expositionsbezug und Datenstand im Bericht."""

import sqlite3
from contextlib import closing
from pathlib import Path

import pandas as pd
from streamlit.testing.v1 import AppTest

from de_projekt import config, counts, serving, storage
from tests.test_quality import delivery
from tests.test_storage import prepare


def yearly(group, kind, before, after):
    years = range(2011, 2020)
    values = [before if year < 2015 else after for year in years]
    return pd.DataFrame(
        {"year": years, "severity_group": group, "AccidentType": kind, "accidents": values}
    )


def test_comparability_separates_definition_change_from_stable_categories():
    by_year = pd.concat(
        [yearly("Personenschaden", "alle", 1000, 1050), yearly("Sachschaden", "alle", 2000, 4000)]
    ).drop(columns="AccidentType")
    details = pd.concat(
        [yearly("Personenschaden", "at0", 200, 380), yearly("Personenschaden", "at2", 220, 210)]
    )
    rules = serving.comparability(by_year, details).set_index(["severity_group", "AccidentType"])
    assert rules.loc[("Personenschaden", "alle"), "comparable_from"] == 2011
    assert rules.loc[("Personenschaden", "at2"), "comparable_from"] == 2011
    assert rules.loc[("Personenschaden", "at0"), "reason"] == "Niveausprung, Ursache offen"
    assert rules.loc[("Sachschaden", "alle"), "comparable_from"] == 2016


def sources(tmp_path):
    """Unfall-Release 2011–2019 und Zähl-DB 2016–2019 in tmp_path anlegen."""
    raw = delivery(range(2011, 2020))
    raw.loc[::3, ["AccidentSeverityCategory", "AccidentInvolvingBicycle"]] = ["as3", "true"]
    raw["AccidentHour"] = [str(hour % 24) for hour in range(len(raw))]
    accidents_db = storage.run(prepare(tmp_path, raw))

    counts_db = tmp_path / "counts.sqlite"
    hours = pd.date_range("2016-01-01", "2019-12-31 23:00", freq="h")
    hourly = pd.DataFrame(
        {
            "site_id": 1,
            "hour": hours.strftime("%Y-%m-%dT%H"),
            "velo": 10 + hours.hour,
            "fuss": None,
            "quarters": 4,
            "east": 2680000,
            "north": 1248000,
        }
    )
    with closing(sqlite3.connect(counts_db)) as connection:
        connection.executescript(counts.SCHEMA)
        with connection:
            for year in range(2016, 2020):
                part = hourly[hourly["hour"].str.startswith(str(year))]
                counts.load_year(connection, year, part)
                connection.execute(
                    "INSERT INTO count_files VALUES (?, 'X', 0, ?, '2026-12-05T06:00:00')",
                    (year, part["hour"].max()),
                )
    return accidents_db, counts_db


def test_serving_links_accidents_to_counts_and_shows_release(tmp_path, monkeypatch):
    accidents_db, counts_db = sources(tmp_path)
    tables = serving.read(serving.build(accidents_db, counts_db, tmp_path / "serving.sqlite"))
    stand = dict(tables["datenstand"].itertuples(index=False))
    assert stand["release_id"] == "unfaelle-2019-12-aaaaaaaa"
    assert stand["counts_until"] == "2019-12-31T23"
    assert stand["lage_until"] == "2019-12-31" and stand["lage_rate_years"] == "2017–2019"
    assert tables["lage_backtest"]["year"].unique().tolist() == [2019]
    assert tables["velo_risk_by_year"]["year"].tolist() == [2016, 2017, 2018, 2019]
    assert tables["velo_risk_by_year"].set_index("year").loc[2016, "risk_index"] == 100
    shares = tables["velo_risk_by_hour"].groupby("is_weekend")["velos_share"].sum()
    assert shares.round(6).eq(1).all()

    # Das Dashboard muss mit genau diesen Serving-Tabellen fehlerfrei durchlaufen.
    monkeypatch.setattr(config, "PROCESSED_DIR", tmp_path)
    app = AppTest.from_file(
        str(Path(serving.__file__).with_name("dashboard.py")), default_timeout=60
    ).run()
    assert not app.exception
    assert "unfaelle-2019-12-aaaaaaaa" in app.info[0].value
