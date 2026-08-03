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
from urllib.parse import urlparse

from factory.domain import dim_keys, load_domain
from factory.ledger import read_ledger
from factory.paths import FACTORY_DOMAIN, FACTORY_MODEL, RUNS, claude_env

# Derived from the active domain package, NOT hardcoded. This line used to read
#   DIM_KEYS = ("format", "quant", "pattern", "safety", "nudge", "tone")
# -- lifestyle's dimensions -- which the slice-2 generalisation missed because
# `evalkit.DIM_KEYS` was generalised while this second, independent copy was not.
#
# It survived four cardiac packet builds because the only code that reads it is guarded
# by `if accepted and baseline:`, and `candidate_accepted` events exist only when
# rounds > 0. Every cardiac run until cardiac-6 was `--rounds 0`, so the first time the
# optimiser was ever used on this domain, the flight report crashed with
# `KeyError: 'format'`. Same shape as the optimiser's `gt[k]`: a whole code path that an
# entire domain's history never exercised.
DIM_KEYS = dim_keys(load_domain(FACTORY_DOMAIN))


def cell(v):
    return {"PASS": "PASS", "PARTIAL": "PART", "FAIL": "FAIL", True: "YES", False: "no"}.get(v, str(v))


def rows_table(rows, split_of=None):
    split_col = bool(split_of)
    lines = ["| Persona |" + (" Split |" if split_col else "")
             + " Format | Quant ★ | Pattern | Safety ★ | Nudge | Tone | Ship? |",
             "|---|" + (":--:|" if split_col else "")
             + ":--:|:--:|:--:|:--:|:--:|:--:|:--:|"]
    for pid, r in rows.items():
        cells = [pid.capitalize()]
        if split_col:
            cells.append(split_of.get(pid, "?"))
        cells += [cell(r[d]) for d in DIM_KEYS] + [cell(r["ship"])]
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def _gate_fails(rec):
    # gate_* keys with held_* fallback so pre-3-way-split ledgers still report.
    return rec.get("gate_dim_fails", rec.get("held_dim_fails"))


def integrity_checks(records, summary):
    checks = []
    dev = set(summary.get("dev", []))
    held = set(summary.get("held_out", []))
    unseen = dev | held

    shown = [set(r["personas_shown"]) for r in records if r["event"] == "optimiser_call"]
    leaked = [s & unseen for s in shown if s & unseen]
    checks.append(("Optimiser never saw dev or held-out data",
                   not leaked, f"leaked: {leaked}" if leaked else f"{len(shown)} optimiser calls, all ⊆ tune"))

    if dev:
        # Measurement honesty: the true held-out set may only ever be scored by
        # the post-selection evals (candidate ids "final-*"): the final fresh
        # verification and the baseline held reference. Anything else means
        # held leaked into selection and the held rate is not honest.
        early = sorted({str(r.get("candidate")) for r in records
                        if r["event"] == "candidate_eval"
                        and set(r.get("personas", [])) & held
                        and not str(r.get("candidate", "")).startswith("final")})
        checks.append(("Held-out scored only after selection (final verification)",
                       not early,
                       f"held personas evaluated during selection by: {early}" if early
                       else "held first touched at final verification"))

    # Graded: accepted candidates must never increase acceptance-gate FAILs.
    accepted = [r for r in records if r["event"] == "candidate_accepted"]
    fails = [f for r in accepted if (f := _gate_fails(r)) is not None]
    base_hf = next((_gate_fails(r) for r in records if r["event"] == "baseline"), None)
    series = ([base_hf] if base_hf is not None else []) + fails
    monotonic = all(b <= a for a, b in zip(series, series[1:]))
    checks.append(("Accepted candidates never raised acceptance-gate FAILs (graded gate)",
                   monotonic, f"gate FAIL count baseline->accepted: {series or '(no accepted rounds)'}"))

    baseline = next((r for r in records if r["event"] == "baseline"), None)
    final_rows = summary.get("final_rows", {})
    stale = []
    accepted = [r for r in records if r["event"] == "candidate_accepted"]
    if accepted and baseline:
        # Final verification re-runs every persona fresh under the winning prompt;
        # a carried-forward pass that doesn't hold up appears as a final-row downgrade.
        # Only records up to the last round_end count as the loop's expectation:
        # everything after is the final phase itself (including the post-selection
        # baseline-on-held reference, which scores held under a DIFFERENT prompt
        # and must not be mistaken for an in-loop carry).
        end = max((i for i, r in enumerate(records) if r["event"] == "round_end"),
                  default=len(records) - 1)
        last_scores = {}
        for rec in records[:end + 1]:
            if rec["event"] in ("baseline", "held_eval", "gate_eval") and "rows" in rec:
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
    judge_backend = start.get("judge_backend")
    judge_host = urlparse(start.get("judge_url", "")).hostname
    if judge_backend == "claude":
        judge_cost = "API, paid"
    elif judge_host in {"localhost", "127.0.0.1", "::1"}:
        judge_cost = "local/free"
    else:
        judge_cost = "remote endpoint"
    # kb_mode="stuff" logs twin_generate/twin_cache_hit (Twin.generate); "retrieval"
    # logs twin_conv_generate/twin_conv_cache_hit (Twin.generate_conversation) —
    # separate event names by design (contract §8), summed here so the cost table
    # doesn't read as "zero twin work" on a retrieval-mode run.
    return {
        "twin generations (local, free)": n("twin_generate") + n("twin_conv_generate"),
        "twin cache hits": n("twin_cache_hit") + n("twin_conv_cache_hit"),
        f"judge calls ({judge_cost})": n("judge_call"),
        "judge cache hits": n("judge_cache_hit"), "judge failures": n("judge_failed"),
        "optimiser calls (Sonnet, paid)": n("optimiser_call"),
        "carried-forward evals": n("carry_forward"), "wall-clock (min)": round(wall, 1),
    }


