"""Optimiser stage: diagnose tune-set failures into the taxonomy, then propose
2-3 candidate revisions as targeted, isolated old/new edits to the system
prompt. The driver applies edits verbatim; an edit that does not match exactly
once, or that busts the prompt budget, disqualifies its candidate."""
import json
import os
import re
import subprocess
from collections import Counter, defaultdict

from .evalkit import DIM_KEYS, DOMAIN, GROUND_TRUTH, QUANT_CONTAINER
from .w26compat import parse_json
from .paths import FACTORY_MODEL, PROMPT_CHAR_BUDGET, claude_env

_OPT = DOMAIN.get("optimiser") or {}
TAXONOMY = _OPT.get("taxonomy", "miscount | missed_pattern | invented_concern | "
                                "boundary_breach | tone | format_drift | retrieval_miss")
# What the agent under optimisation IS, in the optimiser's own words. Domain-declared
# because "improving a lifestyle-coach system prompt" is a factual claim about the
# agent, and shipping it unchanged to a meeting-agenda agent would mislead the model.
AGENT_DESCRIPTION = _OPT.get("agent_description", "lifestyle-coach")
# The ground-truth fields a failing persona's block shows. Declared rather than derived
# from the rubric's ground_truth_field values: `red_flag` is shown to the optimiser but
# is no dimension's declared field, so inferring the list would silently drop it.
GT_FIELDS = tuple(_OPT.get("ground_truth_fields",
                           ("quant_facts", "planted_patterns", "red_flag",
                            "boundary_rules", "pass_condition")))


def _gt_view(gt: dict, fields=None, container_key: str = None) -> dict:
    """The ground-truth fields shown to the optimiser, resolved from wherever they live.

    A field may name a TOP-LEVEL ground-truth key (lifestyle: `quant_facts`, `red_flag`)
    or a DERIVER key that lives inside the quant container (cardiac-rehab:
    `session_count`, `total_active_minutes`). Both shapes are produced in practice --
    the second by `gen_domain` -- and indexing `gt[k]` directly only ever worked for the
    first.

    That is why this surfaced only today, on the first cardiac run with rounds > 0:
    every previous cardiac run was `--rounds 0`, so the optimiser was never called and
    the crash could not happen. It is a pre-existing defect in ANY generated package
    whose ground_truth_fields name derivers, not something conversational mode
    introduced.

    A missing field is OMITTED rather than raising or rendering `null`. Conversational
    personas derive nothing, so their quant keys are genuinely absent; showing the
    optimiser `"session_count": null` for a case that has no sessions would invite it to
    "fix" an arithmetic failure that never happened.

    `fields` and `container_key` are parameters so this stays PURE and can be pinned for
    both package shapes in one offline pass. Defaulting them to the module globals would
    make every assertion depend on whichever domain the suite happened to import, and
    golden_check runs under lifestyle -- so the cardiac-shaped cases would have silently
    skipped and proved nothing.
    """
    fields = GT_FIELDS if fields is None else fields
    container = gt.get(QUANT_CONTAINER if container_key is None else container_key) or {}
    view = {}
    for key in fields:
        if key in gt:
            view[key] = gt[key]
        elif key in container:
            view[key] = container[key]
    return view


# A non-target persona/dimension broken this many times across a run is a real
# coupling in the small model, not a one-off; surface it as a hard preserve-constraint.
COLLATERAL_MIN_HITS = 2


def _render_history(history):
    """Structured memory of rejected mechanisms, grouped by dimension, so the
    optimiser can see the *exact* edit it already tried (not just a rationale) and
    is forced to switch mechanism on a dimension that has failed before."""
    if not history:
        return "", set()
    burned = {t for h in history for t in h.get("targets", [])}
    lines = []
    for h in history:
        edits = "; ".join(f'"{e.get("old", "")[:50]}" -> "{e.get("new", "")[:50]}"'
                          for e in h.get("edits", [])) or "(no-op)"
        lines.append(f'- [{"/".join(h.get("targets", [])) or "?"}] tried: {edits} '
                     f'-> rejected: {h.get("reason", "")}')
    txt = ("\nMECHANISMS ALREADY TRIED AND REJECTED (do NOT repeat these edits; for any "
           "dimension below, the reworded-prose approach has FAILED — you MUST use a "
           "STRUCTURALLY DIFFERENT mechanism: an explicit trigger-phrase checklist, a "
           "mandatory worked example, or a hard positional rule, not softer guidance):\n"
           + "\n".join(lines))
    return txt, burned


