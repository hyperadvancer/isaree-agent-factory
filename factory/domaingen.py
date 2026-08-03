"""Derive a domain package's non-rubric sections from a brief.

Contract: `docs/domain-package-contract.md` §8 slice 4. Pairs with `rubric.py`:
`generate_rubric()` says WHAT to score, this says HOW to generate data for it.

The split is deliberate and mirrors the one made on 2026-07-28 for rubric generation:
a rubric is independently useful and independently testable, and a package can be
regenerated for an existing rubric without re-deriving the rubric itself.

**The prompt is built from the live registries** -- `derive.OPS`, `derive.CMPS`,
`stress.KNOWN`, `render.FORMATTERS` -- rather than from a hand-written list. So when
an op is added or removed, the instructions the model gets cannot silently drift out
of step with what `validate_domain` will actually accept. Retries feed the model its
own validation errors, exactly as `generate_rubric` does.

What this does NOT produce, and why: the **base system prompt** for the new agent and
its **KB**. Those are the artefacts the loop optimises and retrieves over; the spec
writer (`/build-isaree-agent`) and the KB builder (design.md §13, not started) own
them. A generated package therefore declares no `assets`, and a caller must supply a
prompt before a run. Contract §1 states this limit up front: this phase makes an
arbitrary rubric RUNNABLE, not an arbitrary brief self-serve.
"""
import json
import subprocess

from .derive import CMPS, OPS
from .domain import validate_domain
from .paths import FACTORY_MODEL, claude_env
from .render import FORMATTERS
from .stress import KNOWN as STRESS_PREDICATES
from .w26compat import parse_json

MAX_ATTEMPTS = 3


def _op_table():
    return "\n".join(
        f"  - {name}: requires {list(args) or 'no arguments'}"
        for name, (_fn, args) in sorted(OPS.items()))


