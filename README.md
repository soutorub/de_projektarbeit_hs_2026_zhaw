# Verkehrsunfälle in der Stadt Zürich

Projektarbeit Teil 1 und 2 · Data Engineering, ZHAW HS26
Ruben Souto, Issa Fawaz und Drin Muslija

Wir verarbeiten **70’767 Unfälle von 2011–2025** aus dem Open-Data-Katalog der
Stadt Zürich und verbinden sie mit den **täglich aktualisierten automatischen
Velo- und Fusszählungen**. Teil 1 umfasst Beschaffung, Aufbereitung,
SQLite-Speicherung und erste Analysen. Teil 2 macht daraus einen betreibbaren
Datenfluss: Qualitäts-Gates und Releases für die jährliche Unfalllieferung,
inkrementelle Live-Ingestion der Zählungen, eine **Verknüpfung beider Quellen**
(tägliche Lageeinschätzung und Risiko je Zählort) und ein Streamlit-Dashboard,
das jede Aussage mit ihrem Datenstand ausweist.

## Anwendungsfall und Nutzende

| Nutzende | Entscheidung | Benötigte Information | Serving-Tabelle |
|---|---|---|---|
| Dienstabteilung Verkehr (Planung) | Wo setzen wir bei Velo-Infrastruktur Prioritäten? | Velo-Unfälle **je gezähltem Velo**, nach Jahr, Stunde und Zählort | `velo_risk_by_year`, `velo_risk_by_hour`, `site_risk` |
| Stadtpolizei (Prävention, Kontrollen) | Wann setzen wir Kontrollen und Kampagnen ein, auch diese Woche? | Zeitliche Verteilung nach Schwere; aus dem aktuellen Verkehr erwartete Velo-Unfälle | `accidents_by_hour`, `lage_daily` |
| Beide, sowie Medien und Politik | Welche Jahresvergleiche sind zulässig? | Entwicklung nach Schwere mit Vergleichbarkeitsregel um 2015 | `accidents_by_year`, `comparability` |
| Alle | Auf welchem Stand beruht eine Zahl? | Release der Unfalldaten, Zählstand, Erstellzeit | `datenstand` |

Ausgeliefert wird ein [Streamlit-Dashboard](src/de_projekt/dashboard.py) mit
den Bereichen Aktuelle Lage, Zählorte (Karte), Tageszeit sowie Entwicklung und
Vergleichbarkeit. Dazu kommt die Datenbank
[serving.sqlite](data/processed/serving.sqlite) für eigene Abfragen. Das Dashboard
liest nur diese Datenbank, nie Roh- oder Release-Daten.

## Unterlagen und Projektstruktur

- **[Präsentation Teil 1](presentations/teil1_verkehrsunfaelle_zuerich.pptx):**
  15 Hauptfolien und vier Reservefolien für die Diskussion.
- **[Präsentation Teil 2](presentations/teil2_verkehrsunfaelle_zuerich.pptx)**
  ([PDF](presentations/teil2_verkehrsunfaelle_zuerich.pdf)): 18 Folien, kurzer
  Rückblick, Feedback und Data-Engineering-Entscheide; Sprechernotizen enthalten.
- **[Dashboard](src/de_projekt/dashboard.py)** (Start siehe Reproduktion) und
  **[Release-Historie](data/processed/releases.csv)** (Teil 2).
- **[Datenprofil](notebooks/01_datenprofil.ipynb):** ausgeführte Prüfung der Rohdaten.
- **[Analyse](notebooks/02_analyse.ipynb):** SQL-Abfragen, Diagramme, Hypothesentests
  und Antworten auf die Forschungsfragen; ebenfalls ausgeführt.
- **[Hypothesen Teil 2](notebooks/03_hypothesen_teil2.ipynb):** H4 und H5 auf der
  Serving-DB, ausgeführt; Ergebnis in
  [hypothesis_tests_h5.csv](data/processed/hypothesis_tests_h5.csv).
- **[SQLite-Datenbank](data/processed/accidents.sqlite)** und
  **[SQL-Schema](src/de_projekt/schema.sql)**.

| Verzeichnis | Inhalt |
|---|---|
| `data/raw/` | Original-CSV, Katalogbeschreibung und Herkunftsmetadaten |
| `data/processed/` | Bereinigte CSV, Unfall-Release (SQLite), Gate-Ergebnisse, Release-Historie und Serving-DB; die Zähl-DB wird lokal erzeugt |
| `src/de_projekt/` | Ingestion, Transformation, Quality-Gates, Storage, Live-Zählungen, Verknüpfung (`lage.py`), Serving, Dashboard, Pipeline, Statistik und Benchmark |
| `notebooks/` | Datenprofil und Analyse mit gespeicherten Ausgaben |
| `presentations/` | Editierbare Präsentation und aus dem Analyse-Notebook erzeugte Abbildungen |
| `tests/` | Automatisierte Prüfungen der Verarbeitung und Statistik |

