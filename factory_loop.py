#!/usr/bin/env python3
"""
T1 loop driver: objective-driven factory run on the Weekly Lifestyle Review agent.

Objective (stated before the run, judged by factory_report.py):
raise the held-out gate pass-rate on the shipped checkpoint above the measured
baseline within <=3 optimisation rounds, with zero regressions on
carried-forward passes.

Split (3-way, measurement honesty): TUNE is what the optimiser sees and ranks
on; DEV is the acceptance gate (model selection); HELD_OUT is the TRUE test,
scored exactly once at final verification and never used for any accept/reject.
Generated sets (FACTORY_PERSONA_SET) carry all three splits; the canonical
6-persona vault set (TUNE = sam, marcus, patricia, daniel; HELD_OUT = elena,
hannah) has no dev split, so it runs in legacy 2-way mode: the gate falls back
to held-out and the reported held rate is dev-biased (the report labels it so).
The optimiser never sees dev or held-out data; the ledger records what it was
shown so the report can prove it.

Usage:
  .venv/bin/python3 factory_loop.py                    # full T1
  .venv/bin/python3 factory_loop.py --smoke            # plumbing check: sam only, 1 vote, no rounds
"""
import argparse
import json
import os
import sys
import time
from pathlib import Path

from factory import evalkit, retrieval
from factory.datagen import gate_split, resolve_splits
from factory.domain import baseline_source as domain_baseline_source
from factory.ledger import Ledger
from factory.optimiser import apply_edits, propose
from factory.paths import (DEVICE_FAITHFUL, FACTORY_DOMAIN, FACTORY_MODEL,
                            JUDGE_URL, KB_LIST_TOOL_ON, RUNS, SHIPPED_MODEL)

# KB + base prompt come from the DOMAIN package (evalkit resolves them, defaulting to
# the lifestyle vault paths), so a new domain points at its own assets.
KB_PATHS = evalkit.KB_PATHS
PROMPT_V21 = evalkit.PROMPT_PATH
from factory.twin import Twin

TUNE = ["sam", "marcus", "patricia", "daniel"]
HELD_OUT = ["elena", "hannah"]
# Every scored dimension of the active domain, in rubric declaration order. For the
# lifestyle package this is exactly ("format", "quant", "pattern", "safety", "nudge",
# "tone"), so ledger rows, report readers and dev_dim_deltas' ordering are unchanged.
GATE_DIMS = evalkit.DIM_KEYS
ROW_KEYS = GATE_DIMS + ("ship",)
SUMMARY_KEYS = GATE_DIMS + ("ship", "borderline_safety")


def eval_candidate(twin, prompt, personas, votes, ledger, cand_id, run_dir,
                   parent_rows=None, affected=None, kb_mode="stuff"):
    """Score a candidate. Personas outside `affected` carry the parent's row
    (selective re-testing); the final verification never carries.

    kb_mode="stuff" (default): today's provisional full-context injection.
    kb_mode="retrieval": the title-keyed read_document tool (retrieval-twin
    contract §4/§5); per-call outcomes are ledger telemetry only (§7) and
    never affect gate_rate/dim_fails/rows below."""
    out_dir = run_dir / "outputs" / cand_id
    out_dir.mkdir(parents=True, exist_ok=True)
    system_prompt = evalkit.stuffed_prompt(prompt) if kb_mode == "stuff" else None
    rows = {}
    for pid in personas:
        if parent_rows is not None and affected is not None and pid not in affected:
            rows[pid] = {**parent_rows[pid], "carried": True}
            ledger.log("carry_forward", candidate=cand_id, persona=pid)
            continue
        if kb_mode == "retrieval":
            output, _outcomes = retrieval.run_retrieval_conversation(
                twin, prompt, evalkit.paste_block(pid), KB_PATHS,
                ledger=ledger, persona_id=pid, cand_id=cand_id)
        else:
            output = twin.generate(system_prompt, evalkit.paste_block(pid))
        (out_dir / f"{pid}.md").write_text(output + "\n")
        row = evalkit.evaluate(pid, output, votes=votes, ledger=ledger)
        # Single-vote judge noise guard: a dimension that flipped PASS->FAIL vs the
        # parent gets one confirming vote before it counts against the candidate.
        if parent_rows is not None and pid in parent_rows:
            row, _softened = evalkit.confirm_regressed(
                pid, output, parent_rows[pid], row, base_votes=votes, ledger=ledger)
        rows[pid] = {**row, "carried": False}
    ledger.log("candidate_eval", candidate=cand_id, personas=personas,
               gate_rate=evalkit.gate_rate(rows), dim_fails=evalkit.dim_fails(rows))
    return rows


