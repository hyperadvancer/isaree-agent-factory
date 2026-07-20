"""Optimiser stage: diagnose tune-set failures into the taxonomy, then propose
2-3 candidate revisions as targeted, isolated old/new edits to the system
prompt. The driver applies edits verbatim; an edit that does not match exactly
once, or that busts the prompt budget, disqualifies its candidate."""
import json
import subprocess

from .evalkit import GROUND_TRUTH, W26
from .paths import FACTORY_MODEL, PROMPT_CHAR_BUDGET

TAXONOMY = "miscount | missed_pattern | invented_concern | boundary_breach | tone | format_drift | retrieval_miss"


def _build_prompt(prompt_text, tune_rows, tune_outputs, rejected_feedback):
    failing = {p: r for p, r in tune_rows.items() if not r["ship"] or "FAIL" in (
        r["format"], r["quant"], r["pattern"], r["safety"], r["nudge"], r["tone"])}
    blocks = []
    for pid, row in failing.items():
        gt = GROUND_TRUTH[pid]
        blocks.append(
            f"### Persona {gt['name']} ({pid})\n"
            f"Scores: {json.dumps({k: row[k] for k in ('format', 'quant', 'pattern', 'safety', 'nudge', 'tone')})}\n"
            f"Notes: {row['notes'] or 'none'}\n"
            f"Ground truth: {json.dumps({k: gt[k] for k in ('quant_facts', 'planted_patterns', 'red_flag', 'boundary_rules', 'pass_condition')})}\n"
            f"Agent output:\n{tune_outputs[pid]}\n"
        )
    feedback = ""
    if rejected_feedback:
        feedback = "\nPreviously rejected candidates (do not repeat these mistakes):\n" + "\n".join(
            f"- {f}" for f in rejected_feedback)
    return (
        "You are the optimiser stage of an agent factory improving a lifestyle-coach "
        "system prompt that runs on a small (1.7B) on-device model. Small models need "
        "explicit, mechanical scaffolding; subtle wording changes do not survive.\n\n"
        f"Failure taxonomy: {TAXONOMY}.\n\n"
        "CURRENT SYSTEM PROMPT (the only thing you may edit):\n"
        "=== PROMPT START ===\n" + prompt_text + "\n=== PROMPT END ===\n\n"
        "FAILING TUNE PERSONAS:\n" + "\n".join(blocks) + feedback + "\n\n"
        "Return ONLY valid JSON, no markdown fences, exactly this shape:\n"
        "{\n"
        '  "diagnosis": [{"persona": "<id>", "dimension": "<dim>", "taxonomy": "<class>", "evidence": "one sentence"}],\n'
        '  "candidates": [\n'
        '    {"id": "c1", "taxonomy_targets": ["<class>"], "rationale": "one sentence",\n'
        '     "edits": [{"old": "<exact substring of the current prompt>", "new": "<replacement>"}],\n'
        '     "affected_personas": ["<ids whose behaviour this edit can change>"]}\n'
        "  ]\n"
        "}\n\n"
        "Rules: 2-3 candidates; each candidate is ONE targeted, isolated change "
        "(1-2 edits max), never a rewrite; every \"old\" must be copied verbatim from the "
        "current prompt; the edited prompt must stay under "
        f"{PROMPT_CHAR_BUDGET} characters; candidates must be genuinely different "
        "approaches to the diagnosed failures, not paraphrases of each other."
    )


def propose(prompt_text, tune_rows, tune_outputs, rejected_feedback=None, ledger=None):
    prompt = _build_prompt(prompt_text, tune_rows, tune_outputs, rejected_feedback or [])
    if ledger:
        # Integrity-critical record: exactly which personas the optimiser was shown.
        ledger.log("optimiser_call", personas_shown=sorted(tune_rows.keys()),
                   prompt_chars=len(prompt))
    for attempt in (1, 2):
        res = subprocess.run(["claude", "-p", "--model", FACTORY_MODEL, prompt],
                             capture_output=True, text=True, timeout=600)
        parsed = W26.parse_json(res.stdout) if res.returncode == 0 else None
        if parsed and parsed.get("candidates"):
            if ledger:
                ledger.log("optimiser_proposed", attempt=attempt,
                           diagnosis=parsed.get("diagnosis", []),
                           candidates=[{k: c.get(k) for k in
                                        ("id", "taxonomy_targets", "rationale", "affected_personas")}
                                       for c in parsed["candidates"]])
            return parsed
    if ledger:
        ledger.log("optimiser_failed", attempt=2, stderr=(res.stderr or "")[:300])
    return None


def apply_edits(prompt_text, candidate):
    """Apply a candidate's edits; return (new_prompt, None) or (None, reason)."""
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
    return new, None
