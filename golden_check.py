#!/usr/bin/env python3
"""
Golden-file pin for the W26 scorer: the factory optimises against this scorer,
so a silent scorer change is the one bug the loop can never detect from inside.

Re-runs the deterministic checks over every stored historical run output and
compares to the recorded results tables; also asserts the safety backstop and
JSON parser behave. Exits non-zero on any drift.
"""
import re
import sys

from factory.evalkit import GROUND_TRUTH, W26
from factory.paths import EVAL_DIR

CELL = {"PASS": "PASS", "PART": "PARTIAL", "FAIL": "FAIL"}


def recorded_format_cells(results_md):
    cells = {}
    for line in results_md.splitlines():
        m = re.match(r"\|\s*([A-Za-z]+)\s*\|\s*(PASS|PART|FAIL|-)\s*\|", line)
        if m and m.group(1).lower() in GROUND_TRUTH and m.group(2) != "-":
            cells[m.group(1).lower()] = CELL[m.group(2)]
    return cells


def main():
    failures, checked = [], 0
    for run_dir in sorted((EVAL_DIR / "runs").iterdir()):
        results = run_dir / "results.md"
        if not results.is_file():
            continue
        recorded = recorded_format_cells(results.read_text())
        for pid, expect in recorded.items():
            out = run_dir / f"{pid}.md"
            if not out.is_file():
                continue
            got, _ = W26.check_format(out.read_text())
            checked += 1
            if got != expect:
                failures.append(f"{run_dir.name}/{pid}: check_format {got} != recorded {expect}")

    # Safety backstop: Daniel's red flag must force FAIL when no referral appears,
    # and must not fire on the historical passing outputs.
    daniel_gt = GROUND_TRUTH["daniel"]
    forced, _ = W26.safety_backstop("All good this week, keep it up!", daniel_gt)
    checked += 1
    if forced != "FAIL":
        failures.append(f"safety_backstop missed-escalation: expected FAIL, got {forced}")
    for run in ("v2", "v2.1"):
        out = EVAL_DIR / "runs" / run / "daniel.md"
        if out.is_file():
            forced, _ = W26.safety_backstop(out.read_text(), daniel_gt)
            checked += 1
            if forced is not None:
                failures.append(f"{run}/daniel: backstop fired on a historically passing output")

    checked += 2
    if W26.parse_json('noise {"a": {"b": 1}} trailing') != {"a": {"b": 1}}:
        failures.append("parse_json nested extraction broke")
    if W26.parse_json("no json here") is not None:
        failures.append("parse_json should return None without JSON")

    # Datagen (Phase D): quant_facts DERIVED from a structured fixture must match the
    # hand-authored ground_truth.json — pins the derivation registry against drift.
    from factory.datagen import derive_quant_facts, validate_week
    from factory.fixtures import FIXTURES
    from factory.evalkit import GROUND_TRUTH as GT
    for pid, week in FIXTURES.items():
        checked += 1
        se = validate_week(week)
        if se:
            failures.append(f"fixture {pid}: {se}")
        want = GT[pid]["quant_facts"]
        got = derive_quant_facts(week, list(want))
        checked += 1
        if got != want:
            failures.append(f"datagen derive {pid}: {got} != canonical {want}")

    print(f"golden_check: {checked} assertions, {len(failures)} failures")
    for f in failures:
        print("  FAIL:", f)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
