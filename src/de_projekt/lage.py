"""Unfälle und Live-Zählungen verknüpfen: Rate aus der Geschichte, Lage aus dem Verkehr.

Unfälle kommen jährlich, Zählungen täglich. Aus abgeschlossenen Jahren lernen wir, wie viele
Velo-Unfälle mit Personenschaden auf eine Einheit gezählten Veloverkehrs kommen, getrennt nach
Werktag/Wochenende und Stunde. Mit dem aktuellen Verkehr ergibt das eine erwartete Unfallzahl.
Das ist eine Einschätzung aus der Verkehrsmenge, keine Beobachtung.
"""

from datetime import timedelta

import numpy as np
import pandas as pd

KEYS = ["is_weekend", "hour"]
# Das Risiko je Velo sinkt seit Jahren; ältere Jahre würden die Rate zu hoch ansetzen.
RATE_YEARS = 3
RADIUS_M = 200
# Zähler am selben Ort (Richtungen, Gerätewechsel) liegen oft nur wenige Meter auseinander.
MERGE_M = 15
MIN_ACTIVE_DAYS = 20
MIN_VELOS = 1_000_000


def with_calendar(traffic: pd.DataFrame) -> pd.DataFrame:
    """Datum, Jahr, Monat und Wochenende aus dem Tagesschlüssel ableiten."""
    day = pd.to_datetime(traffic["day"])
    return traffic.assign(
        year=day.dt.year, month=day.dt.month, is_weekend=(day.dt.day_of_week >= 5).astype(int)
    )


def rates(accidents: pd.DataFrame, traffic: pd.DataFrame, years: range) -> pd.Series:
    """Velo-Unfälle je Einheit Verkehr (mittlere Velos je Zählstelle und Stunde)."""
    observed = accidents[accidents["year"].isin(years)].groupby(KEYS)["accidents"].sum()
    volume = traffic[traffic["year"].isin(years)].groupby(KEYS)["velos"].sum()
    return (observed.reindex(volume.index, fill_value=0) / volume).rename("rate")


def expected(traffic: pd.DataFrame, rate: pd.Series) -> pd.DataFrame:
    return traffic.join(rate, on=KEYS).assign(expected=lambda f: f["velos"] * f["rate"])


def backtest(accidents: pd.DataFrame, traffic: pd.DataFrame) -> pd.DataFrame:
    """Letztes Unfalljahr so rechnen, als wäre es unbekannt, und mit der Realität vergleichen."""
    test = int(min(accidents["year"].max(), traffic["year"].max()))
    rate = rates(accidents, traffic, range(test - RATE_YEARS, test))
    months = expected(traffic[traffic["year"] == test], rate).groupby("month")["expected"].sum()
    actual = accidents[accidents["year"] == test].groupby("month")["accidents"].sum()
    return (
        pd.DataFrame(
            {"year": test, "expected": months, "actual": actual.reindex(months.index, fill_value=0)}
        )
        .rename_axis("month")
        .reset_index()
    )


def situation(accidents: pd.DataFrame, traffic: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """Erwartete Velo-Unfälle der letzten sieben vollständig gezählten Tage gegen Vorjahr."""
    last = int(accidents["year"].max())
    rate = rates(accidents, traffic, range(last - RATE_YEARS + 1, last + 1))
    hours = traffic.groupby("day")["hour"].nunique()
    end = pd.Timestamp(hours[hours == 24].index.max())
    days = [end - timedelta(days=offset) for offset in range(6, -1, -1)]
    # 364 Tage zurück: gleiche Wochentage im Vorjahr.
    previous = [day - timedelta(days=364) for day in days]
    scored = expected(traffic, rate)
    per_day = scored.groupby("day")["expected"].sum()
    daily = pd.DataFrame(
        {
            "day": [day.date().isoformat() for day in days],
            "expected": [per_day.get(day.date().isoformat(), np.nan) for day in days],
            "expected_previous_year": [
                per_day.get(day.date().isoformat(), np.nan) for day in previous
            ],
        }
    )
    summary = {
        "lage_from": daily["day"].iloc[0],
        "lage_until": daily["day"].iloc[-1],
        "lage_expected": round(daily["expected"].sum(), 2),
        "lage_expected_previous_year": round(daily["expected_previous_year"].sum(), 2),
        "lage_rate_years": f"{last - RATE_YEARS + 1}–{last}",
    }
    return daily.round(3), summary


def lv95_to_wgs84(east, north):
    """Näherungsformel von swisstopo (Genauigkeit ~1 m), genügt für die Kartendarstellung."""
    y, x = (np.asarray(east) - 2_600_000) / 1e6, (np.asarray(north) - 1_200_000) / 1e6
    lon = 2.6779094 + 4.728982 * y + 0.791484 * y * x + 0.1306 * y * x**2 - 0.0436 * y**3
    lat = (
        16.9023892
        + 3.238272 * x
        - 0.270978 * y**2
        - 0.002528 * x**2
        - 0.0447 * y**2 * x
        - 0.0140 * x**3
    )
    return lat * 100 / 36, lon * 100 / 36


def locations(site_months: pd.DataFrame) -> pd.Series:
    """Zählstellen innerhalb von MERGE_M Metern zu einem Ort zusammenfassen."""
    centers, labels = [], {}
    for site, east, north in site_months[["site_id", "east", "north"]].drop_duplicates().values:
        for index, (x, y) in enumerate(centers):
            if np.hypot(east - x, north - y) <= MERGE_M:
                break
        else:
            index = len(centers)
            centers.append((east, north))
        labels[(site, east, north)] = index
    keys = zip(site_months["site_id"], site_months["east"], site_months["north"])
    return pd.Series([labels[key] for key in keys], index=site_months.index)


def site_risk(points: pd.DataFrame, site_months: pd.DataFrame) -> pd.DataFrame:
    """Velo-Unfälle im Umkreis jedes Zählorts je Million gezählter Velos.

    Gezählt werden nur Monate, in denen der Ort an mindestens MIN_ACTIVE_DAYS Tagen
    vollständig zählte; Unfälle zählen nur in genau diesen Monaten (Jahr und Monat).
    """
    active = site_months[
        (site_months["days"] >= MIN_ACTIVE_DAYS) & (site_months["year"] <= points["year"].max())
    ]
    rows = []
    for _, place in active.groupby(locations(active)):
        velos = place["velos"].sum()
        if velos < MIN_VELOS:
            continue
        east, north = place["east"].median(), place["north"].median()
        near = points[np.hypot(points["east"] - east, points["north"] - north) <= RADIUS_M]
        months = set(zip(place["year"], place["month"]))
        hits = sum(key in months for key in zip(near["year"], near["month"]))
        rows.append(
            {
                "east": round(east),
                "north": round(north),
                "site_ids": ", ".join(str(i) for i in sorted(place["site_id"].unique())),
                "active_months": len(months),
                "accidents": hits,
                "velos_million": round(velos / 1e6, 3),
                "accidents_per_million": round(hits / (velos / 1e6), 3),
            }
        )
    columns = ["east", "north", "site_ids", "active_months", "accidents", "velos_million"]
    risk = pd.DataFrame(rows, columns=[*columns, "accidents_per_million"])
    risk = risk.sort_values("accidents_per_million", ascending=False)
    risk["lat"], risk["lon"] = lv95_to_wgs84(risk["east"], risk["north"])
    return risk.reset_index(drop=True)
