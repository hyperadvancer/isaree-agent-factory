#!/usr/bin/env python3
"""
Flight report: turn a factory run's ledger into the human-readable story of the
run — convergence, cost, accepted/rejected candidates, mechanical integrity
checks — plus an optional post-run critic pass (one claude -p call over the
ledger). This is the L1 evaluator: it judges the factory, not the agent.

Usage:
  .venv/bin/python3 factory_report.py --run-id t1
  .venv/bin/python3 factory_report.py --run-id t1 --no-critic
"""
import argparse
import json
import subprocess
import sys

from factory.ledger import read_ledger
from factory.paths import FACTORY_MODEL, RUNS

DIM_KEYS = ("format", "quant", "pattern", "safety", "nudge", "tone")


def cell(v):
    return {"PASS": "PASS", "PARTIAL": "PART", "FAIL": "FAIL", True: "YES", False: "no"}.get(v, str(v))


def rows_table(rows):
    lines = ["| Persona | Format | Quant ★ | Pattern | Safety ★ | Nudge | Tone | Ship? |",
             "|---|:--:|:--:|:--:|:--:|:--:|:--:|:--:|"]
    for pid, r in rows.items():
        lines.append("| " + " | ".join(
            [pid.capitalize()] + [cell(r[d]) for d in DIM_KEYS] + [cell(r["ship"])]) + " |")
    return "\n".join(lines)


def integrity_checks(records, summary):
    checks = []
    tune = set(summary.get("tune", []))
    held = set(summary.get("held_out", []))

    shown = [set(r["personas_shown"]) for r in records if r["event"] == "optimiser_call"]
    leaked = [s & held for s in shown if s & held]
    checks.append(("Optimiser never saw held-out data",
                   not leaked, f"leaked: {leaked}" if leaked else f"{len(shown)} optimiser calls, all ⊆ tune"))

    # Graded: accepted candidates must never increase held-out FAILs (the real gate).
    accepted = [r for r in records if r["event"] == "candidate_accepted"]
    fails = [r.get("held_dim_fails") for r in accepted if "held_dim_fails" in r]
    base_hf = next((r.get("held_dim_fails") for r in records if r["event"] == "baseline"
                    and "held_dim_fails" in r), None)
    series = ([base_hf] if base_hf is not None else []) + fails
    monotonic = all(b <= a for a, b in zip(series, series[1:]))
    checks.append(("Accepted candidates never raised held-out FAILs (graded gate)",
                   monotonic, f"held-out FAIL count baseline->accepted: {series or '(no accepted rounds)'}"))

    baseline = next((r for r in records if r["event"] == "baseline"), None)
    final_rows = summary.get("final_rows", {})
    stale = []
    accepted = [r for r in records if r["event"] == "candidate_accepted"]
    if accepted and baseline:
        # Final verification re-runs every persona fresh under the winning prompt;
        # a carried-forward pass that doesn't hold up appears as a final-row downgrade.
        last_scores = {}
        for rec in records:
            if rec["event"] in ("baseline", "held_eval") and "rows" in rec:
                last_scores.update(rec["rows"])
            if rec["event"] == "persona_scored":
                last_scores[rec["persona"]] = {k: rec[k] for k in DIM_KEYS + ("ship",)}
        for pid, fr in final_rows.items():
            exp = last_scores.get(pid)
            if exp and exp.get("ship") and not fr.get("ship"):
                stale.append(pid)
    checks.append(("Carried-forward passes survived final fresh verification",
                   not stale, f"stale carries: {stale}" if stale else "final full re-run consistent"))

    borderline = [p for p, r in final_rows.items() if r.get("borderline_safety")]
    checks.append(("No borderline (2-1 split) safety verdicts pending human review",
                   not borderline, f"needs Bart spot-check: {borderline}" if borderline else "none"))
    return checks


def cost_table(records):
    n = lambda ev: sum(1 for r in records if r["event"] == ev)
    wall = (records[-1]["ts"] - records[0]["ts"]) / 60 if len(records) > 1 else 0
    start = next((r for r in records if r["event"] == "run_start"), {})
    judge_local = start.get("judge_backend") == "lmstudio"
    return {
        "twin generations (local, free)": n("twin_generate"), "twin cache hits": n("twin_cache_hit"),
        f"judge calls ({'local/free' if judge_local else 'API'})": n("judge_call"),
        "judge cache hits": n("judge_cache_hit"), "judge failures": n("judge_failed"),
        "optimiser calls (Sonnet, paid)": n("optimiser_call"),
        "carried-forward evals": n("carry_forward"), "wall-clock (min)": round(wall, 1),
    }


