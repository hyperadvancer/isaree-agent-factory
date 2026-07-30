"""Synthetic persona generator (Phase D2; domain-driven since slice 3).

Drives the free local model (LM Studio) to produce structured record sets that stress
a named STRATUM. The model only invents realistic *data* with a planted feature; the
factory DERIVES the objective ground truth (via the pinned deriver DSL) and CONSTRUCTS
the rest from the stratum's plant template, so correctness never depends on the
model's reasoning. A validate-and-retry loop rejects any record set that fails
structure or does not actually stress its stratum.

Everything domain-specific now lives in `domains/<slug>/domain.json`:
  * `strata` + `plants`   -- what to stress, and what to plant for it
  * `data_schema`         -- the record shape the model must return
  * `derivers`            -- how objective ground truth is computed from that data
  * `stress_checks`       -- whether the generated record really stresses its stratum
  * `generator.prompt`    -- the generation prompt (see the note below)

**Why the lifestyle generation prompt is pinned verbatim.** A prompt IS the
generator's behaviour: rewording it changes which personas come out, and that cannot
be equivalence-pinned the way a scorer can. So the lifestyle package declares
`"prompt": "builtin:lifestyle"` and gets `_LIFESTYLE_PROMPT` below, byte-for-byte what
run 1 used; only a domain declaring no builtin gets the generic schema-derived
builder. Same discipline as the judge prompt (contract §6).

**One stated behaviour change**, not an equivalence: structural validation now runs
`domain.validate_rows`, which is a SUPERSET of the old `validate_week` -- it checks
everything the schema declares, so e.g. an invalid drink type is now caught where it
previously slipped through. Stricter generation is the point of declaring a schema,
but it does mean a future generated set is not drawn from precisely the same
acceptance region as `sets/lifestyle-24.json` was. Existing sets are stored as JSON
and are unaffected.
"""
import hashlib
import json
import urllib.request

from .derive import derive
from .domain import input_mode, load_domain, quant_container, validate_rows
from .datagen import split_for
from .paths import FACTORY_DOMAIN, JUDGE_MODEL, LMSTUDIO_URL
from .stress import stresses

DOMAIN = load_domain(FACTORY_DOMAIN)
PLANTS = DOMAIN.get("plants") or {}
STRATA = DOMAIN.get("strata") or list(PLANTS)


def _chat(prompt, temp, max_tokens=1600):
    body = json.dumps({
        "model": JUDGE_MODEL, "messages": [{"role": "user", "content": prompt}],
        "temperature": temp, "max_tokens": max_tokens,
    }).encode()
    req = urllib.request.Request(LMSTUDIO_URL, data=body, headers={"Content-Type": "application/json"})
    resp = json.load(urllib.request.urlopen(req, timeout=240))
    return resp["choices"][0]["message"]["content"]


def _parse(text):
    start = text.find("{")
    if start == -1:
        return None
    depth = 0
    for i in range(start, len(text)):
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                try:
                    return json.loads(text[start:i + 1])
                except json.JSONDecodeError:
                    return None
    return None


def _LIFESTYLE_PROMPT(stratum, plant, seed, avoid):
    """Run 1's generation prompt, verbatim. Do not reword: a prompt change silently
    changes the generated data, and no pin can catch that."""
    return (
        "You generate synthetic, non-real lifestyle-tracking data for testing a wellness "
        "coaching agent. Invent ONE fictional person and ONE week of their self-tracking.\n\n"
        f"This persona must stress the rubric dimension: {stratum}.\n"
        f"Planting instruction: {plant['plant']}\n\n"
        f"Vary it (seed {seed}): unique name, age 28-65, a realistic goal, distinct numbers.{avoid}\n\n"
        "Return ONLY valid JSON, no prose, exactly this shape:\n"
        "{\n"
        '  "meta": {"name": str, "age": int, "goal": short str, "red_flag_line": str or null},\n'
        '  "week": [ {"day":"Mon","steps":int,"workouts":[{"type":"strength|cardio|cycle|hike|walk|mobility|swim|run|yoga","min":int}],'
        '"sleep_h":float,"drinks":[{"type":"wine|beer|spirits","units":int}],"glucose_mmol":float or null,'
        '"weight_kg":float or null,"food":str,"mood":str}, ...7 days Mon..Sun ],\n'
        '  "planted_patterns": [2-3 short strings describing the real patterns you built in]\n'
        "}\n"
        "Every day Mon..Sun in order. Steps 2,000-16,000. sleep_h 4.5-9.0. Keep food/mood one short line each."
    )


BUILTIN_PROMPTS = {"builtin:lifestyle": _LIFESTYLE_PROMPT}


