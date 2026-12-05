"""Serving-Schicht: kleine, versionierte Auswertungstabellen für die Nutzenden.

Liest den veröffentlichten Unfall-Release und die Live-Zähldaten nur lesend und baut
daraus serving.sqlite. Bericht und weitere Abnehmer greifen ausschliesslich darauf zu;
jede Tabelle ist über die Tabelle datenstand einem Release und einem Zählstand zugeordnet.
"""

import argparse
import math
import sqlite3
import tempfile
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from de_projekt import config, lage

SERVING_FILENAME = "serving.sqlite"
# Vergleichsfenster um den Erfassungswechsel Juli 2015: je vier volle Jahre, vor Corona.
BEFORE, AFTER = (2011, 2014), (2016, 2019)
# Schwankungsbreite, die ohne Erfassungsänderung noch als stabil gilt.
STABLE_RATIO = (0.8, 1.25)
SEVERITY_GROUP = (
    "CASE WHEN AccidentSeverityCategory = 'as4' THEN 'Sachschaden' ELSE 'Personenschaden' END"
)

# Beteiligungen sind nur für Personenschäden definiert (siehe README).
VELO_ACCIDENT = (
    "AccidentSeverityCategory <> 'as4' AND AccidentInvolvingBicycle = 1 AND is_weekend IS NOT NULL"
)

TABLES = {
    "accidents_by_year": f"""
        SELECT AccidentYear AS year, {SEVERITY_GROUP} AS severity_group, COUNT(*) AS accidents
        FROM acc.accidents GROUP BY 1, 2""",
    # Tageszeitliches Muster nur im vergleichbaren Zeitraum ab 2016.
    "accidents_by_hour": f"""
        SELECT {SEVERITY_GROUP} AS severity_group, is_weekend, AccidentHour AS hour,
               COUNT(*) AS accidents
        FROM acc.accidents
        WHERE AccidentYear >= {AFTER[0]} AND AccidentHour IS NOT NULL AND is_weekend IS NOT NULL
        GROUP BY 1, 2, 3""",
    "velo_accidents": f"""
        SELECT AccidentYear AS year, AccidentMonth AS month, is_weekend, AccidentHour AS hour,
               COUNT(*) AS accidents
        FROM acc.accidents WHERE {VELO_ACCIDENT} AND AccidentHour IS NOT NULL
        GROUP BY 1, 2, 3, 4""",
    "velo_points": f"""
        SELECT AccidentYear AS year, AccidentMonth AS month,
               AccidentLocation_CHLV95_E AS east, AccidentLocation_CHLV95_N AS north
        FROM acc.accidents WHERE {VELO_ACCIDENT} AND AccidentLocation_CHLV95_E IS NOT NULL""",
    # Mittlere Velos je Zählstelle und Stunde, nur vollständig gezählte Stunden.
    "velo_traffic": """
        SELECT substr(hour, 1, 10) AS day, CAST(substr(hour, 12, 2) AS INTEGER) AS hour,
               AVG(velo) AS velos, COUNT(*) AS sites
        FROM cnt.count_hourly WHERE velo IS NOT NULL AND quarters = 4
        GROUP BY 1, 2""",
    "site_months": """
        SELECT site_id, east, north, CAST(substr(hour, 1, 4) AS INTEGER) AS year,
               CAST(substr(hour, 6, 2) AS INTEGER) AS month, SUM(velo) AS velos,
               COUNT(*) / 24.0 AS days
        FROM cnt.count_hourly WHERE velo IS NOT NULL AND quarters = 4
        GROUP BY 1, 2, 3, 4, 5""",
    # Velos pro Zählstelle und vollständig gezähltem Tag; robust gegen wechselnde Standorte.
    "velo_volume_by_year": """
        SELECT CAST(substr(day, 1, 4) AS INTEGER) AS year, AVG(velos) AS velos_per_site_day,
               COUNT(DISTINCT site_id) AS sites
        FROM (
            SELECT site_id, substr(hour, 1, 10) AS day, SUM(velo) AS velos
            FROM cnt.count_hourly WHERE velo IS NOT NULL
            GROUP BY 1, 2 HAVING SUM(quarters) BETWEEN 92 AND 100
        )
        GROUP BY 1""",
}


def comparability(by_year: pd.DataFrame, details: pd.DataFrame) -> pd.DataFrame:
    """Niveau nach/vor 2015 je Kategorie als Poisson-Ratenverhältnis mit 95%-Intervall.

    Vergleichbar über 2015 ist eine Kategorie nur, wenn ihre Definition unverändert ist
    (kein Sachschaden) und das Intervall die stabile Schwankungsbreite berührt.
    """
    rows = []
    frames = [by_year.assign(AccidentType="alle"), details]
    for (group, kind), data in pd.concat(frames).groupby(["severity_group", "AccidentType"]):
        before = data.loc[data["year"].between(*BEFORE), "accidents"].sum()
        after = data.loc[data["year"].between(*AFTER), "accidents"].sum()
        if not before or not after:
            continue
        ratio = after / before  # gleich lange Fenster
        spread = 1.96 * math.sqrt(1 / before + 1 / after)
        low, high = ratio * math.exp(-spread), ratio * math.exp(spread)
        stable = low <= STABLE_RATIO[1] and high >= STABLE_RATIO[0]
        comparable = group == "Personenschaden" and stable
        if group == "Sachschaden":
            reason = "Erfassungswechsel 2015"
        else:
            reason = "stabil" if stable else "Niveausprung, Ursache offen"
        rows.append(
            {
                "severity_group": group,
                "AccidentType": kind,
                "before": int(before),
                "after": int(after),
                "rate_ratio": round(ratio, 3),
                "ci_low": round(low, 3),
                "ci_high": round(high, 3),
                "comparable_from": BEFORE[0] if comparable else AFTER[0],
                "reason": reason,
            }
        )
    return pd.DataFrame(rows)


