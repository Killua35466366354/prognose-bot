# Prognose-Bot für Metaculus

Dieser Bot schätzt Fragen im KI-Wettbewerb FutureEval von Metaculus. Er gehört zu Kirons Projekt und misst von
außen, wie gut unser Prognose-Ablauf ist. Er handelt nie und berührt kein Geld. Was als Ergebnis zählt, steht in
[VORAB_metaculus_bot.yaml](VORAB_metaculus_bot.yaml).

## Was anders ist als in der Vorlage

Die Vorlage von Metaculus (`main.py`, `README.md`) bleibt unverändert. Unser Bot steht in `prognose_bot.py` und
ändert nur drei Dinge.

1. Ja/Nein-Fragen bekommen den Ablauf aus dem Prognose-Buch. Erst die Auflösungsregel genau lesen, dann eine
   Grundrate aus ähnlichen Fällen, dann die Lage, und von der Grundrate nur in kleinen begründeten Schritten weg.
2. Die fünf Schätzungen je Ja/Nein-Frage werden in Log-Odds gemittelt statt mit dem Median.
3. Die Modelle stehen nie im Code, nur in Repository-Variablen bei GitHub.

## Schalter bei GitHub

Unter Settings, Secrets and variables, Actions.

| Name | Art | Wofür |
|---|---|---|
| `METACULUS_TOKEN` | Secret | Schlüssel des Bot-Kontos bei Metaculus |
| `OPENROUTER_API_KEY` | Secret | KI-Guthaben, das Metaculus schenkt |
| `ASKNEWS_CLIENT_ID`, `ASKNEWS_SECRET` | Secret | Nachrichtensuche, für Teilnehmer kostenlos (freiwillig) |
| `BOT_AKTIV` | Variable | `ja` startet die Wettbewerbs-Läufe alle 20 Minuten, alles andere hält sie an |
| `BOT_MODELL` | Variable | Modell für die Schätzungen |
| `BOT_MODELL_KLEIN` | Variable | kleines Modell zum Auslesen der Zahlen und Zusammenfassen |
| `BOT_RECHERCHE` | Variable | `asknews/news-summaries` mit AskNews, sonst leer lassen |
| `CUP_AKTIV` | Variable | `ja` startet die Übung im Metaculus Cup (alle 2 Tage, eine Schätzung je Frage, keine Preise) |
| `UEBUNG_MIT_LEHREN` | Variable | `ja` lässt die Übung mit den Lehren laufen, sonst ohne |
| `REVIEW_BOT_ENABLED` | Variable | `true` startet den wöchentlichen Bericht über aufgelöste Fragen (kostet nichts) |
| `METACULUS_TOKEN_ZWEI` | Secret | Schlüssel des zweiten Bot-Kontos für den lernenden Bot |
| `ZWEITER_BOT_AKTIV` | Variable | `ja` startet den lernenden Bot im Wettbewerb, nur wenn das Guthaben für beide reicht |
| `KEENABLE_API_KEY` | Secret | freie Websuche als Recherche (`BOT_RECHERCHE` = `keenable`), freiwillig |

## Was Kiron einmal tun muss

1. Die Vorlage als eigene Kopie anlegen. https://github.com/Metaculus/metac-bot-template/fork öffnen, als Namen
   `prognose-bot` eintragen, "Create fork" drücken.
2. Bei Metaculus ein Konto anlegen und unter https://www.metaculus.com/futureeval/participate/ ein Bot-Konto mit
   Schlüssel erstellen.
3. Das Teilnahme-Formular ausfüllen und dort das kostenlose KI-Guthaben beantragen
   (https://forms.gle/aQdYMq9Pisrf1v7d8).
4. Die Schlüssel als Secrets eintragen (Tabelle oben). Nie in eine Datei, nie in den Chat, nie nach Drive.
5. Im Tab Actions die Workflows einschalten.

## Lernschleife

Regeln in [VORAB_lernschleife.yaml](VORAB_lernschleife.yaml). Kurz gesagt so.

1. Der Bericht über aufgelöste Fragen (`review_bot.yaml`) landet wöchentlich im Zweig `berichte`.
2. Einmal im Monat liest ein Claude-Thread die Berichte und schreibt Lehren aus Fehlern, die sich mindestens dreimal
   gleich gezeigt haben, nach `lehren/LEHREN.md`. Ab 100 aufgelösten Ja/Nein-Fragen setzt er auch den
   Kalibrier-Faktor in `lehren/kalibrierung.yaml`. Beides als PR, Kiron merged.
3. Nur der lernende Bot (zweites Bot-Konto) und auf Wunsch die Übung lesen die Lehren. Der erste Bot bleibt
   eingefroren.
4. Am Saisonende entscheidet der Vergleich auf denselben Fragen, ob der Stand des lernenden Bots zum ersten Bot wird.

## Saisonstart im Januar

1. Bibliothek aktualisieren, damit sie die neue Turnier-Nummer kennt (`uv lock --upgrade-package forecasting-tools`),
   als PR.
2. Den Workflow "Test Bot" von Hand starten und prüfen, dass die Schätzungen im Testbereich ankommen.
3. `BOT_MODELL`, `BOT_MODELL_KLEIN` und `BOT_RECHERCHE` setzen, danach `BOT_AKTIV` auf `ja`. Ab dann ist alles
   eingefroren.

## Änderungen während der Saison

Noch keine.

## Lokal prüfen

```bash
uv sync
uv run --with pytest python -m pytest -q tests
uv run python prognose_bot.py --mode test_questions --ohne-abgabe   # braucht Token und KI-Schlüssel in .env
```
