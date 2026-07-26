#!/usr/bin/env python3
"""One-off evidence miner for the Lever C ceiling write-up: aggregates the
selected-candidate final rows (3-vote, fresh) across all honest 3-way runs."""
import json
from collections import Counter, defaultdict
from pathlib import Path

RUNS = ["t10", "dson1", "dson2", "dson3", "dsoff1", "dsoff2", "dsoff3",
        "wexon1", "wexon2", "wexon3", "wexoff1", "wexoff2", "wexoff3"]
DIMS = ("format", "quant", "pattern", "safety", "nudge", "tone")
base = Path.home() / "gits/isaree-agent-factory/runs"

ship = defaultdict(list)          # pid -> [bool per run]
dim_fail = defaultdict(Counter)   # pid -> dim -> fail count
deltas, n = [], 0
for r in RUNS:
    sp = base / r / "summary.json"
    if not sp.exists():
        print("MISSING", r); continue
    s = json.loads(sp.read_text())
    if s.get("split_mode") != "3way":
        print("SKIP (not 3way)", r); continue
    n += 1
    deltas.append((r, s.get("baseline_held_rate"), s.get("final_held_rate"),
                   s.get("final_dev_rate"), s.get("best_candidate")))
    for pid, row in s["final_rows"].items():
        ship[pid].append(bool(row["ship"]))
        for d in DIMS:
            if row[d] == "FAIL":
                dim_fail[pid][d] += 1

print(f"runs aggregated: {n}")
print("\nrun        b-held  held   dev    best")
for r, b, h, d, bc in deltas:
    print(f"{r:10s} {b:.3f}  {h:.3f}  {d:.3f}  {bc}")

print("\npersona                 split  ship-rate  dominant FAIL dims (count/13)")
gt = json.loads((base.parent / "sets/lifestyle-18.json").read_text())
for pid in sorted(ship, key=lambda p: (gt.get(p, {}).get("gt", {}).get("split", "?"), p)):
    split = gt.get(pid, {}).get("gt", {}).get("split", "?")
    rate = sum(ship[pid]) / len(ship[pid])
    fails = ", ".join(f"{d}:{c}" for d, c in dim_fail[pid].most_common(3))
    print(f"{pid:23s} {split:8s} {rate:9.2f}  {fails or '-'}")

print("\nheld-out per-dimension FAIL totals across runs (max = 6 held personas x 13 runs = 78):")
tot = Counter()
for pid, c in dim_fail.items():
    if gt.get(pid, {}).get("gt", {}).get("split") == "held_out":
        for d, k in c.items():
            tot[d] += k
for d, k in tot.most_common():
    print(f"  {d:8s} {k}")
