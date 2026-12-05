"""Statischer Bericht aus serving.sqlite: eine HTML-Datei ohne Server und ohne Rohdaten.

Jede Seite beginnt mit dem Datenstand, damit Nutzende wissen, auf welchem Release und
welchem Zählstand eine Aussage beruht.
"""

import argparse
import html
import io
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

from de_projekt import config, serving

REPORT_FILENAME = "dashboard.html"
COLORS = {"Personenschaden": "#087E83", "Sachschaden": "#C56A35", "neutral": "#536773"}
DAY_TYPES = {0: "Werktag", 1: "Wochenende"}
USERS = """<p><b>Dienstabteilung Verkehr</b>: Wo und wann lohnt sich Velo-Infrastruktur?
Dafür zählt das Unfallrisiko je gefahrenem Velo, nicht die reine Unfallzahl.<br>
<b>Stadtpolizei</b>: Zu welchen Tageszeiten sind Kontrollen und Prävention am wirksamsten?
Dafür zählt die zeitliche Verteilung nach Schwere.</p>"""


def svg(figure) -> str:
    buffer = io.StringIO()
    figure.savefig(buffer, format="svg", bbox_inches="tight")
    plt.close(figure)
    return buffer.getvalue()[buffer.getvalue().index("<svg") :]


def chart_years(tables) -> str:
    """Nicht vergleichbare Jahre gestrichelt statt weggelassen: der Bruch bleibt sichtbar."""
    rules = tables["comparability"].query("AccidentType == 'alle'").set_index("severity_group")
    figure, axis = plt.subplots(figsize=(7, 3.2))
    for group, data in tables["accidents_by_year"].groupby("severity_group"):
        start = rules.loc[group, "comparable_from"]
        color = COLORS[group]
        axis.plot(data["year"], data["accidents"], color=color, linestyle=":", alpha=0.6)
        valid = data[data["year"] >= start]
        axis.plot(valid["year"], valid["accidents"], color=color, marker="o", label=group)
    axis.axvline(2015, color=COLORS["neutral"], linewidth=0.8)
    axis.set(ylabel="Unfälle pro Jahr", ylim=(0, None))
    axis.legend(frameon=False, loc="center right")
    return svg(figure)


def chart_hours(tables, group: str) -> str:
    data = tables["accidents_by_hour"].query("severity_group == @group")
    figure, axis = plt.subplots(figsize=(7, 3))
    for weekend, part in data.groupby("is_weekend"):
        share = 100 * part["accidents"] / part["accidents"].sum()
        axis.plot(part["hour"], share, marker="o", label=DAY_TYPES[weekend])
    axis.set(xlabel="Stunde", ylabel="Anteil in %", xticks=range(0, 24, 3))
    axis.legend(frameon=False)
    return svg(figure)


def chart_velo_years(tables) -> str:
    data = tables["velo_risk_by_year"]
    figure, axis = plt.subplots(figsize=(7, 3))
    labels = {
        "accident_index": "Velo-Unfälle",
        "traffic_index": "gezählter Veloverkehr",
        "risk_index": "Unfälle je Verkehr",
    }
    for column, label in labels.items():
        axis.plot(data["year"], data[column], marker="o", label=label)
    axis.axhline(100, color=COLORS["neutral"], linewidth=0.8)
    axis.set(ylabel=f"Index ({serving.AFTER[0]} = 100)")
    axis.legend(frameon=False)
    return svg(figure)


def chart_velo_hours(tables) -> str:
    data = tables["velo_risk_by_hour"]
    figure, axis = plt.subplots(figsize=(7, 3))
    for weekend, part in data.groupby("is_weekend"):
        axis.plot(part["hour"], part["relative_risk"], marker="o", label=DAY_TYPES[weekend])
    axis.axhline(1, color=COLORS["neutral"], linewidth=0.8)
    axis.set(xlabel="Stunde", ylabel="Unfallanteil / Verkehrsanteil", xticks=range(0, 24, 3))
    axis.legend(frameon=False)
    return svg(figure)


