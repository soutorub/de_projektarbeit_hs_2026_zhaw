"""Orchestrierung der zwei Taktungen: Unfall-Jahreslieferung und tägliche Live-Zählungen.

Jahreslieferung: Snapshot → Transformation → Gates und Release (SQLite).
Täglich:         Zähldaten inkrementell laden → Serving-Tabellen (Dashboard liest diese).
"""

import argparse
import logging
import sqlite3
from pathlib import Path

from de_projekt import config, counts, ingestion, serving, storage, transformation

LOGGER = logging.getLogger(__name__)


def run(raw_dir: Path | None = None, output_dir: Path | None = None) -> Path:
    """Explizite Pfadübergabe verhindert die Mischung verschiedener Datenstände."""
    raw_path = ingestion.run(raw_dir)
    clean_path = transformation.run(raw_path, output_dir)
    return storage.run(clean_path)


def serve(output_dir: Path | None = None, *, live: bool = True) -> dict:
    """Serving aus dem aktuellen Release neu aufbauen; live lädt zuerst neue Zählungen.

    Release, Zähl-DB und Serving-DB liegen alle in output_dir. So überschreibt ein
    isolierter Lauf (--output-dir) nie die versionierten Abgabedaten.
    """
    directory = Path(output_dir or config.PROCESSED_DIR)
    counts_db = directory / config.COUNTS_DATABASE_FILENAME
    if not live and not counts_db.exists():
        # Die Zähl-DB ist nicht versioniert (gross, jederzeit neu ladbar). Ohne sie bleibt
        # die vorhandene serving.sqlite der letzte geprüfte Stand; das ist kein Fehler.
        LOGGER.warning("Keine lokale Zähl-DB in %s; Serving wird nicht neu gebaut", directory)
        return {"serving": "unverändert", "reason": f"{counts_db.name} fehlt"}
    summary = counts.run(counts_db) if live else {}
    target = serving.build(
        directory / config.DATABASE_FILENAME, counts_db, directory / serving.SERVING_FILENAME
    )
    return {**summary, "serving": str(target)}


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
        summary = serve(args.output_dir, live=not args.offline)
    except (OSError, ValueError, RuntimeError, sqlite3.Error) as error:
        parser.exit(1, f"Pipeline fehlgeschlagen: {error}\n")
    print(summary)
    if summary.get("stale"):
        parser.exit(2, "Zähldaten sind veraltet; das Dashboard zeigt den letzten Stand\n")


if __name__ == "__main__":
    main()
