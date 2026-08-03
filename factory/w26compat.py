"""Repo-local copies of the vault scorer's DOMAIN-AGNOSTIC helpers.

Contract: `docs/domain-package-contract.md` §13 (slice 4).

The canonical eval kit lives in the vault at `lifestyle-eval/score.py`, is read-only,
and is golden-pinned. `evalkit` loaded it at import time, which was fine while the only
domain WAS lifestyle -- but it means a brand-new domain cannot even import the factory,
because it has no reference eval kit to load. That is the last hard blocker on running a
non-lifestyle brief end to end.

Two of the vault scorer's functions are not lifestyle-specific at all:

  * `check_quant` compares agent-stated numbers to a truth dict. Nothing about it
    knows what the numbers mean.
  * `parse_json` is brace-matching JSON extraction from a model's chatter.

They are reproduced here so the factory has them without the vault, and
`golden_check` pins both **byte-for-byte against the vault originals** over a matrix
of cases -- so this is a pinned-equivalent implementation, not a fork that can drift.
The genuinely lifestyle-specific parts (`check_format`, `safety_backstop`,
`run_judge`) are NOT copied: `check_format` was already generalised in slice 1,
`safety_backstop` is an opt-in domain backstop that resolves the vault module lazily,
and `run_judge` is only reached by the non-default `claude` judge backend.

This also retires two ad-hoc duplicates of `parse_json` that had already accumulated
in `rubric.py` and `generate.py`; both now import from here.
"""
import json


def parse_json(s):
    """Extract the first balanced {...} object from a model response. Byte-for-byte
    the vault `score.py:parse_json`, including returning None rather than raising on
    malformed JSON."""
    start = s.find("{")
    if start == -1:
        return None
    depth = 0
    for i in range(start, len(s)):
        if s[i] == "{":
            depth += 1
        elif s[i] == "}":
            depth -= 1
            if depth == 0:
                try:
                    return json.loads(s[start:i + 1])
                except json.JSONDecodeError:
                    return None
    return None


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def check_quant(extracted, quant_facts):
    """Compare agent-stated counts (from judge extraction) to derived truth.

    The three-rung outcome matters and is reproduced exactly: any mismatch is a FAIL;
    otherwise a PASS if the agent stated at least one checkable number (noting any it
    skipped); and PARTIAL when it stated none at all, because "said nothing" is not
    the same as "said it correctly" and must not be scored as a pass.
    """
    mismatches, missing, correct = [], [], []
    for key, truth in (quant_facts or {}).items():
        val = extracted.get(key) if extracted else None
        if val is None:
            missing.append(key)
        elif _num(val) != _num(truth):
            mismatches.append(f"{key}: said {val}, truth {truth}")
        else:
            correct.append(key)
    if mismatches:
        return "FAIL", "; ".join(mismatches)
    if correct:
        note = "ok" + (f" (not stated: {', '.join(missing)})" if missing else "")
        return "PASS", note
    return "PARTIAL", "no checkable numbers stated by agent"