## Fragestellungen und Methoden

Eine Zeile entspricht einem **Unfall**, nicht einer Person oder einer Fahrt.
Die Ergebnisse beschreiben den registrierten Bestand. Sie können weitere
Untersuchungen zur Verkehrssicherheit begründen, erlauben aber keine Aussage
zum individuellen Risiko einer Verkehrsart.

| Forschungsfrage | Auswertung |
|---|---|
| **F1:** Wie unterscheiden sich registrierte Unfälle nach Tageszeit und Wochentag? | Stunden- und Wochentagsverteilungen; H1 |
| **F2:** Hängt bei **Personenschadenunfällen** die Beteiligung von Fussgängern, Velos bzw. Motorrädern mit der Unfallschwere zusammen? | Drei Beteiligungsvergleiche und Schwereanteile; H2 |
| **F3:** Wie haben sich Anzahl und Zusammensetzung der Unfälle über die Jahre verändert? | Deskriptive Jahresreihen sowie Schwere- und Beteiligungsanteile |

**H1:** Unter H0 ist die Stundenverteilung an Werktagen und Wochenenden gleich;
die Alternative lautet, dass sie sich unterscheidet. Die Tabelle vergleicht
Montag–Freitag und Samstag/Sonntag über 24 Stunden. Für die Darstellung werden
Anteile innerhalb jeder Gruppe verwendet. Feiertage werden nicht separat erfasst.

**H2:** Unter H0 sind das jeweilige Beteiligungsmerkmal und die Unfallschwere
unabhängig; die Alternative erwartet einen Zusammenhang. Je Merkmal wird
beteiligt/nicht beteiligt mit leicht/schwer/tödlich verglichen. Ein Unfall kann
mehrere Beteiligungsmerkmale besitzen, zählt aber innerhalb jedes Tests einmal.

Wir verwenden den Pearson-Chi-Quadrat-Test ohne Kontinuitätskorrektur bei
α = 0,05. Die drei H2-p-Werte werden gemeinsam nach Holm korrigiert; H1 ist
eine separate Testfamilie. Fallzahlen, erwartete Häufigkeiten und Cramérs V
ergänzen die p-Werte. Alle erwarteten Zellen liegen im aktuellen Bestand über 5;
die implementierte Monte-Carlo-Alternative wurde deshalb nicht benötigt.
Zeitliche Unabhängigkeit bleibt eine Modellannahme. Jahreskontrollen sind
deskriptiv und keine um weitere Einflussgrössen bereinigten Tests.

### Teil 2: Aufbereitungsentscheide prüfen

Teil 2 prüft keine weiteren Zusammenhänge, sondern Entscheide der Aufbereitung,
auf denen die Serving-Tabellen beruhen.

| Forschungsfrage | Hypothese und Prüfung | Entscheid im Code |
|---|---|---|
| **F4:** Welche Unfallkategorien sind über den Erfassungswechsel 2015 vergleichbar? | **H4:** Der Wechsel verändert nur das Niveau der Sachschäden. Ratenverhältnis 2016–2019 zu 2011–2014 je Schwere und Unfalltyp mit 95%-Intervall; als stabil gilt ein Intervall, das 0,8–1,25 berührt | `serving.comparability()`: Sachschaden erst ab 2016, Personenschaden ab 2011, Typen mit Niveausprung ab 2016 |
| **F5:** Verändert der Bezug auf den gezählten Veloverkehr die Aussage zur Velo-Unfallentwicklung? | **H5:** Velo-Unfälle mit Personenschaden wachsen langsamer als der gezählte Veloverkehr. H0: Die Rate je gezähltem Velo ist 2016–2025 konstant; H1 (einseitig): sie sinkt. Poisson-Trendtest mit Verkehr als Offset, α = 0,05 | `serving.velo_risk()`: nur vollständig gezählte Stunden und Tage, Beteiligung nur bei Personenschaden; Test in `analysis.rate_trend_test()` |

Die Fenster liegen vor Corona und lassen das Übergangsjahr 2015 aus. Die
Schwelle 0,8–1,25 ist eine Projektentscheidung: Sie erlaubt normale
Entwicklung, aber keinen Sprung wie bei einer Definitionsänderung.

Für H5 regressiert der Test die jährlichen Velo-Unfälle auf das Jahr, mit dem
gezählten Verkehr (Velos je Zählstelle und vollständig gezähltem Tag) als Offset.
Die Jahreszahlen streuen rund viermal stärker, als ein Poisson-Modell erwartet.
Die Standardfehler werden deshalb mit der Pearson-Dispersion skaliert
(Quasi-Poisson), und Test und Intervall verwenden die t-Verteilung mit n − 2
Freiheitsgraden. Ein Trend über alle Jahre hängt weniger von zwei einzelnen
Endjahren ab als der Indexvergleich 2016 → 2025. Als Sensitivitätsprüfung läuft
derselbe Test ab 2011, als nur 11–21 Zählstellen aktiv waren.