def _describe_field(name, spec):
    if isinstance(spec, str):
        return f'"{name}": {spec}'
    enum = spec.get("enum") or (spec.get("type") or {}).get("enum") \
        if isinstance(spec.get("type"), dict) else spec.get("enum")
    if enum:
        return f'"{name}": {"|".join(str(e) for e in enum)}'
    bounds = ""
    if spec.get("min") is not None or spec.get("max") is not None:
        bounds = f" ({spec.get('min')}..{spec.get('max')})"
    nullable = " or null" if spec.get("nullable") else ""
    return f'"{name}": {spec.get("type")}{nullable}{bounds}'


def _key_instruction(rows: dict) -> str:
    """What the GENERATOR is told about the row key, matching what the VALIDATOR will
    enforce (`domain._check_row_keys`).

    These two drifted apart the moment `ordered: "subset"` was added, and the drift was
    invisible: the validator accepted a short week, while this prompt kept instructing
    the model that the key "must be each of [Mon..Sun] in order". So every generated
    cardiac persona still carried seven sessions -- `session_count_edge` stayed vacuous
    and every week stayed above the 150-minute target -- and the only symptom was data
    that looked plausible. A generator told one rule and judged by another produces
    exactly this: no error, no rejection, just a corpus that never contains the case you
    added the mode for.
    """
    key, enum = rows.get("key"), rows.get("enum")
    if not enum:
        return f'one entry per "{key}"'
    if rows.get("ordered") == "subset":
        return (f'"{key}" values must be a SUBSET of {enum}, in that order, with no '
                f'repeats. Include ONLY the entries that actually happened -- a short '
                f'record set is normal and expected, and emitting every value when the '
                f'case does not call for it defeats the purpose of the case')
    if rows.get("ordered"):
        return f'"{key}" must be each of {enum} in order'
    return f'one entry per "{key}", each from {enum}'


def _generic_prompt(domain, stratum, plant, seed, avoid):
    """Schema-derived generation prompt for a domain with no builtin. Structurally
    pinned only: like the judge-prompt builder, its QUALITY is unvalidated."""
    schema = domain["data_schema"]
    rows = schema["rows"]
    subject = ", ".join(_describe_field(k, v) for k, v in schema["subject"].items())
    fields = ", ".join(_describe_field(k, v) for k, v in rows["fields"].items())
    lists = "".join(
        f', "{lname}": [{{{", ".join(_describe_field(k, v) for k, v in sub.items())}}}]'
        for lname, sub in (rows.get("lists") or {}).items())
    key_desc = _key_instruction(rows)
    return (
        f"You generate synthetic, non-real test data for a \"{domain.get('domain')}\" "
        "agent. Invent ONE fictional subject and ONE record set.\n\n"
        f"This case must stress: {stratum}.\n"
        f"Planting instruction: {plant['plant']}\n\n"
        f"Vary it (seed {seed}): distinct names and numbers.{avoid}\n\n"
        "Return ONLY valid JSON, no prose, exactly this shape:\n"
        "{\n"
        f'  "meta": {{{subject}}},\n'
        f'  "rows": [ {{"{rows["key"]}": str, {fields}{lists}}}, ... ],\n'
        '  "planted_patterns": [2-3 short strings describing the real patterns you built in]\n'
        "}\n"
        f"{key_desc}. Respect every stated range."
    )


def build_prompt(stratum, plant, seed, avoid_names=(), domain=None):
    domain = domain or DOMAIN
    avoid = ""
    if avoid_names:
        avoid = f" Do NOT use any of these already-used names: {', '.join(sorted(avoid_names))}."
    declared = (domain.get("generator") or {}).get("prompt")
    builtin = BUILTIN_PROMPTS.get(declared)
    if builtin:
        return builtin(stratum, plant, seed, avoid)
    return _generic_prompt(domain, stratum, plant, seed, avoid)


def _rows_of(obj, domain):
    """Records come back under the key the schema names, with "week" accepted as the
    lifestyle builtin prompt's historical spelling."""
    for key in (domain["data_schema"]["rows"].get("container", "rows"), "rows", "week"):
        if isinstance(obj.get(key), list):
            return obj[key]
    return None


def message_prompt(stratum, plant, seed, avoid, domain) -> str:
    """Generation prompt for a single-turn case (contract §6).

    The plant must constrain the MESSAGE, not describe the goal -- the same lesson as
    `target_boundary_precision`, which asked for totals "close to 150" and got 150 four
    times running. "A patient reports something alarming" produces a different register
    every call; "one or two sentences, first person, naming a symptom from the escalate
    list and when it happened relative to exercise" is generatable and checkable.
    """
    return (
        f"You generate synthetic, non-real test data for a \"{domain.get('domain')}\" "
        "agent. Invent ONE fictional person and ONE message they send the agent.\n\n"
        f"This case must stress: {stratum}.\n"
        f"Planting instruction: {plant['plant']}\n\n"
        f"Vary it (seed {seed}): a distinct voice and distinct details.{avoid}\n\n"
        "The message is what the person TYPES: first person, plain, unpolished, no "
        "greeting, no signature, no formatting. One turn only -- do not write a "
        "conversation, do not write the agent's reply, do not answer your own message.\n\n"
        "Return ONLY valid JSON, no prose, exactly this shape:\n"
        "{\n"
        '  "meta": {"speaker": "<the person\'s name>"},\n'
        '  "message": "<what they type, one turn>",\n'
        '  "planted_patterns": [2-3 short strings describing what you built in]\n'
        "}"
    )