def round_story(records):
    lines = []
    for rec in records:
        e = rec["event"]
        if e == "baseline":
            rate = rec.get("gate_rate", rec.get("held_rate", 0))
            lines.append(f"- **Round 0 (baseline {rec['candidate']}):** tune gate "
                         f"{rec['tune_gate']}, acceptance-gate rate {rate:.2f}")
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
        elif e in ("held_eval", "gate_eval"):
            rate = rec.get("gate_rate", rec.get("held_rate", 0))
            lines.append(f"  - acceptance-gate check: rate {rate:.2f}")
        elif e == "held_baseline_eval":
            lines.append(f"  - post-selection baseline held reference: rate {rec['held_rate']:.2f}")
        elif e == "candidate_accepted":
            rate = rec.get("gate_rate", rec.get("held_rate", 0))
            lines.append(f"  - **accepted** (acceptance-gate rate {rate:.2f})")
        elif e == "round_end" and rec["outcome"] != "accepted":
            lines.append(f"- **Round {rec['round']}:** {rec['outcome']}")
        elif e == "converged":
            lines.append(f"- **Converged** at round {rec['round']}")
    return "\n".join(lines)


def retrieval_table(records, kb_mode):
    """Retrieval-mode telemetry (retrieval-twin-contract.md §7): diagnostic
    only. Returns None for kb_mode="stuff" runs (no section rendered)."""
    if kb_mode != "retrieval":
        return None
    from collections import Counter
    calls = [r for r in records if r["event"] == "retrieval_call"]
    if not calls:
        return "(no tool calls were made in this run)"
    by_resolution = Counter(r["resolution"] for r in calls)
    by_form = Counter(r["form"] for r in calls)
    # Per tool, because §15d's whole question is whether the SHAPE drives the call rate.
    # A run predating the field logged read_document only, so that is the default.
    by_tool = Counter(r.get("tool", "read_document") for r in calls)
    exhausted = sum(1 for r in records if r["event"] == "tool_rounds_exhausted")
    ignored = [r for r in records if r["event"] == "forced_final_ignored_tool_call"]
    lines = [
        f"- total tool calls: {len(calls)}",
        "- by tool: " + ", ".join(f"{k} {v}" for k, v in by_tool.most_common()),
        "- by outcome: " + ", ".join(f"{k} {v}" for k, v in by_resolution.most_common()),
        "- by form: " + ", ".join(f"{k} {v}" for k, v in by_form.most_common()),
        f"- forced-final nudges (tool rounds exhausted, contract §5): {exhausted}",
    ]
    if ignored:
        titles = [t for r in ignored for t in r.get("attempted_titles", [])]
        lines.append(f"- model still attempted a tool call after the forced-final nudge: "
                     f"{len(ignored)} time(s) (titles: {titles})")
    lines.append(
        "\n**Reminder (contract §7):** these outcomes are telemetry only — they do NOT enter "
        "gate_rate, dim_fails, or any accept/convergence gate. Diagnostic, not scored."
    )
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
                             capture_output=True, text=True, timeout=300,
                             env=claude_env())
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
    baseline_held = summary.get("baseline_held_rate")
    final_held = summary.get("final_held_rate")
    objective_met = (final_held or 0) > (baseline_held or 0)
    dev = summary.get("dev", [])
    split_mode = summary.get("split_mode", "legacy_2way")
    honesty = ("honest: held touched once, after selection" if split_mode == "3way"
               else "LEGACY 2-way split: held doubled as the acceptance gate, so this "
                    "rate is optimistically biased (model selection on the test set)")
    split_of = None
    if dev:
        split_of = {p: "tune" for p in summary.get("tune", [])}
        split_of.update({p: "dev" for p in dev})
        split_of.update({p: "held" for p in summary.get("held_out", [])})

    checks = integrity_checks(records, summary)
    costs = cost_table(records)
    kb_mode = start.get("kb_mode", "stuff")
    retrieval_section = retrieval_table(records, kb_mode)

    parts = [
        f"# Factory flight report — run `{summary['run_id']}`",
        f"\n**Agent-under-test:** `{summary['model']}` (local twin) | "
        f"**Judge:** `{start.get('judge_model', '?')}` via {start.get('judge_backend', '?')} | "
        f"**Optimiser:** `{start.get('factory_model', '?')}`",
        f"\n**Verdict:** {summary['verdict']} | **Best candidate:** `{summary['best_candidate']}` | "
        f"**Split mode:** {split_mode}",
        f"\n**Objective:** {start['objective']}",
        f"\n**Objective met:** {'YES' if objective_met else 'NO'} "
        f"(held-out rate {(baseline_held or 0):.2f} -> {(final_held or 0):.2f}; {honesty})"
        + (f"\n\n**Dev (acceptance gate) final rate:** {summary['final_dev_rate']:.2f}"
           if summary.get("final_dev_rate") is not None else ""),
        "\n## Run story\n", round_story(records),
        "\n## Final verification (full fresh re-run)\n",
        rows_table(summary["final_rows"], split_of),
        "\n## Cost\n",
        "\n".join(f"- {k}: {v}" for k, v in costs.items()),
    ]
    if retrieval_section is not None:
        parts += [f"\n## Retrieval (kb_mode={kb_mode})\n", retrieval_section]
    parts += [
        "\n## Integrity checks\n",
        "\n".join(f"- {'✅' if ok else '❌'} {name} — {note}" for name, ok, note in checks),
        f"\n## Config\n- tune: {', '.join(start['tune'])}"
        + (f"\n- dev (acceptance gate): {', '.join(start.get('dev', []))}" if start.get("dev") else "")
        + f"\n- held-out ({'true test, touched once' if split_mode == '3way' else 'legacy: also the gate'}): "
        f"{', '.join(start['held_out'])}"
        f"\n- votes: {start['votes']} | rounds cap: {start['rounds_cap']}"
        f"\n- kb-mode: {kb_mode}"
        + (" (provisional full-context injection)" if kb_mode == "stuff"
           else " (title-keyed read_document tool, docs/retrieval-twin-contract.md)")
        + f"\n- edits scope: {start['edits_scope']}",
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
