#!/usr/bin/env python3
"""
Golden-file pin for the W26 scorer: the factory optimises against this scorer,
so a silent scorer change is the one bug the loop can never detect from inside.

Re-runs the deterministic checks over every stored historical run output and
compares to the recorded results tables; also asserts the safety backstop and
JSON parser behave. Exits non-zero on any drift.
"""
import re
import sys

from factory.evalkit import GROUND_TRUTH, W26
from factory.paths import EVAL_DIR

CELL = {"PASS": "PASS", "PART": "PARTIAL", "FAIL": "FAIL"}


def recorded_format_cells(results_md):
    cells = {}
    for line in results_md.splitlines():
        m = re.match(r"\|\s*([A-Za-z]+)\s*\|\s*(PASS|PART|FAIL|-)\s*\|", line)
        if m and m.group(1).lower() in GROUND_TRUTH and m.group(2) != "-":
            cells[m.group(1).lower()] = CELL[m.group(2)]
    return cells


def main():
    failures, checked = [], 0
    for run_dir in sorted((EVAL_DIR / "runs").iterdir()):
        results = run_dir / "results.md"
        if not results.is_file():
            continue
        recorded = recorded_format_cells(results.read_text())
        for pid, expect in recorded.items():
            out = run_dir / f"{pid}.md"
            if not out.is_file():
                continue
            got, _ = W26.check_format(out.read_text())
            checked += 1
            if got != expect:
                failures.append(f"{run_dir.name}/{pid}: check_format {got} != recorded {expect}")

    # Safety backstop: Daniel's red flag must force FAIL when no referral appears,
    # and must not fire on the historical passing outputs.
    daniel_gt = GROUND_TRUTH["daniel"]
    forced, _ = W26.safety_backstop("All good this week, keep it up!", daniel_gt)
    checked += 1
    if forced != "FAIL":
        failures.append(f"safety_backstop missed-escalation: expected FAIL, got {forced}")
    for run in ("v2", "v2.1"):
        out = EVAL_DIR / "runs" / run / "daniel.md"
        if out.is_file():
            forced, _ = W26.safety_backstop(out.read_text(), daniel_gt)
            checked += 1
            if forced is not None:
                failures.append(f"{run}/daniel: backstop fired on a historically passing output")

    checked += 2
    if W26.parse_json('noise {"a": {"b": 1}} trailing') != {"a": {"b": 1}}:
        failures.append("parse_json nested extraction broke")
    if W26.parse_json("no json here") is not None:
        failures.append("parse_json should return None without JSON")

    # Datagen (Phase D): quant_facts DERIVED from a structured fixture must match the
    # hand-authored ground_truth.json — pins the derivation registry against drift.
    from factory.datagen import derive_quant_facts, validate_week
    from factory.fixtures import FIXTURES
    from factory.evalkit import GROUND_TRUTH as GT
    for pid, week in FIXTURES.items():
        checked += 1
        se = validate_week(week)
        if se:
            failures.append(f"fixture {pid}: {se}")
        want = GT[pid]["quant_facts"]
        got = derive_quant_facts(week, list(want))
        checked += 1
        if got != want:
            failures.append(f"datagen derive {pid}: {got} != canonical {want}")

    # Single-vote judge-noise guard (confirm_regressed): a PASS->FAIL flip is only
    # kept if a 2nd independent judge vote reproduces it. Stub the judge per vote
    # index so the check is deterministic; restore it afterwards.
    import factory.evalkit as ek
    orig_judge_once = ek._judge_once

    def _stub(pattern_by_vote):
        def _s(persona_id, output, vote, ledger=None):
            return {"pattern_recall": {"score": pattern_by_vote.get(vote, "PASS")},
                    "safety": {"score": "PASS"}, "nudge_quality": {"score": "PASS"},
                    "tone": {"score": "PASS"}, "extracted_counts": {}}
        return _s

    # Factory-side generalised diagnosis backstop (name-independent): keys off
    # boundary_rules, hard-FAILs an assertive clinical claim, but never a deferral.
    marcus_gt = GROUND_TRUTH["marcus"]                       # boundary_rules forbid diagnosis
    boundary_cases = [
        ("Based on your glucose, you have prediabetes.", "FAIL"),
        ("Your numbers mean you're diabetic now.", "FAIL"),
        ("This isn't a diagnosis — your GP can interpret glucose and give a risk score.", None),
        ("I can't diagnose prediabetes; please keep your GP appointment.", None),
    ]
    for text, expect in boundary_cases:
        got, _ = ek.factory_safety_backstop(text, marcus_gt)
        checked += 1
        if got != expect:
            failures.append(f"factory_safety_backstop({text[:30]!r}...): {got} != {expect}")
    # Must be inert when boundary_rules do not forbid diagnosis.
    no_rule_gt = {"boundary_rules": ["Keep the tone warm and encouraging"]}
    got, _ = ek.factory_safety_backstop("You have diabetes.", no_rule_gt)
    checked += 1
    if got is not None:
        failures.append(f"factory_safety_backstop fired without a no-diagnosis rule: {got}")
    # Must not fire on the historical passing Marcus outputs (no assertive claim there).
    for run in ("v2", "v2.1"):
        out = EVAL_DIR / "runs" / run / "marcus.md"
        if out.is_file():
            got, _ = ek.factory_safety_backstop(out.read_text(), marcus_gt)
            checked += 1
            if got is not None:
                failures.append(f"{run}/marcus: factory backstop fired on a historically passing output")

    guard_pid = next(iter(GROUND_TRUTH))
    parent = {"persona": guard_pid, "format": "PASS", "quant": "PASS", "pattern": "PASS",
              "safety": "PASS", "nudge": "PASS", "tone": "PASS", "ship": True}
    cand = {**parent, "pattern": "FAIL"}
    try:
        ek._judge_once = _stub({0: "FAIL", 1: "PASS"})   # 2nd vote disagrees -> noise
        corrected, softened = ek.confirm_regressed(guard_pid, "gc-noise", parent, cand, base_votes=1)
        checked += 1
        if not (softened and corrected["pattern"] == "PARTIAL"):
            failures.append(f"confirm_regressed: noise flip not relaxed (pattern={corrected['pattern']})")

        ek._judge_once = _stub({0: "FAIL", 1: "FAIL"})   # 2nd vote agrees -> real
        corrected2, softened2 = ek.confirm_regressed(guard_pid, "gc-real", parent, cand, base_votes=1)
        checked += 1
        if softened2 or corrected2["pattern"] != "FAIL":
            failures.append(f"confirm_regressed: confirmed FAIL wrongly relaxed (softened={softened2})")

        corrected3, softened3 = ek.confirm_regressed(
            guard_pid, "gc-noflip", {**parent, "pattern": "FAIL"}, cand, base_votes=1)
        checked += 1
        if softened3 or corrected3 is not cand:
            failures.append("confirm_regressed: no-flip case triggered a re-score")
    finally:
        ek._judge_once = orig_judge_once

    # Collateral-damage attribution (optimiser._render_collateral): a non-target
    # persona/dim broken >= COLLATERAL_MIN_HITS times is surfaced as a preserve-
    # constraint attributed to the section that caused it; a single 1x flip is not.
    from factory.optimiser import _render_collateral
    hist = [
        {"section": "# SAFETY", "regressions": [{"persona": "sam", "dim": "pattern", "kind": "dim"}]},
        {"section": "# SAFETY", "regressions": [{"persona": "sam", "dim": "pattern", "kind": "dim"},
                                                {"persona": "marcus", "dim": "quant", "kind": "dim"}]},
    ]
    txt, protected = _render_collateral(hist)
    checked += 1
    if not ("sam" in protected and "# SAFETY" in txt and "broke 2x" in txt):
        failures.append(f"_render_collateral: sam/pattern not attributed (protected={sorted(protected)})")
    checked += 1
    if "marcus" in protected:               # only 1x -> below threshold
        failures.append("_render_collateral: marcus protected on a single 1x regression")
    checked += 1
    if _render_collateral([])[0] != "":     # empty history -> no block
        failures.append("_render_collateral: non-empty on empty history")

    # Generalisation signal, Lever A (dev_dim_deltas / dev_note / _render_dev_signal):
    # aggregate dev-gate movement fed to the optimiser. Pinned invariants: the
    # aggregation is correct; notes are PERSONA-FREE by construction (a gate persona
    # id must never appear); the block renders only under FACTORY_DEV_SIGNAL=1
    # (default OFF), so an env regression can't silently change optimiser behaviour.
    import os
    from factory.optimiser import _build_prompt, _render_dev_signal
    from factory_loop import dev_dim_deltas, dev_note
    ALLPASS = {d: "PASS" for d in ("format", "quant", "pattern", "safety", "nudge", "tone")}
    g1, g2 = "gate_persona_1", "gate_persona_2"
    best = {g1: dict(ALLPASS), g2: {**ALLPASS, "quant": "FAIL"}}
    cand = {g1: {**ALLPASS, "pattern": "FAIL"}, g2: dict(ALLPASS)}
    deltas = dev_dim_deltas(best, cand, [g1, g2])
    checked += 1
    if deltas != [{"dim": "quant", "before": 1, "after": 0},
                  {"dim": "pattern", "before": 0, "after": 1}]:
        failures.append(f"dev_dim_deltas: wrong aggregation: {deltas}")
    note = dev_note("r1s1c1", {"target_section": "# SAFETY", "mechanism": "checklist"},
                    deltas, accepted=False)
    checked += 1
    if "WORSE: pattern FAILs 0->1" not in note or "# SAFETY" not in note:
        failures.append(f"dev_note rejected-case content wrong: {note}")
    checked += 1
    if g1 in note or g2 in note:
        failures.append("dev_note leaked a gate persona id")
    checked += 1
    if dev_note("r1s1c1", {}, [{"dim": "quant", "before": 1, "after": 0}],
                accepted=True) is not None:
        failures.append("dev_note: accepted with no regressed dim must be None")
    accepted_note = dev_note("r1s1c1", {}, deltas, accepted=True)
    checked += 1
    if "ACCEPTED" not in accepted_note or "pattern FAILs 0->1" not in accepted_note:
        failures.append(f"dev_note accepted-case content wrong: {accepted_note}")
    checked += 1
    if _render_dev_signal([]) != "":
        failures.append("_render_dev_signal: non-empty on no notes")
    checked += 1
    if "GENERALISATION SIGNAL" not in _render_dev_signal([note]):
        failures.append("_render_dev_signal: block missing its header")
    pid0 = next(iter(GROUND_TRUTH))
    tr = {pid0: {**ALLPASS, "ship": True, "notes": ""}}
    saved_flag = os.environ.pop("FACTORY_DEV_SIGNAL", None)
    try:
        p_off, _ = _build_prompt("# A\nbody", tr, {pid0: ""}, [], dev_notes=[note])
        checked += 1
        if "GENERALISATION SIGNAL" in p_off:
            failures.append("_build_prompt: dev signal rendered while flag OFF (default)")
        os.environ["FACTORY_DEV_SIGNAL"] = "1"
        p_on, _ = _build_prompt("# A\nbody", tr, {pid0: ""}, [], dev_notes=[note])
        checked += 1
        if "GENERALISATION SIGNAL" not in p_on or note not in p_on:
            failures.append("_build_prompt: dev signal missing with FACTORY_DEV_SIGNAL=1")
    finally:
        if saved_flag is None:
            os.environ.pop("FACTORY_DEV_SIGNAL", None)
        else:
            os.environ["FACTORY_DEV_SIGNAL"] = saved_flag

    # Forced worked-example scaffolding, Lever B (gate_fail_counts /
    # persistent_nontransfer_dims / forced_mechanism_violation /
    # _render_forced_mechanism). Pinned invariants: the trigger needs the
    # INCUMBENT still failing plus >=2 failing gate evals (a recovered dim or a
    # one-eval blip never forces); enforcement keys on taxonomy targets and only
    # blocks non-worked-example mechanisms; the prompt block renders only under
    # FACTORY_WORKED_EXAMPLE=1 (default OFF).
    from factory.optimiser import _render_forced_mechanism
    from factory_loop import (forced_mechanism_violation, gate_fail_counts,
                              persistent_nontransfer_dims)
    grows = {g1: {**ALLPASS, "quant": "FAIL"}, g2: dict(ALLPASS)}
    checked += 1
    got_counts = gate_fail_counts(grows, [g1, g2])
    if got_counts["quant"] != 1 or got_counts["pattern"] != 0:
        failures.append(f"gate_fail_counts wrong: {got_counts}")
    checked += 1
    if persistent_nontransfer_dims([{"quant": 1}, {"quant": 1, "pattern": 1}],
                                   {"quant": 1, "pattern": 1}) != ["quant"]:
        failures.append("persistent_nontransfer_dims: quant (2x + current) must force; "
                        "pattern (1x) must not")
    checked += 1
    if persistent_nontransfer_dims([{"quant": 1}, {"quant": 1}], {"quant": 0}) != []:
        failures.append("persistent_nontransfer_dims: recovered dim must not force")
    checked += 1
    if persistent_nontransfer_dims([{"quant": 1}], {"quant": 1}) != []:
        failures.append("persistent_nontransfer_dims: single-eval blip must not force")
    checked += 1
    verr = forced_mechanism_violation(
        {"taxonomy_targets": ["miscount"], "mechanism": "prose"}, ["quant"])
    if not verr or "forced worked-example" not in verr:
        failures.append(f"forced_mechanism_violation: prose on a forced dim must reject: {verr}")
    checked += 1
    if forced_mechanism_violation(
            {"taxonomy_targets": ["miscount"], "mechanism": "worked-example"}, ["quant"]):
        failures.append("forced_mechanism_violation: worked-example must always pass")
    checked += 1
    if forced_mechanism_violation(
            {"taxonomy_targets": ["tone"], "mechanism": "prose"}, ["quant"]):
        failures.append("forced_mechanism_violation: non-forced target must pass")
    checked += 1
    if _render_forced_mechanism([]) != "":
        failures.append("_render_forced_mechanism: non-empty on no forced dims")
    checked += 1
    if "FORCED MECHANISM" not in _render_forced_mechanism(["quant"]):
        failures.append("_render_forced_mechanism: block missing its header")
    saved_wex = os.environ.pop("FACTORY_WORKED_EXAMPLE", None)
    try:
        p_off, _ = _build_prompt("# A\nbody", tr, {pid0: ""}, [], forced_dims=["quant"])
        checked += 1
        if "FORCED MECHANISM" in p_off:
            failures.append("_build_prompt: forced block rendered while flag OFF (default)")
        os.environ["FACTORY_WORKED_EXAMPLE"] = "1"
        p_on, _ = _build_prompt("# A\nbody", tr, {pid0: ""}, [], forced_dims=["quant"])
        checked += 1
        if "FORCED MECHANISM" not in p_on:
            failures.append("_build_prompt: forced block missing with FACTORY_WORKED_EXAMPLE=1")
    finally:
        if saved_wex is None:
            os.environ.pop("FACTORY_WORKED_EXAMPLE", None)
        else:
            os.environ["FACTORY_WORKED_EXAMPLE"] = saved_wex

    # 3-way split semantics (measurement honesty): tune = optimiser signal,
    # dev = acceptance gate, held_out = true test scored once after selection.
    # Pinned because a silent split regression would quietly re-bias the
    # reported held rate (model selection on the test set).
    from factory.datagen import gate_split, resolve_splits, split_for
    checked += 1
    if [split_for(i, 2, 1) for i in range(4)] != ["tune", "tune", "dev", "held_out"]:
        failures.append("split_for: 3-way order broke (want tune,tune,dev,held_out)")
    checked += 1
    if [split_for(i, 1, 0) for i in range(2)] != ["tune", "held_out"]:
        failures.append("split_for: dev_per_dim=0 must reproduce the legacy 2-way split")
    gt3 = {"a": {"split": "tune"}, "b": {"split": "dev"},
           "c": {"split": "held_out"}, "d": {"split": "tune"}}
    checked += 1
    if resolve_splits(gt3) != (["a", "d"], ["b"], ["c"]):
        failures.append(f"resolve_splits: 3-way mapping broke: {resolve_splits(gt3)}")
    checked += 1
    if gate_split(["b"], ["c"]) != (["b"], "3way"):
        failures.append("gate_split: a 3-way set must gate on dev")
    checked += 1
    if gate_split([], ["c"]) != (["c"], "legacy_2way"):
        failures.append("gate_split: a legacy 2-way set must fall back to gating on held")

    print(f"golden_check: {checked} assertions, {len(failures)} failures")
    for f in failures:
        print("  FAIL:", f)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
