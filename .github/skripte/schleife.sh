#!/usr/bin/env bash
# Laesst den Bot alle 20 Minuten nach neuen Fragen sehen, bis die Laufzeit um ist (VORAB_uebernahmen.yaml, B1).
# Grund: GitHubs eigener Zeitplan feuert bei ruhigen Repos oft nur alle paar Stunden, die Fragen sind aber nur
# etwa 3 Stunden offen. Ein Durchlauf ohne neue Frage kostet nichts.
# Aufruf: bash .github/skripte/schleife.sh <modus> <minuten>
set -uo pipefail
modus="${1:?modus fehlt}"
minuten="${2:-300}"
pause="${PAUSE_SEKUNDEN:-1200}"
ende=$(( $(date +%s) + minuten * 60 ))
durchlauf=0
fehler=0
while :; do
  durchlauf=$((durchlauf + 1))
  echo "::group::Durchlauf $durchlauf ($(date -u +%H:%M) UTC)"
  if ! uv run python prognose_bot.py --mode "$modus"; then
    fehler=$((fehler + 1))
  fi
  bash .github/skripte/protokoll_sichern.sh || echo "Protokoll diesmal nicht gesichert, es bleibt fuer den naechsten Durchlauf liegen."
  echo "::endgroup::"
  if [ $(( $(date +%s) + pause )) -ge "$ende" ]; then
    break
  fi
  sleep "$pause"
done
echo "Fertig: $durchlauf Durchlaeufe, $fehler davon mit Fehler." | tee -a "${GITHUB_STEP_SUMMARY:-/dev/null}"
exit 0
