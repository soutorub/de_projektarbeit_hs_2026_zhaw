"""Orchestrierung der zwei Taktungen: Unfall-Jahreslieferung und tägliche Live-Zählungen.

Jahreslieferung: Snapshot → Transformation → Gates und Release (SQLite).
Täglich:         Zähldaten inkrementell laden → Serving-Tabellen → Bericht.
"""

import argparse
import logging
import sqlite3
from pathlib import Path

from de_projekt import config, counts, ingestion, report, serving, storage, transformation


def run(raw_dir: Path | None = None, output_dir: Path | None = None) -> Path:
    """Explizite Pfadübergabe verhindert die Mischung verschiedener Datenstände."""
    raw_path = ingestion.run(raw_dir)
    clean_path = transformation.run(raw_path, output_dir)
    return storage.run(clean_path)


def serve(*, live: bool = True) -> dict:
    """Serving aus dem aktuellen Release neu aufbauen; live lädt zuerst neue Zählungen."""
    summary = counts.run() if live else {}
    tables = serving.read(serving.build())
    path = config.PROCESSED_DIR / report.REPORT_FILENAME
    path.write_text(report.render(tables), encoding="utf-8")
    return {**summary, "report": str(path)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw-dir", type=Path, default=config.RAW_DIR)
    parser.add_argument("--output-dir", type=Path, default=config.PROCESSED_DIR)
    parser.add_argument("--daily", action="store_true", help="Nur Zählungen und Serving")
    parser.add_argument("--offline", action="store_true", help="Zählungen nicht neu laden")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    try:
        if not args.daily:
            print(run(args.raw_dir, args.output_dir))
        summary = serve(live=not args.offline)
    except (OSError, ValueError, RuntimeError, sqlite3.Error) as error:
        parser.exit(1, f"Pipeline fehlgeschlagen: {error}\n")
    print(summary)
    if summary.get("stale"):
        parser.exit(2, "Zähldaten sind veraltet; Bericht zeigt den letzten Stand\n")


if __name__ == "__main__":
    main()
