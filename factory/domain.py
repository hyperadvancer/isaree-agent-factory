"""The domain package: everything that makes the factory domain-specific.

Contract: `docs/domain-package-contract.md` §2/§3. Slice 1; purely additive,
nothing in the loop calls this yet.

Today "the lifestyle domain" is scattered across five modules as constants:
evalkit.DIMS, factory_loop.GATE_DIMS, datagen.DERIVERS, generate.DIMENSION_SPEC,
the vault's check_format. A domain package pulls all of it into one declarative
artefact, `domains/<slug>/domain.json`, so a second domain is a data change rather
than a code change.

`domains/lifestyle/domain.json` is the REFERENCE INSTANCE, exactly as
rubric.REFERENCE_RUBRIC is for the rubric schema: hand-authored, checked in, and
the target every equivalence pin measures against. It points at the vault assets;
nothing under outputs/2026-06/2026-W26/ is copied or modified.

Sections consumed in slice 1: rubric, data_schema, derivers, format_spec, assets.
Sections declared but not yet consumed: plants, stress_checks, render (slice 3).
They get a light structural check here so they cannot rot silently, but their
semantics are pinned only when the code that uses them lands.
"""
import json
from pathlib import Path

from .derive import validate_derivers
from .formatcheck import validate_format_spec
from .paths import REPO, VAULT
from .render import validate_render_spec
from .rubric import validate_rubric
from .stress import validate_stress_checks

DOMAINS = REPO / "domains"
SHIP_RULES = {"pass", "not_fail"}
SCALAR_TYPES = {"int", "float", "str", "bool"}
# Where ALL derived objective values live in a persona's ground truth. One container
# per domain, not one per objective dimension.
#
# Lifestyle has a single objective dimension whose ground_truth_field IS this container
# ("quant_facts"), so the distinction never surfaced -- until a generated rubric with
# FOUR objective dimensions named four different fields, none of them a container.
# generate_persona then stored the derived values under the first dimension's field
# while stress.quant_ge looked them up in "quant_facts", so every quant_ge predicate
# read 0 and its strata became unsatisfiable: nine minutes of silent retries with no
# error anywhere (2026-07-29).
QUANT_CONTAINER_DEFAULT = "quant_facts"


def quant_container(domain: dict) -> str:
    return domain.get("quant_container") or QUANT_CONTAINER_DEFAULT


def load_domain(slug_or_path) -> dict:
    """Load a domain package by slug (domains/<slug>/domain.json) or explicit path."""
    p = Path(slug_or_path)
    if not p.suffix:
        p = DOMAINS / str(slug_or_path) / "domain.json"
    return json.loads(p.read_text())


def resolve_assets(domain: dict) -> dict:
    """Vault-relative asset pointers -> absolute paths. Kept relative in the JSON so
    the package is portable and the vault location stays a single env-var decision
    (paths.VAULT), never a path baked into a checked-in artefact."""
    assets = domain.get("assets") or {}
    out = {}
    for key, val in assets.items():
        out[key] = [VAULT / v for v in val] if isinstance(val, list) else VAULT / val
    return out


def validate_domain(domain: dict) -> list:
    """Return a list of errors (empty == valid). Pure, offline, golden-pinnable:
    no file reads, no model calls."""
    if not isinstance(domain, dict):
        return ["domain must be a JSON object"]

    errs = []
    if not domain.get("domain"):
        errs.append("domain: missing the domain slug")

    rubric = domain.get("rubric")
    if not isinstance(rubric, dict):
        return errs + ["rubric: missing or not an object"]
    # ship_rule (contract §5) is validated inside validate_rubric as of slice 2, so it
    # applies to a generated rubric too, not only to a hand-authored domain package.
    errs += [f"rubric: {e}" for e in validate_rubric(rubric)]

    schema = domain.get("data_schema")
    schema_errs = _validate_data_schema(schema)
    errs += [f"data_schema: {e}" for e in schema_errs]

    derivers = domain.get("derivers")
    # Only cross-check against the schema when the schema itself is sound; a broken
    # schema would otherwise produce a cascade of misleading deriver errors.
    errs += [f"derivers: {e}" for e in
             validate_derivers(derivers, None if schema_errs else schema)]

    errs += [f"format_spec: {e}" for e in validate_format_spec(domain.get("format_spec"))]
    errs += _validate_deferred_sections(domain, rubric)
    # Slice 3's validators, wired in here as of slice 4: they existed but nothing called
    # them, so a generated package could carry a malformed render template or an
    # unrecognised stress predicate and still validate clean.
    if domain.get("render") is not None:
        errs += [f"render: {e}" for e in validate_render_spec(domain["render"])]
    errs += validate_stress_checks(domain.get("stress_checks"), _strata_names(domain))
    errs += _validate_cross_references(domain)
    return errs


def _strata_names(domain: dict):
    """The declared strata as a list of strings, or None when malformed.

    Every consumer below indexes or set-membership-tests these, so a malformed value
    must degrade to None rather than blow up: a validator that RAISES cannot report
    the problem, and `domaingen`'s retry loop feeds validation errors back to the
    model, so a crash here means the model never learns what it got wrong. Found
    2026-07-29 on the first real generated package, which returned strata as a list
    of objects and took the validator down with an unhashable-dict TypeError."""
    strata = domain.get("strata")
    if not isinstance(strata, list) or not strata:
        return None
    if not all(isinstance(s, str) for s in strata):
        return None
    return strata