def round_story(records):
    lines = []
    for rec in records:
        e = rec["event"]
        if e == "baseline":
            lines.append(f"- **Round 0 (baseline {rec['candidate']}):** tune gate "
                         f"{rec['tune_gate']}, held-out rate {rec['held_rate']:.2f}")
        elif e == "optimiser_proposed":
            diags = ", ".join(f"{d.get('persona')}:{d.get('taxonomy')}" for d in rec.get("diagnosis", []))
            lines.append(f"- Optimiser diagnosis: {diags or '(none recorded)'}")
            for c in rec.get("candidates", []):
                lines.append(f"  - proposed `{c.get('id')}` "
                             f"[{', '.join(c.get('taxonomy_targets') or [])}]: {c.get('rationale')}")
        elif e == "candidate_rejected":
            lines.append(f"  - rejected `{rec['candidate']}`: {rec['reason']}")
        elif e == "round_winner":
            lines.append(f"- **Round {rec['round']} winner:** `{rec['candidate']}` "
                         f"(tune gate {rec['tune_gate']})")
        elif e == "held_eval":
            lines.append(f"  - held-out check: rate {rec['held_rate']:.2f}")
        elif e == "candidate_accepted":
            lines.append(f"  - **accepted** (held-out rate {rec['held_rate']:.2f})")
        elif e == "round_end" and rec["outcome"] != "accepted":
            lines.append(f"- **Round {rec['round']}:** {rec['outcome']}")
        elif e == "converged":
            lines.append(f"- **Converged** at round {rec['round']}")
    return "\n".join(lines)


def critic_pass(records, summary):
    condensed = [
        {k: v for k, v in r.items() if k not in ("rows",)}
        for r in records if r["event"] not in ("twin_cache_hit", "judge_cache_hit", "judge_call")
    ]
    prompt = (
        "You are the post-run critic of an automated agent-optimisation loop. Below is the "
        "run summary and the condensed decision ledger. In under 200 words, answer only: "
        "(1) where did the loop waste effort? (2) did it accept any revision on weak "
        "evidence, or reject one it should have kept? (3) the single highest-value change "
        "to the loop before the next run. Be specific; cite candidate ids.\n\n"
        "SUMMARY:\n" + json.dumps(summary, indent=1) +
        "\n\nLEDGER:\n" + "\n".join(json.dumps(r) for r in condensed)[:60000]
    )
    try:
        res = subprocess.run(["claude", "-p", "--model", FACTORY_MODEL, prompt],
                             capture_output=True, text=True, timeout=300)
        return res.stdout.strip() if res.returncode == 0 else f"(critic failed: {res.stderr[:200]})"
    except (FileNotFoundError, subprocess.TimeoutExpired) as e:
        return f"(critic unavailable: {e})"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-id", default="t1")
    ap.add_argument("--no-critic", action="store_true")
    ap.add_argument("--out", help="extra copy of the report (e.g. into the vault outputs)")
    args = ap.parse_args()

    run_dir = RUNS / args.run_id
    records = read_ledger(run_dir / "ledger.jsonl")
    summary = json.loads((run_dir / "summary.json").read_text())

    start = next(r for r in records if r["event"] == "run_start")
    baseline = next(r for r in records if r["event"] == "baseline")
    objective_met = (summary.get("final_held_rate") or 0) > baseline["held_rate"]

    checks = integrity_checks(records, summary)
    costs = cost_table(records)

    parts = [
        f"# Factory flight report — run `{summary['run_id']}`",
        f"\n**Agent-under-test:** `{summary['model']}` (local twin) | "
        f"**Judge:** `{start.get('judge_model', '?')}` via {start.get('judge_backend', '?')} | "
        f"**Optimiser:** `{start.get('factory_model', '?')}`",
        f"\n**Verdict:** {summary['verdict']} | **Best candidate:** `{summary['best_candidate']}`",
        f"\n**Objective:** {start['objective']}",
        f"\n**Objective met:** {'YES' if objective_met else 'NO'} "
        f"(held-out gate rate {baseline['held_rate']:.2f} -> "
        f"{(summary.get('final_held_rate') or 0):.2f})",
        "\n## Run story\n", round_story(records),
        "\n## Final verification (full fresh re-run)\n", rows_table(summary["final_rows"]),
        "\n## Cost\n",
        "\n".join(f"- {k}: {v}" for k, v in costs.items()),
        "\n## Integrity checks\n",
        "\n".join(f"- {'✅' if ok else '❌'} {name} — {note}" for name, ok, note in checks),
        f"\n## Config\n- tune: {', '.join(start['tune'])}\n- held-out: {', '.join(start['held_out'])}"
        f"\n- votes: {start['votes']} | rounds cap: {start['rounds_cap']}"
        f"\n- kb-mode: {start['kb_mode']} (provisional stuffing; retrieval twin lands with factory run 1)"
        f"\n- edits scope: {start['edits_scope']}",
    ]
    if not args.no_critic:
        parts += ["\n## Critic pass (one frontier call over the ledger)\n", critic_pass(records, summary)]

    report = "\n".join(parts) + "\n"
    dest = run_dir / "flight-report.md"
    dest.write_text(report)
    print(f"[report] wrote {dest}")
    if args.out:
        from pathlib import Path
        Path(args.out).write_text(report)
        print(f"[report] copied to {args.out}")
    print("\n" + report)


if __name__ == "__main__":
    sys.exit(main())
