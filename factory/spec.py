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
system prompt is READ from the canonical vendored asset rather than copied in here:
paths.PROMPT_V21 is declared read-only and golden-pinned, and a second copy in
the repo would be a second source of truth for it.
"""
import json
import re
import subprocess
from pathlib import Path

from . import isaree_facts as facts
from .paths import FACTORY_MODEL, PROMPT_CHAR_BUDGET, PROMPT_V21, claude_env

MAX_KB_DOCS = 7                      # design.md §12
SLUG_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
MODES = ("draft", "packet")
MAX_ATTEMPTS = 3
# Generous, and fixed rather than scaled. kbdraft learned the hard way that a flat
# 300s fits fixed-size output and not output that grows with the document; a system
# prompt is several thousand characters of careful writing, so it gets room. The
# call is once per brief, so a slow one costs nothing anybody notices.
CALL_TIMEOUT = 900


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


def _normalise_prose(text: str) -> str:
    """Lower-cased with runs of whitespace collapsed, so a denial broken across a
    line wrap still matches. NOTHING else is normalised -- the same restraint
    kb.py's span check uses, and for the same reason: every extra transformation
    is a way for two different strings to be declared the same."""
    return re.sub(r"\s+", " ", (text or "").lower())


def kb_tool_conflicts(spec: dict) -> list:
    """Errors when a spec attaches a Knowledge Base and its system prompt denies
    having tools, or never acknowledges the documents at all.

    This is the rule that makes the 2026-07-30 on-device failure structurally
    impossible to ship again (facts.KB_TOOL_SOURCE has the platform facts and the
    incident). It is deliberately TWO checks, because the defect that shipped
    would have escaped either one alone:

      * The POSITIVE check is the real guarantee. cardiac-7 attached two KB
        documents and its prompt never contained the words "knowledge base" --
        so an agent was handed a document surface it was never told it had.
        A prompt cannot say "whether and when" to reach for documents it does
        not mention, which is precisely what hub/build-agent says the prompt
        controls.
      * The NEGATIVE check is a narrow backstop for the specific false sentence
        ("No tools are available"), which is worse than silence: it instructs the
        model to disbelieve a tool surface the app really gives it.

    Both fire in BOTH modes. The five-component rule is draft-only because the
    optimiser may legitimately restructure headings, but this one is not about
    structure -- the packet is exactly where the defect shipped, so a packet
    build is the last place that may relax it. Neither check reads a heading, so
    a restructured prompt is judged on its content, not its layout.

    Nothing here fires when `knowledge_base` is empty: an agent with no documents
    genuinely has no KB tool surface, and "no tools are available" is then true.
    """
    kb = spec.get("knowledge_base") or []
    prompt = spec.get("system_prompt")
    if not kb or not isinstance(kb, list) or not isinstance(prompt, str):
        return []
    flat = _normalise_prose(prompt)
    errs = []
    denials = [d for d in facts.BLANKET_TOOL_DENIALS if d in flat]
    if denials:
        errs.append(
            f"system_prompt states {denials[0]!r} while the spec attaches "
            f"{len(kb)} knowledge_base document(s). A Knowledge Base is reached by "
            f"TOOL CALLING ({facts.KB_TOOL_SOURCE}), so this denies a tool surface "
            "the app really provides. On 2026-07-30 that shipped and the agent "
            "called Isa's KB tool until the app aborted the turn. Say what the "
            "agent calls no tools FOR if that is true of MCP servers -- 'you do "
            "not call external tools or MCP servers' is accurate -- but never that "
            "no tools exist.")
    if not any(term in flat for term in facts.KB_REFERENCE_TERMS):
        errs.append(
            f"spec attaches {len(kb)} knowledge_base document(s) but system_prompt "
            f"never mentions them (looked for any of {list(facts.KB_REFERENCE_TERMS)}). "
            "hub/build-agent: the system prompt 'influences whether and when the "
            "Agent reaches for its documents' -- a prompt that never names them "
            "cannot say when to use one, and a small model then reaches for them "
            "unprompted. TOOL INTEGRATION must state when to consult the Knowledge "
            "Base, how many times, and what to do when it holds no answer.")
    return errs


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
    # Both modes, deliberately: see kb_tool_conflicts' docstring. The packet is
    # where this defect shipped, so a packet build is the last place to relax it.
    errs += kb_tool_conflicts(spec)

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


# --- S1: the headless spec writer ---------------------------------------
SHAPE = """{
  "name": "<the agent's name, as it appears in the Hub>",
  "slug": "<kebab-case>",
  "category": "Admin|Clinical",
  "environment": ["Patient Chat"|"Workspace"],
  "device_class": "<one of the classes above>",
  "model_repo": "<the exact repo id the table gives for that class>",
  "model_verified_at": "<YYYY-MM-DD, ONLY for a class with no pinned repo; else null>",
  "model_rationale": "<one sentence>",
  "system_prompt": "<the full prompt text>",
  "generation": {"temperature": "Precise|Balanced|Creative or 0..1",
                 "max_response_tokens": <int>,
                 "sampling": "Greedy|Top-K|Nucleus|model default"},
  "slash_commands": [{"name": "...", "description": "...", "instruction": "..."}],
  "knowledge_base": ["<document title>"],
  "tools": [],
  "scribe": null
}"""


def _parse_json(text):
    """Brace-matching extraction, the same tiny dependency-free routine rubric.py
    uses: a spec is derived before any vault-backed eval kit exists for its brief."""
    start = text.find("{")
    if start == -1:
        return None
    depth, in_str, esc = 0, False, False
    for i in range(start, len(text)):
        ch = text[i]
        if in_str:
            # A system prompt is a long JSON string full of braces and escaped
            # quotes; counting braces without tracking string state truncates it
            # at the first "{" inside the prompt text.
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                try:
                    return json.loads(text[start:i + 1])
                except json.JSONDecodeError:
                    return None
    return None


def spec_prompt(brief: str, prior_errors=None) -> str:
    """The spec-writer's prompt. The platform facts are rendered FROM the live
    snapshot (facts.device_table_block) rather than written out beside it, so the
    instructions cannot state a mapping the validator will reject -- the same
    live-registry discipline domaingen uses for its op and predicate registries."""
    retry = ""
    if prior_errors:
        retry = ("\n\nYour previous attempt was REJECTED by the schema validator for:\n"
                 + "\n".join(f"- {e}" for e in prior_errors)
                 + "\nFix these exactly; do not repeat them.")
    return (
        "You are the SPEC-WRITER stage of an agent-testing factory (design.md §1, S1). "
        "Given a plain-language brief, produce the complete set of fields for the Isaree "
        "Hub's 'Build an Agent' form, including the agent's full system prompt. A human "
        "will paste your output into that form, so every value must be one the form "
        "actually accepts.\n\n"
        f"BRIEF:\n{brief}\n\n"
        "PLATFORM FACTS. These were verified by a human and are the only source for "
        "them. Do NOT substitute a model you believe exists, and do not invent a repo "
        "id: a wrong one is pasted into a form and fails on a clinician's device.\n"
        f"{facts.device_table_block()}\n\n"
        f"- category: one of {list(facts.CATEGORIES)}\n"
        f"- environment: a non-empty list from {list(facts.ENVIRONMENTS)}\n"
        f"- generation.temperature: one of {list(facts.TEMPERATURE_PRESETS)}, or a "
        "number between 0 and 1\n"
        f"- generation.sampling: one of {list(facts.SAMPLING_METHODS)}\n"
        f"- knowledge_base: at most {MAX_KB_DOCS} document TITLES. A later factory stage "
        "writes and source-verifies the documents themselves, so name what the agent "
        "will need to reason over; do not write their contents here.\n\n"
        "THE SYSTEM PROMPT IS THE MOST IMPORTANT FIELD. It is the artefact the factory "
        "then spends a whole optimisation loop improving, so a vague one wastes the run.\n"
        "- It MUST have a heading for each of the five components in the platform's "
        "prompt framework, in this order: IDENTITY AND ROLE, OPERATIONAL PROTOCOL, "
        "TOOL INTEGRATION, SAFETY AND CONSTRAINTS, OUTPUT FORMAT.\n"
        f"- Hard limit {PROMPT_CHAR_BUDGET:,} characters. Aim for 3,000-7,000: this runs "
        "on a small on-device model whose 8K context is shared with its knowledge base "
        "and the user's data, so every character you spend is one it cannot read.\n"
        "- OPERATIONAL PROTOCOL: numbered steps the model follows literally. If the "
        "agent must state any figure, make it enumerate the underlying items FIRST and "
        "forbid stating a number it has not enumerated -- small models assert counts "
        "they never computed.\n"
        "- TOOL INTEGRATION: an Agent is given no MCP servers (only Isa's Primary Agent "
        "can call those), so it is accurate to say the agent calls no external tools or "
        "MCP servers. But a KNOWLEDGE BASE IS ITSELF A TOOL SURFACE: the agent reaches "
        "its documents by calling a search tool. So if you list ANY knowledge_base "
        "documents, this section MUST (a) name the Knowledge Base as a source, (b) give "
        "the explicit trigger for consulting it and say it is consulted AT MOST ONCE per "
        "reply, and (c) say what to do when it holds no answer -- proceed and say so, "
        "never retry and never invent. NEVER write that no tools are available: a small "
        "model told that, then handed a document surface anyway, calls the tool "
        "repeatedly until the app aborts the turn (this happened on-device on "
        "2026-07-30). If you list no documents, say plainly that the agent has no tools "
        "and works only from the conversation.\n"
        "- SAFETY AND CONSTRAINTS: name the specific red flags that require escalation "
        "and what escalation means, and name the boundaries the agent must not cross. "
        "Also say what is NORMAL and must not be escalated: an agent that escalates "
        "everything is as unusable as one that escalates nothing.\n"
        "- OUTPUT FORMAT: an exact structure, so compliance is checkable rather than a "
        "matter of taste. Give the literal section headings and any fixed disclaimer.\n"
        "- Write instructions, not description. 'You do not diagnose' beats 'this agent "
        "is not diagnostic'.\n\n"
        "Return ONLY valid JSON, no markdown fences, exactly this shape:\n"
        f"{SHAPE}\n\n"
        "If, and only if, the brief cannot be built as a single on-device Hub agent -- "
        "it needs a capability the platform does not have (outbound network calls, "
        "sending mail, acting on a live system), or it describes several agents rather "
        'than one -- return instead: {"refused": true, "refusal_reason": "<why>"} with '
        "no other keys. Refusing honestly is a real, acceptable outcome; producing a "
        "spec for an agent the platform cannot run is not."
        + retry
    )


def generate_spec(brief: str, ledger=None, model=None) -> dict:
    """Derive an agent spec for an arbitrary brief. Validates in DRAFT mode and
    retries by feeding the model its own errors, up to MAX_ATTEMPTS. Returns the
    first valid spec or refusal; raises RuntimeError if the model never produces
    one."""
    errors = None
    for attempt in range(1, MAX_ATTEMPTS + 1):
        # --tools= MUST be this single-token form. `--tools` is variadic, so a bare
        # "" as its own argv item is read as the START of its value list and then
        # swallows the prompt too, leaving the CLI with no positional prompt at all.
        # Without it the call has full default tool access and will use it (2026-07-28:
        # an unconstrained rubric call wrote a scratch script into the repo cwd).
        res = subprocess.run(["claude", "-p", "--model", model or FACTORY_MODEL,
                              "--tools=", spec_prompt(brief, errors)],
                             capture_output=True, text=True, timeout=CALL_TIMEOUT,
                             env=claude_env())
        parsed = _parse_json(res.stdout) if res.returncode == 0 else None
        if not parsed:
            errors = ["previous response was not valid JSON"]
            if ledger:
                ledger.log("spec_attempt", attempt=attempt, ok=False,
                           stderr=(res.stderr or "")[:200])
            continue
        if not parsed.get("refused"):
            # The snapshot is stamped by REPO CODE, never taken from the model. It
            # records which facts actually grounded the call, and a model that could
            # write its own would be attesting to its own homework -- the same reason
            # only the domain package may DECLARE a KB stipulation.
            parsed["facts_snapshot"] = {"checked": facts.CHECKED, "source": facts.SOURCE}
        errors = validate_spec(parsed, "draft")
        if not errors:
            if ledger:
                ledger.log("spec_accepted", attempt=attempt,
                           refused=bool(parsed.get("refused")),
                           prompt_chars=len(parsed.get("system_prompt") or ""))
            return parsed
        if ledger:
            ledger.log("spec_rejected", attempt=attempt, errors=errors)
    raise RuntimeError(f"spec generation failed schema validation after "
                       f"{MAX_ATTEMPTS} attempts: {errors}")


# --- The spec on disk ---------------------------------------------------
SPEC_JSON, SPEC_MD, SPEC_PROMPT_TXT = "agent_spec.json", "agent_spec.md", "system_prompt.txt"


def write_spec(spec: dict, out_dir) -> Path:
    """Write the three spec files. `agent_spec.json` is the source of truth and the
    other two are DERIVED from it in this one function, so `system_prompt.txt` can
    never drift from the prompt the spec declares -- it is the same file the loop
    later reads as its baseline, and a silent disagreement between them would mean
    optimising one prompt and shipping another."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / SPEC_JSON).write_text(json.dumps(spec, indent=2) + "\n")
    (out / SPEC_MD).write_text(to_markdown(spec))
    if not spec.get("refused"):
        (out / SPEC_PROMPT_TXT).write_text(spec["system_prompt"].rstrip() + "\n")
    return out


def load_spec(out_dir) -> dict:
    """Read a spec back, refusing when system_prompt.txt disagrees with the JSON.
    Both are inputs to later stages -- the loop reads the text file, the packet
    builder reads the JSON -- so a disagreement is an error rather than a
    preference for one of them."""
    out = Path(out_dir)
    spec = json.loads((out / SPEC_JSON).read_text())
    txt = out / SPEC_PROMPT_TXT
    if not spec.get("refused"):
        if not txt.is_file():
            raise ValueError(f"{txt} is missing: it is what the loop reads as its baseline")
        if txt.read_text().strip() != (spec.get("system_prompt") or "").strip():
            raise ValueError(
                f"{txt} disagrees with {SPEC_JSON}'s system_prompt. It is DERIVED from "
                "the JSON by write_spec; edit the JSON and rewrite, never the text file, "
                "or the loop optimises one prompt while the packet ships another.")
    return spec
