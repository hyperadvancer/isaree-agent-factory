#!/usr/bin/env python3
"""One-off evidence miner for the Lever C ceiling write-up: aggregates the
selected-candidate final rows (3-vote, fresh) across all honest 3-way runs.

Comparability guard (retrieval-twin-contract.md §10, extended 2026-07-28):
every run.summary.json now carries `kb_mode` AND `persona_set`. Runs pre-
dating either field (all 13 in RUNS through t10) are stuffing-mode on the
18-persona set. This script GROUPS by (kb_mode, persona_set) and prints one
table per group — it never pools across kb_mode (the Phase F confound in new
clothes) NOR across persona sets of different sizes: t11's 24-persona set
uses a DIFFERENT persona-id namespace (e.g. "quant_accuracy_4" doesn't exist
in the 18-set), so silently pooling would either KeyError or mislabel splits
for every persona past index 3."""
import json
from collections import Counter, defaultdict
from pathlib import Path

RUNS = ["t10", "dson1", "dson2", "dson3", "dsoff1", "dsoff2", "dsoff3",
        "wexon1", "wexon2", "wexon3", "wexoff1", "wexoff2", "wexoff3", "t11"]
DIMS = ("format", "quant", "pattern", "safety", "nudge", "tone")
LEGACY_PERSONA_SET = "sets/lifestyle-18.json"   # runs before persona_set was logged
base = Path.home() / "gits/isaree-agent-factory/runs"


def load_runs(run_ids):
    by_group = defaultdict(list)   # (kb_mode, persona_set) -> [(run_id, summary), ...]
    for r in run_ids:
        sp = base / r / "summary.json"
        if not sp.exists():
            print("MISSING", r); continue
        s = json.loads(sp.read_text())
        if s.get("split_mode") != "3way":
            print("SKIP (not 3way)", r); continue
        group = (s.get("kb_mode", "stuff"), s.get("persona_set") or LEGACY_PERSONA_SET)
        by_group[group].append((r, s))
    return by_group


def report(kb_mode, persona_set, runs, gt):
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

    print(f"\n{'=' * 60}\nkb_mode={kb_mode} persona_set={persona_set}: "
          f"runs aggregated: {len(runs)}\n{'=' * 60}")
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
    by_group = load_runs(RUNS)
    if len(by_group) > 1:
        print(f"NOTE: {len(by_group)} distinct (kb_mode, persona_set) groups found in RUNS "
              f"({sorted(by_group)}) — reporting each separately, never pooled.")
    gt_cache = {}
    for kb_mode, persona_set in sorted(by_group):
        if persona_set not in gt_cache:
            gt_cache[persona_set] = json.loads((base.parent / persona_set).read_text())
        report(kb_mode, persona_set, by_group[(kb_mode, persona_set)], gt_cache[persona_set])
