#!/bin/zsh
# Continuation of ab_devsig.sh after the driver was killed mid-dsoff2
# (2026-07-26 ~15:40): resume dsoff2 from state.json, then run the remaining
# dson3 / dsoff3. Appends to the same progress log so the tail -f monitor and
# ab_devsig_aggregate.py keep working unchanged.
set -u
cd ~/gits/isaree-agent-factory || exit 1
export BARTOS_VAULT=~/Obsidian/BartOS
export FACTORY_PERSONA_SET=sets/lifestyle-18.json
PROG=runs/ab-devsig-progress.log
PY=.venv/bin/python3

run() {  # run <id> <devsig_flag> [extra factory_loop args]
  local id=$1 flag=$2; shift 2
  echo "[$(date '+%H:%M:%S')] START $id (FACTORY_DEV_SIGNAL=$flag)" >> "$PROG"
  FACTORY_DEV_SIGNAL=$flag $PY factory_loop.py --run-id "$id" --rounds 3 "$@" \
      >> "runs/$id-driver.log" 2>&1 || echo "[$(date '+%H:%M:%S')] $id FAILED" >> "$PROG"
  local verdict=$($PY -c "import json;print(json.load(open('runs/$id/summary.json'))['verdict'])" 2>/dev/null || echo "NO-SUMMARY")
  echo "[$(date '+%H:%M:%S')] END   $id -> $verdict" >> "$PROG"
}

echo "[$(date '+%H:%M:%S')] AB-DEVSIG CONTINUE (resume dsoff2, then dson3, dsoff3)" >> "$PROG"
run dsoff2 0 --resume
run dson3  1
run dsoff3 0
echo "[$(date '+%H:%M:%S')] AB-DEVSIG ALL DONE" >> "$PROG"
touch runs/ab-devsig-DONE