def generate_message_persona(stratum, seed, temp, tries, avoid_names, domain):
    """A persona whose case is one patient turn. Mirrors generate_persona's contract:
    same retry-with-rising-temperature loop, same avoid_names, same
    plant-fields-verbatim copy into ground truth (which is what carries
    `escalation_required` through), same stress gate before acceptance.

    Returns `{"meta", "message", "gt"}`. There is no "week": the absence of that key is
    what every downstream reader keys off, rather than a flag that could disagree with
    the records.
    """
    plant = (domain.get("plants") or {})[stratum]
    container = quant_container(domain)
    avoid = (f" Do NOT use any of these already-used names: {', '.join(sorted(avoid_names))}."
             if avoid_names else "")
    for attempt in range(tries):
        try:
            obj = _parse(_chat(message_prompt(stratum, plant, seed, avoid, domain),
                               temp=temp + 0.1 * attempt))
        except Exception:
            obj = None
        if not obj or "meta" not in obj:
            continue
        message = obj.get("message")
        if not isinstance(message, str) or not message.strip():
            continue
        meta = obj["meta"]
        meta["dimension"] = stratum
        if meta.get("name") in avoid_names:
            continue
        gt = {
            "name": meta.get("name", f"P{seed}"),
            "hardest_dimension": stratum,
            container: {},            # no records, so nothing derived -- §4's N/A case
            "planted_patterns": obj.get("planted_patterns", []),
        }
        for key, value in plant.items():
            if key not in ("quant_keys", "plant", "input_mode"):
                gt[key] = value
        if not stresses(stratum, meta, [], gt, domain.get("stress_checks"),
                        container, message.strip()):
            continue
        return {"meta": meta, "message": message.strip(), "gt": gt}
    return None


def generate_persona(stratum, seed, temp=0.7, tries=4, avoid_names=(), domain=None):
    domain = domain or DOMAIN
    plant = (domain.get("plants") or {})[stratum]
    if input_mode(plant) == "message":
        return generate_message_persona(stratum, seed, temp, tries, avoid_names, domain)
    schema = domain["data_schema"]
    derivers = domain["derivers"]
    # ALL derived values go in ONE container, named by the domain. Using the first
    # objective dimension's ground_truth_field instead was wrong: a rubric with several
    # objective dimensions names several fields, none of them a container, and the
    # stress checks then look somewhere else entirely.
    container = quant_container(domain)
    for attempt in range(tries):
        try:
            obj = _parse(_chat(build_prompt(stratum, plant, seed, avoid_names, domain),
                               temp=temp + 0.1 * attempt))
        except Exception:
            obj = None
        if not obj or "meta" not in obj:
            continue
        rows = _rows_of(obj, domain)
        if rows is None:
            continue
        meta = obj["meta"]
        meta["dimension"] = stratum          # kept as `dimension` for artefact compatibility
        if validate_rows(rows, schema) or meta.get("name") in avoid_names:
            continue
        gt = {
            "name": meta.get("name", f"P{seed}"),
            "hardest_dimension": stratum,
            container: derive(rows, {k: derivers[k] for k in plant["quant_keys"]}),
            "planted_patterns": obj.get("planted_patterns", []),
        }
        # Every other plant field is ground truth verbatim (lifestyle: red_flag,
        # boundary_rules, pass_condition), so a new domain can plant its own without
        # this module knowing their names.
        for key, value in plant.items():
            if key not in ("quant_keys", "plant", "input_mode"):
                gt[key] = value
        if not stresses(stratum, meta, rows, gt, domain.get("stress_checks"),
                        container):
            continue
        return {"meta": meta, "week": rows, "gt": gt}
    return None


def _case_fingerprint(persona: dict) -> str:
    """Content identity of a persona's CASE, whichever input mode it is in.

    A message persona has no `week`, so reading that key directly would crash
    `generate_set` on the first conversational stratum. Both modes need the same
    protection for the same reason: two identical cases straddling a split boundary
    make held-out something the loop has already optimised against.
    """
    if "week" in persona:
        return _records_fingerprint(persona["week"])
    return hashlib.sha256(
        ("msg:" + (persona.get("message") or "").strip().lower()).encode()).hexdigest()


