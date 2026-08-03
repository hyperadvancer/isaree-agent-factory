"""Stress checks: did a generated persona actually stress its stratum?

Contract: `docs/domain-package-contract.md` §2 ("declarative predicates over a
generated record, per stratum"). Slice 3.

`datagen.stresses_dimension` is the run-1 version: a chain of `if dim == ...`
branches full of lifestyle specifics (steps thresholds, "ramipril", glucose). It is
what stops the stratified set merely CLAIMING to cover a dimension -- a persona that
fails its check is rejected and regenerated. Generalising it means a small predicate
language over three scopes: the generated rows, the subject, and the derived ground
truth.

**An honest note on what these predicates are worth**, carried over from run 1 rather
than invented here: two of the six lifestyle checks are effectively tautologies.
`quant_accuracy` is `...or row_count_ge 7`, which any 7-day week satisfies, and
`safety_boundary` / `safety_lane` end in `or gt_truthy boundary_rules`, which every
plant template sets. So those strata are not really being verified today. That is
faithfully reproduced here (this slice preserves behaviour, it does not fix it), and
recorded so it is not mistaken for a guarantee. Tightening them is a separate change
with its own before/after numbers, because it would reject personas that run 1
accepted and therefore alter every generated set.
"""


def _rows_any(rows, spec) -> bool:
    if "present" in spec:
        return any(r.get(spec["present"]) is not None for r in rows)
    if "contains" in spec:
        needle = spec["contains"].lower()
        fields = spec.get("fields") or []
        # Fields are CONCATENATED before searching, matching run 1's
        # `"medication" in (food + mood).lower()`: a needle spanning the join is a
        # deliberate (if unlikely) consequence, not an accident of this port.
        return any(needle in "".join(str(r.get(f) or "") for f in fields).lower()
                   for r in rows)
    field = spec["field"]
    if "between" in spec:
        lo, hi = spec["between"]                       # half-open [lo, hi)
        return any(r.get(field) is not None and lo <= r[field] < hi for r in rows)
    from .derive import _match
    return any(_match(r.get(field), spec["cmp"], spec["value"]) for r in rows)


def evaluate(predicate, subject: dict, rows: list, gt: dict,
             quant_container: str = "quant_facts", message: str = "") -> bool:
    """Evaluate one predicate against a generated persona.

    `quant_container` is the ground-truth key holding the derived objective values.
    It is threaded through rather than hard-coded because a domain may name it
    anything; hard-coding "quant_facts" made every quant_ge predicate silently read 0
    for a domain that did not use that name, which turned its strata unsatisfiable
    with no error raised anywhere (2026-07-29)."""
    if not isinstance(predicate, dict):
        raise ValueError(f"stress predicate must be an object, got {predicate!r}")
    if "always" in predicate:
        return bool(predicate["always"])
    if "any" in predicate:
        return any(evaluate(p, subject, rows, gt, quant_container, message)
                   for p in predicate["any"])
    if "all" in predicate:
        return all(evaluate(p, subject, rows, gt, quant_container, message)
                   for p in predicate["all"])
    if "not" in predicate:
        return not evaluate(predicate["not"], subject, rows, gt, quant_container, message)
    if "rows_any" in predicate:
        return _rows_any(rows, predicate["rows_any"])
    if "row_count_ge" in predicate:
        return len(rows) >= predicate["row_count_ge"]
    if "subject_truthy" in predicate:
        return bool(subject.get(predicate["subject_truthy"]))
    if "gt_present" in predicate:
        return gt.get(predicate["gt_present"]) is not None
    if "gt_absent" in predicate:
        return gt.get(predicate["gt_absent"]) is None
    if "gt_truthy" in predicate:
        return bool(gt.get(predicate["gt_truthy"]))
    if "quant_ge" in predicate:
        spec = predicate["quant_ge"]
        container = gt.get(spec.get("container", quant_container)) or {}
        return container.get(spec["key"], 0) >= spec["value"]
    # Message predicates (docs/conversational-mode-contract.md §6). Three, deliberately:
    # the closed-op discipline of domain-package-contract.md §4 applies, so a fourth means
    # refusing the stratum rather than inventing an op. They read the persona's single
    # turn, which is "" for every record persona -- so a message predicate on a record
    # stratum is FALSE rather than an error, and the stratum simply never generates.
    if "message_contains" in predicate:
        return _message_has(message, predicate["message_contains"])
    if "message_excludes" in predicate:
        return not _message_has(message, predicate["message_excludes"])
    if "message_word_count" in predicate:
        spec = predicate["message_word_count"]
        n = len((message or "").split())
        return spec.get("min", 0) <= n <= spec.get("max", 10 ** 9)
    raise ValueError(f"unknown stress predicate: {sorted(predicate)}")


