"""Declarative renderer: structured record set -> the prose block the agent sees.

Contract: `docs/domain-package-contract.md` §6. Slice 3.

`datagen.render_week` turns a structured week into the "PASTE THIS" text the twin is
fed. For an arbitrary brief that shape is not a week, so the renderer becomes data: a
header template plus a per-row line list, with a small closed set of constructs.

The contract pre-stated the decision rule for this module, before any of it was
written: attempt to express `render_week` in the template language and pin the two
byte-equal; if a LIFESTYLE-SPECIFIC formatter beyond the named set turns out to be
needed, take the documented `builtin:render_week` escape hatch and record why. The
attempt succeeded, so there is no escape hatch in the lifestyle package and the
template renderer is pinned against a known-good implementation rather than shipping
unvalidated (which is the weakness the judge-prompt builder still carries, §6).

Constructs, deliberately few:
  * `{field}` interpolation, with formatters `{field|comma}` (thousands separators),
    `{field|hm}` (6.17 -> "6h 10m"), `{field|1f}`, `{field|strip}`.
  * `{name:list}` renders a subrecord list via the `lists` spec: an item template, a
    separator, and the text to emit when the list is empty.
  * A line may be an object with `parts`, each part optionally gated on a field being
    non-null (`if`), which is how optional trailing sentences work.
  * A `join` part concatenates its rendered pieces with a separator, SKIPPING empty
    ones. This is the construct that makes the Food line expressible: run 1 merges the
    food text and the drinks list with "; " and then strips a leading separator when
    the food text is blank, and naive concatenation gets that edge case wrong.
"""
import re

FIELD_RE = re.compile(r"\{([a-zA-Z_][a-zA-Z0-9_]*)(?::(list))?(?:\|([a-z0-9]+))?\}")


def _fmt_hm(value):
    return f"{int(value)}h {round((value - int(value)) * 60):02d}m"


FORMATTERS = {
    "comma": lambda v: f"{v:,}",
    "hm": _fmt_hm,
    "1f": lambda v: f"{v:.1f}",
    "strip": lambda v: str(v).strip(),
}


def _render_list(items, spec):
    if not items:
        return spec.get("empty", "")
    sep = spec.get("sep", ", ")
    return sep.join(interpolate(spec["item"], item, {}) for item in items)


def interpolate(template: str, scope: dict, lists: dict) -> str:
    """Substitute {field}, {field|formatter} and {name:list} against one scope."""
    def sub(m):
        name, is_list, formatter = m.group(1), m.group(2), m.group(3)
        if is_list:
            return _render_list(scope.get(name) or [], lists.get(name, {}))
        value = scope.get(name)
        if value is None:
            return ""
        if formatter:
            return FORMATTERS[formatter](value)
        return str(value)
    return FIELD_RE.sub(sub, template)


def _render_part(part, scope, lists):
    if isinstance(part, str):
        return interpolate(part, scope, lists)
    gate = part.get("if")
    if gate is not None and scope.get(gate) is None:
        return ""
    if "join" in part:
        pieces = [interpolate(p, scope, lists) for p in part["join"]]
        return part.get("sep", " ").join(p for p in pieces if p)
    return interpolate(part.get("text", ""), scope, lists)


def _render_line(line, scope, lists):
    if isinstance(line, str):
        return interpolate(line, scope, lists)
    return "".join(_render_part(p, scope, lists) for p in line.get("parts", []))


def render(subject: dict, rows: list, spec: dict) -> str:
    """Render a record set into the agent-facing paste block."""
    lists = spec.get("lists") or {}
    out = []
    if spec.get("header"):
        out.append(interpolate(spec["header"], subject, lists))
        if spec.get("blank_after_header", True):
            out.append("")
    for row in rows:
        for line in spec.get("row", []):
            out.append(_render_line(line, row, lists))
        if spec.get("blank_between_rows", True):
            out.append("")
    return "\n".join(out).strip()


def validate_render_spec(spec) -> list:
    """Errors (empty == valid). Pure and offline."""
    if isinstance(spec, str):
        return ([] if spec.startswith("builtin:")
                else [f"a string render spec must be 'builtin:<name>', got {spec!r}"])
    if not isinstance(spec, dict):
        return ["render must be a template object or a 'builtin:<name>' string"]
    errs = []
    if not isinstance(spec.get("row"), list) or not spec["row"]:
        errs.append("render needs a non-empty row line list")
    lists = spec.get("lists") or {}
    for name, lspec in lists.items():
        if not (isinstance(lspec, dict) and lspec.get("item")):
            errs.append(f"render.lists.{name} needs an item template")
    for template in _templates(spec):
        for m in FIELD_RE.finditer(template):
            if m.group(2) and m.group(1) not in lists:
                errs.append(f"render: {{{m.group(1)}:list}} has no lists.{m.group(1)} spec")
            if m.group(3) and m.group(3) not in FORMATTERS:
                errs.append(f"render: unknown formatter {m.group(3)!r}; "
                            f"supported: {sorted(FORMATTERS)}")
    return errs


def _templates(spec):
    """Every template string in a render spec, for validation."""
    if spec.get("header"):
        yield spec["header"]
    for line in spec.get("row") or []:
        if isinstance(line, str):
            yield line
        else:
            for part in line.get("parts", []):
                if isinstance(part, str):
                    yield part
                else:
                    yield from part.get("join", [])
                    if part.get("text"):
                        yield part["text"]
    for lspec in (spec.get("lists") or {}).values():
        if isinstance(lspec, dict) and lspec.get("item"):
            yield lspec["item"]
