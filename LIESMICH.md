# Prognose-Bot für Metaculus

Dieser Bot schätzt Fragen im KI-Wettbewerb FutureEval von Metaculus. Er gehört zu Kirons Projekt und misst von
außen, wie gut unser Prognose-Ablauf ist. Er handelt nie und berührt kein Geld. Was als Ergebnis zählt, steht in
[VORAB_metaculus_bot.yaml](VORAB_metaculus_bot.yaml).

## Was anders ist als in der Vorlage

Die Vorlage von Metaculus (`main.py`, `README.md`) bleibt unverändert. Unser Bot steht in `prognose_bot.py` und
ändert nur diese Dinge.

1. Ja/Nein-Fragen bekommen den Ablauf aus dem Prognose-Buch. Erst die Auflösungsregel genau lesen, dann eine
   Grundrate aus ähnlichen Fällen, dann die Lage, und von der Grundrate nur in kleinen begründeten Schritten weg.
2. Die fünf Schätzungen je Ja/Nein-Frage werden in Log-Odds gemittelt statt mit dem Median und auf 2 bis 98 %
   begrenzt.
3. Die Modelle stehen nie im Code, nur in Repository-Variablen bei GitHub. Mit `BOT_MODELLE` teilen sich bis zu fünf
   Modelle die fünf Schätzungen.
4. Der Bot liest die Seiten, die in der Auflösungsregel stehen, selbst (`quellen.py`). Ohne jede Recherche gibt er
   nichts ab.
5. Jede Abgabe kommt mit allen Einzelschätzungen ins Protokoll im Zweig `berichte` (Ordner `protokoll/`).

## Von den besten offenen Bots übernommen

Am 10.12.2026 gelesen: die Liste offener Bots bei Metaculus, die Ratschläge von 45 Bot-Bauern aus dem Sommer 2026 und
die Auswertungen von Metaculus. Übernommen wurden nur kleine, kostenlose Dinge mit dem meisten Zuspruch. Was, warum
und was bewusst nicht, steht in [VORAB_uebernahmen.yaml](VORAB_uebernahmen.yaml).

1. Zahlen auf 2 bis 98 % begrenzen.
2. Die Quellseite der Frage selbst lesen.
3. Ohne Recherche keine Abgabe.
4. Auf Wunsch mehrere Modelle verschiedener Firmen.
5. Kurze Hinweise im Prompt zu den teuersten Lesefehlern.
6. Zuverlässig jede Frage erwischen: der Workflow sieht im Lauf selbst alle 20 Minuten nach, weil GitHubs Zeitplan bei
   ruhigen Repos oft Stunden ausfallen lässt. Dazu Protokoll und Lebenszeichen.

## Aus alten Wettbewerben gelernt

Kirons Wunsch vom 12.12.2026. Regel vorab in [VORAB_alte_wettbewerbe.yaml](VORAB_alte_wettbewerbe.yaml). Der
Workflow "Alte Wettbewerbe zaehlen" wird einmal von Hand gestartet. Er liest mit `METACULUS_TOKEN`, wie oft die
Ja/Nein-Fragen der sieben alten FutureEval-Saisons und der vier Cups mit Ja ausgingen, auch nach Frist, und ob das
Konto im laufenden Wettbewerb schon Auflösungen sieht. Er gibt nichts ab, ruft kein Modell auf und kostet nichts.
Das Ergebnis liegt im Zweig `berichte` unter `alte_wettbewerbe/`, ohne Fragetexte.

Ist der Anteil Ja deutlich schief (höchstens 40 % oder mindestens 60 % bei mindestens 300 Fragen, und die meisten
Saisons sehen gleich aus), bekommen beide Bots eine feste Zeile mit dieser Grundrate in den Prompt. Das kommt per PR,
nur vor `BOT_AKTIV = ja`. Sonst bleibt der Bot, wie er ist.

## Schalter bei GitHub

Unter Settings, Secrets and variables, Actions.