LABELS = {
    "severity_group": "Schwere",
    "AccidentType": "Unfalltyp",
    "before": f"{serving.BEFORE[0]}–{serving.BEFORE[1]}",
    "after": f"{serving.AFTER[0]}–{serving.AFTER[1]}",
    "rate_ratio": "Verhältnis",
    "ci_low": "95%-KI unten",
    "ci_high": "95%-KI oben",
    "comparable_from": "vergleichbar ab",
    "reason": "Begründung",
}


def table(frame) -> str:
    return frame.rename(columns=LABELS).to_html(index=False, border=0, classes="table")


def render(tables: dict) -> str:
    stand = dict(tables["datenstand"].itertuples(index=False))
    rules = tables["comparability"]
    flagged = rules.query("severity_group == 'Personenschaden' and comparable_from > 2011")
    banner = (
        f"<b>Datenstand</b> Unfälle: Release <code>{html.escape(stand['release_id'])}</code>, "
        f"Daten bis {stand['accidents_until']}, bezogen {stand['accidents_retrieved_at'][:10]} · "
        f"Live-Zählungen bis {stand['counts_until'].replace('T', ' ')} Uhr, "
        f"geladen {stand['counts_loaded_at'][:16].replace('T', ' ')} UTC · "
        f"Bericht erstellt {stand['built_at'][:16].replace('T', ' ')} UTC"
    )
    sections = [
        ("Wer nutzt diesen Bericht?", USERS),
        (
            "Entwicklung nach Schwere",
            chart_years(tables)
            + "<p>Gestrichelt: wegen des Erfassungswechsels 2015 nicht mit späteren Jahren "
            "vergleichbar. Sachschaden erst ab 2016 vergleichen.</p>",
        ),
        ("Tagesverlauf Personenschaden (ab 2016)", chart_hours(tables, "Personenschaden")),
        ("Tagesverlauf Sachschaden (ab 2016)", chart_hours(tables, "Sachschaden")),
        (
            "Velo: Unfälle im Verhältnis zum Verkehr",
            chart_velo_years(tables)
            + "<p>Personenschaden mit Velobeteiligung, bezogen auf die mittlere Tagesmenge je "
            "automatischer Zählstelle. Die Zählstellen decken nicht das ganze Stadtgebiet ab.</p>",
        ),
        (
            "Velo: relatives Risiko nach Stunde",
            chart_velo_hours(tables)
            + "<p>Über 1: In dieser Stunde passieren mehr Velo-Unfälle, als es dem Anteil am "
            "gezählten Veloverkehr entspricht.</p>",
        ),
        (
            "Vergleichbarkeit über den Erfassungswechsel 2015",
            table(rules.query("AccidentType == 'alle'"))
            + "<p>Personenschaden-Unfalltypen mit Niveausprung (erst ab 2016 vergleichen):</p>"
            + table(flagged),
        ),
    ]
    body = "".join(f"<h2>{title}</h2>{content}" for title, content in sections)
    return f"""<!DOCTYPE html>
<html lang="de"><head><meta charset="utf-8"><title>Verkehrsunfälle Zürich</title>
<style>
body {{ font-family: Aptos, Segoe UI, sans-serif; max-width: 860px; margin: 2em auto;
       color: #102C3B; padding: 0 1em; }}
.banner {{ background: #E3EFED; border-left: 4px solid #087E83; padding: .7em 1em; }}
.table {{ border-collapse: collapse; font-size: .85em; }}
.table td, .table th {{ padding: .2em .6em; border-bottom: 1px solid #CFD9DD; }}
svg {{ max-width: 100%; height: auto; }}
</style></head><body>
<h1>Verkehrsunfälle Stadt Zürich</h1>
<div class="banner">{banner}</div>
{body}
</body></html>
"""


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=config.PROCESSED_DIR / REPORT_FILENAME)
    args = parser.parse_args()
    args.output.write_text(render(serving.read()), encoding="utf-8")
    print(args.output)


if __name__ == "__main__":
    main()
