#!/usr/bin/env bash
# Geplanter Papier-Lauf fuer eine Cloud-Sitzung ohne festen Speicher.
#
#   bash scalable-routine/geplant.sh            # Zustand holen, Tag spielen, Zustand sichern
#   PAPIER_BRANCH=mein-branch bash ...          # anderer Branch fuer den Zustand
#   PAPIER_PUSH=0 bash ...                      # nur rechnen, nichts pushen
#
# Der Zustand (trader/config.json, trader/journal.json, trader/routine/) liegt auf
# einem eigenen Branch ohne Code (Standard: claude/papier-journal). Der Lauf holt
# ihn, spielt mit routine.py die offenen Handelstage im Papiermodus durch und
# committet das Ergebnis zurueck. Er spricht nie mit Scalable, platziert keine
# Order und aendert weder main noch den Code.
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BRANCH="${PAPIER_BRANCH:-claude/papier-journal}"
URL="$(git -C "$REPO" remote get-url origin)"
WT="$(mktemp -d)/zustand"

mkdir -p "$WT"
git -C "$WT" init -q
git -C "$WT" remote add origin "$URL"
if git -C "$WT" fetch -q origin "$BRANCH" 2>/dev/null; then
  git -C "$WT" checkout -q -b "$BRANCH" FETCH_HEAD
  echo "Zustand von $BRANCH geholt."
else
  git -C "$WT" checkout -q --orphan "$BRANCH"
  echo "Kein Branch $BRANCH: neuer Zustand."
fi

T="$WT/trader"
mkdir -p "$T/routine"
if [ ! -f "$T/config.json" ]; then
  cp "$REPO/scalable-budget/config.example.json" "$T/config.json"
  echo "Neue Konfiguration aus config.example.json."
fi

set +e
python3 "$REPO/scalable-routine/routine.py" tag --trader-dir "$T"
RC=$?
set -e
if [ "$RC" -ne 0 ]; then
  echo "routine.py endete mit Code $RC; nichts gesichert." >&2
  exit "$RC"
fi

if [ "${PAPIER_PUSH:-1}" = "0" ]; then
  echo "PAPIER_PUSH=0: Zustand liegt nur lokal in $T"
  exit 0
fi

cd "$WT"
git add -f trader/config.json trader/routine
if [ -f trader/journal.json ]; then git add -f trader/journal.json; fi
if git diff --cached --quiet; then
  echo "Nichts Neues zu sichern."
  exit 0
fi
LETZTER="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("letzter",""))' trader/routine/status.json 2>/dev/null || true)"
git -c user.name="scalable-routine" -c user.email="scalable-routine@users.noreply.github.com" \
  commit -q -m "Papier-Routine ${LETZTER:-Lauf}"
for i in 1 2 3 4; do
  if git push -q -u origin "$BRANCH"; then
    echo "Zustand auf $BRANCH gesichert (${LETZTER:-ohne Tag})."
    exit 0
  fi
  sleep $((2 ** i))
done
echo "Push nach $BRANCH fehlgeschlagen; Zustand liegt nur lokal in $T" >&2
exit 3
