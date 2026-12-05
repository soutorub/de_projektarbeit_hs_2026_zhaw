"""Live-Zähldaten: Stundenaggregation, Upsert und Einfrieren abgeschlossener Jahre."""

import shutil
import sqlite3
from datetime import date
from io import StringIO

import pandas as pd
import pytest

from de_projekt import counts

HEADER = ",".join(counts.COLUMNS)


def quarter_rows(year, lines):
    return "\n".join([HEADER, *(line.format(year=year) for line in lines)]) + "\n"


BASE = [
    "1,{year}-03-02T08:00,2,1,,,2680000,1248000",
    "1,{year}-03-02T08:15,3,,,,2680000,1248000",
    "2,{year}-03-02T08:00,,,5,4,2681000,1249000",
    "2,{year}-03-02T09:00,,,,,2681000,1249000",
]


def frame(text):
    return pd.read_csv(StringIO(text), dtype={"DATUM": "string"})


def test_aggregate_sums_quarters_and_keeps_unmeasured_modes_empty():
    hourly = counts.aggregate(frame(quarter_rows(2026, BASE)), 2026)
    assert hourly.to_dict("records") == [
        {
            "site_id": 1,
            "hour": "2026-03-02T08",
            "velo": 6,
            "fuss": None,
            "quarters": 2,
            "east": 2680000,
            "north": 1248000,
        },
        {
            "site_id": 2,
            "hour": "2026-03-02T08",
            "velo": None,
            "fuss": 9,
            "quarters": 1,
            "east": 2681000,
            "north": 1249000,
        },
    ]


def test_aggregate_accepts_doubled_hour_at_end_of_summer_time():
    lines = [f"1,{{year}}-10-25T02:{15 * (i % 4):02d},1,1,,,2680000,1248000" for i in range(8)]
    hourly = counts.aggregate(frame(quarter_rows(2026, lines)), 2026)
    assert hourly[["velo", "quarters"]].values.tolist() == [[16, 8]]


@pytest.mark.parametrize(
    "line",
    [
        "1,2025-12-31T23:45,1,1,,,2680000,1248000",
        "1,{year}-03-02T08:10,1,1,,,2680000,1248000",
        "1,{year}-03-02T08:00,-1,1,,,2680000,1248000",
    ],
)
def test_aggregate_rejects_wrong_year_grid_or_negative_values(line):
    with pytest.raises(ValueError):
        counts.aggregate(frame(quarter_rows(2026, [line])), 2026)


@pytest.fixture
def source(tmp_path, monkeypatch):
    """Lokale Dateien statt Open Data Zürich; Inhalt pro Jahr im Test änderbar."""
    files = {year: tmp_path / f"source_{year}.csv" for year in (2025, 2026)}
    for year, path in files.items():
        path.write_text(quarter_rows(year, BASE), encoding="utf-8")
    catalog = {
        "success": True,
        "result": {
            "resources": [
                {"name": f"{year}_verkehrszaehlungen_werte_fussgaenger_velo.csv", "url": str(path)}
                for year, path in files.items()
            ]
            + [{"name": "alle_jahre.parquet", "url": "ignored"}]
        },
    }
    downloads = []

    def download(url, destination):
        downloads.append(url)
        shutil.copy(url, destination)

    monkeypatch.setattr(counts, "fetch_catalog", lambda: catalog)
    monkeypatch.setattr(counts.ingestion, "download", download)
    return files, downloads


def test_incremental_run_freezes_closed_years_and_upserts_open_year(tmp_path, source):
    files, downloads = source
    db = tmp_path / "counts.sqlite"
    today = date(2026, 3, 3)
    first = counts.run(db, first_year=2025, today=today)
    assert first["changes"][2026] == {"inserted": 2, "updated": 0, "deleted": 0}
    assert first["watermark"] == "2026-03-02T08" and not first["stale"]

    # Gleiche Datei: geladen, aber dank Prüfsumme keine Änderung; 2025 wird gar nicht geholt.
    downloads.clear()
    assert counts.run(db, first_year=2025, today=today)["changes"] == {}
    assert downloads == [str(files[2026])]

    corrected = BASE[:2] + ["1,2026-03-02T09:00,4,4,,,2680000,1248000"]
    files[2026].write_text(quarter_rows(2026, corrected), encoding="utf-8")
    third = counts.run(db, first_year=2025, today=date(2026, 3, 10))
    assert third["changes"][2026] == {"inserted": 1, "updated": 0, "deleted": 1}
    assert third["stale"]
    with sqlite3.connect(db) as connection:
        assert connection.execute("SELECT COUNT(*) FROM count_hourly").fetchone() == (4,)
