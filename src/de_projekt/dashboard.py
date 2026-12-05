"""Streamlit-Dashboard auf serving.sqlite.

Start: streamlit run src/de_projekt/dashboard.py
Das Dashboard liest ausschliesslich die Serving-Datenbank, nie Roh- oder Release-Daten.
"""

from datetime import date

import pandas as pd
import streamlit as st

from de_projekt import config, counts, serving

DAY_TYPES = {0: "Werktag", 1: "Wochenende"}
st.set_page_config(page_title="Verkehrsunfälle Zürich", layout="wide")


@st.cache_data
def load(path: str, modified: float) -> dict[str, pd.DataFrame]:
    # modified gehört zum Cache-Schlüssel: Ein neuer Serving-Lauf wird sofort sichtbar.
    return serving.read(path)


path = config.PROCESSED_DIR / serving.SERVING_FILENAME
tables = load(str(path), path.stat().st_mtime)
stand = dict(tables["datenstand"].itertuples(index=False))

st.title("Verkehrsunfälle Stadt Zürich")
st.info(
    f"**Datenstand** · Unfälle: Release `{stand['release_id']}`, Daten bis "
    f"{stand['accidents_until']} · Live-Zählungen bis {stand['counts_until'].replace('T', ' ')} "
    f"Uhr · Serving erstellt {stand['built_at'][:16].replace('T', ' ')} UTC"
)
age = (date.today() - date.fromisoformat(stand["counts_until"][:10])).days
if age > counts.MAX_AGE_DAYS:
    st.warning(f"Die Zähldaten sind {age} Tage alt; die Lage zeigt den letzten geladenen Stand.")

lage_tab, sites_tab, time_tab, trend_tab = st.tabs(
    ["Aktuelle Lage", "Zählorte", "Tageszeit", "Entwicklung und Vergleichbarkeit"]
)

with lage_tab:
    st.subheader(
        f"Velo-Unfälle, erwartet aus dem gezählten Verkehr ({stand['lage_from']} bis "
        f"{stand['lage_until']})"
    )
    now, before = float(stand["lage_expected"]), float(stand["lage_expected_previous_year"])
    left, right = st.columns(2)
    left.metric(
        "Erwartet, letzte 7 Tage",
        f"{now:.1f}",
        f"{now / before - 1:+.0%} zum Vorjahr",
        delta_color="inverse",
    )
    right.metric("Gleiche Wochentage im Vorjahr", f"{before:.1f}")
    daily = tables["lage_daily"].set_index("day")
    st.bar_chart(
        daily.rename(columns={"expected": "aktuell", "expected_previous_year": "Vorjahr"}),
        stack=False,
    )
    st.caption(
        f"Rate aus den Unfalljahren {stand['lage_rate_years']} je Stunde und Tagestyp, "
        "multipliziert mit dem aktuell gezählten Veloverkehr. Einschätzung, keine Beobachtung."
    )
    test = tables["lage_backtest"]
    error = test["expected"].sum() / test["actual"].sum() - 1
    st.subheader(f"Rückwärtstest {int(test['year'].iloc[0])}: erwartet gegen tatsächlich")
    st.line_chart(
        test.set_index("month")[["expected", "actual"]].rename(
            columns={"expected": "erwartet", "actual": "tatsächlich"}
        )
    )
    st.caption(
        f"Abweichung über das Jahr {error:+.0%}. Das Risiko je Velo sinkt seit Jahren; "
        "die Rate aus den drei Vorjahren überschätzt deshalb. Mit jeder neuen Jahreslieferung "
        "wiederholt die Pipeline diesen Test."
    )

with sites_tab:
    st.subheader("Velo-Unfälle je Million gezählter Velos im Umkreis von 200 m")
    risk = tables["site_risk"]
    # Punktgrösse in Metern, proportional zum Risiko je Velo.
    st.map(
        risk.assign(size=risk["accidents_per_million"] * 8),
        latitude="lat",
        longitude="lon",
        size="size",
    )
    st.dataframe(
        risk.drop(columns=["lat", "lon"]),
        hide_index=True,
        column_config={
            "site_ids": "Zählstellen",
            "active_months": "Monate",
            "accidents": "Unfälle",
            "velos_million": "Velos (Mio.)",
            "accidents_per_million": "je Mio. Velos",
        },
    )
    st.caption(
        "Nur Monate mit vollständiger Zählung; Unfälle im Umkreis müssen nicht auf der "
        "gezählten Strecke liegen."
    )

with time_tab:
    group = st.radio("Schwere", ["Personenschaden", "Sachschaden"], horizontal=True)
    hours = tables["accidents_by_hour"].query("severity_group == @group")
    shares = hours.assign(
        share=hours["accidents"] / hours.groupby("is_weekend")["accidents"].transform("sum"),
        Tag=hours["is_weekend"].map(DAY_TYPES),
    )
    st.subheader(f"Anteil der Unfälle je Stunde ({group}, ab {serving.AFTER[0]})")
    st.line_chart(shares.pivot(index="hour", columns="Tag", values="share"))
    st.subheader("Velo: Unfallanteil im Verhältnis zum Verkehrsanteil")
    relative = tables["velo_risk_by_hour"].assign(Tag=lambda f: f["is_weekend"].map(DAY_TYPES))
    st.line_chart(relative.pivot(index="hour", columns="Tag", values="relative_risk"))
    st.caption("Über 1: mehr Velo-Unfälle, als es dem Anteil am gezählten Verkehr entspricht.")

with trend_tab:
    rules = tables["comparability"]
    start = rules.query("AccidentType == 'alle'").set_index("severity_group")["comparable_from"]
    years = tables["accidents_by_year"]
    comparable = years[years["year"] >= years["severity_group"].map(start)]
    st.subheader("Unfälle pro Jahr, nur vergleichbare Jahre")
    # Jahre als Text, sonst formatiert die Achse sie als Tausenderzahl.
    st.line_chart(
        comparable.astype({"year": str}).pivot(
            index="year", columns="severity_group", values="accidents"
        )
    )
    st.subheader(f"Velo: Index {serving.AFTER[0]} = 100")
    st.line_chart(
        tables["velo_risk_by_year"]
        .astype({"year": str})
        .set_index("year")[["accident_index", "traffic_index", "risk_index"]]
        .rename(
            columns={
                "accident_index": "Velo-Unfälle",
                "traffic_index": "gezählter Veloverkehr",
                "risk_index": "Unfälle je Verkehr",
            }
        )
    )
    st.subheader("Vergleichbarkeit über den Erfassungswechsel 2015")
    st.dataframe(rules, hide_index=True)
