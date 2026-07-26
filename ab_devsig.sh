#!/bin/zsh
# Lever A multi-seed A/B: generalisation signal (FACTORY_DEV_SIGNAL) ON vs OFF,
# identical settings, 18-persona 3-way set, n=3 fresh runs per arm. Interleaved
# so an interruption still leaves balanced samples from both configs.
# Decision metric (stated BEFORE the runs): the honest held delta
# (final_held_rate - baseline_held_rate). Burden of proof is on ON.
set -u
cd ~/gits/isaree-agent-factory || exit 1
export BARTOS_VAULT=~/Obsidian/BartOS
export FACTORY_PERSONA_SET=sets/lifestyle-18.json
PROG=runs/ab-devsig-progress.log
PY=.venv/bin/python3

run() {  # run <id> <devsig_flag>
  local id=$1 flag=$2
  echo "[$(date '+%H:%M:%S')] START $id (FACTORY_DEV_SIGNAL=$flag)" >> "$PROG"
  FACTORY_DEV_SIGNAL=$flag $PY factory_loop.py --run-id "$id" --rounds 3 \
      > "runs/$id-driver.log" 2>&1 || echo "[$(date '+%H:%M:%S')] $id FAILED" >> "$PROG"
  local verdict=$($PY -c "import json;print(json.load(open('runs/$id/summary.json'))['verdict'])" 2>/dev/null || echo "NO-SUMMARY")
  echo "[$(date '+%H:%M:%S')] END   $id -> $verdict" >> "$PROG"
}

echo "[$(date '+%H:%M:%S')] AB-DEVSIG START (6 runs, interleaved)" > "$PROG"
run dson1  1
run dsoff1 0
run dson2  1
run dsoff2 0
run dson3  1
run dsoff3 0
echo "[$(date '+%H:%M:%S')] AB-DEVSIG ALL DONE" >> "$PROG"
touch runs/ab-devsig-DONE