## Datenquelle und Aussagegrenzen

Quelle: [Open Data Zürich – Verkehrsunfälle seit 2011](https://data.stadt-zuerich.ch/dataset/sid_dav_strassenverkehrsunfallorte).
Datenowner: Dienstabteilung Verkehr; Datenlieferant und Quellenangabe:
**Bundesamt für Strassen ASTRA**. Lizenz laut gespeichertem Katalog:
Creative Commons Attribution.

Unser Snapshot wurde am **13. Oktober 2026** bezogen: 70’767 eindeutige Unfall-IDs,
36 Spalten. Enthalten sind Jahr, Monat, Wochentag, Stunde, Unfallart, Schwere,
Strassenart, Beteiligungsmerkmale und LV95-Koordinaten. Ein exaktes Datum fehlt.
Velobeteiligung umfasst laut Katalog auch E-Bikes. Die Quelle wird jährlich
aktualisiert. URLs, Abrufzeit und SHA-256-Prüfsumme stehen in
[source_metadata.json](data/raw/source_metadata.json); die Katalogbeschreibung
liegt in [catalog_metadata.json](data/raw/catalog_metadata.json).

**Live-Ergänzung:** [Daten der automatischen Fussgänger- und Velozählung](https://data.stadt-zuerich.ch/dataset/ted_taz_verkehrszaehlungen_werte_fussgaenger_velo),
Viertelstundenwerte je Zählstelle seit 2009, eine CSV pro Jahr, täglich
aktualisiert, Lizenz CC0. Wir laden ab 2011 (Beginn der Unfalldaten); Stand
beim letzten Lauf: 03.12.2026, 23 Uhr. Die Rohdateien (rund 700 MB) werden nicht
versioniert, weil sie jederzeit neu ladbar sind; Prüfsumme und Zeilenzahl jeder
geladenen Datei stehen im Ladeprotokoll `count_files`.

- **Erfassungswechsel:** Seit Juli 2015 werden auch polizeilich registrierte
  Bagatellunfälle als Sachschäden gemeldet. Gesamtzahlen vor und nach diesem
  Zeitpunkt sind eingeschränkt vergleichbar.
- **Beteiligungsdefinition:** Der Katalog bezieht die Beteiligungsmerkmale auf
  Personenschäden. Der Snapshot enthält auch positive Sachschadenangaben:
  Fussgänger 169, Velo 1’612, Motorrad 1’777. Die Ursache ist ungeklärt. Wir
  erhalten die Werte und begrenzen F2/H2 auf Personenschadenunfälle.
- **Grenzen:** Nicht registrierte Unfälle fehlen. Ein Risiko pro Fahrt oder
  Kilometer gibt es auch mit den Zählungen nicht, nur einen Bezug auf die
  gezählte Menge an wenigen Standorten. Wetter und Infrastruktur sind nicht
  kontrolliert; Zusammenhänge belegen keine Ursache. Der Schweregrad gehört zum
  gesamten Unfall und identifiziert nicht die verletzte Person.

## Data-Engineering-Lebenszyklus

Zwei Quellen mit unterschiedlichem Takt laufen getrennt ein und treffen sich
erst im Serving. So blockiert eine verspätete Zählung nie den Unfall-Release
und umgekehrt.

```mermaid
flowchart LR
    subgraph jahr [Unfälle · jährlich]
        U[ASTRA → Open Data Zürich] --> UI[Ingestion: Snapshot + Prüfsumme]
        UI --> UT[Transformation]
        UT --> G{Quality-Gates}
        G -- bestanden --> R[(accidents.sqlite<br/>Release)]
        G -- nicht bestanden --> X[alter Release bleibt]
    end
    subgraph tag [Zählungen · täglich]
        Z[Zählstellen → Open Data Zürich] --> ZI[Ingestion: Jahresdateien]
        ZI --> ZU[Upsert je Jahr]
        ZU --> C[(counts.sqlite<br/>Wasserstand)]
    end
    R --> S[(serving.sqlite<br/>+ Datenstand)]
    C --> S
    S --> B[Streamlit-Dashboard]
```

| Phase | Unfälle (Teil 1, erweitert) | Zählungen (Teil 2) |
|---|---|---|
| Generation | Polizeiliche Erfassung, Meldung an ASTRA | Automatische Zählstellen, Viertelstundenwerte |
| Ingestion | Vollständiger Snapshot, Prüfsumme, Metadaten | Katalog lesen, neue Jahresdateien finden, Prüfsumme gegen letzten Lauf |
| Storage | Unveränderter Raw-Snapshot; Release-DB wird atomar ersetzt | Stundenwerte je Zählstelle, inkrementell; Ladeprotokoll `count_files` |
| Transformation | Typisierung, Features, Gates gegen Vorgänger-Release | Stundenaggregation, Prüfung von Raster, Jahr und Werten |
| Serving | Verknüpfung beider Quellen in `serving.sqlite`; Vergleichbarkeitsregel, Exposition, Lage, Zählorte; Streamlit-Dashboard | (gemeinsam) |

**Unterströmungen** (nach Reis & Housley) und wo sie im Projekt umgesetzt sind:

| Unterströmung | Umsetzung | Beleg |
|---|---|---|
| Sicherheit | Nur öffentliche Daten (CC BY, CC0), keine Zugangsdaten im Repository; Serving und Dashboard öffnen die Datenbanken nur lesend | `.gitignore`, `serving.read()` (`mode=ro`) |
| Data Management | Herkunft je Quelle mit Prüfsumme, Abrufzeit und Katalog; Release-Kennung und Release-Historie; Lizenz und Quellenangabe | `source_metadata.json`, `releases.csv`, Ladeprotokoll `count_files` |
| DataOps | Fünf Quality-Gates vor jedem Release, Frische-Prüfung der Zählungen, 70 automatische Tests, Exit-Codes für Fehler (1) und veraltete Daten (2) | `quality.py`, `quality_gates.json`, `tests/` |
| Datenarchitektur | Zwei Quellen mit eigenem Takt, getrennt bis zum Serving; Schichten Raw → Release → Serving → Dashboard; Austausch jeder Datenbank als atomarer Dateitausch | Diagramm oben, `storage.py`, `serving.py` |
| Orchestrierung | `pipeline.py` steuert Jahreslieferung und täglichen Lauf (`--daily`) in fester Reihenfolge; ausgelegt für einen Scheduler (Cron, Windows-Aufgabenplanung), der die Exit-Codes auswertet | `pipeline.py` |
| Software Engineering | Paket mit einem Modul je Phase, Lockfile, Ruff, Tests je Modul; Quellen und Vorlagen als Kommentar im Code | `pyproject.toml`, `requirements-lock.txt`, `src/de_projekt/` |

Der Scheduler ist beschrieben, aber nicht als Dienst eingerichtet: Der Prototyp
läuft lokal, und der tägliche Lauf wird von Hand oder per lokaler Aufgabe gestartet.

## Speicherwahl und erste Aufbereitung

| Option | Entscheidung |
|---|---|
| CSV | Originalformat und bereinigter Export; einfach austauschbar, aber ohne Datenbank-Constraints |
| **SQLite** | Gewählt für lokale SQL-Analysen: Primärschlüssel, CHECK-Regeln und Transaktionen ohne Datenbankserver |
| PostgreSQL | Alternative für zentralen Mehrnutzerbetrieb mit vielen Schreibzugriffen; aktuell kein entsprechender Bedarf |

**Warum SQLite – und was im Stadtbetrieb anders wäre.** Pro Datenbank schreibt
genau ein Prozess (die Pipeline), gelesen wird von wenigen Stellen, die Datenmengen
sind klein (Release 15 MB, Zählungen 150 MB mit 3,9 Mio. Zeilen, Serving unter
1 MB) und alles muss ohne Server reproduzierbar sein. Dafür ist SQLite gebaut:
Transaktionen, `STRICT`, `CHECK`, `UPSERT`, und ein neuer Release ersetzt die
Datei atomar, ohne Lesende zu blockieren. Würde die Stadt das Projekt betreiben,
käme **PostgreSQL mit PostGIS** zum Einsatz: Rollen und Rechte, Zugriff übers
Netz, mehrere schreibende Systeme, Backups und Ausfallsicherheit, und räumliche
Abfragen (Umkreis, Stadtgrenze) direkt in SQL statt in Python. Für sehr viel mehr
Zähldaten wäre DuckDB (spaltenorientiert) eine leichte Zwischenstufe. Die
Schichten Raw → Release → Serving → Dashboard und die Serving-Tabellen bleiben
gleich; anzupassen wären vor allem `storage.py`, `counts.py` und das
SQLite-spezifische SQL (`STRICT`, `GLOB`, `strftime`).

Die festen Attribute und die eindeutige Unfall-ID passen zur relationalen
Speicherung. Eine Unfalltabelle genügt für diese Fragen. `pipeline_metadata`
speichert Herkunft, Prüfsummen und Versionen. Jede Person verwendet eine lokale
Kopie. Die Datei ist keine gleichzeitig über ein Netzlaufwerk bearbeitete Datenbank.

Das Datenprofil zeigt keine leeren Felder, geprüften NA-Marker, Rand-Leerzeichen
oder Duplikate. Die Zeitwerte sind gültig und alle 180 Jahr-Monat-Kombinationen
vertreten; dies beweist keine vollständige Erfassung aller Tage. 803 Unfälle
haben mehrere Beteiligungsmerkmale. Koordinaten werden numerisch und seit
Teil 2 gegen ein Rechteck um das Stadtgebiet geprüft, nicht gegen die genaue
Stadtgrenze.

Die Transformation übernimmt **19 Originalfelder und ergänzt 3 Features**.
Keine Zeile wird gelöscht und kein Wert imputiert. Alle Originalspalten bleiben
im Raw erhalten. Textcodes behalten führende Nullen; Beteiligung wird als 0/1
gespeichert. Fehlende Werte bleiben unbekannt, ungültige Werte führen zum Abbruch.

| Feature | Regel und Verwendung |
|---|---|
| `is_weekend` | Samstag/Sonntag = 1; Gruppierung für H1 |
| `time_period` | Vier Sechs-Stunden-Blöcke; ergänzende Gruppierung, H1 verwendet die genaue Stunde |
| `vulnerable_road_user` | Projektbezogene Zusammenfassung Fussgänger ODER Velo; kein eigener H2-Test |

Regeln und Änderungen stehen im [Qualitätsbericht](data/processed/quality_report.json).
`storage.py` prüft CSV und Bericht, baut die neue Datenbank temporär und
transaktional auf und vergleicht alle Werte mit der CSV. Erst nach der
Integritätsprüfung ersetzt sie die alte Datei. Neuläufe hängen keine Unfälle an.
CSV und Bericht werden einzeln atomar geschrieben; die Prüfsumme erkennt ein
unpassendes Dateipaar.

## Qualitäts-Gates und Datenstand

Die Transformation prüft einzelne Werte. Vor einer Veröffentlichung prüft
[`quality.py`](src/de_projekt/quality.py) die **Lieferung als Ganzes gegen den
zuletzt veröffentlichten Release**. Schlägt ein Gate fehl, bricht `storage.py`
ab und der bisherige Release bleibt unverändert; das Ergebnis steht trotzdem in
[quality_gates.json](data/processed/quality_gates.json).

| Gate | Regel | Erkennt |
|---|---|---|
| `completeness` | höchstens 1 % fehlend in Jahr, Monat, Schwere, Unfalltyp | abgeschnittene oder leere Spalten |
| `coordinates_in_city` | alle Koordinaten im LV95-Rechteck um Zürich | vertauschte oder falsch projizierte Koordinaten |
| `history_stable` | Jahreszahlen bisheriger Jahre ändern sich höchstens um 1 % | stille Neuerfassung der Vergangenheit |
| `uid_retention` | mindestens 99 % der bisherigen Unfall-IDs bleiben erhalten | neu vergebene Schlüssel, Teilexporte |
| `new_year_complete` | ein neues Jahr folgt direkt, hat 12 Monate und 70–130 % des Vorjahres | unvollständige Jahre, Lücken |

Beim ersten Release sind die Vergleichs-Gates `skipped`. Die Schwellen sind
bewusst streng: ASTRA korrigiert einzelne Fälle nachträglich, aber kein
Gate soll eine Neuerfassung oder ein Teiljahr durchlassen.

**Wie Nutzende den Datenstand erkennen:** Jeder Release erhält eine Kennung
aus letztem Datenmonat und Prüfsumme der Quelle, aktuell
`unfaelle-2025-12-df426e85`. Sie steht in `pipeline_metadata`, wird in
[releases.csv](data/processed/releases.csv) fortgeschrieben (ein identischer
Neuaufbau erzeugt keinen neuen Eintrag) und erscheint zusammen mit dem
Zählstand oben im Dashboard und in der Tabelle `datenstand` der Serving-DB.

## Live-Zählungen inkrementell laden

[`counts.py`](src/de_projekt/counts.py) liest zuerst den Katalog und findet
die Jahresdateien selbst; ein neues Jahr braucht keine Codeänderung.

- **Einfrieren und Abgleichen:** Abgeschlossene Jahre werden einmal geladen.
  Danach wird nur das laufende Jahr (im Januar zusätzlich das Vorjahr) neu
  geholt. Ist die Prüfsumme gleich wie beim letzten Lauf, wird nichts
  geschrieben. Sonst gleicht ein Upsert das Jahr ab: neue Stunden einfügen,
  geänderte aktualisieren, nicht mehr gelieferte löschen. Jedes Jahr ist eine
  Transaktion.
- **Prüfungen:** feste Spaltenliste, Zeitstempel im Viertelstundenraster und im
  Dateijahr, keine negativen oder gebrochenen Werte.
- **Sommerzeit:** Die Quelle liefert Lokalzeit. Bei der Rückstellung kommt
  die Stunde 02 doppelt vor (76 doppelte Viertelstunden 2026); wir summieren sie
  wie die Unfallstunde in Lokalzeit und halten die Abdeckung in `quarters` fest.
  Für Verkehrsanteile zählen nur Stunden mit genau vier Viertelstunden.
- **Frische:** Der Wasserstand ist die letzte geladene Stunde. Ist er älter als
  drei Tage, endet der Lauf mit Exit-Code 2, damit ein Scheduler die verspätete
  Quelle meldet; das Dashboard zeigt dann eine Warnung und den letzten Stand.

Gemessen auf macOS/arm64: Erstladung 2011–2026 mit 3,94 Mio. Stundenwerten in
85 s; ein täglicher Lauf ohne neue Daten inklusive Serving in rund 7 s.

## Verknüpfung: warum der tägliche Abruf etwas bringt

Unfälle kommen jährlich, Zählungen täglich. Ein direkter Tagesvergleich ist
deshalb unmöglich. [`lage.py`](src/de_projekt/lage.py) verbindet die Quellen so,
dass jeder neue Zähltag eine neue Aussage ergibt:

| Baustein | Vorgehen | Nutzen |
|---|---|---|
| **Lage** | Rate = Velo-Unfälle (Personenschaden) je gezählter Verkehrseinheit, je Stunde und Werktag/Wochenende, aus den letzten drei Unfalljahren. Rate × aktuell gezählter Verkehr = erwartete Velo-Unfälle der letzten 7 vollständig gezählten Tage, verglichen mit denselben Wochentagen im Vorjahr | Polizei: aktuelle Einschätzung, wann Prävention am meisten bringt |
| **Rückwärtstest** | Letztes Unfalljahr mit der Rate der drei Vorjahre schätzen und je Monat mit den echten Unfällen vergleichen; läuft bei jeder neuen Lieferung neu | Zeigt, wie weit man der Lage trauen kann |
| **Zählorte** | Velo-Unfälle im Umkreis von 200 m um jeden Zählort, nur in Monaten mit vollständiger Zählung (≥ 20 Tage), je Million gezählter Velos. Zähler im Abstand ≤ 15 m gelten als ein Ort; Orte unter 1 Mio. Velos fallen weg | Planung: wo das Risiko je Velo hoch ist, nicht nur wo viel passiert |

**Stand beim Lauf vom 5. Dezember 2026:** Für 27.11.–03.12.2026 ergeben sich
9,4 erwartete Velo-Unfälle, 6 % weniger als an denselben Wochentagen 2025, weil
weniger gezählt wurde. Der Rückwärtstest 2025 schätzt 640 statt der tatsächlichen
529 Unfälle (+21 %). Der Monatsverlauf passt, das Niveau liegt zu hoch, weil das
Risiko je Velo seit Jahren sinkt (siehe F5). Ein längeres Fenster verschlechtert
das, zwei statt drei Jahre bringen keinen stabilen Gewinn (2023–2025 geprüft). Bei
den Zählorten reicht die Spanne von rund 1 bis 30 Velo-Unfällen je Million
gezählter Velos.

Grenzen: Die Lage ist eine Erwartung aus der Verkehrsmenge, keine Beobachtung.
Unfälle im Umkreis müssen nicht auf der gezählten Strecke liegen. Feiertage und
Wetter sind nur über die gezählte Menge enthalten.

## Ergebnisse Teil 2

| Frage | Befund | Folge für Serving |
|---|---|---|
| F4/H4 | Personenschaden 2016–2019 zu 2011–2014: 1,19 (95%-KI 1,15–1,24). Sachschaden: 1,90 (1,85–1,95). Von elf Personenschaden-Unfalltypen zeigen zwei einen Niveausprung: Schleuder-/Selbstunfall 1,65 und «andere» 0,44 | H4 weitgehend gestützt: Es gilt für die Gesamtreihen, für die zwei Typen ist es verworfen. Ihre gegenläufigen Werte deuten eher auf eine geänderte Zuordnung zwischen den Typen hin; die Ursache ist offen. Sachschaden-Reihen erst ab 2016; Personenschaden ab 2011, ausser den zwei auffälligen Typen |
| F5/H5 | 2016 → 2025: gezählter Veloverkehr je Zählstelle und Tag +56 %, Velo-Unfälle mit Personenschaden +12 %, Unfälle je Verkehr −28 %. Trendtest: −3,3 % pro Jahr (95%-KI −5,3 % bis −1,2 %), t(8) = −3,58, einseitig p = 0,004; Dispersion 3,8. Ab 2011: −1,5 % pro Jahr, p = 0,02 | H5 gestützt. Die steigende Zahl der Velo-Unfälle ist kein steigendes Risiko je gezähltem Velo |
| Stunden | Werktags 15 Uhr 1,27-mal so viele Velo-Unfälle wie Verkehrsanteil, 18–21 Uhr darunter; nachts deutlich darüber, aber mit kleinen Fallzahlen | Hinweis für die Polizei: Nachmittag und Nacht beachten, nicht nur die Abendspitze |

Die Zählstellen wechseln über die Jahre (11 bis 36 aktive Standorte mit
vollständig gezählten Tagen) und decken nur ausgewählte Orte ab. Der Index ist deshalb ein Hinweis auf die
Richtung, keine Risikoberechnung für das ganze Stadtgebiet.

## Erste Ergebnisse (Teil 1)

| Frage | Befund | Einordnung |
|---|---|---|
| F1 | Spitzenstunde werktags 17 Uhr, am Wochenende 14 Uhr. Nachtanteil 3,71 % gegenüber 14,63 %. χ²(23) = 3’877,06; p < 0,001; V = 0,234 | Stundenanteile innerhalb jeder Gruppe, keine Risiken pro Fahrt |
| F2 | Alle drei Tests nach Holm signifikant. V: Fussgänger 0,104, Velo 0,054, Motorrad 0,036. Schwer/tödlich mit Fussgängerbeteiligung 23,42 %, ohne 15,02 % | 18’164 Personenschadenunfälle; kleine Assoziationen, keine Kausalaussage |
| F3 | 2016–2025: Gesamtzahl 5’556 → 4’714, Personenschäden 1’262 → 1’310. Veloanteil an Personenschadenunfällen 26,12 % (2011) → 40,38 % (2025) | Keine stetige Zunahme; Erfassungswechsel 2015 beachten |

Die kleinste erwartete Zelle beträgt bei H1 114,61 und bei H2 mindestens 15,59.
Der H1-p-Wert unterläuft numerisch auf 0; wir berichten p < 0,001. Ein kleiner
p-Wert allein zeigt keine praktische Relevanz. Deskriptiv ist der Nachtanteil
am Wochenende in 15/15 Jahren höher. Höhere schwere/tödliche Anteile mit
Beteiligung zeigen sich für Fussgänger in 15/15, Velo in 11/15 und Motorrad in
13/15 Jahren. Tabellen, Rechenwege und Grenzen stehen im
[Analyse-Notebook](notebooks/02_analyse.ipynb) und in
[analysis_summary.json](data/processed/analysis_summary.json).

### Ergänzender Mengentest

`benchmark.py` vervielfacht den Snapshot mit neuen IDs und misst die Verarbeitung
in getrennten Prozessen. Dies sind synthetische Testdaten, keine neuen Unfallbeobachtungen.
Die gespeicherte [Messreihe](data/processed/scaling_benchmark.csv) stammt von
macOS/arm64 mit Python 3.14.7:

| Faktor | Zeilen | Verarbeitung inkl. SQL | Spitzenspeicher des Prozesses |
|---|---:|---:|---:|
| 1× | 70’767 | 5,162 s | 304 MiB |
| 2× | 141’534 | 9,558 s | 440 MiB |
| 5× | 353’835 | 27,053 s | 966 MiB |
| 10× | 707’670 | 56,211 s | 1’835 MiB |

Je Faktor liegt ein Messwert vor. Bei 10× Daten wurden rund 11× Laufzeit und
6× Spitzenspeicher gegenüber 1× gemessen. Daraus folgt keine belastbare
Kapazitätsprognose für 8 GB RAM, andere Rechner oder zukünftige Daten. Die Zeiten
enthalten weder die Vorbereitung der Testdaten noch den Python-Start; der
Spitzenspeicher umfasst Imports und Verarbeitung. Der Benchmark wurde auf
Windows nicht neu gemessen. Seine Speichermessung unterstützt nur macOS/Linux;
die eigentliche Pipeline und die Tests sind davon unabhängig.

## Reproduktion

Benötigt werden Python ≥ 3.11 und SQLite ≥ 3.37 (`STRICT`-Tabellen). Python
bringt SQLite mit. Die Abschlussprüfung erfolgte unter **Windows, Python 3.14.3,
SQLite 3.50.4**. Das Lockfile beschreibt diese Windows-Referenzumgebung.
Die gespeicherten Benchmarkwerte belegen keine Prüfung des Lockfiles auf macOS.

Unter Windows im Projektordner, mit einer funktionsfähigen Python-Installation:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-lock.txt
.\.venv\Scripts\python.exe -m pip install --no-deps -e .

.\.venv\Scripts\python.exe -m de_projekt.pipeline
.\.venv\Scripts\python.exe -m de_projekt.pipeline --daily
.\.venv\Scripts\python.exe -m jupyter nbconvert --to notebook --execute --inplace notebooks/01_datenprofil.ipynb
.\.venv\Scripts\python.exe -m jupyter nbconvert --to notebook --execute --inplace notebooks/02_analyse.ipynb
.\.venv\Scripts\python.exe -m jupyter nbconvert --to notebook --execute --inplace notebooks/03_hypothesen_teil2.ipynb
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m ruff check .
```

Auf anderen Systemen die Anforderungen aus `pyproject.toml` installieren:
`python -m pip install -e ".[dev]"` in einer eigenen virtuellen Umgebung;
die Paketauflösung dort gesondert prüfen. Der optionale Mengentest läuft unter
macOS/Linux mit `python -m de_projekt.benchmark`. Er überschreibt standardmässig
die Mess-CSV; für einen Vergleich einen anderen Pfad mit `--output` wählen.

`pipeline` ohne Option verarbeitet die Unfall-Jahreslieferung und danach die
Zählungen; `--daily` ist der tägliche Lauf nur für Zählungen und Serving. Die
Zählungen brauchen Internet; die erste Ladung holt rund 700 MB. Mit `--offline`
wird das Serving aus der vorhandenen Zähl-DB neu gebaut. Ohne lokale Zähl-DB
(z. B. direkt nach dem Klonen) meldet `--offline` dies als Warnung, baut das
Serving nicht neu und endet erfolgreich: Die versionierte `serving.sqlite` bleibt
der letzte geprüfte Stand, und das Dashboard funktioniert damit. Start des Dashboards:
`streamlit run src/de_projekt/dashboard.py` (Windows:
`.\.venv\Scripts\streamlit.exe run src/de_projekt/dashboard.py`). Streamlit
wurde im Lockfile auf macOS ergänzt. Alle Pakete des Lockfiles sind als
Windows-Wheels für Python 3.14 verfügbar (Probeauflösung mit `pip --dry-run`,
6. Dezember 2026); ein Start des Dashboards unter Windows steht noch aus.

Die Unfall-Ingestion arbeitet offline mit dem vorhandenen Snapshot. Bei einer neuen
Quelle muss zunächst das Datenprofil geprüft werden, bevor neue Regeln festgelegt
werden. `ingestion --refresh` bezieht einen separaten Snapshot. Die Pipeline
unterstützt `--raw-dir` und `--output-dir`. Mit `--output-dir` landen Release,
Zähl-DB und Serving-DB alle im angegebenen Verzeichnis; ein isolierter Lauf
überschreibt so keine Abgabedaten. Notebooks und Dashboard verwenden die
Standardpfade aus `config.py`. Neuläufe ändern Erstellzeitpunkte, nicht den Raw-Snapshot.

**Prüfstand Teil 2, 5. Dezember 2026 (macOS, Python 3.14.7):** 65 Tests
(inklusive eines automatischen Dashboard-Laufs)
bestanden, Ruff erfolgreich, Live-Ladung und täglicher Lauf gegen Open Data
Zürich ausgeführt. **Nachtrag 6. Dezember 2026 (macOS, Python 3.14.0):** 70 Tests
bestanden (neu: Trendtest H5, Ausgabeverzeichnis und Offline-Lauf der Pipeline),
Ruff erfolgreich, Hypothesen-Notebook ausgeführt.

**Prüfstand Teil 1, 27. Oktober 2026:** 45 Tests bestanden, Ruff erfolgreich; Snapshot
und SQLite-Integrität geprüft. Die statistischen Ergebnisse wurden unabhängig
nachgerechnet. Ein isolierter Pipeline-/Notebook-Lauf reproduzierte die fachlichen
Ergebnisse und die bereinigte CSV, ohne die gespeicherten Abgabedaten zu überschreiben.

## Grenzen und Ausblick

- Die Zählstellen bilden nur einen Teil des Veloverkehrs ab; Lage und
  Zählort-Risiko gelten für diese Orte.
- Die Lage überschätzt im Rückwärtstest um rund ein Fünftel. Eine Trendkorrektur
  der Rate wäre der nächste fachliche Schritt.
- Die Gate-Schwellen sind begründete Annahmen. Mit der ersten echten neuen
  Jahreslieferung 2027 sollten sie überprüft werden.

## Quellen und Hilfsmittel

- [Open Data Zürich / Bundesamt für Strassen ASTRA](https://data.stadt-zuerich.ch/dataset/sid_dav_strassenverkehrsunfallorte)
- [Open Data Zürich: Automatische Fussgänger- und Velozählung](https://data.stadt-zuerich.ch/dataset/ted_taz_verkehrszaehlungen_werte_fussgaenger_velo)
- [SQLite: Appropriate Uses](https://www.sqlite.org/whentouse.html)
- [SQLite: UPSERT](https://www.sqlite.org/lang_upsert.html)
- [SciPy: chi2_contingency](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.chi2_contingency.html)
- Holm (1979), *A Simple Sequentially Rejective Multiple Test Procedure*,
  Scandinavian Journal of Statistics 6(2), 65–70.
- McCullagh & Nelder (1989), *Generalized Linear Models*, 2. Aufl., Chapman & Hall,
  Kap. 6 (log-lineare Modelle mit Offset) und Kap. 9 (Quasi-Likelihood, Dispersion).
- Reis & Housley (2022), *Fundamentals of Data Engineering*, O’Reilly
  (Lebenszyklus und Unterströmungen).
- OpenAI Codex / ChatGPT und Anthropic Claude Code unterstützten Code,
  Dokumentation, Prüfung und Folien. Die fachliche Verantwortung liegt beim Team;
  ergänzende Kursvorgaben zu Hilfsmittelerklärungen gelten zusätzlich.
