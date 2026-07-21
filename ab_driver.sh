#!/bin/zsh
# Phase F multi-seed A/B: collateral attribution ON vs OFF, identical settings.
# ON samples = {t9 (existing), abon2, abon3}; OFF samples = {aboff1, aboff2, aboff3}.
# Interleaved so an interruption still leaves balanced samples from both configs.
set -u
cd ~/gits/isaree-agent-factory || exit 1
export BARTOS_VAULT=~/Obsidian/BartOS
export FACTORY_PERSONA_SET=sets/lifestyle-12.json
PROG=runs/ab-progress.log
PY=.venv/bin/python3

run() {  # run <id> <collateral_flag>
  local id=$1 flag=$2
  echo "[$(date '+%H:%M:%S')] START $id (FACTORY_COLLATERAL=$flag)" >> "$PROG"
  FACTORY_COLLATERAL=$flag $PY factory_loop.py --run-id "$id" --rounds 3 \
      > "runs/$id-driver.log" 2>&1 || echo "[$(date '+%H:%M:%S')] $id FAILED" >> "$PROG"
  local verdict=$($PY -c "import json;print(json.load(open('runs/$id/summary.json'))['verdict'])" 2>/dev/null || echo "NO-SUMMARY")
  echo "[$(date '+%H:%M:%S')] END   $id -> $verdict" >> "$PROG"
}

echo "[$(date '+%H:%M:%S')] AB START (5 new runs; t9 reused as ON sample)" > "$PROG"
run aboff1 0
run abon2  1
run aboff2 0
run abon3  1
run aboff3 0
echo "[$(date '+%H:%M:%S')] AB ALL DONE" >> "$PROG"
touch runs/ab-DONE