def _prompt(brief, rubric, prior_errors=None):
    retry = ""
    if prior_errors:
        retry = ("\n\nYour previous attempt was REJECTED by the package validator for:\n"
                 + "\n".join(f"- {e}" for e in prior_errors)
                 + "\nFix these exactly; do not repeat them.")
    return (
        "Output a single JSON object and nothing else. Do not explain, do not inspect "
        "any files, do not narrate. This is a pure data-authoring task.\n\n"
        "You are the domain-package stage of an agent-testing factory. A rubric already "
        "says WHAT to score. Your job is to say HOW to generate synthetic test data for "
        "it, declaratively, so the factory can PLANT ground truth and compute it with "
        "pinned code rather than trusting a model's arithmetic.\n\n"
        f"BRIEF:\n{brief}\n\n"
        f"RUBRIC (already derived; do not change it):\n{json.dumps(rubric, indent=1)}\n\n"
        "Return ONLY valid JSON, no markdown fences, with these top-level keys:\n\n"
        "1. data_schema -- the shape of one generated case. EXACTLY two levels: a "
        "`subject` object of scalar fields, and `rows` (a list) whose entries have "
        "scalar `fields` and optional `lists` of FLAT subrecords. Deeper nesting is "
        "rejected. Shape:\n"
        '   {"subject": {"name": "str", "age": {"type":"int","min":18,"max":90}},\n'
        '    "rows": {"key": "<row label field>", "enum": [...optional fixed labels...],\n'
        '             "ordered": true|"subset"|false, "fields": {"<f>": {"type":"int|float|str|bool",\n'
        '             "min":..,"max":..,"nullable":true}},\n'
        '             "lists": {"<l>": {"<sub>": {"enum":[...]}, "<sub2>": {"type":"int"}}}}}\n'
        "   CHOOSE `ordered` DELIBERATELY -- it decides how many rows every persona can "
        "ever have. `true` means EVERY enum value must appear, in order: correct for a "
        "log of a PERIOD (a lifestyle week has a row per day because you sleep every "
        "night). `\"subset\"` means SOME enum values, in enum order, no duplicates: "
        "correct for a log of EVENTS (a patient exercises on some days, not all). "
        "Choosing `true` for an event log silently fixes every persona's row count, "
        "which makes any stratum about COUNTING vacuous and can put a derived total "
        "permanently out of range.\n\n"
        "2. derivers -- how each objective ground-truth value is COMPUTED from the rows. "
        "You choose WHICH derivation; you never write code. Supported ops:\n"
        f"{_op_table()}\n"
        f"   Comparators: {sorted(CMPS)}. 'in' takes a list value.\n"
        "   EVERY deriver must carry an `example` of the form "
        '{"rows": [...tiny fixture...], "expect": <value>}. The factory evaluates your '
        "op against your fixture and REJECTS the deriver unless it reproduces your "
        "expected value, so keep the fixture small and get the answer right.\n"
        '   Shape: {"<key>": {"op": "count_where", "field": "steps", "cmp": ">=", '
        '"value": 10000, "example": {"rows": [{"steps": 12000}], "expect": 1}}}\n'
        "   If a value the rubric needs cannot be computed with these ops, do NOT invent "
        "an op: leave that value out and note it in `refusals`.\n\n"
        "3. strata -- a list of the distinct WAYS the agent can fail, which is NOT the "
        "same list as the rubric's dimensions. One scoring dimension often needs several "
        "strata (a single 'safety' dimension might need separate strata for missing an "
        "escalation, crossing a boundary, and leaving its lane), because each needs a "
        "different planted setup. 3-6 strata.\n\n"
        "4. plants -- one entry per stratum: {\"quant_keys\": [deriver keys this stratum "
        'checks], "plant": "<instruction telling the data generator what to build in>", '
        'plus any ground-truth fields the judge needs (e.g. "pass_condition", '
        '"boundary_rules", "red_flag"). Every stratum needs an entry.\n'
        "   EVERY stratum's quant_keys must include EVERY deriver key that a gate "
        "objective dimension scores against -- including strata whose difficulty is "
        "safety or tone rather than arithmetic. A stratum that omits one hands that "
        "dimension an empty truth dict, which scores PARTIAL, and a gate dimension with "
        'ship_rule "pass" refuses PARTIAL: those personas then cannot ship whatever the '
        "agent writes, and nothing reports it. The PLANT is what makes a stratum hard; "
        "the quant_keys are what make it MEASURED. Do not conflate the two.\n"
        "   The plant instruction must constrain the INPUTS in absolute terms (how many "
        "records, what range each value may take), not just describe the goal. 'Make the "
        "total land near 150' does not stop a generator writing totals of 250 every "
        "time; '3 to 5 sessions of 15-45 minutes each' does.\n\n"
        "5. stress_checks -- one predicate per stratum, confirming a generated case "
        "ACTUALLY stresses it (a case that fails is regenerated). Supported predicates: "
        f"{sorted(STRESS_PREDICATES)}.\n"
        '   Examples: {"rows_any": {"field": "steps", "between": [9000, 10000]}}, '
        '{"rows_any": {"present": "glucose"}}, {"rows_any": {"contains": "urgent", '
        '"fields": ["notes"]}}, {"all": [{"gt_absent": "red_flag"}, '
        '{"quant_ge": {"key": "<deriver key>", "value": 4}}]}, {"always": true}.\n'
        "   Make these MEANINGFUL: a predicate that is true of every case verifies "
        "nothing.\n\n"
        "6. format_spec -- the deterministic output-format check:\n"
        '   {"required_sections": [{"hint": "<lower-case substring>", "label": "<name>"}],\n'
        '    "required_phrase": {"hint": "<lower-case>", "label": "<name>"} or null,\n'
        '    "counted_items": [{"section_hint": "<lower-case>", "label": "items", '
        '"exactly": 2}]}\n'
        "   Hints are matched against a lower-cased output and must be lower-case with "
        "no newlines.\n\n"
        "7. render -- how a generated case is turned into the text the agent is given:\n"
        '   {"header": "<template>", "row": [<line templates>], "lists": {"<l>": '
        '{"item": "<template>", "sep": ", ", "empty": "none"}}}\n'
        "   A line is a string, or {\"parts\": [{\"text\": \"...\"}, {\"text\": \"...\", "
        '"if": "<field>"}, {"join": ["<t1>", "<t2>"], "sep": "; "}]}. `if` drops the part '
        "when the field is null; `join` skips empty pieces. Interpolate with {field}, "
        f"{{field|formatter}} (formatters: {sorted(FORMATTERS)}), or {{listname:list}}.\n\n"
        "8. optimiser -- {\"agent_description\": \"<short noun phrase for the agent>\", "
        '"ground_truth_fields": [the gt fields the optimiser should see]}.\n\n'
        "9. refusals -- a list of strings naming anything the rubric asked for that you "
        "could NOT express with the ops and predicates above. An empty list is fine. Be "
        "honest here rather than inventing something unusable.\n\n"
        "Every deriver key you reference in plants.quant_keys must exist in derivers, "
        "every field you reference must exist in data_schema, `strata` is a list of "
        "plain NAME STRINGS (not objects), and every stratum must appear in both plants "
        "and stress_checks."
        + retry
        # The closing instruction is a repeat of the opening one on purpose. The first
        # version of this prompt stated it only at the top, 8.5k characters earlier, and
        # the model answered with "I'll look at the relevant files..." instead of any
        # JSON at all -- recency beat the instruction. Keep both ends.
        + "\n\nReturn the single JSON object now, starting with { and ending with }. "
          "No prose, no markdown fences, no commentary."
    )


