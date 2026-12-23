# CLAUDE.md für das Repo prognose-bot

Kirons Prognose-Bot für den Metaculus-Wettbewerb FutureEval. Kopie der Vorlage von Metaculus. Zuerst
`LIESMICH.md` und `VORAB_metaculus_bot.yaml` lesen.

## Feste Regeln

1. Nie mergen, nie force-pushen, nie direkt auf `main` pushen. Jede Änderung als PR, nur Kiron merged.
2. `VORAB_metaculus_bot.yaml` wird nie geändert. Eine neue Regel bekommt eine neue Datei.
3. Ab `BOT_AKTIV = ja` ist der Bot bis Saisonende eingefroren (siehe VORAB). Verbesserungen nur als zweiter Bot.
4. Keine Schlüssel, Passwörter oder Kontonummern in Dateien, Commits, PR-Texten oder Chat. Das Repo ist öffentlich.
   Schlüssel trägt nur Kiron als GitHub-Secret ein.
5. Keine Modellnamen in Code, Commits, PR-Titeln oder PR-Texten. Modelle stehen nur in Repository-Variablen.
   (`main.py` und `main_with_no_framework.py` sind Vorlage von Metaculus und bleiben, wie sie sind.)
6. Kein Geld. Nur das geschenkte Guthaben von Metaculus oder kostenlose Modelle. Nie ein eigener bezahlter
   Schlüssel ohne Kirons Wort.
7. Der Bot liest und schreibt nie das Prognose-Buch im Repo portfolio-manager, und keine Metaculus-Frage kommt dort
   hinein.
8. Kein Test wird abgeschaltet oder gelockert, damit etwas grün wird. Tests: `uv run --with pytest python -m pytest -q tests`.
9. Updates aus der Vorlage von Metaculus nur als PR.
10. Lehren (`lehren/LEHREN.md`) und Kalibrierung (`lehren/kalibrierung.yaml`) ändern sich nur nach
    `VORAB_lernschleife.yaml` (Kalibrierung gerechnet nach `VORAB_uebernahmen.yaml` mit `kalibrierung_rechnen.py`,
    welche Zahl und welche Fragen zählen, auch für Lehren, steht in `VORAB_kalibrierung_grundlage.yaml`),
    höchstens einmal im Monat, per PR. Quelle sind nur die Berichte und das Protokoll im Zweig `berichte`.
11. Das Protokoll (`protokoll/` im Zweig `berichte`) schreiben nur die Workflows. Es nennt Modelle nur mit Nummer.
