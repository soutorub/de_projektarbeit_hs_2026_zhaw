"""Statistische Methoden mit nachvollziehbaren kleinen Beispielen prüfen."""

import numpy as np
import pytest

from de_projekt.analysis import holm_adjust, independence_test, rate_trend_test


def test_independent_table_has_no_effect():
    result = independence_test([[20, 30], [40, 60]])
    assert result["chi2"] == pytest.approx(0)
    assert result["p_value"] == pytest.approx(1)
    assert result["cramers_v"] == pytest.approx(0)


def test_holm_preserves_order_and_enforces_monotonicity():
    np.testing.assert_allclose(holm_adjust([0.04, 0.01, 0.03]), [0.06, 0.03, 0.06])
    np.testing.assert_allclose(holm_adjust([0.8, 0.9]), [1, 1])


def test_sparse_table_uses_reproducible_simulation():
    first = independence_test([[1, 8], [7, 2]], seed=42, resamples=999)
    second = independence_test([[1, 8], [7, 2]], seed=42, resamples=999)
    assert first == second
    assert "Monte Carlo" in first["method"]
    assert first["expected_cells_lt5"] > 0


@pytest.mark.parametrize("table", [[[1, -1], [2, 3]], [[1.5, 2], [3, 4]], [[0, 0], [0, 0]]])
def test_invalid_tables_fail(table):
    with pytest.raises(ValueError):
        independence_test(table)


def test_rate_trend_detects_falling_rate():
    years = np.arange(2016, 2026)
    exposure = np.linspace(1000, 1600, len(years))
    events = np.round(0.4 * exposure * 0.95 ** (years - 2016))
    result = rate_trend_test(events, exposure, years)
    assert result["change_per_year"] == pytest.approx(-0.05, abs=0.005)
    assert result["ci_low"] < result["change_per_year"] < result["ci_high"] < 0
    assert result["p_value"] < 0.001


def test_rate_trend_without_change_is_not_significant():
    years = np.arange(2016, 2026)
    exposure = np.linspace(1000, 1600, len(years))
    # Rate konstant 0,4 mit symmetrischem Rauschen: kein Trend.
    events = np.round(0.4 * exposure) + np.array([5, -5, 3, -3, 0, 0, -3, 3, -5, 5])
    result = rate_trend_test(events, exposure, years)
    assert abs(result["change_per_year"]) < 0.01
    assert result["p_value"] > 0.3
    assert result["dispersion"] < 1  # wird für den Standardfehler auf 1 begrenzt


def test_rate_trend_rejects_invalid_input():
    with pytest.raises(ValueError):
        rate_trend_test([1, 2], [10, 10], [2016, 2017])
    with pytest.raises(ValueError):
        rate_trend_test([1, 2, 3], [10, 0, 10], [2016, 2017, 2018])
