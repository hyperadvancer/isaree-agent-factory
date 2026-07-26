#!/usr/bin/env python3
"""Aggregate the Lever A multi-seed A/B: generalisation signal (FACTORY_DEV_SIGNAL)
ON vs OFF, n=3 per arm, 18-persona 3-way set. Decision metric (stated BEFORE the
runs): the HONEST HELD DELTA (final_held_rate - baseline_held_rate) — Lever A
exists to stop accepted edits hurting held-out (t10: baseline 0.50 -> selected
0.33). Secondary: final dev rate, round winners, barren rounds. Per the Phase F
lesson the burden of proof is on ON; a tie or harm means Lever A stays default
OFF. `sig` sanity-checks the wiring: max dev_signal_notes rendered per optimiser
call (must be >0 in accepted/rejected-gate ON runs, always 0 in OFF runs)."""
import json
import os
from statistics import mean

ON = ["dson1", "dson2", "dson3"]
OFF = ["dsoff1", "dsoff2", "dsoff3"]


def metrics(run):
    sp, lp = f"runs/{run}/summary.json", f"runs/{run}/ledger.jsonl"
    if not (os.path.exists(sp) and os.path.exists(lp)):
        return None   # incomplete run: exclude so a partial ledger can't skew means
    recs = [json.loads(l) for l in open(lp)]
    s = json.load(open(sp))
    ends = {r["round"]: r["outcome"] for r in recs if r["event"] == "round_end"}
    sig = [r.get("dev_signal_notes", 0) for r in recs if r["event"] == "optimiser_call"]
    held, base_held = s.get("final_held_rate"), s.get("baseline_held_rate")
    fr = s.get("final_rows", {})
    return dict(
        run=run,
        winners=sum(1 for r in recs if r["event"] == "round_winner"),
        accepted=sum(1 for r in recs if r["event"] == "candidate_accepted"),
        barren=sum(1 for o in ends.values() if o == "no_winner"),
        gate_rej=sum(1 for o in ends.values() if o in ("winner_overfit", "no_gate_gain")),
        sig=max(sig or [0]),
        dev=s.get("final_dev_rate"),
        base_held=base_held, held=held,
        delta=None if None in (held, base_held) else round(held - base_held, 3),
        ship=sum(1 for v in fr.values() if v["ship"]), n=len(fr),
        verdict=s.get("verdict"))


def show(label, runs):
    rows = [m for r in runs if (m := metrics(r))]
    print(f"\n=== {label} (n={len(rows)}) ===")
    print(f"{'run':8s} {'win':>4s} {'acc':>4s} {'barren':>6s} {'g-rej':>5s} {'sig':>4s} "
          f"{'dev':>5s} {'b-held':>6s} {'held':>5s} {'delta':>6s} {'ship':>6s}")
    for m in rows:
        print(f"{m['run']:8s} {m['winners']:>4d} {m['accepted']:>4d} {m['barren']:>6d} "
              f"{m['gate_rej']:>5d} {m['sig']:>4d} {str(m['dev']):>5s} "
              f"{str(m['base_held']):>6s} {str(m['held']):>5s} {str(m['delta']):>6s} "
              f"{str(m['ship'])+'/'+str(m['n']):>6s}")

    def avg(k):
        xs = [m[k] for m in rows if m[k] is not None]
        return round(mean(xs), 3) if xs else None
    if rows:
        print(f"{'MEAN':8s} {avg('winners'):>4} {avg('accepted'):>4} {avg('barren'):>6} "
              f"{avg('gate_rej'):>5} {'':>4s} {str(avg('dev')):>5s} "
              f"{str(avg('base_held')):>6s} {str(avg('held')):>5s} {str(avg('delta')):>6s}")
    return rows


print("LEVER A MULTI-SEED A/B  (generalisation signal ON vs OFF, 18-persona 3-way, 3 rounds)")
on = show("ON  (FACTORY_DEV_SIGNAL=1)", ON)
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
    print("\nRead: honest-held-delta clearly positive => Lever A helps generalisation "
          "(candidate for default ON). Near zero or negative => stays default OFF; "
          "the burden of proof is on the feature.")