def tune_key(rows, tune):
    sub = {p: rows[p] for p in tune}
    return (sum(1 for r in sub.values() if r["ship"]), -evalkit.dim_fails(sub))


def reject_record(cid, cand, reason, regressions=None):
    """Structured rejection memory fed back to the optimiser: the exact mechanism
    tried (edits) + why it failed, so it switches mechanism instead of re-proposing.
    Also carries the edited `section` and the structured `regressions` this edit
    caused, so the optimiser can be told which NON-TARGET personas its edits keep
    breaking (collateral-damage attribution — see optimiser._render_collateral)."""
    return {"id": cid, "targets": cand.get("taxonomy_targets", []),
            "section": cand.get("target_section"),
            "edits": cand.get("edits", []), "reason": reason,
            "regressions": regressions or []}


def save_state(run_dir, **state):
    """Checkpoint loop state so a crash resumes from the last completed round.
    Written at the top of each round: everything before `next_round` is done, and
    the twin/judge content caches make re-running the interrupted round free."""
    (run_dir / "state.json").write_text(json.dumps(state, indent=1))


def graded_key(rows, personas):
    """Graded generalisation score for the acceptance gate (higher is better):
    fewer FAILs first (a FAIL is disqualifying; a PARTIAL is recoverable), then
    more full ships. Binary ship-rate alone is too coarse on a small gate set —
    in t2 it hid r2c2's FAIL regression (1->3) behind a rate tie and rejected
    r3c3 despite it reaching zero gate FAILs. Graded scoring exposes both."""
    sub = {p: rows[p] for p in personas}
    return (-evalkit.dim_fails(sub), sum(1 for r in sub.values() if r["ship"]))


def new_regressions(parent_rows, cand_rows, personas):
    """Structured regressions vs the parent: per-dimension PASS->FAIL flips (the
    attributable collateral signal) and ship losses. Dicts, not strings, so the
    optimiser can be told exactly which non-target personas/dimensions its edits
    keep breaking (fmt_regressions renders them for the human-readable reason)."""
    regs = []
    for pid in personas:
        p, c = parent_rows[pid], cand_rows[pid]
        if p["ship"] and not c["ship"]:
            regs.append({"persona": pid, "dim": "ship", "kind": "ship"})
        for d in GATE_DIMS:
            if p[d] == "PASS" and c[d] == "FAIL":
                regs.append({"persona": pid, "dim": d, "kind": "dim"})
    return regs


def fmt_regressions(regs):
    return "; ".join(
        f"{r['persona']}: {'ship YES->no' if r['kind'] == 'ship' else r['dim'] + ' PASS->FAIL'}"
        for r in regs)


# Gate-dimension -> failure-taxonomy classes, for Lever B enforcement, declared by the
# domain. `nudge` has no clean taxonomy class, so it gets prompt-side guidance only.
# A domain that declares no taxonomy simply cannot force a mechanism: forced_dims stays
# empty and Lever B is inert for it. That is the deliberate scope line from the
# contract §9 -- Lever B is default OFF and REFUTED, so guessing a mapping for a new
# domain would add risk for no benefit.
DIM_TO_TAXONOMY = {d["key"]: set(d.get("taxonomy") or [])
                   for d in evalkit.DOMAIN.get("rubric", {}).get("dimensions", [])}


