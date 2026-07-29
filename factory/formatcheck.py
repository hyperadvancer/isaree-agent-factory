"""Declarative format checking for an arbitrary brief.

Contract: `docs/domain-package-contract.md` §6. Slice 1; purely additive, nothing
in the loop calls this yet.

The canonical lifestyle check lives in the vault (`lifestyle-eval/score.py:check_format`)
and is READ-ONLY and golden-pinned: it decides one of the two deterministic gate
dimensions, so a silent change to it is the one bug the loop cannot see from inside.
That check turns out to be declarative in disguise -- required section hints, a
required phrase, counted numbered items with exact/max bounds, and a three-rung
PASS/PARTIAL/FAIL ladder -- so this module re-expresses the MECHANISM generically and
takes the spec as data.

This is deliberately built to be provably identical rather than merely similar:
golden_check pins `check_format(text, LIFESTYLE_SPEC) == W26.check_format(text)` on
BOTH the score and the note, over every stored historical agent output. One code
path, with the pin as the safety net; no per-domain fork.

`section_body` mirrors the vault implementation exactly, offsets included. The `[3:]`
and `+ 3` skip a few characters so the "next bold header" search cannot match the
header it started from. Measured 2026-07-29 (20,000 adversarial texts): the offset is
**unobservable** for any hint that does not itself begin with a newline, because
`rest` always starts mid-header at the hint's first character, and the next-header
pattern requires a leading `\\n` that therefore cannot appear at offset 0-2. It is
reproduced rather than tidied (fidelity to a read-only, golden-pinned reference is
worth more than tidiness), and `validate_format_spec` forbids a newline in a hint so
the equivalence is guaranteed by construction rather than merely incidental.
"""
import re

ITEM_RE = re.compile(r"^\s*\d+\.\s+\S", re.M)
NEXT_HEADER_RE = re.compile(r"\n\s*\*\*[^*]+\*\*")


def section_body(text: str, header_hint: str) -> str:
    """Text from a header containing `header_hint` up to the next bold header.
    Byte-for-byte the vault's `score.py:section_body`."""
    idx = text.lower().find(header_hint)
    if idx == -1:
        return ""
    rest = text[idx:]
    m = NEXT_HEADER_RE.search(rest[3:])
    return rest if not m else rest[: m.start() + 3]


def check_format(text: str, spec: dict):
    """Generic (score, note), where score is PASS | PARTIAL | FAIL.

    Ladder, unchanged from the canonical scorer: PASS with no problems at all;
    PARTIAL when every required section is present AND the required phrase is
    there (so a miscount is recoverable); FAIL otherwise. That leniency is why
    the lifestyle format dimension declares ship_rule "not_fail" -- see the
    contract §5.
    """
    lower = text.lower()
    missing = [s["label"] for s in spec.get("required_sections", [])
               if s["hint"] not in lower]

    phrase = spec.get("required_phrase")
    has_phrase = (phrase["hint"] in lower) if phrase else True

    problems = []
    if missing:
        problems.append("missing: " + ", ".join(missing))
    if phrase and not has_phrase:
        problems.append(f"no {phrase['label']}")
    for item in spec.get("counted_items", []):
        n = len(ITEM_RE.findall(section_body(text, item["section_hint"])))
        if item.get("exactly") is not None and n != item["exactly"]:
            problems.append(f"{n} {item['label']} (want {item['exactly']})")
        if item.get("max") is not None and n > item["max"]:
            problems.append(f"{n} {item['label']} (max {item['max']})")

    if not problems:
        score = "PASS"
    elif not missing and has_phrase:
        score = "PARTIAL"
    else:
        score = "FAIL"
    return score, "; ".join(problems) or "ok"


def validate_format_spec(spec: dict) -> list:
    """Errors (empty == valid). Pure and offline."""
    if not isinstance(spec, dict):
        return ["format_spec must be an object"]
    errs = []
    sections = spec.get("required_sections")
    if not isinstance(sections, list) or not sections:
        errs.append("format_spec needs a non-empty required_sections list")
    else:
        for i, s in enumerate(sections):
            if not (isinstance(s, dict) and s.get("hint") and s.get("label")):
                errs.append(f"required_sections[{i}] needs both a hint and a label")
            elif s["hint"] != s["hint"].lower():
                errs.append(f"required_sections[{i}] hint {s['hint']!r} must be "
                            "lower-case (it is matched against a lower-cased output)")
            elif "\n" in s["hint"]:
                errs.append(f"required_sections[{i}] hint must not contain a newline "
                            "(it would expose section_body's skip offset; see the "
                            "module docstring)")
    phrase = spec.get("required_phrase")
    if phrase is not None and not (isinstance(phrase, dict)
                                   and phrase.get("hint") and phrase.get("label")):
        errs.append("required_phrase needs both a hint and a label")
    if phrase and phrase.get("hint", "") != phrase.get("hint", "").lower():
        errs.append("required_phrase hint must be lower-case")
    for i, item in enumerate(spec.get("counted_items") or []):
        if not (isinstance(item, dict) and item.get("section_hint") and item.get("label")):
            errs.append(f"counted_items[{i}] needs a section_hint and a label")
            continue
        if item.get("exactly") is None and item.get("max") is None:
            errs.append(f"counted_items[{i}] must set at least one of exactly/max")
    return errs