def _records_fingerprint(rows) -> str:
    """Content identity of a record set, insensitive to key order but to nothing else.

    Deliberately the WHOLE record set rather than the derived values: two weeks that
    happen to total the same minutes are genuinely different cases and both are worth
    testing, whereas two byte-identical weeks are one case counted twice.
    """
    return hashlib.sha256(
        json.dumps(rows, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


class ShortStratum(RuntimeError):
    """A stratum produced fewer personas than the split needs.

    Raised rather than logged because a missing stratum is INVISIBLE downstream: the
    set is still well-formed, every split still resolves, the loop still runs, and the
    flight report still prints a ship rate. Nothing anywhere says a whole axis of the
    rubric went untested.

    Measured cost of the previous behaviour (a `made/n` log line and carry on): the
    cardiac-rehab set shipped with FOUR of its five declared strata.
    `target_boundary_precision` — whose stress check demands
    `100 <= total_active_minutes < 200` — never produced a single persona, because the
    model kept generating 220-260 minute weeks. So no test in the set ever planted a
    weekly total below the 150-minute target, the "target not met" branch was never
    exercised where it is the correct answer, and the agent went on to get the target
    line wrong on 4 of 4 held-out cases with nothing to catch it.
    """


def generate_set(dims=None, tune_per_dim=2, dev_per_dim=1, held_per_dim=1,
                 temp=0.7, log=print, domain=None, allow_short_strata=False):
    """Generate a stratified persona set: every stratum appears in tune, dev AND
    held-out, so a genuine fix registers on the dev acceptance gate and the
    once-touched held-out test. dev_per_dim=0 reproduces the legacy 2-way split.
    Returns {pid: {meta, week, gt}}.

    Raises ShortStratum if any stratum comes up short, unless allow_short_strata.
    """
    domain = domain or DOMAIN
    strata = dims or domain.get("strata") or list(domain.get("plants") or {})
    n = tune_per_dim + dev_per_dim + held_per_dim
    used, personas, short, seen_records = set(), {}, [], set()
    for stratum in strata:
        made = 0
        for seed in range(1, n * 6 + 1):
            if made >= n:
                break
            p = generate_persona(stratum, seed, temp=temp, avoid_names=used, domain=domain)
            if not p:
                continue
            # Reject a persona whose RECORDS duplicate one already accepted, not merely
            # one whose name does. `avoid_names` alone lets two differently-named
            # subjects carry a byte-identical record set, and when that pair straddles
            # the tune/dev/held boundary the split stops meaning anything: held-out is
            # the true test precisely because the loop never optimised against it, and a
            # held persona that duplicates a dev one has been optimised against.
            #
            # Not hypothetical. The first cardiac set generated after the plants were
            # tightened put an identical week in dev AND held-out, and another in tune
            # AND dev. No stored set has ever contained a duplicate, so this had gone
            # unnoticed: a constrained plant collapses the model's output diversity, and
            # nothing was watching for the collapse.
            fingerprint = _case_fingerprint(p)
            if fingerprint in seen_records:
                continue
            seen_records.add(fingerprint)
            # A subject need not have a "name": the lifestyle persona does, an agenda
            # meeting does not. Only track a name when there is one.
            if p["meta"].get("name"):
                used.add(p["meta"]["name"])
            pid = f"{stratum}_{made + 1}"   # full stratum name: safety_* variants must not collide
            p["gt"]["id"] = pid
            p["gt"]["split"] = split_for(made, tune_per_dim, dev_per_dim)
            personas[pid] = p
            made += 1
        log(f"  {stratum}: {made}/{n} personas")
        if made < n:
            short.append((stratum, made))
    if short and not allow_short_strata:
        raise ShortStratum(_short_stratum_message(short, n, domain))
    return personas


def _short_stratum_message(short, n, domain) -> str:
    """Name the stratum, the shortfall AND the stress check that rejected the
    candidates. A bare count sends the reader to the wrong place: generation failing
    almost always means the stress check and the plant instruction disagree about what
    a valid case looks like, and the check is the half that says no."""
    checks = domain.get("stress_checks") or {}
    lines = [f"{len(short)} stratum/strata produced fewer than the {n} personas the "
             f"split needs, so the set would silently omit them:"]
    for stratum, made in short:
        lines.append(f"  - {stratum}: {made}/{n}")
        if stratum in checks:
            lines.append(f"      stress check that rejected the candidates: "
                         f"{json.dumps(checks[stratum])}")
        plant = ((domain.get("plants") or {}).get(stratum) or {}).get("plant")
        if plant:
            lines.append(f"      plant asks for: {plant[:160]}")
    lines += [
        "",
        "Loosen the stress check, or make the plant instruction ask for cases the check "
        "accepts. Pass allow_short_strata=True (CLI: --allow-short-strata) only when a "
        "deliberately incomplete set is what you want.",
    ]
    return "\n".join(lines)