| Name | Art | Wofür |
|---|---|---|
| `METACULUS_TOKEN` | Secret | Schlüssel des Bot-Kontos bei Metaculus |
| `OPENROUTER_API_KEY` | Secret | KI-Guthaben, das Metaculus schenkt |
| `ASKNEWS_API_KEY` (neue Konten) oder `ASKNEWS_CLIENT_ID` und `ASKNEWS_SECRET` (ältere Konten) | Secret | Nachrichtensuche, Startguthaben ohne Karte, für Teilnehmer kostenlos (freiwillig). Nie eine Karte hinterlegen |
| `BOT_AKTIV` | Variable | `ja` startet die Wettbewerbs-Läufe (alle 2 Stunden ein Lauf, der rund 5 Stunden lang alle 20 Minuten nachsieht), alles andere hält sie an |
| `BOT_MODELL` | Variable | Modell für die Schätzungen |
| `BOT_MODELLE` | Variable | statt `BOT_MODELL` bis zu fünf Modelle mit Komma getrennt, sie teilen sich die fünf Schätzungen (freiwillig) |
| `BOT_MODELL_KLEIN` | Variable | kleines Modell zum Auslesen der Zahlen und Zusammenfassen |
| `BOT_RECHERCHE` | Variable | `asknews/news-summaries` mit AskNews, sonst leer lassen |
| `CUP_AKTIV` | Variable | `ja` startet die Übung im Metaculus Cup (alle 2 Tage, eine Schätzung je Frage, keine Preise) |
| `UEBUNG_MIT_LEHREN` | Variable | `ja` lässt die Übung mit den Lehren laufen, sonst ohne |
| `REVIEW_BOT_ENABLED` | Variable | `true` startet den wöchentlichen Bericht über aufgelöste Fragen (kostet nichts) |
| `METACULUS_TOKEN_ZWEI` | Secret | Schlüssel des zweiten Bot-Kontos für den lernenden Bot |
| `ZWEITER_BOT_AKTIV` | Variable | `ja` startet den lernenden Bot im Wettbewerb, nur wenn das Guthaben für beide reicht |
| `KEENABLE_API_KEY` | Secret | freie Websuche als Recherche (`BOT_RECHERCHE` = `keenable`), freiwillig |
| `LEBENSZEICHEN_URL` | Secret | Ping-Adresse eines Checks bei healthchecks.io. Bleiben Abgaben zwei Tage aus, kommt eine E-Mail (freiwillig) |
| `TURNIER_ID`, `CUP_ID` | Variable | Nummer oder Kurzname des Turniers, wenn die Bibliothek die neue Saison noch nicht kennt (freiwillig) |

## Was Kiron einmal tun muss

1. Die Vorlage als eigene Kopie anlegen. https://github.com/Metaculus/metac-bot-template/fork öffnen, als Namen
   `prognose-bot` eintragen, "Create fork" drücken.
2. Bei Metaculus ein Konto anlegen und unter https://www.metaculus.com/futureeval/participate/ ein Bot-Konto mit
   Schlüssel erstellen.
3. Das Teilnahme-Formular ausfüllen und dort das kostenlose KI-Guthaben beantragen
   (https://forms.gle/aQdYMq9Pisrf1v7d8).
4. Die Schlüssel als Secrets eintragen (Tabelle oben). Nie in eine Datei, nie in den Chat, nie nach Drive.
5. Im Tab Actions die Workflows einschalten.
6. Freiwillig: bei healthchecks.io einen Check "prognose-bot" anlegen (Zeitraum 2 Tage, Nachfrist 12 Stunden) und
   seine Ping-Adresse als Secret `LEBENSZEICHEN_URL` eintragen.

## Lernschleife

Regeln in [VORAB_lernschleife.yaml](VORAB_lernschleife.yaml). Kurz gesagt so.

1. Der Bericht über aufgelöste Fragen (`review_bot.yaml`) landet wöchentlich im Zweig `berichte`. Daneben liegt dort
   das Protokoll jeder Abgabe mit allen Einzelschätzungen (`protokoll/`).
2. Einmal im Monat liest ein Claude-Thread die Berichte und schreibt Lehren aus Fehlern, die sich mindestens dreimal
   gleich gezeigt haben, nach `lehren/LEHREN.md`. Ab 100 aufgelösten Ja/Nein-Fragen rechnet er mit
   `kalibrierung_rechnen.py` Faktor und Verschiebung für `lehren/kalibrierung.yaml`. Übernommen wird nur, was auf den
   neueren 30 % der Fragen besser ist (VORAB_uebernahmen.yaml). Beides als PR, Kiron merged.
   In die Rechnung kommt die Zahl vor der Anpassung, und es zählen nur Fragen, deren geplante Auflösung mindestens
   7 Tage vorbei ist ([VORAB_kalibrierung_grundlage.yaml](VORAB_kalibrierung_grundlage.yaml)). Sonst wären früh
   aufgelöste Ja-Fälle in der Überzahl.
3. Nur der lernende Bot (zweites Bot-Konto) und auf Wunsch die Übung lesen die Lehren. Der erste Bot bleibt
   eingefroren.
4. Am Saisonende entscheidet der Vergleich auf denselben Fragen, ob der Stand des lernenden Bots zum ersten Bot wird.

## Saisonstart im Januar

1. Bibliothek aktualisieren, damit sie die neue Turnier-Nummer kennt (`uv lock --upgrade-package forecasting-tools`),
   als PR. Geht das nicht rechtzeitig, die Variable `TURNIER_ID` auf die Nummer der neuen Saison setzen.
2. Wenn noch nicht geschehen, "Alte Wettbewerbe zaehlen" einmal starten und die Regel R1 anwenden (siehe oben).
   Den Workflow "Test Bot" von Hand starten und prüfen, dass die Schätzungen im Testbereich ankommen.
3. `BOT_MODELL`, `BOT_MODELL_KLEIN` und `BOT_RECHERCHE` setzen, danach `BOT_AKTIV` auf `ja`. Ab dann ist alles
   eingefroren.

## Änderungen während der Saison

Noch keine.

## Lokal prüfen

```bash
uv sync
uv run --with pytest python -m pytest -q tests
uv run python prognose_bot.py --mode test_questions --ohne-abgabe   # braucht Token und KI-Schlüssel in .env
# Vorschlag für lehren/kalibrierung.yaml, beide Ordner aus dem Zweig berichte
uv run python kalibrierung_rechnen.py --protokoll protokoll --berichte berichte --stichtag 2027-05-03
```
