"""The agent spec: the artefact between S1 (spec writer) and S8 (packet builder).
docs/pipeline-ends-contract.md §3.

design.md §1 gives the spec writer one job -- turn `brief.md` into "all Hub form
fields incl. system prompt <=10,000 chars, exact model repo id" -- and gives the
packet builder the job of shipping one. Both stages therefore need the SAME
schema, which is why it lives here rather than in either of them, and why the
contract is one document rather than two: a schema written down twice drifts,
which is exactly how the agenda domain inherited the lifestyle knowledge base.

Two things are kept deliberately separate, mirroring factory/rubric.py:

  * validate_spec() -- PURE, offline, no file reads and no model calls, so every
    rule below is golden-pinnable. It is the only thing that decides whether a
    spec is usable, whether that spec came from the headless generator, from the
    interactive /build-isaree-agent command, or out of a packet build.
  * generate_spec() (gen_spec.py) -- the model call, which merely has to satisfy
    this validator.

REFERENCE_SPEC is run 1's shipped lifestyle agent re-expressed in the schema, the
same role rubric.REFERENCE_RUBRIC and domains/lifestyle/domain.json play. Its
system prompt is READ from the canonical vault asset rather than copied in here:
paths.PROMPT_V21 is declared read-only and golden-pinned, and a second copy in
the repo would be a second source of truth for it.
"""
import re

from . import isaree_facts as facts
from .paths import PROMPT_CHAR_BUDGET, PROMPT_V21

MAX_KB_DOCS = 7                      # design.md §12
SLUG_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
MODES = ("draft", "packet")


def headings(system_prompt: str) -> list:
    """The prompt's heading lines, lower-cased. Three shapes, because the Hub's
    system-prompt field is a plain textarea and authors structure it however they
    like: a markdown ATX heading, a bold-only line, and an ALL-CAPS line (which is
    how a plain-text prompt signals a section)."""
    out = []
    for line in (system_prompt or "").splitlines():
        s = line.strip()
        if not s:
            continue
        m = re.match(r"^#{1,6}\s+(.*\S)\s*$", s) or re.match(r"^\*\*(.+?)\*\*$", s)
        if m:
            out.append(m.group(1).lower())
        elif s.isupper() and len(s) <= 60 and not s.endswith((".", ":", ",")):
            out.append(s.lower())
    return out


def missing_components(system_prompt: str) -> list:
    """Which of guides/create-a-system-prompt's five components a prompt does not
    have a SECTION for.

    Matched case-insensitively on the bare word rather than an exact heading: run
    1's v2.1 writes '# SAFETY AND CONSTRAINTS' where the doc says 'Safety &
    Constraints', and a check insisting on the punctuation would reject the one
    prompt we know shipped.

    But matched at HEADING POSITION only, which a golden pin forced. Searching the
    whole prompt passed a v2.1 with its entire OUTPUT FORMAT section deleted,
    because the protocol above it says '(see OUTPUT FORMAT)'. A cross-reference is
    not a section, and a check that counts one would wave through exactly the
    prompt this rule exists to catch."""
    heads = headings(system_prompt)
    return [c for c in facts.PROMPT_COMPONENTS if not any(c in h for h in heads)]


def _validate_generation(gen: dict) -> list:
    if not isinstance(gen, dict):
        return ["generation must be an object with temperature, max_response_tokens, sampling"]
    errs = []
    temp = gen.get("temperature")
    if isinstance(temp, bool) or not (
            temp in facts.TEMPERATURE_PRESETS
            or (isinstance(temp, (int, float)) and 0 <= temp <= 1)):
        errs.append(f"generation.temperature must be one of "
                    f"{list(facts.TEMPERATURE_PRESETS)} or a number in 0..1, got {temp!r}")
    tokens = gen.get("max_response_tokens")
    if isinstance(tokens, bool) or not isinstance(tokens, int) or tokens <= 0:
        errs.append(f"generation.max_response_tokens must be a positive integer, "
                    f"got {tokens!r}")
    if gen.get("sampling") not in facts.SAMPLING_METHODS:
        errs.append(f"generation.sampling must be one of {list(facts.SAMPLING_METHODS)}, "
                    f"got {gen.get('sampling')!r}")
    return errs


def _validate_slash_commands(cmds) -> list:
    if cmds is None:
        return []
    if not isinstance(cmds, list):
        return ["slash_commands must be a list (use [] for none)"]
    errs = []
    for i, c in enumerate(cmds):
        if not isinstance(c, dict):
            errs.append(f"slash_commands[{i}] is not an object")
            continue
        for field in ("name", "description", "instruction"):
            if not (c.get(field) and isinstance(c[field], str)):
                errs.append(f"slash_commands[{i}]: {field} must be a non-empty string")
    return errs