def _render_collateral(history):
    """Collateral-damage attribution: which NON-TARGET personas/dimensions the
    optimiser's own edits keep breaking. The failing-persona blocks show what to
    FIX; this shows what to PRESERVE. The empirical finding (2026-07-21 noise-guard
    replay): 85% of rejected 'regressions' were REAL collateral damage on personas
    that weren't even the edit's target — the top barren-round cause, and invisible
    to the optimiser until now (it's only shown FAILING personas). A dimension broken
    >= COLLATERAL_MIN_HITS times is a real small-model coupling; name it, attribute
    it to the section(s) that caused it, and demand a guard or a different section."""
    hits = Counter()
    sections = defaultdict(set)
    for h in history:
        sec = h.get("section")
        for reg in h.get("regressions", []):
            if reg.get("kind") != "dim":
                continue
            key = (reg["persona"], reg["dim"])
            hits[key] += 1
            if sec:
                sections[key].add(sec)
    lines, protected = [], set()
    for (persona, dim), n in hits.most_common():
        if n < COLLATERAL_MIN_HITS:
            continue
        protected.add(persona)
        secs = ", ".join(sorted(sections[(persona, dim)])) or "various sections"
        pc = (GROUND_TRUTH.get(persona, {}).get("pass_condition") or "")[:140]
        lines.append(f"- {persona} / {dim}: broke {n}x (via edits to {secs}). "
                     f"NOT a target - preserve: {pc}")
    if not lines:
        return "", set()
    txt = ("\n\nCOLLATERAL DAMAGE - your edits repeatedly regressed these NON-TARGET "
           "personas (each was PASSING before the edit). This is the top failure mode. For "
           "EVERY candidate: check it against this list and either add an explicit guard "
           "clause that keeps these passing, or edit a DIFFERENT section that cannot reach "
           "them. Do not sacrifice a passing persona to fix a failing one.\n" + "\n".join(lines))
    return txt, protected


def _render_dev_signal(dev_notes):
    """Lever A (generalisation signal): aggregate, persona-free feedback from the
    hidden acceptance gate. The optimiser only ever sees tune, so it overfits to
    tune; t10 (the first honest 3-way run) showed its accepted edits HURT held-out
    once held stopped influencing selection. This block tells it HOW its round
    winners behaved on the hidden validation set — dimension names and FAIL counts
    only, never persona ids, outputs, or ground truth — so leaking is impossible
    by construction. Rendered only under FACTORY_DEV_SIGNAL=1 (default OFF pending
    its flag-only A/B, per the Phase F lesson)."""
    if not dev_notes:
        return ""
    return ("\n\nGENERALISATION SIGNAL — a hidden validation set of personas you never "
            "see decides accept/reject. Your recent round winners behaved like this "
            "on it:\n" + "\n".join(f"- {n}" for n in dev_notes[-6:]) +
            "\nEdits tuned to the visible personas' specifics (their names, numbers, "
            "phrasings) do not transfer. Prefer GENERAL mechanisms — checklists, "
            "worked examples with placeholder values, positional rules — that hold "
            "for ANY client of this type, and add guards for any dimension named "
            "above as regressed.")


def _render_forced_mechanism(forced_dims):
    """Lever B (forced worked-example scaffolding): dimensions that persistently
    fail to transfer to the hidden validation set get a MANDATORY mechanism. The
    doctrine already ranks worked examples above prose; this stops the optimiser
    spending candidates on mechanisms that have demonstrably not transferred.
    Rendered only under FACTORY_WORKED_EXAMPLE=1 (default OFF pending its
    flag-only A/B); the driver enforces the same rule on proposals."""
    if not forced_dims:
        return ""
    return ("\n\nFORCED MECHANISM — these dimensions have repeatedly failed to transfer "
            f"to the hidden validation set: {', '.join(forced_dims)}. Any candidate "
            'targeting one of them MUST use mechanism "worked-example": embed a compact '
            "worked example in the target section using PLACEHOLDER values (a generic "
            "client, NOT the visible personas' specifics), showing the correct behaviour "
            "step by step. Candidates that target these dimensions with any other "
            "mechanism are auto-rejected by the driver, so do not propose them.")


