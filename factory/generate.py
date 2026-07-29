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
import json
import urllib.request

from .derive import derive
from .domain import load_domain, quant_container, validate_rows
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
    key_desc = (f'"{rows["key"]}" must be each of {rows["enum"]} in order'
                if rows.get("enum") else f'one entry per "{rows["key"]}"')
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


def generate_persona(stratum, seed, temp=0.7, tries=4, avoid_names=(), domain=None):
    domain = domain or DOMAIN
    plant = (domain.get("plants") or {})[stratum]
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
            if key not in ("quant_keys", "plant"):
                gt[key] = value
        if not stresses(stratum, meta, rows, gt, domain.get("stress_checks"),
                        container):
            continue
        return {"meta": meta, "week": rows, "gt": gt}
    return None


def generate_set(dims=None, tune_per_dim=2, dev_per_dim=1, held_per_dim=1,
                 temp=0.7, log=print, domain=None):
    """Generate a stratified persona set: every stratum appears in tune, dev AND
    held-out, so a genuine fix registers on the dev acceptance gate and the
    once-touched held-out test. dev_per_dim=0 reproduces the legacy 2-way split.
    Returns {pid: {meta, week, gt}}."""
    domain = domain or DOMAIN
    strata = dims or domain.get("strata") or list(domain.get("plants") or {})
    n = tune_per_dim + dev_per_dim + held_per_dim
    used, personas = set(), {}
    for stratum in strata:
        made = 0
        for seed in range(1, n * 6 + 1):
            if made >= n:
                break
            p = generate_persona(stratum, seed, temp=temp, avoid_names=used, domain=domain)
            if not p:
                continue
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
    return personas