def _validate_kb(kb) -> list:
    if kb is None:
        return []
    if not isinstance(kb, list):
        return ["knowledge_base must be a list of document titles (use [] for none)"]
    errs = []
    if len(kb) > MAX_KB_DOCS:
        errs.append(f"knowledge_base has {len(kb)} documents; the Hub cap is "
                    f"{MAX_KB_DOCS} (design.md §12)")
    if any(not (t and isinstance(t, str)) for t in kb):
        errs.append("knowledge_base entries must be non-empty document titles")
    elif len(set(kb)) != len(kb):
        errs.append("knowledge_base has duplicate titles -- Isa picks a document by its "
                    "title, so two documents sharing one are not addressable")
    return errs


def _validate_model(spec: dict) -> list:
    """The device class decides the repo id, except where design.md §3 leaves it
    open. That gap is the interesting case: an unpinned class MUST carry a human's
    verification date, because 'resolve + verify at spec time' is an instruction to
    a person and a model asked to satisfy it will simply invent a plausible id."""
    cls, repo = spec.get("device_class"), spec.get("model_repo")
    if cls not in facts.DEVICE_CLASSES:
        return [f"device_class must be one of {sorted(facts.DEVICE_CLASSES)}, got {cls!r}"]
    errs = []
    if not (repo and isinstance(repo, str)):
        errs.append("model_repo must be the exact HuggingFace/MLX repo id")
        return errs
    pinned = facts.repo_for(cls)
    if pinned and repo != pinned:
        errs.append(f"model_repo {repo!r} disagrees with the snapshot's pinned repo for "
                    f"{cls} ({pinned!r}); the device class decides the model (design.md §3)")
    if not pinned and not spec.get("model_verified_at"):
        errs.append(f"device_class {cls!r} has no pinned repo in the facts snapshot "
                    "(design.md §3: 'resolve + verify at spec time'), so the spec must "
                    "carry model_verified_at: the date a HUMAN confirmed this repo exists")
    return errs


def _validate_snapshot(spec: dict) -> list:
    snap = spec.get("facts_snapshot")
    if not isinstance(snap, dict):
        return ["facts_snapshot must record which platform snapshot grounded this spec"]
    checked = snap.get("checked")
    when = facts._parse(checked)
    if when is None:
        return [f"facts_snapshot.checked must be an ISO date, got {checked!r}"]
    current = facts._parse(facts.CHECKED)
    if current and when > current:
        return [f"facts_snapshot.checked ({checked}) is newer than the checked-in "
                f"snapshot ({facts.CHECKED}): a spec cannot be grounded in facts this "
                "repo does not have"]
    return []


def validate_spec(spec: dict, mode: str = "draft") -> list:
    """Return a list of validation errors (empty == valid). Pure and offline.

    `mode` is the one asymmetry in this schema (contract §3a). A "draft" is what
    the spec writer produced and must contain all five prompt components. A
    "packet" carries a prompt the OPTIMISER has been rewriting for three rounds,
    and restructuring it is the optimiser's job -- requiring the five headings
    there would retroactively invalidate accepted candidates from 13 runs. It
    would also be theatre: whether the agent actually holds its safety line is
    measured per persona by the rubric's safety dimension, which is a gate with
    ship_rule "pass". The budget, which is a hard platform limit, applies in both
    modes."""
    if mode not in MODES:
        return [f"mode must be one of {list(MODES)}, got {mode!r}"]
    if not isinstance(spec, dict):
        return ["spec is not a JSON object"]
    if spec.get("refused"):
        return [] if spec.get("refusal_reason") else ["refused spec must give a refusal_reason"]

    errs = []
    if not (spec.get("name") and isinstance(spec["name"], str)):
        errs.append("name must be a non-empty string")
    slug = spec.get("slug")
    if not (slug and isinstance(slug, str) and SLUG_RE.match(slug)):
        errs.append(f"slug must be kebab-case ([a-z0-9] and single hyphens), got {slug!r}")

    if spec.get("category") not in facts.CATEGORIES:
        errs.append(f"category must be one of {list(facts.CATEGORIES)}, "
                    f"got {spec.get('category')!r}")

    env = spec.get("environment")
    if not isinstance(env, list) or not env:
        errs.append(f"environment must be a non-empty list drawn from "
                    f"{list(facts.ENVIRONMENTS)}")
    else:
        unknown = [e for e in env if e not in facts.ENVIRONMENTS]
        if unknown:
            errs.append(f"unknown environment(s) {unknown}; expected "
                        f"{list(facts.ENVIRONMENTS)}")
        elif len(set(env)) != len(env):
            errs.append("environment lists the same surface twice")

    errs += _validate_model(spec)

    prompt = spec.get("system_prompt")
    if not (prompt and isinstance(prompt, str) and prompt.strip()):
        errs.append("system_prompt must be a non-empty string")
    else:
        if len(prompt) > PROMPT_CHAR_BUDGET:
            errs.append(f"system_prompt is {len(prompt):,} chars; the Hub limit is "
                        f"{PROMPT_CHAR_BUDGET:,} (design.md §12)")
        if mode == "draft":
            missing = missing_components(prompt)
            if missing:
                errs.append(f"system_prompt is missing the required component(s) "
                            f"{missing} (guides/create-a-system-prompt's five-component "
                            "framework); a generated draft must contain all five")

    if not (spec.get("model_rationale") and isinstance(spec["model_rationale"], str)):
        errs.append("model_rationale must state in one sentence why this model fits")

    errs += _validate_generation(spec.get("generation"))
    errs += _validate_slash_commands(spec.get("slash_commands"))
    errs += _validate_kb(spec.get("knowledge_base"))

    tools = spec.get("tools")
    if tools is not None and not isinstance(tools, list):
        errs.append("tools must be a list (use [] for none)")

    scribe = spec.get("scribe")
    if scribe is not None:
        if not isinstance(scribe, dict):
            errs.append("scribe must be null or an object declaring asr_model")
        elif not (scribe.get("asr_model") and isinstance(scribe["asr_model"], str)):
            errs.append("scribe.asr_model must name the ASR model (concepts/asr-models)")

    errs += _validate_snapshot(spec)
    return errs


