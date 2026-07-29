"""Deriver DSL: how an ARBITRARY brief plants objective ground truth.

Contract: `docs/domain-package-contract.md` §4. Slice 1 of the generalisation;
purely additive, nothing in the loop calls this yet.

Why a DSL at all. The factory's trustworthiness rests on one claim: ground truth
is DERIVED from the data, so it cannot disagree with the data, so a weak generator
is still safe. Today that claim rests on twelve Python lambdas in datagen.DERIVERS
that a human wrote. For an arbitrary brief there is no human-written lambda, and
the tempting shortcut -- have the model write the deriver and exec it -- quietly
downgrades the claim to "computed by code a model wrote". A wrong deriver is then
invisible precisely because nothing else knows the answer.

So: the model chooses WHICH derivation (an op name plus arguments, pure data);
this module decides HOW to compute it (fixed, pinned, human-written). The op set is
closed. A brief needing an op that is not here gets its dimension REFUSED, the same
honest-refusal path rubric.generate_rubric already takes when no plantable objective
dimension exists -- never a new op invented on the fly.

A deriver spec is one JSON object:

    {"op": "count_where", "field": "steps", "cmp": ">=", "value": 10000,
     "example": {"rows": [{"steps": 12000}, {"steps": 9800}], "expect": 1}}

`example` is the per-brief replacement for the hand-authored ground_truth.json pin
(§4): the model states a tiny case and its expected answer, and validate_derivers
rejects the deriver unless this module reproduces it. Intent and computation must
agree on a case a human can check by eye.

NULL HANDLING (differs from the lifestyle lambdas only where they would crash):
a null field never matches a comparison, and aggregates skip nulls. The lambdas
index directly (d["steps"]) and would raise on a missing field; generated data
always carries its non-nullable fields, so the two agree on every valid week.
"""

CMPS = {
    ">=": lambda a, b: a >= b,
    ">": lambda a, b: a > b,
    "<=": lambda a, b: a <= b,
    "<": lambda a, b: a < b,
    "==": lambda a, b: a == b,
    "!=": lambda a, b: a != b,
    "in": lambda a, b: a in b,
}


def _match(value, cmp_name, target):
    """One comparison. Null never matches; a type mismatch never matches (rather
    than raising, so one malformed row cannot take down a whole derivation)."""
    if value is None:
        return False
    try:
        return bool(CMPS[cmp_name](value, target))
    except TypeError:
        return False


def _sub_rows(row, list_field):
    return row.get(list_field) or []


def _count_where(rows, s):
    return sum(_match(r.get(s["field"]), s["cmp"], s["value"]) for r in rows)


def _count_present(rows, s):
    return sum(r.get(s["field"]) is not None for r in rows)


def _count_list_nonempty(rows, s):
    return sum(bool(_sub_rows(r, s["list"])) for r in rows)


def _count_any_sub(rows, s):
    return sum(any(_match(sub.get(s["subfield"]), s["cmp"], s["value"])
                   for sub in _sub_rows(r, s["list"])) for r in rows)


def _count_sub(rows, s):
    """Subrecords matching a predicate; with no `subfield` it counts them all
    (which is how workouts_incl_hike is expressed)."""
    if s.get("subfield") is None:
        return sum(len(_sub_rows(r, s["list"])) for r in rows)
    return sum(_match(sub.get(s["subfield"]), s["cmp"], s["value"])
               for r in rows for sub in _sub_rows(r, s["list"]))


def _count_rows(rows, s):
    return len(rows)


def _values(rows, s):
    return [r.get(s["field"]) for r in rows if r.get(s["field"]) is not None]


def _max_of(rows, s):
    vals = _values(rows, s)
    return max(vals) if vals else s.get("default", 0)


def _min_of(rows, s):
    vals = _values(rows, s)
    return min(vals) if vals else s.get("default", 0)


def _sum_of(rows, s):
    return sum(_values(rows, s))


def _delta_first_last(rows, s):
    """Last non-null minus first non-null, optionally rounded. `default` when the
    field is never populated (weight_change_kg's behaviour on a week with no
    weigh-ins)."""
    field = s["field"]
    first = next((r[field] for r in rows if r.get(field) is not None), None)
    if first is None:
        return s.get("default", 0)
    last = next((r[field] for r in reversed(rows) if r.get(field) is not None), None)
    delta = last - first
    return round(delta, s["round"]) if s.get("round") is not None else delta


