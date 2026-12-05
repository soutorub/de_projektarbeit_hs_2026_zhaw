"""Gates einer Jahreslieferung: was gegenüber dem letzten Release blockiert wird."""

import csv
import sqlite3

import pytest

from de_projekt import quality, storage, transformation
from tests.test_storage import prepare
from tests.test_transformation import example_rows


def delivery(years, per_month=1, start=0):
    rows = example_rows(len(years) * 12 * per_month)
    rows["AccidentUID"] = [f"{start + i:032X}" for i in range(len(rows))]
    rows["AccidentYear"] = [str(y) for y in years for _ in range(12 * per_month)]
    rows["AccidentMonth"] = [str(m) for _ in years for m in range(1, 13) for _ in range(per_month)]
    return rows


def status(results):
    return {result["gate"]: result["status"] for result in results}


def test_first_release_skips_comparisons():
    clean, _ = transformation.transform(delivery([2024, 2025]))
    results = quality.check(clean, None)
    assert quality.passed(results)
    assert status(results)["history_stable"] == "skipped"
    assert quality.data_until(clean) == "2025-12"


def test_complete_new_year_passes():
    old, _ = transformation.transform(delivery([2024]))
    new, _ = transformation.transform(delivery([2024, 2025]))
    assert status(quality.check(new, old)) == {
        "completeness": "ok",
        "coordinates_in_city": "ok",
        "history_stable": "ok",
        "uid_retention": "ok",
        "new_year_complete": "ok",
    }


@pytest.mark.parametrize(
    "change,gate",
    [
        (lambda raw: raw.iloc[:-12], "new_year_complete"),
        (lambda raw: raw.iloc[3:], "history_stable"),
        (lambda raw: raw.assign(AccidentLocation_CHLV95_N="1148000"), "coordinates_in_city"),
    ],
)
def test_suspicious_delivery_fails(change, gate):
    old, _ = transformation.transform(delivery([2024], per_month=10))
    new, _ = transformation.transform(change(delivery([2024, 2025], per_month=10)))
    assert status(quality.check(new, old))[gate] == "failed"


def test_failed_gate_keeps_published_release(tmp_path):
    db = storage.run(prepare(tmp_path, delivery([2024])))
    original = db.read_bytes()
    with pytest.raises(ValueError, match="uid_retention"):
        storage.run(prepare(tmp_path, delivery([2024], start=1000)))
    assert db.read_bytes() == original
    assert '"failed"' in (tmp_path / storage.GATES_FILENAME).read_text(encoding="utf-8")


def test_release_is_logged_once_and_visible_in_database(tmp_path):
    path = prepare(tmp_path, delivery([2024]))
    db = storage.run(path)
    storage.run(path)
    with (tmp_path / storage.RELEASES_FILENAME).open(encoding="utf-8") as handle:
        releases = list(csv.DictReader(handle))
    assert [release["release_id"] for release in releases] == ["unfaelle-2024-12-aaaaaaaa"]
    with sqlite3.connect(db) as connection:
        assert connection.execute(
            "SELECT value FROM pipeline_metadata WHERE key = 'release_id'"
        ).fetchone() == ("unfaelle-2024-12-aaaaaaaa",)