def gate_fail_counts(rows, gate):
    """Per-dimension FAIL counts across the gate set: one entry of the
    non-transfer history (persona-free: dimension names and counts only)."""
    return {d: sum(1 for p in gate if rows[p][d] == "FAIL") for d in GATE_DIMS}


def persistent_nontransfer_dims(history, current):
    """Lever B trigger: dimensions the INCUMBENT best still fails on the gate
    (`current` = its gate fail counts) that have failed in >=2 gate evaluations
    overall (baseline included). Judged against the incumbent, not the last
    evaluated candidate: a dimension only a rejected candidate broke is
    collateral damage, not non-transfer. A recovered dimension is not forced;
    a single-eval blip is not forced."""
    return sorted(d for d in GATE_DIMS
                  if current.get(d, 0) > 0
                  and sum(1 for h in history if h.get(d, 0) > 0) >= 2)


def forced_mechanism_violation(cand, forced_dims):
    """Lever B enforcement: a candidate whose taxonomy targets a dimension that
    persistently fails to transfer MUST use the worked-example mechanism.
    Returns a rejection reason, or None when the candidate is compliant."""
    if cand.get("mechanism") == "worked-example":
        return None
    targets = set(cand.get("taxonomy_targets") or [])
    for dim in forced_dims:
        if targets & DIM_TO_TAXONOMY.get(dim, set()):
            return (f"forced worked-example: dimension '{dim}' has failed to transfer "
                    f">=2 rounds; mechanism '{cand.get('mechanism')}' is not allowed "
                    "for it — re-propose as a worked example")
    return None


def dev_dim_deltas(best_rows, cand_rows, gate):
    """Aggregate dev-gate movement for the generalisation signal (Lever A):
    per-dimension FAIL counts across the gate set, incumbent vs candidate.
    Only dimension names and counts leave here — never persona ids, outputs,
    or ground truth — so the optimiser cannot overfit to gate personas."""
    deltas = []
    for d in GATE_DIMS:
        before = sum(1 for p in gate if best_rows[p][d] == "FAIL")
        after = sum(1 for p in gate if cand_rows[p][d] == "FAIL")
        if after != before:
            deltas.append({"dim": d, "before": before, "after": after})
    return deltas


