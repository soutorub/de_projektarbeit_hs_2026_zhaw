"""Verknüpfung von Unfällen und Zählungen: Rate, Lage, Rückwärtstest und Zählorte."""

import pandas as pd
import pytest

from de_projekt import lage


def traffic(days, velos=10.0):
    hours = pd.date_range(days[0], days[1] + " 23:00", freq="h")
    frame = pd.DataFrame(
        {"day": hours.strftime("%Y-%m-%d"), "hour": hours.hour, "velos": velos, "sites": 3}
    )
    return lage.with_calendar(frame)


def accidents(years, per_year=24):
    rows = [
        {"year": year, "month": 1 + i % 12, "is_weekend": 0, "hour": 8, "accidents": 1}
        for year in years
        for i in range(per_year)
    ]
    return pd.DataFrame(rows)


def test_rate_scales_expected_accidents_with_traffic():
    history = traffic(("2024-01-01", "2024-12-31"))
    rate = lage.rates(accidents([2024]), history, range(2024, 2025))
    # 24 Unfälle auf 262 Werktage × 10 Velos um 8 Uhr; andere Stunden ohne Unfall.
    assert rate.loc[(0, 8)] == pytest.approx(24 / (262 * 10))
    assert rate.loc[(1, 8)] == 0
    busy = lage.expected(history.assign(velos=20.0), rate)["expected"].sum()
    assert busy == pytest.approx(48)


def test_backtest_uses_only_years_before_the_test_year():
    counted = traffic(("2021-01-01", "2024-12-31"))
    result = lage.backtest(accidents([2021, 2022, 2023, 2024], per_year=12), counted)
    assert result["year"].unique().tolist() == [2024]
    assert result["actual"].sum() == 12
    assert result["expected"].sum() == pytest.approx(12, rel=0.02)


def test_situation_compares_last_complete_week_with_same_weekdays():
    counted = pd.concat(
        [traffic(("2024-01-01", "2025-12-31")), traffic(("2026-01-01", "2026-03-04"))]
    )
    counted = counted[~((counted["day"] == "2026-03-04") & (counted["hour"] > 10))]
    daily, summary = lage.situation(accidents([2023, 2024, 2025]), counted)
    assert summary["lage_until"] == "2026-03-03"
    assert summary["lage_from"] == "2026-02-25"
    # 364 Tage zurück liegt derselbe Wochentag; gleiche Mengen ergeben gleiche Erwartung.
    assert daily["expected"].tolist() == daily["expected_previous_year"].tolist()


def test_site_risk_merges_nearby_counters_and_counts_only_active_months():
    months = pd.DataFrame(
        {
            "site_id": [1, 2, 3],
            "east": [2_683_000, 2_683_005, 2_690_000],
            "north": [1_248_000, 1_248_005, 1_248_000],
            "year": 2025,
            "month": [5, 5, 5],
            "velos": [600_000, 600_000, 100_000],
            "days": [31, 31, 31],
        }
    )
    points = pd.DataFrame(
        {
            "year": [2025, 2025, 2025],
            "month": [5, 6, 5],
            "east": [2_683_100, 2_683_100, 2_683_400],
            "north": [1_248_000, 1_248_000, 1_248_000],
        }
    )
    risk = lage.site_risk(points, months)
    assert risk[["site_ids", "accidents", "velos_million"]].values.tolist() == [["1, 2", 1, 1.2]]


def test_lv95_conversion_hits_swisstopo_reference_point():
    lat, lon = lage.lv95_to_wgs84(2_600_000, 1_200_000)
    assert (round(float(lat), 4), round(float(lon), 4)) == (46.9511, 7.4386)