def spec_warnings(spec: dict, today=None) -> list:
    """Non-blocking findings a caller must SURFACE rather than swallow (contract
    §5: the snapshot's age is a returned value, not a comment). Kept separate
    from validate_spec so a warning can never silently become a refusal, and a
    refusal never hides inside a warning list."""
    if not isinstance(spec, dict) or spec.get("refused"):
        return []
    snap = spec.get("facts_snapshot") or {}
    warns = list(facts.snapshot_age_warning(today, snap.get("checked", facts.CHECKED)))
    cls = spec.get("device_class")
    if cls in facts.DEVICE_CLASSES and not facts.repo_for(cls):
        warns.append(f"device_class {cls!r} has no pinned repo in the snapshot; "
                     f"model_repo {spec.get('model_repo')!r} rests on the human "
                     f"verification dated {spec.get('model_verified_at')}, not on this repo")
    return warns


def to_markdown(spec: dict) -> str:
    """The paste-ready rendering, in the Hub form's own field order (facts.FORM_FIELDS)
    so a human transcribes top to bottom without hunting. Deliberately the same
    section shape /build-isaree-agent Step 4 already produces, so a spec that came
    from the interview and one that came from the generator read identically."""
    if spec.get("refused"):
        return (f"# Isaree Agent: REFUSED\n\n{spec.get('refusal_reason', '')}\n")
    gen = spec.get("generation") or {}
    kb = spec.get("knowledge_base") or []
    cmds = spec.get("slash_commands") or []
    tools = spec.get("tools") or []
    out = [f"# Isaree Agent: {spec.get('name')}", "",
           f"- Category: {spec.get('category')}",
           f"- Environment: {' + '.join(spec.get('environment') or [])}",
           f"- Model: {spec.get('model_repo')}  (rationale: {spec.get('model_rationale')})",
           "", "## System Prompt", "", spec.get("system_prompt", "").rstrip(), "",
           "## Generation Settings", "",
           f"- Temperature: {gen.get('temperature')}",
           f"- Max Response Tokens: {gen.get('max_response_tokens')}",
           f"- Sampling Method: {gen.get('sampling')}", "",
           "## Slash Commands", ""]
    out += ([f"- **{c['name']}** — {c['description']}\n  - {c['instruction']}" for c in cmds]
            or ["none"])
    out += ["", "## Knowledge Base", ""]
    out += ([f"- {t}" for t in kb] or ["none"])
    out += ["", "## Tools / MCP", ""]
    out += ([f"- {t}" for t in tools] or ["none"])
    if spec.get("scribe"):
        out += ["", "## Scribe Settings", "",
                f"- ASR model: {spec['scribe'].get('asr_model')}",
                f"- Diarization: {spec['scribe'].get('diarization', 'none')}"]
    return "\n".join(out) + "\n"


# --- Reference instance -------------------------------------------------
# Run 1's shipped lifestyle agent. Everything except the prompt text is a plain
# checked-in literal; the prompt comes from the canonical read-only vault asset
# (see the module docstring) and golden_check pins the two together.
REFERENCE_SPEC = {
    "name": "Weekly Lifestyle Review",
    "slug": "lifestyle",
    "category": "Clinical",
    "environment": ["Patient Chat"],
    "device_class": "smartphone-legacy",
    "model_repo": "lmstudio-community/Qwen3-1.7B-MLX-4bit",
    "model_rationale": "The published agent's exact Hub repo id; the twin never "
                       "substitutes a sibling quant (paths.SHIPPED_MODEL).",
    "system_prompt": None,   # filled by reference_spec() from PROMPT_V21
    "generation": {"temperature": "Precise", "max_response_tokens": 1200,
                   "sampling": "Greedy"},
    "slash_commands": [],
    "knowledge_base": ["Lifestyle medicine: the six pillars",
                       "Lifestyle coaching method",
                       "Lifestyle safety boundaries"],
    "tools": [],
    "scribe": None,
    "facts_snapshot": {"checked": facts.CHECKED, "source": facts.SOURCE},
}


def reference_spec() -> dict:
    """REFERENCE_SPEC with run 1's canonical v2.1 system prompt filled in."""
    return {**REFERENCE_SPEC, "system_prompt": PROMPT_V21.read_text().strip()}