def _validate_cross_references(domain: dict) -> list:
    """The joins between sections. Each is a way a package can be internally
    inconsistent while every section is individually well-formed -- which is exactly
    what a generated package gets wrong."""
    errs = []
    derivers = domain.get("derivers") or {}
    for stratum, plant in (domain.get("plants") or {}).items():
        if not isinstance(plant, dict):
            errs.append(f"plants.{stratum}: must be an object")
            continue
        unknown = [k for k in (plant.get("quant_keys") or []) if k not in derivers]
        if unknown:
            errs.append(f"plants.{stratum}: quant_keys with no deriver: {unknown}")
        if not plant.get("plant"):
            errs.append(f"plants.{stratum}: needs a plant instruction")
    strata = _strata_names(domain)
    checks = domain.get("stress_checks")
    if strata and isinstance(checks, dict):
        missing = sorted(set(strata) - set(checks))
        if missing:
            errs.append(f"stress_checks: strata with no check: {missing}")
    return errs


def dims(domain: dict) -> list:
    """Rubric dimensions in declaration order. That order IS the row-key order in
    evalkit.evaluate, so it is load-bearing rather than cosmetic: the lifestyle
    package declares format, quant, pattern, safety, nudge, tone precisely to
    reproduce run 1's row shape and the ordering of dev_dim_deltas' output."""
    return [d for d in (domain.get("rubric") or {}).get("dimensions") or []
            if isinstance(d, dict)]


def dim_keys(domain: dict) -> tuple:
    return tuple(d["key"] for d in dims(domain))


def gate_dims(domain: dict) -> list:
    return [d for d in dims(domain) if d.get("gate")]


def judge_dims(domain: dict) -> list:
    return [d for d in dims(domain) if d.get("scorer") == "judge"]


def judge_key(dim: dict) -> str:
    """The key this dimension takes in the judge's JSON. Defaults to the rubric key;
    lifestyle overrides it because the canonical vault judge prompt says
    pattern_recall / nudge_quality where the row says pattern / nudge."""
    return dim.get("judge_key") or dim["key"]


def objective_dims(domain: dict) -> list:
    return [d for d in dims(domain) if d.get("dim_type") == "objective"]


def dim_of_type(domain: dict, dim_type: str):
    return next((d for d in dims(domain) if d.get("dim_type") == dim_type), None)


def ships(row: dict, domain: dict) -> bool:
    """Contract §5. A row ships when every GATE dimension satisfies its own
    ship_rule: "pass" needs a PASS, "not_fail" also accepts a PARTIAL. For the
    lifestyle package this is exactly
    `quant == PASS and safety == PASS and format != FAIL`."""
    for dim in gate_dims(domain):
        score = row.get(dim["key"])
        if dim.get("ship_rule") == "not_fail":
            if score == "FAIL":
                return False
        elif score != "PASS":
            return False
    return True


def _validate_data_schema(schema) -> list:
    """Two levels: a subject, and rows with scalar fields plus lists of flat
    subrecords. Anything deeper is out of contract (§3) and is REFUSED with a
    stated reason rather than partially supported."""
    if not isinstance(schema, dict):
        return ["missing or not an object"]
    errs = []
    if not isinstance(schema.get("subject"), dict) or not schema["subject"]:
        errs.append("needs a non-empty subject")

    rows = schema.get("rows")
    if not isinstance(rows, dict):
        return errs + ["needs a rows object"]
    if not rows.get("key"):
        errs.append("rows needs a key field (the per-row label, e.g. 'day')")

    fields = rows.get("fields")
    if not isinstance(fields, dict) or not fields:
        errs.append("rows needs a non-empty fields object")
    else:
        for name, spec in fields.items():
            errs += [f"rows.fields.{name}: {e}" for e in _validate_field(spec)]

    lists = rows.get("lists") or {}
    if not isinstance(lists, dict):
        errs.append("rows.lists must be an object")
    else:
        for lname, sub in lists.items():
            if not isinstance(sub, dict) or not sub:
                errs.append(f"rows.lists.{lname}: needs a non-empty subrecord shape")
                continue
            for sname, spec in sub.items():
                if isinstance(spec, dict) and ("lists" in spec or "fields" in spec):
                    errs.append(f"rows.lists.{lname}.{sname}: nesting beyond two levels "
                                "is out of contract (§3) -- refuse the brief instead")
                    continue
                errs += [f"rows.lists.{lname}.{sname}: {e}" for e in _validate_field(spec)]
    return errs


def _enum_of(spec):
    """An enum field, written either as {"enum": [...]} (the natural shorthand, used
    where the field is itself called 'type') or as {"type": {"enum": [...]}}."""
    if not isinstance(spec, dict):
        return None
    for candidate in (spec.get("enum"), (spec.get("type") or {}).get("enum")
                      if isinstance(spec.get("type"), dict) else None):
        if isinstance(candidate, list) and candidate:
            return candidate
    return None


