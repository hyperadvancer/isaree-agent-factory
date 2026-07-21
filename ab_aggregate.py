#!/usr/bin/env python3
"""Aggregate the Phase F multi-seed A/B. ON = collateral attribution enabled,
OFF = ablated (FACTORY_COLLATERAL=0). Reports per-run metrics + per-config
distribution so the barren-round/mechanics win is separated from the final-quality
(held-rate) effect."""
import json
import os
from statistics import mean

ON = ["t9", "abon2", "abon3"]
OFF = ["aboff1", "aboff2", "aboff3"]


def metrics(run):
    p = f"runs/{run}/ledger.jsonl"
    if not os.path.exists(p):
        return None
    recs = [json.loads(l) for l in open(p)]
    ends = {r["round"]: r["outcome"] for r in recs if r["event"] == "round_end"}
    winners = [r["round"] for r in recs if r["event"] == "round_winner"]
    rej = [r for r in recs if r["event"] == "candidate_rejected"]
    net_tune = sum(1 for r in rej if "net tune not improved" in r.get("reason", ""))
    barren = sum(1 for o in ends.values() if o == "no_winner")
    sp = f"runs/{run}/summary.json"
    if not os.path.exists(sp):
        return None   # incomplete run: exclude so a partial ledger can't skew the means
    s = json.load(open(sp))
    held = round(s.get("final_held_rate") or 0, 3)
    fr = s["final_rows"]
    ship = sum(1 for v in fr.values() if v["ship"])
    verdict = s["verdict"]
    return dict(run=run, winners=len(winners), barren=barren, rej_total=len(rej),
                rej_collateral=net_tune, held=held, ship=ship, verdict=verdict)


def show(label, runs):
    rows = [m for r in runs if (m := metrics(r))]
    print(f"\n=== {label} (n={len(rows)}) ===")
    hdr = f"{'run':8s} {'winners':>7s} {'barren':>6s} {'rej':>4s} {'collat':>6s} {'held':>5s} {'ship':>5s}"
    print(hdr)
    for m in rows:
        print(f"{m['run']:8s} {m['winners']:>7d} {m['barren']:>6d} {m['rej_total']:>4d} "
              f"{m['rej_collateral']:>6d} {str(m['held']):>5s} {str(m['ship'])+'/12':>5s}")
    if rows:
        def avg(k):
            xs = [m[k] for m in rows if m[k] is not None]
            return round(mean(xs), 2) if xs else None
        print(f"{'MEAN':8s} {avg('winners'):>7} {avg('barren'):>6} {avg('rej_total'):>4} "
              f"{avg('rej_collateral'):>6} {str(avg('held')):>5s} {str(avg('ship')):>5s}")
    return rows


print("PHASE F MULTI-SEED A/B  (collateral attribution ON vs OFF, 12-persona, 3 rounds)")
on = show("ON  (collateral attribution)", ON)
off = show("OFF (ablated)", OFF)
if on and off:
    def a(rows, k):
        xs = [m[k] for m in rows if m[k] is not None]
        return mean(xs) if xs else 0
    print("\n=== DELTA (ON - OFF, means) ===")
    for k, lbl in [("winners", "round winners"), ("barren", "barren rounds (no_winner)"),
                   ("rej_collateral", "collateral rejections"), ("held", "final held rate")]:
        print(f"  {lbl:28s} {a(on,k)-a(off,k):+.2f}")
    print("\nRead: winners UP + barren/collateral DOWN => mechanics win (expected). "
          "held-rate DELTA near 0 => the t9 dip was variance; clearly negative => guard "
          "over-conservatism; clearly positive => a real quality win.")