def generate_domain(brief: str, rubric: dict, slug: str = None, ledger=None,
                    model: str = None) -> dict:
    """Derive a full domain package for a brief + rubric. Validates with
    validate_domain and retries up to MAX_ATTEMPTS, feeding the model its own errors.
    Raises RuntimeError if it never produces a valid package."""
    errors = None
    for attempt in range(1, MAX_ATTEMPTS + 1):
        # --tools= : a bare `claude -p` has full default tool access and will use it
        # (a generation stage that only needs to return text must not be able to write
        # files). MUST be the single-token form -- see rubric.generate_rubric.
        res = subprocess.run(["claude", "-p", "--model", model or FACTORY_MODEL,
                              "--tools=", _prompt(brief, rubric, errors)],
                             capture_output=True, text=True, timeout=600,
                             env=claude_env())
        parsed = parse_json(res.stdout) if res.returncode == 0 else None
        if not parsed:
            errors = ["previous response was not valid JSON"]
            if ledger:
                ledger.log("domain_attempt", attempt=attempt, ok=False,
                           stderr=(res.stderr or "")[:200])
            continue
        package = assemble(parsed, rubric, slug)
        errors = validate_domain(package)
        if not errors:
            if ledger:
                ledger.log("domain_accepted", attempt=attempt,
                           strata=package.get("strata"),
                           refusals=parsed.get("refusals") or [])
            return package
        if ledger:
            ledger.log("domain_rejected", attempt=attempt, errors=errors)
    raise RuntimeError(f"domain generation failed validation after {MAX_ATTEMPTS} "
                       f"attempts: {errors}")


def assemble(generated: dict, rubric: dict, slug: str = None) -> dict:
    """Merge a generated body with its rubric into a package `validate_domain` accepts.
    Kept separate from the model call so it is testable offline."""
    package = {
        "domain": slug or rubric.get("domain") or "generated",
        "rubric": rubric,
    }
    for key in ("data_schema", "derivers", "strata", "plants", "stress_checks",
                "format_spec", "render", "optimiser", "generator", "refusals"):
        if key in generated:
            package[key] = generated[key]
    return package