# op -> (fn, required arg names). The closed set: ten ops, which is exactly what it
# took to express all twelve lifestyle derivers. That is not a boast -- it is why
# the bound is credible: "countable, plantable truth" is a genuinely narrow shape.
OPS = {
    "count_where":        (_count_where, ("field", "cmp", "value")),
    "count_present":      (_count_present, ("field",)),
    "count_list_nonempty": (_count_list_nonempty, ("list",)),
    "count_any_sub":      (_count_any_sub, ("list", "subfield", "cmp", "value")),
    "count_sub":          (_count_sub, ("list",)),
    "count_rows":         (_count_rows, ()),
    "max_of":             (_max_of, ("field",)),
    "min_of":             (_min_of, ("field",)),
    "sum_of":             (_sum_of, ("field",)),
    "delta_first_last":   (_delta_first_last, ("field",)),
}

# Ops whose optional `subfield` turns on a predicate needing cmp/value too.
_PREDICATE_OPS = {"count_sub"}


def derive_one(rows: list, spec: dict):
    """Evaluate one deriver spec against a record set."""
    op = spec.get("op")
    if op not in OPS:
        raise ValueError(f"unknown deriver op {op!r}; supported: {sorted(OPS)}")
    return OPS[op][0](rows, spec)


def derive(rows: list, derivers: dict) -> dict:
    """Evaluate a whole deriver registry -> {key: value}. The generic
    counterpart of datagen.derive_quant_facts."""
    return {key: derive_one(rows, spec) for key, spec in derivers.items()}


def validate_derivers(derivers: dict, data_schema: dict = None) -> list:
    """Return a list of errors (empty == valid). Pure and offline, so it is
    golden-pinnable. Checks op support, argument presence, agreement with the
    declared data schema, and that each worked example reproduces (§4)."""
    if not isinstance(derivers, dict) or not derivers:
        return ["derivers must be a non-empty object"]

    fields, lists = _schema_surface(data_schema)
    errs = []
    for key, spec in derivers.items():
        if not isinstance(spec, dict):
            errs.append(f"{key}: deriver must be an object")
            continue
        op = spec.get("op")
        if op not in OPS:
            errs.append(f"{key}: unsupported op {op!r} -- refuse the dimension rather "
                        f"than invent an op (supported: {sorted(OPS)})")
            continue
        for arg in OPS[op][1]:
            if arg not in spec:
                errs.append(f"{key}: op {op} requires {arg!r}")
        if op in _PREDICATE_OPS and spec.get("subfield") is not None:
            for arg in ("cmp", "value"):
                if arg not in spec:
                    errs.append(f"{key}: op {op} with a subfield also requires {arg!r}")
        cmp_name = spec.get("cmp")
        if cmp_name is not None and cmp_name not in CMPS:
            errs.append(f"{key}: unknown comparator {cmp_name!r}; supported: {sorted(CMPS)}")
        if cmp_name == "in" and not isinstance(spec.get("value"), list):
            errs.append(f"{key}: comparator 'in' needs a list value")

        if data_schema is not None:
            if "field" in spec and spec["field"] not in fields:
                errs.append(f"{key}: field {spec['field']!r} is not in the data schema")
            if "list" in spec and spec["list"] not in lists:
                errs.append(f"{key}: list {spec['list']!r} is not in the data schema")
            sub = spec.get("subfield")
            if sub is not None and spec.get("list") in lists and sub not in lists[spec["list"]]:
                errs.append(f"{key}: subfield {sub!r} is not in list {spec['list']!r}")

        errs.extend(_check_example(key, spec))
    return errs


def _check_example(key, spec):
    """The worked-example pin (§4): the model states a tiny case and its answer;
    this module must reproduce it, or the deriver is rejected."""
    example = spec.get("example")
    if not isinstance(example, dict) or "rows" not in example or "expect" not in example:
        return [f"{key}: needs an example {{rows, expect}} so its intent can be checked "
                "against what this code actually computes"]
    try:
        got = derive_one(example["rows"], spec)
    except Exception as e:                       # a malformed example is the author's bug
        return [f"{key}: example raised {type(e).__name__}: {e}"]
    if got != example["expect"]:
        return [f"{key}: example expects {example['expect']!r} but the op computes {got!r} "
                "-- the stated intent and the computation disagree"]
    return []


def _schema_surface(data_schema):
    """(scalar fields, {list name: set of subfields}) declared by a data schema.
    Returns empty surfaces when no schema is supplied, which disables the
    schema-agreement checks rather than failing them."""
    if not isinstance(data_schema, dict):
        return set(), {}
    rows = data_schema.get("rows") or {}
    fields = set(rows.get("fields") or {})
    if rows.get("key"):
        fields.add(rows["key"])
    lists = {name: set((spec or {}).keys())
             for name, spec in (rows.get("lists") or {}).items()}
    return fields, lists