def velo_risk(accidents: pd.DataFrame, traffic: pd.DataFrame, volume: pd.DataFrame) -> tuple:
    """Velo-Unfälle ins Verhältnis zum gezählten Veloverkehr setzen (Expositionsbezug)."""
    years = sorted(set(accidents["year"]) & set(volume["year"]))
    yearly = (
        accidents.groupby("year")["accidents"]
        .sum()
        .loc[years]
        .to_frame()
        .join(volume.set_index("year"))
    )
    base = yearly.loc[AFTER[0]] if AFTER[0] in yearly.index else yearly.iloc[0]
    yearly["accident_index"] = 100 * yearly["accidents"] / base["accidents"]
    yearly["traffic_index"] = 100 * yearly["velos_per_site_day"] / base["velos_per_site_day"]
    yearly["risk_index"] = 100 * yearly["accident_index"] / yearly["traffic_index"]

    # Stundenanteile aus allen gemeinsamen Jahren; >1 heisst: mehr Unfälle als Verkehrsanteil.
    keys = ["is_weekend", "hour"]
    share = (
        accidents[accidents["year"].isin(years)]
        .groupby(keys)["accidents"]
        .sum()
        .to_frame()
        .join(traffic[traffic["year"].isin(years)].groupby(keys)["velos"].sum())
    )
    for column in ("accidents", "velos"):
        share[f"{column}_share"] = share[column] / share.groupby(level=0)[column].transform("sum")
    share["relative_risk"] = share["accidents_share"] / share["velos_share"]
    return yearly.reset_index().round(3), share.reset_index().round(4)


def build(
    accidents_db: Path | None = None, counts_db: Path | None = None, target: Path | None = None
) -> Path:
    """Serving-Datenbank vollständig neu aufbauen und atomar austauschen."""
    accidents_db = Path(accidents_db or config.PROCESSED_DIR / config.DATABASE_FILENAME)
    counts_db = Path(counts_db or config.PROCESSED_DIR / config.COUNTS_DATABASE_FILENAME)
    target = Path(target or config.PROCESSED_DIR / SERVING_FILENAME)
    for source in (accidents_db, counts_db):
        if not source.exists():
            raise FileNotFoundError(f"Quelle für Serving fehlt: {source}")
    with tempfile.TemporaryDirectory(prefix=".serving-", dir=target.parent) as temporary:
        staged = Path(temporary) / SERVING_FILENAME
        with closing(sqlite3.connect(staged, uri=True)) as connection:
            for alias, source in (("acc", accidents_db), ("cnt", counts_db)):
                connection.execute(
                    f"ATTACH DATABASE ? AS {alias}", (f"{source.resolve().as_uri()}?mode=ro",)
                )
            frames = {name: pd.read_sql_query(sql, connection) for name, sql in TABLES.items()}
            details = pd.read_sql_query(
                f"SELECT AccidentYear AS year, {SEVERITY_GROUP} AS severity_group, AccidentType,"
                " COUNT(*) AS accidents FROM acc.accidents GROUP BY 1, 2, 3",
                connection,
            )
            release = dict(connection.execute("SELECT key, value FROM acc.pipeline_metadata"))
            counts = connection.execute(
                "SELECT MAX(hour), (SELECT MAX(loaded_at) FROM cnt.count_files)"
                " FROM cnt.count_hourly"
            ).fetchone()
            for alias in ("acc", "cnt"):
                connection.execute(f"DETACH DATABASE {alias}")

            frames["comparability"] = comparability(frames["accidents_by_year"], details)
            accidents = frames.pop("velo_accidents")
            traffic = lage.with_calendar(frames.pop("velo_traffic"))
            frames["velo_risk_by_year"], frames["velo_risk_by_hour"] = velo_risk(
                accidents, traffic, frames.pop("velo_volume_by_year")
            )
            # Verknüpfung: historische Rate × aktueller Verkehr, Rückwärtstest, Zählstellen.
            frames["lage_daily"], summary = lage.situation(accidents, traffic)
            frames["lage_backtest"] = lage.backtest(accidents, traffic)
            frames["site_risk"] = lage.site_risk(
                frames.pop("velo_points"), frames.pop("site_months")
            )
            frames["datenstand"] = pd.DataFrame(
                {
                    "release_id": release["release_id"],
                    "accidents_until": release["data_until"],
                    "accidents_retrieved_at": release["source_retrieved_at"],
                    "accidents_published_at": release["created_at"],
                    "counts_until": counts[0],
                    "counts_loaded_at": counts[1],
                    "built_at": datetime.now(UTC).isoformat(),
                    **{key: str(value) for key, value in summary.items()},
                }.items(),
                columns=["key", "value"],
            )
            for name, frame in frames.items():
                frame.to_sql(name, connection, index=False)
            connection.commit()
        staged.replace(target)
    return target


def read(database: Path | None = None) -> dict[str, pd.DataFrame]:
    """Alle Serving-Tabellen lesend laden."""
    database = Path(database or config.PROCESSED_DIR / SERVING_FILENAME)
    with closing(sqlite3.connect(f"{database.resolve().as_uri()}?mode=ro", uri=True)) as connection:
        names = [row[0] for row in connection.execute("SELECT name FROM sqlite_master")]
        return {name: pd.read_sql_query(f'SELECT * FROM "{name}"', connection) for name in names}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    try:
        path = build()
    except (OSError, ValueError, KeyError, sqlite3.Error) as error:
        parser.exit(1, f"Serving fehlgeschlagen: {error}\n")
    print(path)


if __name__ == "__main__":
    main()
