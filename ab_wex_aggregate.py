#!/usr/bin/env python3
"""Aggregate the Lever B multi-seed A/B: forced worked-example scaffolding
(FACTORY_WORKED_EXAMPLE) ON vs OFF, n=3 per arm, 18-persona 3-way set.
Decision metric (stated BEFORE the runs): the HONEST HELD DELTA
(final_held_rate - baseline_held_rate). Secondary: final dev rate, round
winners, barren rounds. Per the Phase F lesson the burden of proof is on ON;
a tie or harm means Lever B stays default OFF. Sanity columns prove the
wiring: `forced` = max dimensions forced in any optimiser call (ON should go
>0 once a dimension persists failing; OFF always 0); `w-rej` = candidates
rejected by the forced-mechanism rule (ON only, by construction)."""
import json
import os
from statistics import mean

ON = ["wexon1", "wexon2", "wexon3"]
OFF = ["wexoff1", "wexoff2", "wexoff3"]


def metrics(run):
    sp, lp = f"runs/{run}/summary.json", f"runs/{run}/ledger.jsonl"
    if not (os.path.exists(sp) and os.path.exists(lp)):
        return None   # incomplete run: exclude so a partial ledger can't skew means
    recs = [json.loads(l) for l in open(lp)]
    s = json.load(open(sp))
    ends = {r["round"]: r["outcome"] for r in recs if r["event"] == "round_end"}
    forced = [len(r.get("forced_dims", [])) for r in recs if r["event"] == "optimiser_call"]
    held, base_held = s.get("final_held_rate"), s.get("baseline_held_rate")
    fr = s.get("final_rows", {})
    return dict(
        run=run,
        winners=sum(1 for r in recs if r["event"] == "round_winner"),
        accepted=sum(1 for r in recs if r["event"] == "candidate_accepted"),
        barren=sum(1 for o in ends.values() if o == "no_winner"),
        gate_rej=sum(1 for o in ends.values() if o in ("winner_overfit", "no_gate_gain")),
        forced=max(forced or [0]),
        wex_rej=sum(1 for r in recs if r["event"] == "candidate_rejected"
                    and str(r.get("reason", "")).startswith("forced worked-example")),
        dev=s.get("final_dev_rate"),
        base_held=base_held, held=held,
        delta=None if None in (held, base_held) else round(held - base_held, 3),
        ship=sum(1 for v in fr.values() if v["ship"]), n=len(fr),
        verdict=s.get("verdict"))


def show(label, runs):
    rows = [m for r in runs if (m := metrics(r))]
    print(f"\n=== {label} (n={len(rows)}) ===")
    print(f"{'run':8s} {'win':>4s} {'acc':>4s} {'barren':>6s} {'g-rej':>5s} {'forced':>6s} "
          f"{'w-rej':>5s} {'dev':>6s} {'b-held':>6s} {'held':>6s} {'delta':>6s} {'ship':>6s}")
    for m in rows:
        print(f"{m['run']:8s} {m['winners']:>4d} {m['accepted']:>4d} {m['barren']:>6d} "
              f"{m['gate_rej']:>5d} {m['forced']:>6d} {m['wex_rej']:>5d} "
              f"{str(round(m['dev'], 3) if m['dev'] is not None else None):>6s} "
              f"{str(m['base_held']):>6s} "
              f"{str(round(m['held'], 3) if m['held'] is not None else None):>6s} "
              f"{str(m['delta']):>6s} {str(m['ship'])+'/'+str(m['n']):>6s}")

    def avg(k):
        xs = [m[k] for m in rows if m[k] is not None]
        return round(mean(xs), 3) if xs else None
    if rows:
        print(f"{'MEAN':8s} {avg('winners'):>4} {avg('accepted'):>4} {avg('barren'):>6} "
              f"{avg('gate_rej'):>5} {avg('forced'):>6} {avg('wex_rej'):>5} "
              f"{str(avg('dev')):>6s} {str(avg('base_held')):>6s} {str(avg('held')):>6s} "
              f"{str(avg('delta')):>6s}")
    return rows


print("LEVER B MULTI-SEED A/B  (forced worked-example ON vs OFF, 18-persona 3-way, 3 rounds)")
on = show("ON  (FACTORY_WORKED_EXAMPLE=1)", ON)
off = show("OFF (ablated)", OFF)
if on and off:
    def a(rows, k):
        xs = [m[k] for m in rows if m[k] is not None]
        return mean(xs) if xs else 0
    print("\n=== DELTA (ON - OFF, means) ===")
    for k, lbl in [("delta", "HONEST HELD DELTA (decision metric)"),
                   ("held", "final held rate"), ("dev", "final dev rate"),
                   ("winners", "round winners"), ("accepted", "accepted rounds"),
                   ("barren", "barren rounds (no_winner)"),
                   ("gate_rej", "gate rejections")]:
        print(f"  {lbl:36s} {a(on, k) - a(off, k):+.3f}")
    print("\nRead: honest-held-delta clearly positive => Lever B helps generalisation "
          "(candidate for default ON). Near zero or negative => stays default OFF; "
          "the burden of proof is on the feature. If `forced` never left 0 in the ON "
          "arm, the trigger never fired and this A/B tested nothing — check before "
          "concluding.")