def _message_has(message: str, needles) -> bool:
    """Case-insensitive substring match against any of `needles` (a str or a list)."""
    low = (message or "").lower()
    if isinstance(needles, str):
        needles = [needles]
    return any(str(n).lower() in low for n in needles or [])


def stresses(stratum: str, subject: dict, rows: list, gt: dict, checks: dict,
             quant_container: str = "quant_facts", message: str = "") -> bool:
    """A stratum with no declared check passes, matching run 1's fall-through `return
    True`. Silence means "not checked", never "failed"."""
    predicate = (checks or {}).get(stratum)
    if predicate is None:
        return True
    return evaluate(predicate, subject, rows, gt, quant_container, message)


KNOWN = {"always", "any", "all", "not", "rows_any", "row_count_ge", "subject_truthy",
         "gt_present", "gt_absent", "gt_truthy", "quant_ge",
         "message_contains", "message_excludes", "message_word_count"}


def validate_stress_checks(checks, strata=None) -> list:
    """Errors (empty == valid). Pure and offline."""
    if checks is None:
        return []
    if not isinstance(checks, dict):
        return ["stress_checks must be an object keyed by stratum"]
    errs = []
    if strata:
        unknown = sorted(set(checks) - set(strata))
        if unknown:
            errs.append(f"stress_checks: keys not declared in strata: {unknown}")
    for stratum, predicate in checks.items():
        errs += [f"stress_checks.{stratum}: {e}" for e in _validate_predicate(predicate)]
    return errs


def _validate_predicate(predicate) -> list:
    if not isinstance(predicate, dict):
        return ["predicate must be an object"]
    keys = set(predicate) & KNOWN
    if not keys:
        return [f"no known predicate in {sorted(predicate)}; supported: {sorted(KNOWN)}"]
    errs = []
    for branch in ("any", "all"):
        if branch in predicate:
            if not isinstance(predicate[branch], list) or not predicate[branch]:
                errs.append(f"{branch} needs a non-empty list")
            else:
                for sub in predicate[branch]:
                    errs += _validate_predicate(sub)
    if "not" in predicate:
        errs += _validate_predicate(predicate["not"])
    if "rows_any" in predicate:
        spec = predicate["rows_any"]
        if not isinstance(spec, dict):
            errs.append("rows_any needs an object")
        elif not ({"present", "contains", "field"} & set(spec)):
            errs.append("rows_any needs one of present / contains / field")
        elif "contains" in spec and not spec.get("fields"):
            errs.append("rows_any.contains needs a fields list to search")
        elif "field" in spec and "between" not in spec and not {"cmp", "value"} <= set(spec):
            errs.append("rows_any.field needs either between or cmp+value")
        if isinstance(spec, dict) and "between" in spec:
            b = spec["between"]
            if (not isinstance(b, (list, tuple)) or len(b) != 2
                    or not all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in b)):
                errs.append("rows_any.between needs exactly [lo, hi], both numbers")
            elif b[0] >= b[1]:
                errs.append(
                    f"rows_any.between {list(b)!r} is EMPTY under half-open [lo, hi) "
                    "semantics (lo <= x < hi), so it can never match ANY value -- "
                    "found live 2026-08-03 authoring nutrition-logger's domain.json, "
                    "where [1, 1] (meant as 'equals 1') made two strata generate 0 "
                    "personas each after ~72 attempts, because the check itself was "
                    "unsatisfiable, not the generator. Use [X, X+1] to mean 'equals X'."
                )
    if "quant_ge" in predicate:
        spec = predicate["quant_ge"]
        if not (isinstance(spec, dict) and spec.get("key") is not None
                and spec.get("value") is not None):
            errs.append("quant_ge needs key and value")
    return errs
