#!/usr/bin/env bash
# Haengt neue Protokoll-Zeilen (Ordner protokoll_neu) an die Dateien im Zweig berichte an (VORAB_uebernahmen.yaml, B2).
# Lokal geloescht wird erst nach dem erfolgreichen Push, damit keine Zeile verloren geht.
set -euo pipefail
shopt -s nullglob
dateien=(protokoll_neu/*.jsonl)
if [ ${#dateien[@]} -eq 0 ]; then
  echo "Kein neues Protokoll."
  exit 0
fi
baum="$(mktemp -d)/berichte"
git config user.name "prognose-bot"
git config user.email "prognose-bot@users.noreply.github.com"
for versuch in 1 2 3 4 5; do
  git worktree remove --force "$baum" >/dev/null 2>&1 || rm -rf "$baum"
  git worktree prune
  if git fetch -q --depth=1 origin berichte 2>/dev/null; then
    git worktree add -q --detach "$baum" FETCH_HEAD
  else
    git worktree add -q --detach "$baum" HEAD
    git -C "$baum" checkout -q --orphan berichte-neu
    git -C "$baum" rm -rqf . >/dev/null 2>&1 || true
  fi
  mkdir -p "$baum/protokoll"
  for f in "${dateien[@]}"; do
    cat "$f" >> "$baum/protokoll/$(basename "$f")"
  done
  git -C "$baum" add protokoll
  git -C "$baum" commit -qm "Protokoll $(date -u +%FT%H:%MZ)"
  if git -C "$baum" push -q origin HEAD:refs/heads/berichte; then
    zeilen=$(cat "${dateien[@]}" | wc -l)
    rm -f "${dateien[@]}"
    git worktree remove --force "$baum" >/dev/null 2>&1 || true
    echo "Protokoll gesichert: $zeilen Zeilen im Zweig berichte."
    exit 0
  fi
  sleep $((versuch * 5))
done
git worktree remove --force "$baum" >/dev/null 2>&1 || true
echo "Protokoll konnte nicht gesichert werden."
exit 1
