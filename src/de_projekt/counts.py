"""Live-Daten: automatische Velo- und Fusszählungen der Stadt Zürich inkrementell laden.

Die Stadt publiziert täglich pro Jahr eine CSV mit Viertelstundenwerten je Zählstelle.
Abgeschlossene Jahre werden einmal geladen und danach eingefroren; das laufende Jahr
(im Januar zusätzlich das Vorjahr) wird bei jedem Lauf neu geholt und per Upsert
abgeglichen. Unveränderte Dateien erkennt die Prüfsumme, sie lösen keinen Schreibzugriff aus.
"""

import argparse
import hashlib
import json
import logging
import re
import sqlite3
import tempfile
from contextlib import closing
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from urllib.request import urlopen

import pandas as pd

from de_projekt import config, ingestion

LOGGER = logging.getLogger(__name__)
COLUMNS = ["FK_STANDORT", "DATUM", "VELO_IN", "VELO_OUT", "FUSS_IN", "FUSS_OUT", "OST", "NORD"]
RESOURCE_NAME = re.compile(r"^(\d{4})_verkehrszaehlungen_werte_fussgaenger_velo\.csv$")
MAX_AGE_DAYS = 3

SCHEMA = """
-- Stundenwerte in Lokalzeit wie die Unfallstunde; quarters zeigt die Abdeckung.
-- Bis 8 Viertelstunden, weil die Stunde 02 bei der Rückstellung auf Winterzeit doppelt vorkommt.
CREATE TABLE IF NOT EXISTS count_hourly (
    site_id INTEGER NOT NULL,
    hour TEXT NOT NULL CHECK (hour GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T[0-9][0-9]'),
    velo INTEGER CHECK (velo >= 0),
    fuss INTEGER CHECK (fuss >= 0),
    quarters INTEGER NOT NULL CHECK (quarters BETWEEN 1 AND 8),
    east INTEGER NOT NULL,
    north INTEGER NOT NULL,
    PRIMARY KEY (site_id, hour)
) STRICT, WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS count_files (
    year INTEGER PRIMARY KEY,
    sha256 TEXT NOT NULL,
    source_rows INTEGER NOT NULL,
    last_hour TEXT NOT NULL,
    loaded_at TEXT NOT NULL
) STRICT;
"""


def resources(catalog: dict) -> dict[int, str]:
    """Jahresdateien aus der Katalogantwort; neue Jahre erscheinen ohne Codeänderung."""
    if catalog.get("success") is not True:
        raise ValueError("Ungültige Katalogantwort der Zähldaten")
    found = {}
    for resource in catalog["result"]["resources"]:
        match = RESOURCE_NAME.match(resource.get("name", ""))
        if match:
            found[int(match.group(1))] = resource["url"]
    return found


def aggregate(raw: pd.DataFrame, year: int) -> pd.DataFrame:
    """Viertelstunden prüfen und je Zählstelle zu Stunden summieren."""
    if list(raw.columns) != COLUMNS:
        raise ValueError(f"Unerwartete Spalten in Zähldaten {year}: {list(raw.columns)}")
    timestamp = pd.to_datetime(raw["DATUM"], format="%Y-%m-%dT%H:%M")
    if (timestamp.dt.year != year).any() or (timestamp.dt.minute % 15 != 0).any():
        raise ValueError(f"Zeitstempel ausserhalb {year} oder nicht im Viertelstundenraster")
    values = raw[["VELO_IN", "VELO_OUT", "FUSS_IN", "FUSS_OUT"]].apply(pd.to_numeric)
    if (values < 0).any().any() or (values.fillna(0) % 1 != 0).any().any():
        raise ValueError(f"Negative oder gebrochene Zählwerte in {year}")
    frame = pd.DataFrame(
        {
            "site_id": raw["FK_STANDORT"].astype("int64"),
            "hour": timestamp.dt.strftime("%Y-%m-%dT%H"),
            # Einseitige Zählstellen liefern nur eine Richtung; min_count hält "nicht gezählt" leer.
            "velo": values[["VELO_IN", "VELO_OUT"]].sum(axis=1, min_count=1),
            "fuss": values[["FUSS_IN", "FUSS_OUT"]].sum(axis=1, min_count=1),
            "east": raw["OST"].astype("int64"),
            "north": raw["NORD"].astype("int64"),
        }
    )
    frame = frame.dropna(subset=["velo", "fuss"], how="all")
    grouped = frame.groupby(["site_id", "hour"])
    hourly = (
        grouped[["velo", "fuss"]]
        .sum(min_count=1)
        .join([grouped.size().rename("quarters"), grouped[["east", "north"]].first()])
    )
    hourly = hourly.reset_index()
    if (hourly["quarters"] > 8).any():
        raise ValueError(f"Doppelte Viertelstunden in Zähldaten {year}")
    return hourly.astype({"velo": "Int64", "fuss": "Int64"})


