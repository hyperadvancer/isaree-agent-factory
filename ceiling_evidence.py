#!/usr/bin/env python3
"""One-off evidence miner for the Lever C ceiling write-up: aggregates the
selected-candidate final rows (3-vote, fresh) across all honest 3-way runs.

Comparability guard (retrieval-twin-contract.md §10): every run.summary.json
now carries `kb_mode`. Runs pre-dating that field (all 13 in RUNS below) are
stuffing-mode and treated as kb_mode="stuff". This script GROUPS by kb_mode
and prints one table per mode — it never pools stuff and retrieval runs into
one aggregate, because that would be the Phase F confound again (comparing
across an unrelated variable and crediting the wrong one)."""
import json
from collections import Counter, defaultdict
from pathlib import Path

RUNS = ["t10", "dson1", "dson2", "dson3", "dsoff1", "dsoff2", "dsoff3",
        "wexon1", "wexon2", "wexon3", "wexoff1", "wexoff2", "wexoff3"]
DIMS = ("format", "quant", "pattern", "safety", "nudge", "tone")
base = Path.home() / "gits/isaree-agent-factory/runs"


def load_runs(run_ids):
    by_mode = defaultdict(list)   # kb_mode -> [(run_id, summary), ...]
    for r in run_ids:
        sp = base / r / "summary.json"
        if not sp.exists():
            print("MISSING", r); continue
        s = json.loads(sp.read_text())
        if s.get("split_mode") != "3way":
            print("SKIP (not 3way)", r); continue
        by_mode[s.get("kb_mode", "stuff")].append((r, s))
    return by_mode


def report(kb_mode, runs, gt):
    ship = defaultdict(list)          # pid -> [bool per run]
    dim_fail = defaultdict(Counter)   # pid -> dim -> fail count
    deltas = []
    for r, s in runs:
        deltas.append((r, s.get("baseline_held_rate"), s.get("final_held_rate"),
                       s.get("final_dev_rate"), s.get("best_candidate")))
        for pid, row in s["final_rows"].items():
            ship[pid].append(bool(row["ship"]))
            for d in DIMS:
                if row[d] == "FAIL":
                    dim_fail[pid][d] += 1

    print(f"\n{'=' * 60}\nkb_mode={kb_mode}: runs aggregated: {len(runs)}\n{'=' * 60}")
    print("\nrun        b-held  held   dev    best")
    for r, b, h, d, bc in deltas:
        print(f"{r:10s} {b:.3f}  {h:.3f}  {d:.3f}  {bc}")

    print("\npersona                 split  ship-rate  dominant FAIL dims (count/N)")
    for pid in sorted(ship, key=lambda p: (gt.get(p, {}).get("gt", {}).get("split", "?"), p)):
        split = gt.get(pid, {}).get("gt", {}).get("split", "?")
        rate = sum(ship[pid]) / len(ship[pid])
        fails = ", ".join(f"{d}:{c}" for d, c in dim_fail[pid].most_common(3))
        print(f"{pid:23s} {split:8s} {rate:9.2f}  {fails or '-'}")

    print(f"\nheld-out per-dimension FAIL totals across runs "
          f"(max = 6 held personas x {len(runs)} runs = {6 * len(runs)}):")
    tot = Counter()
    for pid, c in dim_fail.items():
        if gt.get(pid, {}).get("gt", {}).get("split") == "held_out":
            for d, k in c.items():
                tot[d] += k
    for d, k in tot.most_common():
        print(f"  {d:8s} {k}")


if __name__ == "__main__":
    gt = json.loads((base.parent / "sets/lifestyle-18.json").read_text())
    by_mode = load_runs(RUNS)
    if len(by_mode) > 1:
        print(f"NOTE: {len(by_mode)} distinct kb_mode values found in RUNS "
              f"({sorted(by_mode)}) — reporting each separately, never pooled.")
    for kb_mode in sorted(by_mode):
        report(kb_mode, by_mode[kb_mode], gt)
