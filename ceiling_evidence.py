#!/usr/bin/env python3
"""One-off evidence miner for the Lever C ceiling write-up: aggregates the
selected-candidate final rows (3-vote, fresh) across all honest 3-way runs.

Comparability guard (retrieval-twin-contract.md §10, extended 2026-07-28,
extended again 2026-07-29): every run.summary.json now carries `kb_mode`,
`persona_set`, `domain`, `baseline_source` AND `judge`. Runs pre-dating any of those
fields (all 13 in RUNS through t10) are stuffing-mode, 18-persona, lifestyle,
human-baseline and local Gemma judge. This script GROUPS by (domain, kb_mode,
persona_set, baseline_source, judge) and prints one table per group — it
never pools across kb_mode (the Phase F confound in new clothes), NOR across
persona sets of different sizes (t11's 24-persona set uses a DIFFERENT
persona-id namespace: "quant_accuracy_4" doesn't exist in the 18-set, so
silently pooling would either KeyError or mislabel splits for every persona
past index 3), NOR across domains — a domain has entirely different
dimensions and personas, so pooling would not merely be noisy, it would be
meaningless, and a silent merge would read as agreement, NOR across
baseline_source — every held delta in this table is measured AGAINST the
baseline, so a run whose baseline is a spec-writer first draft is not
comparable with one whose baseline is a real shipped prompt (a generated
baseline is easier to beat, which would show up as the loop working better).
A run that recorded no baseline_source is UNKNOWN and gets its own group;
folding it into "human" for tidiness is exactly the silent pooling this
guard exists to stop.

Dimensions are read PER GROUP from the runs' own rows rather than hard-coded,
so a non-lifestyle domain reports its own dimension names instead of printing
empty lifestyle columns."""
import json
from collections import Counter, defaultdict
from pathlib import Path

RUNS = ["t10", "dson1", "dson2", "dson3", "dsoff1", "dsoff2", "dsoff3",
        "wexon1", "wexon2", "wexon3", "wexoff1", "wexoff2", "wexoff3", "t11"]
NON_DIM_KEYS = ("ship", "borderline_safety", "persona", "carried", "notes")
LEGACY_PERSONA_SET = "sets/lifestyle-18.json"   # runs before persona_set was logged
LEGACY_DOMAIN = "lifestyle-coaching"            # runs before domain was logged
LEGACY_BASELINE_SOURCE = "human"                # runs before baseline_source was logged
LEGACY_JUDGE = "lmstudio:gemma-4-26b-a4b-it-mlx"  # all stored local runs
base = Path(__file__).resolve().parent / "runs"


def dims_of(runs):
    """The dimension names actually present in these runs' final rows, in order."""
    for _r, s in runs:
        for row in (s.get("final_rows") or {}).values():
            return tuple(k for k in row if k not in NON_DIM_KEYS)
    return ()


def load_runs(run_ids):
    by_group = defaultdict(list)   # comparability key -> [(run_id, summary), ...]
    for r in run_ids:
        sp = base / r / "summary.json"
        if not sp.exists():
            print("MISSING", r); continue
        s = json.loads(sp.read_text())
        if s.get("split_mode") != "3way":
            print("SKIP (not 3way)", r); continue
        group = (s.get("domain") or LEGACY_DOMAIN, s.get("kb_mode", "stuff"),
                 s.get("persona_set") or LEGACY_PERSONA_SET,
                 # Absent means the run predates the field, and every such run used the
                 # vault v2.1 prompt. An EXPLICIT null means the run could not say, which
                 # is a different thing and stays its own group.
                  LEGACY_BASELINE_SOURCE if "baseline_source" not in s
                  else (s["baseline_source"] or "unknown"),
                  s.get("judge") or LEGACY_JUDGE)
        by_group[group].append((r, s))
    return by_group


def report(domain, kb_mode, persona_set, baseline_source, judge, runs, gt):
    dims = dims_of(runs)
    ship = defaultdict(list)          # pid -> [bool per run]
    dim_fail = defaultdict(Counter)   # pid -> dim -> fail count
    deltas = []
    for r, s in runs:
        deltas.append((r, s.get("baseline_held_rate"), s.get("final_held_rate"),
                       s.get("final_dev_rate"), s.get("best_candidate")))
        for pid, row in s["final_rows"].items():
            ship[pid].append(bool(row["ship"]))
            for d in dims:
                if row[d] == "FAIL":
                    dim_fail[pid][d] += 1

    print(f"\n{'=' * 60}\ndomain={domain} kb_mode={kb_mode} "
           f"persona_set={persona_set} baseline_source={baseline_source} judge={judge}: "
          f"runs aggregated: {len(runs)}\n{'=' * 60}")
    print(f"dimensions (read from these runs' own rows): {', '.join(dims)}")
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
        print(f"NOTE: {len(by_group)} distinct (domain, kb_mode, persona_set, "
               f"baseline_source, judge) groups found in RUNS ({sorted(by_group)}) — "
              "reported separately, never pooled.")
    gt_cache = {}
    for key in sorted(by_group):
        domain, kb_mode, persona_set, baseline_source, judge = key
        if persona_set not in gt_cache:
            gt_cache[persona_set] = json.loads((base.parent / persona_set).read_text())
        report(domain, kb_mode, persona_set, baseline_source, judge,
               by_group[key], gt_cache[persona_set])
