"""Statistische Hilfsfunktionen; Auswertung in den Analyse-Notebooks.

Testimplementierung und Resampling-API:
https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.chi2_contingency.html
Holm: Holm (1979), A Simple Sequentially Rejective Multiple Test Procedure,
Scandinavian Journal of Statistics 6(2), 65–70.
Poisson-Regression mit Offset und Quasi-Poisson-Dispersion (Teil 2, H5):
McCullagh & Nelder (1989), Generalized Linear Models, 2. Aufl., Kap. 6 und 9.
"""

import numpy as np
from scipy.stats import MonteCarloMethod, chi2_contingency
from scipy.stats import t as student_t


def independence_test(table, *, seed=20261013, resamples=99999) -> dict:
    """Pearson-Test; bei kleinen erwarteten Zellen reproduzierbares Monte Carlo.

    Leere Randkategorien werden vor dem Test entfernt. Der p-Wert setzt weiterhin
    ein geeignetes Unabhängigkeitsmodell voraus; Simulation löst keine zeitlichen
    Abhängigkeiten. Cramérs V wird aus derselben Pearson-Statistik berechnet.
    """
    values = np.asarray(table, dtype=float)
    if values.ndim != 2 or not np.isfinite(values).all():
        raise ValueError("Erwartet wird eine endliche zweidimensionale Häufigkeitstabelle")
    if (values < 0).any() or (values != np.floor(values)).any():
        raise ValueError("Häufigkeiten müssen nicht negative ganze Zahlen sein")
    values = values[values.sum(axis=1) > 0][:, values.sum(axis=0) > 0].astype(np.int64)
    if min(values.shape) < 2:
        raise ValueError("Mindestens zwei besetzte Kategorien je Dimension erforderlich")
    result = chi2_contingency(values, correction=False)
    expected = result.expected_freq
    method = "Pearson chi-square (asymptotic)"
    p_value = float(result.pvalue)
    simulated = bool((expected < 5).any())
    if simulated:
        simulation = MonteCarloMethod(
            n_resamples=resamples, batch=1000, rng=np.random.default_rng(seed)
        )
        p_value = float(chi2_contingency(values, correction=False, method=simulation).pvalue)
        method = "Pearson chi-square (Monte Carlo, fixed margins)"
    n = int(values.sum())
    return {
        "n": n,
        "chi2": float(result.statistic),
        "df": int(result.dof),
        "p_value": p_value,
        "cramers_v": float(np.sqrt(result.statistic / (n * (min(values.shape) - 1)))),
        "expected_min": float(expected.min()),
        "expected_cells_lt5": int((expected < 5).sum()),
        "method": method,
        "seed": seed if simulated else None,
        "resamples": resamples if simulated else None,
        "expected_counts": expected.tolist(),
    }


def holm_adjust(p_values) -> np.ndarray:
    """Holm-Korrektur: sortieren, mit m-rang multiplizieren, kumulatives Maximum."""
    values = np.asarray(p_values, dtype=float)
    if values.ndim != 1 or not np.isfinite(values).all() or ((values < 0) | (values > 1)).any():
        raise ValueError("p-Werte müssen ein endlicher Vektor im Bereich 0–1 sein")
    order = np.argsort(values, kind="stable")
    corrected = np.minimum(1, np.maximum.accumulate(values[order] * np.arange(len(values), 0, -1)))
    output = np.empty_like(values)
    output[order] = corrected
    return output


def rate_trend_test(events, exposure, years, *, alternative="less") -> dict:
    """Trend einer Rate (Ereignisse je Exposition) über die Jahre testen.

    Modell: log E[Ereignisse_t] = log(Exposition_t) + a + b · t (Poisson-Regression mit
    Offset). H0: b = 0, die Rate ist konstant. alternative="less" prüft einseitig, ob die
    Rate sinkt. Jahreszahlen streuen meist stärker als Poisson; die Standardfehler werden
    deshalb mit der Pearson-Dispersion skaliert (Quasi-Poisson, nie unter 1), und Test und
    Intervall verwenden die t-Verteilung mit n − 2 Freiheitsgraden. Die Exposition gilt
    als bekannt; ihre eigene Messunsicherheit ist nicht enthalten.
    """
    y = np.asarray(events, dtype=float)
    volume = np.asarray(exposure, dtype=float)
    year = np.asarray(years, dtype=float)
    if not (y.ndim == volume.ndim == year.ndim == 1 and len(y) == len(volume) == len(year)):
        raise ValueError("Ereignisse, Exposition und Jahre brauchen dieselbe Länge")
    valid_volume = np.isfinite(volume).all() and (volume > 0).all()
    if len(y) < 3 or (y < 0).any() or (y != np.floor(y)).any() or not valid_volume:
        raise ValueError("Mindestens drei Jahre, ganze Ereignisse ≥ 0 und Exposition > 0")
    offset = np.log(volume)
    if alternative not in {"less", "greater", "two-sided"}:
        raise ValueError("alternative muss less, greater oder two-sided sein")

    x = np.column_stack([np.ones_like(year), year - year[0]])
    beta = np.array([np.log(y.sum() / np.exp(offset).sum()), 0.0])
    for _ in range(100):  # IRLS (iterativ gewichtete kleinste Quadrate)
        mu = np.exp(x @ beta + offset)
        step = np.linalg.solve(x.T @ (mu[:, None] * x), x.T @ (y - mu))
        beta = beta + step
        if np.abs(step).max() < 1e-10:
            break
    mu = np.exp(x @ beta + offset)
    df = len(y) - 2
    dispersion = float(((y - mu) ** 2 / mu).sum() / df)
    se = float(np.sqrt(np.linalg.inv(x.T @ (mu[:, None] * x))[1, 1] * max(dispersion, 1.0)))
    statistic = float(beta[1] / se)
    p_value = {
        "less": student_t.cdf(statistic, df),
        "greater": student_t.sf(statistic, df),
        "two-sided": 2 * student_t.sf(abs(statistic), df),
    }[alternative]
    margin = student_t.ppf(0.975, df) * se
    span = year[-1] - year[0]
    return {
        "years": f"{int(year[0])}–{int(year[-1])}",
        "n_years": len(y),
        "events": int(y.sum()),
        "change_per_year": float(np.expm1(beta[1])),
        "ci_low": float(np.expm1(beta[1] - margin)),
        "ci_high": float(np.expm1(beta[1] + margin)),
        "change_over_period": float(np.expm1(beta[1] * span)),
        "t": statistic,
        "df": df,
        "p_value": float(p_value),
        "alternative": alternative,
        "dispersion": dispersion,
        "method": "Poisson-Regression mit Offset, Quasi-Poisson-Standardfehler",
    }
