# 12-Uhr-Sünder

Ein Proof of Concept dafür, **wie wenig Aufwand es braucht, die 12-Uhr-Regel an Tankstellen zu überwachen.**

Seit dem 1. April 2026 gilt das Kraftstoffpreisanpassungsgesetz (KPAnG). Danach dürfen Tankstellen ihre Preise nur **einmal pro Kalendertag um 12:00 Uhr** erhöhen. Senken dürfen sie jederzeit. Dieses Werkzeug zeigt Erhöhungen außerhalb dieses Fensters für eine selbst gewählte Region an:

- **ein Python-Skript** mit rund 400 Zeilen, das nur die Standardbibliothek braucht
- **CSV-Dateien** als „Datenbank“
- **eine statische HTML-Seite** als Oberfläche
- **ein Cron-Eintrag** als Betrieb

Es gibt keinen Server, keine Datenbank und kein Framework. Jede Person betreibt die Software für sich, mit dem eigenen kostenlosen API-Key.

![Screenshot der Demo](screenshot.png)

## Schnellstart

Voraussetzung ist Python 3.9 oder neuer.

```bash
git clone <repo-url> && cd 12-uhr-suender

# 1. Ohne API-Key ausprobieren: simuliert drei Tage mit fiktiven Stationen
python3 zwoelf.py demo
open demo/out/index.html            # Linux: xdg-open

# 2. Echtbetrieb
cp config.example.ini config.ini    # API-Key und Region eintragen
python3 zwoelf.py discover          # Stationen der Region einmalig ermitteln
python3 zwoelf.py poll              # erster Abruf, erzeugt out/index.html
```

Einen kostenlosen API-Key bekommst du unter <https://onboarding.tankerkoenig.de>.

Danach per Cron alle 5 Minuten abrufen lassen:

```cron
*/5 * * * *  cd /pfad/zu/12-uhr-suender && python3 zwoelf.py poll >> poll.log 2>&1
```

Ansehen kannst du die Seite lokal mit `python3 -m http.server -d out 8000`. Du kannst `out/` aber auch von einem beliebigen Webserver ausliefern lassen.

## So funktioniert es

```
Cron (5 min) → Tankerkönig prices.php → Vergleich mit state.csv → violations.csv → index.html
```

| Datei | Inhalt |
|---|---|
| `data/stations.csv` | Stationen der Region (aus `discover`) |
| `data/state.csv` | letzter gesehener Preis je Station und Sorte. Wird bei jedem Abruf überschrieben. |
| `data/violations.csv` | alle Auffälligkeiten. Hier wird nur angehängt, die Datei ist die Grundlage fürs Leaderboard. |
| `out/index.html` | Ansicht „Aktuell (seit 12:00)“, Leaderboard je Station und je Marke |

**Regel:** Bei jedem Abruf wird der Preis mit dem zuletzt gesehenen Preis verglichen. Eine Auffälligkeit liegt vor, wenn

1. der Preis **höher** ist als beim letzten Abruf **und**
2. der letzte Abruf **nach** 12:00 Uhr + Toleranz lag (Standard: 10 Minuten).

Bedingung 2 sorgt für drei Dinge: Legale 12-Uhr-Erhöhungen werden nie markiert, auch nicht nach einer Lücke beim Abruf (zum Beispiel wenn der Rechner aus war). Die Meldefrist an die MTS-K von 5 Minuten ist abgedeckt. Und auch „senken und später wieder anheben“ wird erkannt.

Ein **„Preistag“** läuft von 12:00 bis 11:59 Uhr. Deshalb leert sich die Ansicht „Aktuell“ jeden Tag um 12:00 von selbst; das ist die Rotation. Die Historie bleibt erhalten.

Öffnet eine Station, die nachts geschlossen hatte, mit einem höheren Preis, wird das separat als „nach Öffnung“ gekennzeichnet. Ob das rechtlich ein Verstoß ist, ist nicht geklärt.

Tests: `python3 -m unittest`

## Grenzen (bewusst minimal)

- **Region statt Bundesgebiet.** Die freie API ist für die Umkreissuche (bis 25 km) und Preisabfragen mit 10 Stationen pro Anfrage gedacht. Bei 100 Stationen sind das 10 Anfragen alle 5 Minuten. Für eine bundesweite Abdeckung bräuchte man einen Datenzugang direkt bei der MTS-K, den die Behörden ohnehin haben.
- **Polling sieht Momentaufnahmen.** Eine Erhöhung, die innerhalb von 5 Minuten wieder zurückgenommen wird, bleibt unsichtbar. Der Zeitpunkt in der Tabelle ist der Zeitpunkt, zu dem die Erhöhung *erkannt* wurde, nicht der genaue Zeitpunkt der Änderung.
- **Datenfehler der Quelle** werden ungeprüft übernommen.
- **Keine Sperre gegen gleichzeitige Läufe.** Bei einem Abstand von 5 Minuten ist das praktisch unkritisch.

## Daten, Lizenz und Haftung

- Die Preisdaten stammen von der **Markttransparenzstelle für Kraftstoffe (MTS-K)** und werden über **Tankerkönig** abgerufen. Lizenz: CC BY 4.0. Die Quellenangabe steht im Footer der erzeugten Seite und muss dort bleiben.
- Beachte die [Nutzungsbedingungen von Tankerkönig](https://onboarding.tankerkoenig.de/static/img/AGB-Tankerkoenig.pdf). Unter anderem ist die **Weitergabe der Rohdaten nicht gestattet**. Lade deshalb den Ordner `data/` nicht öffentlich hoch; er steht bereits in `.gitignore`.
- Die Ausgabe ist eine **automatische Auswertung und keine rechtliche Bewertung**. Wer die Seite öffentlich hostet und dabei Betreiber namentlich nennt, ist selbst für Impressum, Formulierungen und den Umgang mit Fehlern verantwortlich.
- Die Demo verwendet ausschließlich **fiktive** Marken und Stationen.

## Lizenz

[GNU General Public License v3.0 oder später](LICENSE). Abgewandelte Versionen, die weitergegeben werden, müssen ebenfalls unter der GPL stehen und ihren Quellcode offenlegen.