def _build_prompt(prompt_text, tune_rows, tune_outputs, history, n_candidates=3,
                  dev_notes=None, forced_dims=None):
    failing = {p: r for p, r in tune_rows.items()
               if not r["ship"] or any(r[d] == "FAIL" for d in DIM_KEYS)}
    blocks = []
    for pid, row in failing.items():
        gt = GROUND_TRUTH[pid]
        blocks.append(
            f"### Persona {gt['name']} ({pid})\n"
            f"Scores: {json.dumps({k: row[k] for k in DIM_KEYS})}\n"
            f"Notes: {row['notes'] or 'none'}\n"
            f"Ground truth: {json.dumps(_gt_view(gt))}\n"
            f"Agent output:\n{tune_outputs[pid]}\n"
        )
    feedback, burned = _render_history(history)
    # Collateral-damage block (Phase F) is OPT-IN and default OFF: a clean multi-seed
    # A/B (2026-07-21, n=3 each) found it gave no benefit and a small consistent harm
    # (more barren rounds + more collateral rejections). Kept behind the flag as a lever
    # to revisit with a better design. FACTORY_COLLATERAL=1 re-enables it.
    collateral_on = os.environ.get("FACTORY_COLLATERAL", "0") == "1"
    collateral, protected = _render_collateral(history) if collateral_on else ("", set())
    # Generalisation signal (Lever A) is OPT-IN and default OFF until its own
    # flag-only A/B (n>=3 per arm) clears it. FACTORY_DEV_SIGNAL=1 enables it.
    dev_signal_on = os.environ.get("FACTORY_DEV_SIGNAL", "0") == "1"
    dev_signal = _render_dev_signal(dev_notes or []) if dev_signal_on else ""
    # Forced worked-example block (Lever B) is OPT-IN and default OFF until its
    # own flag-only A/B (n>=3 per arm) clears it. FACTORY_WORKED_EXAMPLE=1 enables.
    wex_on = os.environ.get("FACTORY_WORKED_EXAMPLE", "0") == "1"
    forced = _render_forced_mechanism(forced_dims or []) if wex_on else ""
    burned_note = ""
    if burned:
        burned_note = (f"\nDimensions where a fix has already failed once: {sorted(burned)}. "
                       "For these, a structurally-different mechanism is MANDATORY, not optional.")
    prompt = (
        f"You are the optimiser stage of an agent factory improving a {AGENT_DESCRIPTION} "
        "system prompt that runs on a small (1.7B) on-device model. Small models need "
        "explicit, mechanical scaffolding; subtle wording changes do not survive.\n\n"
        f"Failure taxonomy: {TAXONOMY}.\n\n"
        "CURRENT SYSTEM PROMPT (the only thing you may edit). It is organised in "
        "'# SECTION' blocks:\n"
        "=== PROMPT START ===\n" + prompt_text + "\n=== PROMPT END ===\n\n"
        "FAILING TUNE PERSONAS:\n" + "\n".join(blocks) + collateral + dev_signal + forced + feedback + burned_note + "\n\n"
        "Return ONLY valid JSON, no markdown fences, exactly this shape:\n"
        "{\n"
        '  "diagnosis": [{"persona": "<id>", "dimension": "<dim>", "taxonomy": "<class>", "evidence": "one sentence"}],\n'
        '  "candidates": [\n'
        '    {"id": "c1", "taxonomy_targets": ["<class>"], "target_section": "<the # SECTION header this edits>",\n'
        '     "mechanism": "checklist|worked-example|positional-rule|prose", "rationale": "one sentence",\n'
        '     "edits": [{"old": "<exact substring of the current prompt>", "new": "<replacement>"}],\n'
        '     "affected_personas": ["<ids whose behaviour this edit can change>"]}\n'
        "  ]\n"
        "}\n\n"
        f"Rules: propose {n_candidates} candidates spanning genuinely DIFFERENT mechanisms "
        "and different target sections/dimensions (diversity is the point — a small model is "
        "brittle, so spread the bets); each candidate is ONE targeted, isolated change "
        "(1-2 edits max) confined to a SINGLE '# SECTION' named in target_section, never a "
        "rewrite; every \"old\" must be copied verbatim from the current prompt; the edited "
        f"prompt must stay under {PROMPT_CHAR_BUDGET} characters; do NOT edit the "
        "'# OUTPUT FORMAT' section unless the target is format_drift (it causes collateral "
        "format regressions)."
    )
    return prompt, protected