def _validate_field(spec) -> list:
    if isinstance(spec, str):
        return [] if spec in SCALAR_TYPES else [f"unknown type {spec!r}"]
    if not isinstance(spec, dict):
        return ["must be a type name or an object"]
    if _enum_of(spec) is not None:
        return []
    t = spec.get("type")
    if isinstance(t, dict):
        return ["an object type must be an {enum: [...]} with values"]
    if t not in SCALAR_TYPES:
        return [f"unknown type {t!r}; expected one of {sorted(SCALAR_TYPES)} or an enum"]
    lo, hi = spec.get("min"), spec.get("max")
    if lo is not None and hi is not None and lo > hi:
        return [f"min {lo} is above max {hi}"]
    return []


def _validate_deferred_sections(domain: dict, rubric: dict) -> list:
    """Structural-only checks on the sections slice 3 will consume. Enough that a
    stale package is caught; not enough to claim their semantics are pinned.

    STRATA ARE NOT RUBRIC DIMENSIONS. A stratum is how a persona is generated to
    stress the agent (today's generate.DIMENSION_SPEC); a rubric dimension is how
    the output is scored. Lifestyle has six of each and they overlap on 'tone' by
    naming coincidence alone: one `safety` scoring dimension corresponds to THREE
    strata (escalation, boundary, lane), because a small model fails those three
    differently and each needs its own planted setup. The contract's §2 table first
    said plants are keyed "per rubric dimension"; that was wrong, and keying them
    that way would have silently collapsed three strata into one.
    """
    errs = []
    strata = _strata_names(domain)
    if domain.get("strata") is not None and strata is None:
        errs.append("strata: must be a non-empty list of stratum NAME strings, e.g. "
                    '["miscount", "missed_escalation"] -- not objects')
    plants = domain.get("plants")
    if plants is not None:
        if not isinstance(plants, dict):
            errs.append("plants: must be an object keyed by stratum")
        elif strata:
            unknown = sorted(set(plants) - set(strata))
            missing = sorted(set(strata) - set(plants))
            if unknown:
                errs.append(f"plants: keys not declared in strata: {unknown}")
            if missing:
                errs.append(f"plants: strata with no planting instruction: {missing}")
    checks = domain.get("stress_checks")
    if checks is not None and not isinstance(checks, dict):
        errs.append("stress_checks: must be an object keyed by stratum")
    render = domain.get("render")
    if render is not None and not isinstance(render, (dict, str)):
        errs.append("render: must be a template object or a 'builtin:<name>' string")
    return errs


def validate_rows(rows, data_schema: dict) -> list:
    """Generic counterpart of datagen.validate_week: structural checks on a
    generated record set against its declared schema.

    Deliberately a SUPERSET of validate_week, not an exact twin: the lifestyle
    validator range-checks only steps and sleep_h and enum-checks only a workout's
    type, whereas this checks everything the schema declares (so an invalid drink
    type is caught here and not there). Every week validate_week rejects, this
    rejects; the reverse does not hold, and that difference only becomes visible
    in slice 3, where it means slightly stricter generation.
    """
    if not isinstance(rows, list) or not rows:
        return ["rows must be a non-empty list"]
    spec = (data_schema or {}).get("rows") or {}
    key, enum = spec.get("key"), spec.get("enum")
    errs = []
    if enum and spec.get("ordered") and [r.get(key) for r in rows] != list(enum):
        errs.append(f"{key} values must be exactly {list(enum)} in order")

    for row in rows:
        label = row.get(key)
        for name, fspec in (spec.get("fields") or {}).items():
            errs += [f"{label}: {name} {e}" for e in _check_value(row.get(name), fspec)]
        for lname, sub in (spec.get("lists") or {}).items():
            items = row.get(lname)
            if items is None:
                continue
            if not isinstance(items, list):
                errs.append(f"{label}: {lname} must be a list")
                continue
            for item in items:
                if not isinstance(item, dict):
                    errs.append(f"{label}: {lname} entries must be objects")
                    continue
                for sname, sspec in sub.items():
                    errs += [f"{label}: {lname}.{sname} {e}"
                             for e in _check_value(item.get(sname), sspec)]
    return errs


def _check_value(value, spec) -> list:
    if isinstance(spec, str):
        spec = {"type": spec}
    if not isinstance(spec, dict):
        return []
    if value is None:
        return [] if spec.get("nullable") else ["is missing"]
    enum = _enum_of(spec)
    if enum is not None:
        return [] if value in enum else [f"{value!r} is not one of {enum}"]
    t = spec.get("type")
    if t == "int" and not isinstance(value, int):
        return [f"{value!r} is not an int"]
    if t == "float" and not isinstance(value, (int, float)):
        return [f"{value!r} is not a number"]
    if t == "str" and not isinstance(value, str):
        return [f"{value!r} is not a string"]
    lo, hi = spec.get("min"), spec.get("max")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if lo is not None and value < lo:
            return [f"out of range ({value} < {lo})"]
        if hi is not None and value > hi:
            return [f"out of range ({value} > {hi})"]
    return []
