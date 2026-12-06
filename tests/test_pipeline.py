"""Orchestrierung: Ausgabeverzeichnis und Offline-Lauf ohne lokale Zähl-DB."""

from de_projekt import config, pipeline, serving
from tests.test_serving import sources


def test_serve_writes_only_into_output_dir(tmp_path, monkeypatch):
    default = tmp_path / "standard"
    monkeypatch.setattr(config, "PROCESSED_DIR", default)
    output = tmp_path / "isoliert"
    output.mkdir()
    sources(output)

    summary = pipeline.serve(output, live=False)

    assert summary["serving"] == str(output / serving.SERVING_FILENAME)
    assert "datenstand" in serving.read(output / serving.SERVING_FILENAME)
    # Ein isolierter Lauf darf die versionierten Abgabedaten nicht anfassen.
    assert not default.exists()


def test_offline_without_counts_keeps_existing_serving(tmp_path):
    existing = tmp_path / serving.SERVING_FILENAME
    existing.write_bytes(b"letzter Stand")

    summary = pipeline.serve(tmp_path, live=False)

    assert summary["serving"] == "unverändert"
    assert existing.read_bytes() == b"letzter Stand"
