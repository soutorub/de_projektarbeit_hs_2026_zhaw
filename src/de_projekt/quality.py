"""Qualitäts-Gates für eine neue Unfall-Jahreslieferung.

Die Transformation prüft einzelne Werte. Hier wird die Lieferung als Ganzes gegen den
zuletzt veröffentlichten Release geprüft: Eine neue Lieferung darf die Vergangenheit
nur geringfügig korrigieren und muss das neue Jahr vollständig enthalten.
"""

import pandas as pd

# Stadtgebiet Zürich in LV95 mit etwas Rand; Punkte ausserhalb deuten auf vertauschte
# oder falsch projizierte Koordinaten hin.
CITY_BOUNDS = {"east": (2_674_000, 2_692_000), "north": (1_240_000, 1_256_000)}
MAX_HISTORY_CHANGE = 0.01
MIN_UID_RETENTION = 0.99
MAX_MISSING_SHARE = 0.01
NEW_YEAR_RANGE = (0.7, 1.3)


def _gate(name: str, passed: bool | None, detail: str) -> dict:
    # passed=None: ohne Vorgänger-Release nicht prüfbar, blockiert aber nicht.
    return {
        "gate": name,
        "status": {True: "ok", False: "failed", None: "skipped"}[passed],
        "detail": detail,
    }


def data_until(clean: pd.DataFrame) -> str:
    """Letzter enthaltener Monat, z. B. '2025-12'."""
    year = int(clean["AccidentYear"].max())
    month = int(clean.loc[clean["AccidentYear"] == year, "AccidentMonth"].max())
    return f"{year}-{month:02d}"


def check(clean: pd.DataFrame, previous: pd.DataFrame | None) -> list[dict]:
    """Gates gegen die neue Lieferung; previous enthält UID und Jahr des alten Releases."""
    results = []
    required = ["AccidentYear", "AccidentMonth", "AccidentSeverityCategory", "AccidentType"]
    missing = clean[required].isna().mean()
    results.append(
        _gate(
            "completeness",
            bool((missing <= MAX_MISSING_SHARE).all()),
            f"max. Anteil fehlend {missing.max():.2%} (Grenze {MAX_MISSING_SHARE:.0%})",
        )
    )
    east = clean["AccidentLocation_CHLV95_E"].dropna()
    north = clean["AccidentLocation_CHLV95_N"].dropna()
    outside = int(
        (~east.between(*CITY_BOUNDS["east"])).sum() + (~north.between(*CITY_BOUNDS["north"])).sum()
    )
    results.append(_gate("coordinates_in_city", outside == 0, f"{outside} Koordinaten ausserhalb"))

    counts = clean.groupby("AccidentYear").size()
    if previous is None or previous.empty:
        for name in ("history_stable", "uid_retention", "new_year_complete"):
            results.append(_gate(name, None, "kein veröffentlichter Vorgänger"))
        return results

    old_counts = previous.groupby("AccidentYear").size()
    change = (counts.reindex(old_counts.index, fill_value=0) - old_counts).abs() / old_counts
    worst = change.idxmax()
    results.append(
        _gate(
            "history_stable",
            bool((change <= MAX_HISTORY_CHANGE).all()),
            f"grösste Abweichung {change.max():.2%} im Jahr {worst}",
        )
    )
    retained = previous["AccidentUID"].isin(clean["AccidentUID"]).mean()
    results.append(
        _gate("uid_retention", bool(retained >= MIN_UID_RETENTION), f"{retained:.2%} erhalten")
    )
    old_last, new_last = int(old_counts.index.max()), int(counts.index.max())
    if new_last == old_last:
        results.append(_gate("new_year_complete", None, f"kein neues Jahr nach {old_last}"))
    else:
        months = clean.loc[clean["AccidentYear"] == new_last, "AccidentMonth"].nunique()
        ratio = counts[new_last] / old_counts[old_last]
        low, high = NEW_YEAR_RANGE
        results.append(
            _gate(
                "new_year_complete",
                bool(new_last == old_last + 1 and months == 12 and low <= ratio <= high),
                f"{new_last}: {months} Monate, {ratio:.0%} des Vorjahres",
            )
        )
    return results


def passed(results: list[dict]) -> bool:
    return all(result["status"] != "failed" for result in results)
