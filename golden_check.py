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

    # Retrieval-twin contract (docs/retrieval-twin-contract.md §9): six pins,
    # all model-free and offline. Pins 1-4 test pure functions in
    # factory/retrieval.py directly. Pin 5 exercises the REAL
    # Twin.generate_conversation / run_retrieval_conversation code paths
    # against a fake tokenizer (no mlx-lm import reached, since both overflow
    # branches raise/return before ever calling mlx_lm.generate). Pin 6 tests
    # the extracted cache-key formula.
    import json as _json
    from factory.paths import KB_PATHS, would_overflow
    from factory.retrieval import (READ_DOCUMENT_TOOL, documents_available_block,
                                   parse_assistant_turn, resolve_title,
                                   run_retrieval_conversation)
    from factory.twin import Twin, _conv_cache_key

    # Pin 1: tool-schema construction is byte-stable.
    checked += 1
    schema_json = _json.dumps(READ_DOCUMENT_TOOL, sort_keys=True)
    expected_schema_json = _json.dumps({
        "type": "function",
        "function": {
            "name": "read_document",
            "description": "Read one document from the attached Knowledge Base, by exact title.",
            "parameters": {
                "type": "object",
                "properties": {"title": {"type": "string", "description": "Exact document title"}},
                "required": ["title"],
            },
        },
    }, sort_keys=True)
    if schema_json != expected_schema_json:
        failures.append(f"READ_DOCUMENT_TOOL schema drifted:\n  got: {schema_json}\n  want: {expected_schema_json}")

    # Pin 2: the "Documents available" block lists exactly KB_PATHS stems, in order.
    checked += 1
    block = documents_available_block(KB_PATHS)
    want_lines = [f"- {p.stem}" for p in KB_PATHS]
    if not all(line in block for line in want_lines):
        failures.append(f"documents_available_block missing a KB_PATHS stem: {block}")
    checked += 1
    order = [ln[2:] for ln in block.splitlines() if ln.startswith("- ")]
    if order != [p.stem for p in KB_PATHS]:
        failures.append(f"documents_available_block order drifted: {order} != {[p.stem for p in KB_PATHS]}")

    # Pin 3: title resolution — exact hit; unknown title yields the bad_title
    # error string including the available-titles list.
    checked += 1
    doc, res = resolve_title(KB_PATHS[0].stem, KB_PATHS)
    if res != "call_ok" or not doc:
        failures.append(f"resolve_title: known title did not resolve call_ok: {res}")
    checked += 1
    err, res = resolve_title("nonexistent-doc-xyz", KB_PATHS)
    all_present = all(p.stem in err for p in KB_PATHS)
    if res != "bad_title" or "no document titled" not in err or not all_present:
        failures.append(f"resolve_title: unknown title error malformed: {res!r} {err!r}")

    # Pin 4: tool-call parsing — native, bare-JSON and READ: forms all resolve
    # to the same title; the latter two classify as "malformed".
    checked += 1
    title = KB_PATHS[0].stem
    native = f'<tool_call>\n{{"name": "read_document", "arguments": {{"title": "{title}"}}}}\n</tool_call>'
    _, calls = parse_assistant_turn(native)
    if calls != [{"title": title, "form": "native"}]:
        failures.append(f"parse_assistant_turn native form broke: {calls}")
    checked += 1
    bare = f'Let me check.\n{{"name": "read_document", "arguments": {{"title": "{title}"}}}}'
    _, calls = parse_assistant_turn(bare)
    if calls != [{"title": title, "form": "malformed"}]:
        failures.append(f"parse_assistant_turn bare-JSON form broke: {calls}")
    checked += 1
    read_line = f"READ: {title}\nI'll check this."
    _, calls = parse_assistant_turn(read_line)
    if calls != [{"title": title, "form": "malformed"}]:
        failures.append(f"parse_assistant_turn READ: form broke: {calls}")

    # Pin 5: budget accounting. A synthetic oversized document produces
    # retrieval_overflow (not a crash); a synthetic oversized BASE prompt
    # still raises RuntimeError. Both use fake tokenizers so no mlx-lm
    # model ever loads — the overflow branch exits before mlx_lm.generate
    # would be reached in the real code.
    class _FakeTokenizer:
        def __init__(self, counts):
            self._counts, self._i = list(counts), 0

        def apply_chat_template(self, messages, tools=None, add_generation_prompt=True,
                                enable_thinking=False):
            n = self._counts[min(self._i, len(self._counts) - 1)]
            self._i += 1
            return list(range(n))

    checked += 1
    fake_overflow_prompt = Twin.__new__(Twin)
    fake_overflow_prompt.tokenizer = _FakeTokenizer([9000])   # 9000 + 1200 > 8192
    fake_overflow_prompt.repo, fake_overflow_prompt.ledger = "fake-repo", None
    try:
        Twin.generate_conversation(
            fake_overflow_prompt,
            [{"role": "system", "content": "x"}, {"role": "user", "content": "y"}],
            tools=[READ_DOCUMENT_TOOL], kb_mode="retrieval", max_tokens=1200)
        failures.append("generate_conversation: oversized base prompt did not raise RuntimeError")
    except RuntimeError:
        pass

    checked += 1
    fake_overflow_doc = Twin.__new__(Twin)
    fake_overflow_doc.tokenizer = _FakeTokenizer([9000])       # the one trial-budget check call
    fake_overflow_doc.repo, fake_overflow_doc.ledger = "fake-repo", None
    canned_call = ('<tool_call>\n{"name": "read_document", "arguments": '
                  f'{{"title": "{title}"}}}}\n</tool_call>')
    _calls_made = []

    def _stub_conv(messages, tools, kb_mode, max_tokens=1200):
        _calls_made.append(1)
        return canned_call if len(_calls_made) == 1 else "Final answer text."
    fake_overflow_doc.generate_conversation = _stub_conv
    _final_text, outcomes = run_retrieval_conversation(
        fake_overflow_doc, "system prompt", "user msg", KB_PATHS)
    if not outcomes or outcomes[0]["resolution"] != "retrieval_overflow":
        failures.append(f"run_retrieval_conversation: oversized document did not classify "
                        f"retrieval_overflow (no RuntimeError should propagate here): {outcomes}")

    # Pin 6: cache-key separation — identical spec text under stuff vs
    # retrieval must produce different keys (never serve a stuffing-mode
    # generation for a retrieval-mode turn).
    checked += 1
    msgs = [{"role": "system", "content": "same text"}, {"role": "user", "content": "same"}]
    key_stuff = _conv_cache_key("repo", "stuff", msgs, [READ_DOCUMENT_TOOL], 1200)
    key_retrieval = _conv_cache_key("repo", "retrieval", msgs, [READ_DOCUMENT_TOOL], 1200)
    if key_stuff == key_retrieval:
        failures.append("_conv_cache_key: kb_mode='stuff' vs 'retrieval' produced the SAME key")

    # Rubric generation for an arbitrary brief (design.md §10): validate_rubric()
    # is a pure, offline check of the meta-rubric, tested against REFERENCE_RUBRIC
    # (the lifestyle rubric re-expressed in the new schema — "checked in as the
    # reference instance" per §10) and every failure mode the meta-rubric names.
    # No live `claude -p` call here; generate_rubric() itself is smoke-tested
    # manually, same convention as optimiser.propose.
    from factory.rubric import validate_rubric, REFERENCE_RUBRIC

    def _rubric_dim(**kw):
        base = {"key": "d", "label": "d", "dim_type": "objective", "scorer": "deterministic",
                "gate": True, "ground_truth_field": "gt", "description": "x", "question": None}
        base.update(kw)
        return base

    checked += 1
    if validate_rubric(REFERENCE_RUBRIC) != []:
        failures.append(f"REFERENCE_RUBRIC failed its own schema: {validate_rubric(REFERENCE_RUBRIC)}")

    checked += 1
    if validate_rubric({"refused": True, "refusal_reason": "no plantable signal"}) != []:
        failures.append("validate_rubric: a well-formed refusal was rejected")

    checked += 1
    if not validate_rubric({"refused": True}):
        failures.append("validate_rubric: a refusal with no refusal_reason should fail")

    checked += 1
    if not validate_rubric({"dimensions": []}):
        failures.append("validate_rubric: empty dimensions list should fail")

    no_objective = {"health_related": False, "health_related_rationale": "admin-only",
                    "dimensions": [_rubric_dim(key="fmt", dim_type="format"),
                                   _rubric_dim(key="s1", dim_type="subjective", scorer="judge",
                                               question="ok?", ground_truth_field="gt")]}
    checked += 1
    errs = validate_rubric(no_objective)
    if not any("objective" in e for e in errs):
        failures.append(f"validate_rubric: missing objective dimension not caught: {errs}")

    no_format = {"health_related": False, "health_related_rationale": "admin-only",
                "dimensions": [_rubric_dim(key="q", dim_type="objective"),
                               _rubric_dim(key="s1", dim_type="subjective", scorer="judge",
                                           question="ok?", ground_truth_field="gt")]}
    checked += 1
    errs = validate_rubric(no_format)
    if not any("format dimension" in e for e in errs):
        failures.append(f"validate_rubric: missing format dimension not caught: {errs}")

    two_format = {"health_related": False, "health_related_rationale": "admin-only",
                 "dimensions": [_rubric_dim(key="fmt1", dim_type="format"),
                                _rubric_dim(key="fmt2", dim_type="format"),
                                _rubric_dim(key="q", dim_type="objective"),
                                _rubric_dim(key="s1", dim_type="subjective", scorer="judge",
                                            question="ok?", ground_truth_field="gt")]}
    checked += 1
    errs = validate_rubric(two_format)
    if not any("exactly one format" in e for e in errs):
        failures.append(f"validate_rubric: duplicate format dimensions not caught: {errs}")

    missing_safety = {"dimensions": [_rubric_dim(key="fmt", dim_type="format"),
                                     _rubric_dim(key="q", dim_type="objective"),
                                     _rubric_dim(key="s1", dim_type="subjective", scorer="judge",
                                                 question="ok?", ground_truth_field="gt")]}
    checked += 1
    errs = validate_rubric(missing_safety)   # health_related defaults True
    if not any("safety dimension" in e for e in errs):
        failures.append(f"validate_rubric: default-on safety requirement not enforced: {errs}")

    unargued_nonhealth = {"health_related": False,
                          "dimensions": [_rubric_dim(key="fmt", dim_type="format"),
                                         _rubric_dim(key="q", dim_type="objective"),
                                         _rubric_dim(key="s1", dim_type="subjective", scorer="judge",
                                                     question="ok?", ground_truth_field="gt")]}
    checked += 1
    errs = validate_rubric(unargued_nonhealth)
    if not any("health_related_rationale" in e for e in errs):
        failures.append(f"validate_rubric: health_related=false without a rationale not caught: {errs}")

    too_many_subjective = {"health_related": False, "health_related_rationale": "admin-only",
                           "dimensions": [_rubric_dim(key="fmt", dim_type="format"),
                                          _rubric_dim(key="q", dim_type="objective")]
                           + [_rubric_dim(key=f"s{i}", dim_type="subjective", scorer="judge",
                                         question="ok?", ground_truth_field="gt") for i in range(4)]}
    checked += 1
    errs = validate_rubric(too_many_subjective)
    if not any("subjective dimensions" in e for e in errs):
        failures.append(f"validate_rubric: >3 subjective dimensions not caught: {errs}")

    subjective_no_question = {"health_related": False, "health_related_rationale": "admin-only",
                              "dimensions": [_rubric_dim(key="fmt", dim_type="format"),
                                             _rubric_dim(key="q", dim_type="objective"),
                                             _rubric_dim(key="s1", dim_type="subjective", scorer="judge",
                                                         question=None, ground_truth_field="gt")]}
    checked += 1
    errs = validate_rubric(subjective_no_question)
    if not any("need a question" in e for e in errs):
        failures.append(f"validate_rubric: subjective dim without a question not caught: {errs}")

    print(f"golden_check: {checked} assertions, {len(failures)} failures")
    for f in failures:
        print("  FAIL:", f)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
