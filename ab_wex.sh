#!/bin/zsh
# Lever B multi-seed A/B: forced worked-example scaffolding (FACTORY_WORKED_EXAMPLE)
# ON vs OFF, identical settings, 18-persona 3-way set, n=3 fresh runs per arm.
# Interleaved so an interruption still leaves balanced samples from both configs.
# Decision metric (stated BEFORE the runs): the honest held delta
# (final_held_rate - baseline_held_rate). Burden of proof is on ON.
set -u
cd ~/gits/isaree-agent-factory || exit 1
export BARTOS_VAULT=~/Obsidian/BartOS
export FACTORY_PERSONA_SET=sets/lifestyle-18.json
PROG=runs/ab-wex-progress.log
PY=.venv/bin/python3

run() {  # run <id> <wex_flag>
  local id=$1 flag=$2
  echo "[$(date '+%H:%M:%S')] START $id (FACTORY_WORKED_EXAMPLE=$flag)" >> "$PROG"
  FACTORY_WORKED_EXAMPLE=$flag $PY factory_loop.py --run-id "$id" --rounds 3 \
      >> "runs/$id-driver.log" 2>&1 || echo "[$(date '+%H:%M:%S')] $id FAILED" >> "$PROG"
  local verdict=$($PY -c "import json;print(json.load(open('runs/$id/summary.json'))['verdict'])" 2>/dev/null || echo "NO-SUMMARY")
  echo "[$(date '+%H:%M:%S')] END   $id -> $verdict" >> "$PROG"
}

echo "[$(date '+%H:%M:%S')] AB-WEX START (6 runs, interleaved)" > "$PROG"
run wexon1  1
run wexoff1 0
run wexon2  1
run wexoff2 0
run wexon3  1
run wexoff3 0
echo "[$(date '+%H:%M:%S')] AB-WEX ALL DONE" >> "$PROG"
touch runs/ab-wex-DONE