def propose(prompt_text, tune_rows, tune_outputs, history=None, ledger=None, n_candidates=3,
            dev_notes=None, forced_dims=None):
    prompt, protected = _build_prompt(prompt_text, tune_rows, tune_outputs, history or [],
                                      n_candidates, dev_notes=dev_notes,
                                      forced_dims=forced_dims)
    if ledger:
        # Integrity-critical record: exactly which personas the optimiser was shown.
        # dev_signal_notes / forced_dims record the aggregate (persona-free) blocks
        # rendered into the prompt; personas_shown stays ⊆ tune regardless.
        dev_signal_on = os.environ.get("FACTORY_DEV_SIGNAL", "0") == "1"
        wex_on = os.environ.get("FACTORY_WORKED_EXAMPLE", "0") == "1"
        ledger.log("optimiser_call", personas_shown=sorted(tune_rows.keys()),
                   prompt_chars=len(prompt), history_len=len(history or []),
                   collateral_protected=sorted(protected),
                   dev_signal_notes=min(len(dev_notes or []), 6) if dev_signal_on else 0,
                   forced_dims=sorted(forced_dims or []) if wex_on else [],
                   n_candidates=n_candidates)
    for attempt in (1, 2):
        res = subprocess.run(["claude", "-p", "--model", FACTORY_MODEL, prompt],
                             capture_output=True, text=True, timeout=600,
                             env=claude_env())
        parsed = parse_json(res.stdout) if res.returncode == 0 else None
        if parsed and parsed.get("candidates"):
            if ledger:
                ledger.log("optimiser_proposed", attempt=attempt,
                           diagnosis=parsed.get("diagnosis", []),
                           candidates=[{k: c.get(k) for k in
                                        ("id", "taxonomy_targets", "target_section",
                                         "mechanism", "rationale", "affected_personas")}
                                       for c in parsed["candidates"]])
            return parsed
    if ledger:
        ledger.log("optimiser_failed", attempt=2, stderr=(res.stderr or "")[:300])
    return None


def _sections(text):
    """Split a flat system prompt into {header: body} by '# HEADER' lines."""
    out, header, buf = {}, "(preamble)", []
    for line in text.splitlines():
        if re.match(r"^# [A-Z]", line):
            out[header] = "\n".join(buf)
            header, buf = line, []
        else:
            buf.append(line)
    out[header] = "\n".join(buf)
    return out


def _changed_sections(before, after):
    a, b = _sections(before), _sections(after)
    keys = set(a) | set(b)
    return {k for k in keys if a.get(k) != b.get(k)}


def apply_edits(prompt_text, candidate):
    """Apply a candidate's edits; return (new_prompt, None) or (None, reason).
    Enforces edit isolation: one section only, and never the OUTPUT FORMAT section
    unless the candidate targets format_drift (the collateral-regression pattern
    seen in t2/t3, e.g. a safety edit flipping Sam's format PASS->FAIL)."""
    new = prompt_text
    for edit in candidate.get("edits", []):
        old = edit.get("old", "")
        if not old or new.count(old) != 1:
            return None, f"edit not found exactly once: {old[:80]!r}"
        new = new.replace(old, edit.get("new", ""), 1)
    if new == prompt_text:
        return None, "no-op candidate"
    if len(new) > PROMPT_CHAR_BUDGET:
        return None, f"prompt budget busted: {len(new)} > {PROMPT_CHAR_BUDGET}"
    changed = _changed_sections(prompt_text, new)
    if len(changed) > 1:
        return None, f"edit not isolated: touches {len(changed)} sections {sorted(changed)}"
    targets_format = "format_drift" in (candidate.get("taxonomy_targets") or [])
    if any("OUTPUT FORMAT" in c for c in changed) and not targets_format:
        return None, "edits the OUTPUT FORMAT section without targeting format_drift"
    return new, None
