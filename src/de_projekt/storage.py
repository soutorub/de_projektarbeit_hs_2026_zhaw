"""Bereinigte Daten mit explizitem Schema in einer portablen SQLite-Datei sichern."""

import argparse
import csv
import hashlib
import json
import sqlite3
import tempfile
from contextlib import closing
from datetime import UTC, datetime
from importlib.resources import files
from pathlib import Path

import numpy as np
import pandas as pd

from de_projekt import config, quality, transformation

RELEASES_FILENAME = "releases.csv"
GATES_FILENAME = "quality_gates.json"


def published(database: Path) -> pd.DataFrame | None:
    """UID und Jahr des aktuell veröffentlichten Releases, falls vorhanden."""
    if not database.exists():
        return None
    # closing(): Unter Windows darf kein offenes Handle den späteren Austausch blockieren.
    with closing(sqlite3.connect(f"{database.resolve().as_uri()}?mode=ro", uri=True)) as connection:
        return pd.read_sql_query("SELECT AccidentUID, AccidentYear FROM accidents", connection)


def log_release(path: Path, entry: dict) -> None:
    """Release-Historie fortschreiben; ein identischer Neuaufbau erzeugt keinen Eintrag."""
    rows = []
    if path.exists():
        with path.open(encoding="utf-8", newline="") as handle:
            rows = list(csv.DictReader(handle))
    if rows and rows[-1]["release_id"] == entry["release_id"]:
        return
    with path.open("a", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(entry), lineterminator="\n")
        if not rows:
            writer.writeheader()
        writer.writerow(entry)


def run(clean_path: Path | None = None, database_path: Path | None = None) -> Path:
    """CSV und Qualitätsbericht prüfen, neue DB aufbauen, erst danach veröffentlichen.

    Kein Anhängen: Wiederholungen erzeugen denselben Unfallbestand. Bei Fehlern oder
    nicht bestandenen Gates bleibt der bisherige Release erhalten. Die SQLite-Verbindung
    wird vor dem Austausch geschlossen (wichtig auch unter Windows).
    """
    if sqlite3.sqlite_version_info < (3, 37, 0):
        raise RuntimeError("Das STRICT-Schema benötigt SQLite >= 3.37")
    path = (
        Path(clean_path) if clean_path is not None else config.PROCESSED_DIR / config.CLEAN_FILENAME
    )
    target = (
        Path(database_path) if database_path is not None else path.parent / config.DATABASE_FILENAME
    )
    if target.resolve() in {path.resolve(), (path.parent / config.QUALITY_FILENAME).resolve()}:
        raise ValueError("Datenbankziel darf keine Eingabedatei überschreiben")
    report = json.loads((path.parent / config.QUALITY_FILENAME).read_text(encoding="utf-8"))
    digest = hashlib.sha256(path.read_bytes()).hexdigest().upper()
    if report.get("output_sha256") != digest:
        raise ValueError("CSV-Prüfsumme passt nicht zum Qualitätsbericht")
    if report.get("rule_version") != transformation.RULE_VERSION:
        raise ValueError("Unbekannte Transformationsregelversion")
    clean = transformation.read_clean(path)
    expected_columns = [
        *transformation.SELECTED_COLUMNS,
        "is_weekend",
        "time_period",
        "vulnerable_road_user",
    ]
    if list(clean.columns) != expected_columns or len(clean) != report.get("rows_after"):
        raise ValueError("Spalten oder Zeilenzahl passen nicht zum vereinbarten Datenbestand")
    if clean.empty:
        raise ValueError("Leerer Unfallbestand")
    gates = quality.check(clean, published(target))
    (target.parent / GATES_FILENAME).write_text(
        json.dumps(gates, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    if not quality.passed(gates):
        failed = ", ".join(gate["gate"] for gate in gates if gate["status"] == "failed")
        raise ValueError(f"Qualitäts-Gates nicht bestanden: {failed}")
    until = quality.data_until(clean)
    release_id = f"unfaelle-{until}-{report['source_sha256'][:8].lower()}"
    schema = files("de_projekt").joinpath("schema.sql").read_text(encoding="utf-8")
    metadata = {
        "release_id": release_id,
        "data_until": until,
        "source_retrieved_at": report.get("source_retrieved_at", "unbekannt"),
        "quality_gates": json.dumps(gates, ensure_ascii=False),
        "schema_version": "1.0",
        "source_sha256": report["source_sha256"],
        "clean_sha256": digest,
        "rule_version": report["rule_version"],
        "quality_report_sha256": hashlib.sha256(
            (path.parent / config.QUALITY_FILENAME).read_bytes()
        )
        .hexdigest()
        .upper(),
        "source_url": report["source_url"],
        "rows": str(len(clean)),
        "sqlite_version": sqlite3.sqlite_version,
        "created_at": datetime.now(UTC).isoformat(),
    }
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".storage-", dir=target.parent) as temporary:
        staged = Path(temporary) / config.DATABASE_FILENAME
        connection = sqlite3.connect(staged)
        try:
            connection.executescript("BEGIN;\n" + schema)
            # Nur interne Spaltennamen; Werte werden als SQL-Parameter übergeben.
            columns = ", ".join(f'"{column}"' for column in expected_columns)
            placeholders = ", ".join("?" for _ in expected_columns)
            records = (
                tuple(
                    None
                    if pd.isna(value)
                    else value.item()
                    if isinstance(value, np.generic)
                    else value
                    for value in row
                )
                for row in clean.itertuples(index=False, name=None)
            )
            connection.executemany(
                f"INSERT INTO accidents ({columns}) VALUES ({placeholders})", records
            )
            connection.executemany("INSERT INTO pipeline_metadata VALUES (?, ?)", metadata.items())
            # Alle Werte vergleichen, nicht nur Zeilenzahlen; NULL und Typen einschliessen.
            restored = pd.read_sql_query("SELECT * FROM accidents ORDER BY AccidentUID", connection)
            restored = restored.astype(clean.dtypes.to_dict())
            expected = clean.sort_values("AccidentUID").reset_index(drop=True)
            pd.testing.assert_frame_equal(expected, restored)
            if connection.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                raise ValueError("SQLite-Integritätsprüfung fehlgeschlagen")
            connection.commit()
        finally:
            connection.close()
        staged.replace(target)
    log_release(
        target.parent / RELEASES_FILENAME,
        {
            "release_id": release_id,
            "published_at": metadata["created_at"],
            "data_until": until,
            "rows": metadata["rows"],
            "source_retrieved_at": metadata["source_retrieved_at"],
            "source_sha256": metadata["source_sha256"],
        },
    )
    return target


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--processed-dir", type=Path, default=config.PROCESSED_DIR)
    args = parser.parse_args()
    try:
        path = run(args.processed_dir / config.CLEAN_FILENAME)
    except (OSError, ValueError, RuntimeError, sqlite3.Error) as error:
        parser.exit(1, f"Storage fehlgeschlagen: {error}\n")
    print(path)


if __name__ == "__main__":
    main()