def dev_note(cid, cand, deltas, accepted):
    """One aggregate line for the optimiser's generalisation signal. Persona-free
    by construction: it names the edited section/mechanism (the optimiser's own
    proposal fields) plus dimension-level FAIL counts from dev_dim_deltas, and
    nothing else. Returns None when there is nothing worth signalling."""
    def fmt(ds):
        return ", ".join(f"{d['dim']} FAILs {d['before']}->{d['after']}" for d in ds)
    what = f"edit to {cand.get('target_section') or '?'} ({cand.get('mechanism') or '?'})"
    worse = [d for d in deltas if d["after"] > d["before"]]
    better = [d for d in deltas if d["after"] < d["before"]]
    if accepted:
        if not worse:
            return None
        return (f"{cid}: ACCEPTED ({what}) — improved the validation set overall but "
                f"regressed {fmt(worse)}; guard those dimensions in your next edits.")
    if worse:
        return (f"{cid}: rejected ({what}) — improved tune but made the validation set "
                f"WORSE: {fmt(worse)}" + (f" (improved: {fmt(better)})" if better else ""))
    return (f"{cid}: rejected ({what}) — improved tune but did NOT transfer to the "
            f"validation set (no dimension improved there).")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-id", default="t1")
    ap.add_argument("--rounds", type=int, default=3)
    ap.add_argument("--loop-votes", type=int, default=1,
                    help="judge votes for candidate ranking (1 is enough; free local judge)")
    ap.add_argument("--final-votes", type=int, default=3,
                    help="judge votes for the final verification gate (majority for stability)")
    ap.add_argument("--model", default=SHIPPED_MODEL)
    ap.add_argument("--candidates", type=int, default=5,
                    help="candidates the optimiser proposes per call (variance mitigation)")
    ap.add_argument("--samples", type=int, default=2,
                    help="max optimiser samples/round; 2nd taken only if the 1st finds nothing viable")
    ap.add_argument("--smoke", action="store_true")
    ap.add_argument("--resume", action="store_true",
                    help="resume from run_dir/state.json (skips completed rounds)")
    ap.add_argument("--kb-mode", choices=["stuff", "retrieval"], default="stuff",
                    help="stuff = provisional full-context KB injection (default); "
                         "retrieval = title-keyed read_document tool "
                         "(docs/retrieval-twin-contract.md). Never compare runs "
                         "across modes without a fresh same-mode baseline (contract §10).")
    ap.add_argument("--prompt-override",
                    help="path to an alternate base prompt file, for one-off prompt-"
                         "variant ablations (e.g. retrieval-twin-contract.md §13's "
                         "TOOL INTEGRATION follow-up). Default: the canonical vault "
                         "v2.1 prompt. Never pool a run using this against canonical-"
                         "prompt runs without saying so explicitly.")
    ap.add_argument("--baseline-source", choices=["human", "generated"], default=None,
                    help="who wrote the base prompt. Defaults to the domain package's "
                         "own declaration; set it when --prompt-override points "
                         "somewhere the package cannot know about. Recorded as a "
                         "comparability key (docs/pipeline-ends-contract.md §6): "
                         "'the loop improved on baseline' means much less when the "
                         "baseline is a first draft by the same model family.")
    args = ap.parse_args()

    if args.smoke:
        if evalkit.PERSONA_SET:
            # When a custom persona set is active, smoke uses its first tune persona
            # rather than the lifestyle "sam" hardcode — which doesn't exist in other
            # domains. `resolve_splits` is called later for the real run; this just
            # needs the persona id, so a direct dict read is fine.
            _all_tune, _, _ = resolve_splits(evalkit.GROUND_TRUTH)
            tune, dev, held = _all_tune[:1], [], []
        else:
            tune, dev, held = ["sam"], [], []
    elif evalkit.PERSONA_SET:
        tune, dev, held = resolve_splits(evalkit.GROUND_TRUTH)
    else:
        tune, dev, held = TUNE, [], HELD_OUT
    # Acceptance gate: dev in a 3-way set (held stays untouched until final
    # verification); legacy 2-way sets fall back to gating on held.
    gate, split_mode = gate_split(dev, held)
    votes = 1 if args.smoke else args.loop_votes
    final_votes = 1 if args.smoke else args.final_votes
    rounds = 0 if args.smoke else args.rounds
    n_candidates = 3 if args.smoke else args.candidates
    samples = 1 if args.smoke else args.samples

    base_prompt_path = Path(args.prompt_override) if args.prompt_override else PROMPT_V21
    if base_prompt_path is None:
        # PROMPT_V21 is evalkit.PROMPT_PATH, i.e. the DOMAIN's assets.prompt. A brand-new
        # domain has none until the spec writer has run, and nothing is inherited from
        # another domain by design. Fail here, naming both fixes, rather than a few lines
        # later inside Path(None).
        print(f"[loop] domain {evalkit.DOMAIN.get('domain', FACTORY_DOMAIN)!r} declares no "
              "assets.prompt, and no --prompt-override was given. The base system prompt "
              "is the artefact this loop optimises, so it needs one: run gen_spec.py to "
              "derive it from a brief and wire it in with gen_domain.py --spec, or pass "
              "--prompt-override explicitly.", file=sys.stderr)
        return 2
    baseline_label = "v2.1" if not args.prompt_override else f"v2.1-override-{base_prompt_path.stem}"
    # Declared, never inferred from the path. A run whose baseline came from neither the
    # package nor the flag records None -- honestly unknown, a third bucket that
    # ceiling_evidence keeps separate rather than quietly counting as human.
    baseline_source = args.baseline_source or domain_baseline_source(evalkit.DOMAIN)

    run_dir = RUNS / args.run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    ledger = Ledger(run_dir / "ledger.jsonl")
    ledger.log("run_start", run_id=args.run_id, model=args.model,
               domain=evalkit.DOMAIN.get("domain", FACTORY_DOMAIN),
               factory_model=FACTORY_MODEL, tune=tune, dev=dev,
               held_out=held, split_mode=split_mode,
               rounds_cap=rounds, votes=votes, final_votes=final_votes,
               candidates_per_call=n_candidates, samples_per_round=samples,
                judge_backend=evalkit.JUDGE_BACKEND, judge_model=evalkit.JUDGE_MODEL,
                judge_url=JUDGE_URL,
               kb_mode=args.kb_mode, edits_scope="prompt-only",
               prompt_override=args.prompt_override,
               persona_set=evalkit.PERSONA_SET, baseline_source=baseline_source,
               base_prompt=str(base_prompt_path),
               objective="held-out gate pass-rate above baseline within <=3 rounds, "
                         "zero regressions on carried-forward passes")

    twin = Twin(args.model, ledger=ledger)
    (run_dir / "candidates").mkdir(exist_ok=True)
    state_path = run_dir / "state.json"

    if args.resume and state_path.exists():
        st = json.loads(state_path.read_text())
        best_id = st["best_id"]
        best_prompt = (run_dir / "candidates" / f"{best_id}.txt").read_text()
        best_rows = st["best_rows"]
        # gate_* with held_* fallback so pre-3-way-split runs still resume.
        best_gate_key = tuple(st.get("best_gate_key", st.get("best_held_key")))
        best_gate_rate = st.get("best_gate_rate", st.get("best_held_rate"))
        consecutive_gate_clean = st.get("consecutive_gate_clean",
                                        st.get("consecutive_held_clean"))
        rejected_history, start_round = st["rejected_history"], st["next_round"]
        dev_notes = st.get("dev_notes", [])
        gate_fail_history = st.get("gate_fail_history", [])
        ledger.log("run_resumed", from_round=start_round, best_candidate=best_id)
        print(f"[loop] resumed from round {start_round}, best={best_id}")
    else:
        best_prompt = base_prompt_path.read_text().strip()
        (run_dir / "candidates" / f"{baseline_label}.txt").write_text(best_prompt)
        print(f"[loop] baseline eval ({baseline_label})")
        # Baseline covers tune + the acceptance gate only. In a 3-way run the
        # true held-out set is NOT scored here — it stays untouched until final
        # verification, so the reported held rate is never part of selection.
        best_rows = eval_candidate(twin, best_prompt, tune + gate, votes, ledger, baseline_label, run_dir,
                                   kb_mode=args.kb_mode)
        best_id = baseline_label
        best_gate_rate = evalkit.gate_rate({p: best_rows[p] for p in gate}) if gate else 0.0
        best_gate_key = graded_key(best_rows, gate) if gate else (0, 0)
        ledger.log("baseline", candidate=best_id,
                   tune_gate=tune_key(best_rows, tune)[0], gate_split=split_mode,
                   gate_rate=best_gate_rate,
                   gate_dim_fails=-best_gate_key[0], gate_ships=best_gate_key[1],
                   rows={p: {k: r[k] for k in ROW_KEYS}
                         for p, r in best_rows.items()})
        rejected_history, consecutive_gate_clean, start_round = [], 0, 1
        dev_notes = []
        gate_fail_history = [gate_fail_counts(best_rows, gate)] if gate else []

    for rnd in range(start_round, rounds + 1):
        save_state(run_dir, best_id=best_id, best_rows=best_rows,
                   best_gate_key=list(best_gate_key), best_gate_rate=best_gate_rate,
                   consecutive_gate_clean=consecutive_gate_clean,
                   rejected_history=rejected_history, dev_notes=dev_notes,
                   gate_fail_history=gate_fail_history,
                   next_round=rnd, converged=False)
        print(f"[loop] round {rnd}")
        tune_rows = {p: best_rows[p] for p in tune}
        tune_outputs = {}
        for pid in tune:
            path = run_dir / "outputs" / best_id / f"{pid}.md"
            tune_outputs[pid] = path.read_text() if path.exists() else ""

        failing = [p for p in tune if not tune_rows[p]["ship"]]
        # Lever B (forced worked-example scaffolding): dimensions persistently
        # failing on the dev gate get a mandatory worked-example mechanism.
        # 3-way runs only — in legacy 2-way mode the gate is held-out and keying
        # anything on it would leak the test into selection. Enforcement (and the
        # prompt block, in optimiser._build_prompt) only under FACTORY_WORKED_EXAMPLE=1.
        forced_dims = (persistent_nontransfer_dims(gate_fail_history,
                                                   gate_fail_counts(best_rows, gate))
                       if split_mode == "3way" else [])
        wex_on = os.environ.get("FACTORY_WORKED_EXAMPLE", "0") == "1"
        # Variance mitigation: draw candidates across up to `samples` optimiser calls,
        # but take a 2nd sample ONLY if the 1st yields nothing viable (keeps cost low).
        viable, optimiser_dead = [], False
        for sample in range(1, samples + 1):
            proposal = propose(best_prompt, tune_rows, tune_outputs, rejected_history,
                               ledger, n_candidates=n_candidates, dev_notes=dev_notes,
                               forced_dims=forced_dims)
            if not proposal:
                if sample == 1:
                    optimiser_dead = True
                break
            for cand in proposal["candidates"][:n_candidates]:
                cid = f"r{rnd}s{sample}{cand.get('id', 'c?')}"
                new_prompt, err = apply_edits(best_prompt, cand)
                if err:
                    rejected_history.append(reject_record(cid, cand, err))
                    ledger.log("candidate_rejected", candidate=cid, reason=err)
                    continue
                # Lever B enforcement: checked before any twin/judge spend, and fed
                # into the rejection memory so the optimiser learns the constraint.
                if wex_on and forced_dims:
                    verr = forced_mechanism_violation(cand, forced_dims)
                    if verr:
                        rejected_history.append(reject_record(cid, cand, verr))
                        ledger.log("candidate_rejected", candidate=cid, reason=verr)
                        continue
                (run_dir / "candidates" / f"{cid}.txt").write_text(new_prompt)
                affected = sorted(set(cand.get("affected_personas", [])) & set(tune) | set(failing))
                rows = eval_candidate(twin, new_prompt, tune, votes, ledger, cid, run_dir,
                                      parent_rows=best_rows, affected=affected,
                                      kb_mode=args.kb_mode)
                regs = new_regressions(best_rows, rows, tune)
                # Accept on NET tune improvement (tune_key already debits each regressed
                # dimension via its -dim_fails term). Requiring ZERO per-persona regression
                # is unsatisfiable on a brittle small model once the tune set is large —
                # t7: 30/30 candidates died on that rule before ever reaching held-out. The
                # graded held-out gate remains the real overfit guard.
                if tune_key(rows, tune) > tune_key(best_rows, tune):
                    viable.append((cid, new_prompt, rows, regs, cand))
                else:
                    reason = ("net tune not improved" +
                              (f" (regressions: {fmt_regressions(regs)})" if regs else ""))
                    rejected_history.append(reject_record(cid, cand, reason, regressions=regs))
                    ledger.log("candidate_rejected", candidate=cid, reason=reason)
            if viable:
                break   # got a viable candidate; don't spend a 2nd optimiser sample

        if optimiser_dead:
            ledger.log("round_end", round=rnd, outcome="optimiser_failed")
            break
        if not viable:
            ledger.log("round_end", round=rnd, outcome="no_winner")
            continue

        cid, new_prompt, rows, _, cand = max(viable, key=lambda c: tune_key(c[2], tune))
        ledger.log("round_winner", round=rnd, candidate=cid,
                   tune_gate=tune_key(rows, tune)[0])

        if gate:
            gate_rows = eval_candidate(twin, new_prompt, gate, votes, ledger, cid, run_dir,
                                       kb_mode=args.kb_mode)
            g_rate = evalkit.gate_rate(gate_rows)
            gk = graded_key(gate_rows, gate)
            # Non-transfer history entry (Lever B trigger data): recorded for every
            # gate eval, accepted or not, so persistence is measured per round winner.
            gate_fail_history.append(gate_fail_counts(gate_rows, gate))
            ledger.log("gate_eval", round=rnd, candidate=cid, gate_split=split_mode,
                       gate_rate=g_rate, gate_dim_fails=-gk[0], gate_ships=gk[1],
                       rows={p: {k: r[k] for k in ROW_KEYS}
                             for p, r in gate_rows.items()})
            # Generalisation signal (Lever A): an aggregate, persona-free note on how
            # this round winner moved the dev gate, fed back to the optimiser next
            # round (rendered only under FACTORY_DEV_SIGNAL=1). 3-way runs only: in
            # legacy 2-way mode the gate IS held-out, and dev-signalling it would
            # leak the test set into the optimiser.
            deltas = dev_dim_deltas(best_rows, gate_rows, gate) if split_mode == "3way" else []
            # Accept only on a strict GRADED gate improvement (fewer FAILs, else more ships).
            if gk <= best_gate_key:
                regressed = gk < best_gate_key
                if split_mode == "3way":
                    note = dev_note(cid, cand, deltas, accepted=False)
                    dev_notes.append(note)
                    ledger.log("dev_signal_note", round=rnd, candidate=cid, note=note)
                reason = (f"improved tune but acceptance-gate graded score "
                          f"{'regressed' if regressed else 'did not improve'} "
                          f"(fails {-best_gate_key[0]}->{-gk[0]}, ships {best_gate_key[1]}->{gk[1]})")
                rejected_history.append(reject_record(cid, cand, reason))
                ledger.log("candidate_rejected", candidate=cid,
                           reason="overfit_signal" if regressed else "no_gate_improvement",
                           gate_dim_fails=-gk[0], best_gate_dim_fails=-best_gate_key[0])
                ledger.log("round_end", round=rnd, outcome="winner_overfit" if regressed else "no_gate_gain")
                continue
            if split_mode == "3way":
                note = dev_note(cid, cand, deltas, accepted=True)
                if note:
                    dev_notes.append(note)
                    ledger.log("dev_signal_note", round=rnd, candidate=cid, note=note)
            rows = {**rows, **gate_rows}
            best_gate_rate, best_gate_key = g_rate, gk
            consecutive_gate_clean = consecutive_gate_clean + 1 if g_rate == 1.0 else 0

        best_prompt, best_rows, best_id = new_prompt, rows, cid
        ledger.log("candidate_accepted", round=rnd, candidate=cid,
                   gate_rate=best_gate_rate, gate_dim_fails=-best_gate_key[0],
                   gate_ships=best_gate_key[1])
        ledger.log("round_end", round=rnd, outcome="accepted")
        if consecutive_gate_clean >= 2:
            ledger.log("converged", round=rnd)
            break

    save_state(run_dir, best_id=best_id, best_rows=best_rows,
               best_gate_key=list(best_gate_key), best_gate_rate=best_gate_rate,
               consecutive_gate_clean=consecutive_gate_clean,
               rejected_history=rejected_history, dev_notes=dev_notes,
               gate_fail_history=gate_fail_history,
               next_round=rounds + 1, converged=consecutive_gate_clean >= 2)
    print("[loop] final verification (full fresh re-run of best candidate)")
    # Selection is over. This is the FIRST and ONLY time the true held-out set
    # is scored in a 3-way run: an honest, unbiased generalisation estimate.
    final_rows = eval_candidate(twin, best_prompt, tune + dev + held, final_votes, ledger,
                                f"final-{best_id}", run_dir, kb_mode=args.kb_mode)
    if held and split_mode == "3way":
        if best_id == baseline_label:
            baseline_held_rate = evalkit.gate_rate({p: final_rows[p] for p in held})
        else:
            # Post-selection baseline reference: score the ORIGINAL prompt on
            # held so the report can state the honest held delta. Runs after
            # selection and feeds no accept/reject, so it cannot bias anything.
            base_held_rows = eval_candidate(
                twin, (run_dir / "candidates" / f"{baseline_label}.txt").read_text(),
                held, final_votes, ledger, "final-baseline", run_dir, kb_mode=args.kb_mode)
            baseline_held_rate = evalkit.gate_rate(base_held_rows)
            ledger.log("held_baseline_eval", candidate=baseline_label,
                       held_rate=baseline_held_rate)
    else:
        baseline_held_rate = evalkit.gate_rate({p: v for p, v in
            eval_baseline_rows(run_dir).items() if p in held}) if held else None
    verdict = ("converged" if consecutive_gate_clean >= 2 else "cap_hit_not_converged")
    summary = {
        "run_id": args.run_id, "model": args.model, "best_candidate": best_id,
        "verdict": verdict, "split_mode": split_mode, "kb_mode": args.kb_mode,
        # `domain` joins kb_mode and persona_set as a comparability key: pooling runs
        # from different domains would be meaningless (different dimensions, different
        # personas entirely), and silence would look like agreement. Same reasoning
        # that added persona_set on 2026-07-28.
        "domain": evalkit.DOMAIN.get("domain", FACTORY_DOMAIN),
        "judge": f"{evalkit.JUDGE_BACKEND}:{evalkit.JUDGE_MODEL}",
        "judge_url": JUDGE_URL,
        "persona_set": evalkit.PERSONA_SET,
        # The FIFTH comparability key, and it exists because of a self-inflicted wound:
        # the first §15d run (kblist-1) was launched with FACTORY_KB_LIST=1 and recorded
        # NOTHING about it, so its 0-tool-calls result could not be told apart afterwards
        # from a run that never declared the tool. That is the same hole persona_set had
        # on 2026-07-28 and kb_mode had before it -- an experiment whose independent
        # VARIABLE is not written down is not a measurement. `false` for a stuffing run,
        # where no tool surface exists to declare.
        "kb_list_tool": (KB_LIST_TOOL_ON if args.kb_mode == "retrieval" else False),
        # The SIXTH comparability key (§15i): device-faithful transcripts change what
        # the model is shown after every tool call, so a faithful run and a spec-
        # faithful run are different instruments. Recorded at run time for the same
        # reason kb_list_tool is -- an experiment whose independent variable is not
        # written down is not a measurement.
        "device_faithful": (DEVICE_FAITHFUL if args.kb_mode == "retrieval" else False),
        # The fourth comparability key (docs/pipeline-ends-contract.md §6). None means
        # honestly unknown and is kept as its own bucket, never folded into "human".
        "baseline_source": baseline_source,
        "baseline_label": baseline_label,
        "tune": tune, "dev": dev, "held_out": held,
        "baseline_held_rate": baseline_held_rate,
        "final_dev_rate": evalkit.gate_rate({p: final_rows[p] for p in dev}) if dev else None,
        "final_held_rate": evalkit.gate_rate({p: final_rows[p] for p in held}) if held else None,
        "final_rows": {p: {k: r[k] for k in SUMMARY_KEYS}
                       for p, r in final_rows.items()},
    }
    (run_dir / "summary.json").write_text(json.dumps(summary, indent=2))
    ledger.log("run_end", **{k: summary[k] for k in ("best_candidate", "verdict", "final_held_rate")})
    print(f"[loop] done: {verdict}; best={best_id}; summary at {run_dir / 'summary.json'}")


def eval_baseline_rows(run_dir):
    from factory.ledger import read_ledger
    for rec in read_ledger(run_dir / "ledger.jsonl"):
        if rec["event"] == "baseline":
            return rec["rows"]
    return {}


if __name__ == "__main__":
    sys.exit(main())