def load_year(connection: sqlite3.Connection, year: int, hourly: pd.DataFrame) -> dict:
    """Ein Jahr abgleichen: neue Stunden einfügen, geänderte aktualisieren, entfernte löschen."""
    connection.execute("CREATE TEMP TABLE staging AS SELECT * FROM count_hourly WHERE 0")
    try:
        connection.executemany(
            "INSERT INTO staging VALUES (?, ?, ?, ?, ?, ?, ?)",
            hourly.astype(object).where(hourly.notna(), None).values.tolist(),
        )
        # Ohne Index würde der Lösch-Abgleich jede Stunde einzeln durch staging suchen.
        connection.execute("CREATE UNIQUE INDEX temp.staging_key ON staging (site_id, hour)")
        inserted = connection.execute(
            "SELECT COUNT(*) FROM staging s WHERE NOT EXISTS (SELECT 1 FROM count_hourly c "
            "WHERE c.site_id = s.site_id AND c.hour = s.hour)"
        ).fetchone()[0]
        connection.execute(
            """
            INSERT INTO count_hourly SELECT * FROM staging WHERE true
            ON CONFLICT (site_id, hour) DO UPDATE SET
                velo = excluded.velo, fuss = excluded.fuss, quarters = excluded.quarters,
                east = excluded.east, north = excluded.north
            WHERE (velo, fuss, quarters, east, north)
                IS NOT (excluded.velo, excluded.fuss, excluded.quarters,
                        excluded.east, excluded.north)
            """
        )
        updated = connection.execute("SELECT changes()").fetchone()[0] - inserted
        connection.execute(
            "DELETE FROM count_hourly WHERE hour >= ? AND hour < ? AND NOT EXISTS (SELECT 1 "
            "FROM staging s WHERE s.site_id = count_hourly.site_id AND s.hour = count_hourly.hour)",
            (str(year), str(year + 1)),
        )
        deleted = connection.execute("SELECT changes()").fetchone()[0]
    finally:
        connection.execute("DROP TABLE staging")
    return {"inserted": inserted, "updated": updated, "deleted": deleted}


def fetch_catalog() -> dict:
    with urlopen(config.COUNTS_CATALOG_URL, timeout=60) as response:
        return json.load(response)


def run(
    database: Path | None = None,
    *,
    first_year: int = config.COUNTS_FIRST_YEAR,
    today: date | None = None,
) -> dict:
    """Neue oder geänderte Jahresdateien laden; liefert Wasserstand und Änderungen."""
    database = Path(database or config.PROCESSED_DIR / config.COUNTS_DATABASE_FILENAME)
    today = today or datetime.now(UTC).date()
    open_years = {today.year, today.year - 1} if today.month == 1 else {today.year}
    database.parent.mkdir(parents=True, exist_ok=True)
    changes = {}
    with closing(sqlite3.connect(database)) as connection:
        connection.executescript(SCHEMA)
        known = dict(connection.execute("SELECT year, sha256 FROM count_files"))
        for year, url in sorted(resources(fetch_catalog()).items()):
            if year < first_year or (year in known and year not in open_years):
                continue
            with tempfile.TemporaryDirectory(prefix=".counts-", dir=database.parent) as temporary:
                path = Path(temporary) / f"{year}.csv"
                ingestion.download(url, path)
                digest = hashlib.sha256(path.read_bytes()).hexdigest().upper()
                if known.get(year) == digest:
                    LOGGER.info("%s unverändert", year)
                    continue
                raw = pd.read_csv(path, dtype={"DATUM": "string"}, encoding="utf-8-sig")
            hourly = aggregate(raw, year)
            # Ein Jahr ist eine Transaktion: Fehler lassen bereits geladene Jahre unberührt.
            with connection:
                changes[year] = load_year(connection, year, hourly)
                connection.execute(
                    "INSERT OR REPLACE INTO count_files VALUES (?, ?, ?, ?, ?)",
                    (year, digest, len(raw), hourly["hour"].max(), datetime.now(UTC).isoformat()),
                )
            LOGGER.info("%s: %s", year, changes[year])
        watermark = connection.execute("SELECT MAX(hour) FROM count_hourly").fetchone()[0]
    if watermark is None:
        raise ValueError("Keine Zähldaten geladen")
    age = today - date.fromisoformat(watermark[:10])
    return {"watermark": watermark, "stale": age > timedelta(days=MAX_AGE_DAYS), "changes": changes}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path)
    parser.add_argument("--first-year", type=int, default=config.COUNTS_FIRST_YEAR)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    try:
        summary = run(args.database, first_year=args.first_year)
    except (OSError, ValueError, sqlite3.Error) as error:
        parser.exit(1, f"Zähldaten-Ingestion fehlgeschlagen: {error}\n")
    print(json.dumps(summary, ensure_ascii=False))
    if summary["stale"]:
        # Eigener Exit-Code, damit ein Scheduler eine verspätete Quelle melden kann.
        parser.exit(2, f"Zähldaten älter als {MAX_AGE_DAYS} Tage\n")


if __name__ == "__main__":
    main()
