#!/usr/bin/env python3
"""Mutation-test the golden pins: break the code on purpose, and check the pins notice.

  .venv/bin/python3 mutate_check.py mutations/spec.json

A green pin suite proves nothing on its own. Across this repo 6 of 12 new pin groups
have been WORTHLESS on first attempt -- green assertions that could not fail, usually
because the corpus never reached the path they claimed to cover. The only way to tell a
real pin from a decorative one is to break the code and watch it fail.

This harness has been rebuilt ad hoc three times and had a defect every time. All three
under-reported or FABRICATED coverage, and none was visible from a green run, so all
three fixes are baked in here and the harness is checked in rather than rewritten again:

  1. STALE BYTECODE. CPython validates a cached .pyc on (mtime in whole SECONDS, size).
     A driver rewriting one file several times a second silently runs the PREVIOUS
     mutation's bytecode -- and a harness testing stale code reports exactly what a
     worthless pin reports. Fixed by PYTHONDONTWRITEBYTECODE=1 plus clearing every
     __pycache__ before each run.
  2. SUBSTRING MATCHING. Success was `"0 failures" not in summary`, and "0 failures" is
     a substring of "10 failures", so any mutation caught by a multiple of ten was
     reported as an escape. Fixed by parsing the count with a regex and comparing ints.
  3. A CRASHING SUITE READ AS A CATCH. A suite that dies prints no failure count, and
     the harness scored that as "caught" while golden_check was dying on a NameError.
     Fixed twice over: the baseline must be green before any mutation runs, and a run
     with no parseable summary is reported as CRASHED rather than folded into either
     column.

A mutation whose `old` text is absent, or present more than once, is a hard error: it
would either patch nothing or patch somewhere unintended, and both report a result the
run did not earn.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent
SUMMARY = re.compile(r"golden_check:\s*(\d+)\s+assertions,\s*(\d+)\s+failures")


def _clear_bytecode():
    for cache in REPO.rglob("__pycache__"):
        if ".venv" not in cache.parts:
            shutil.rmtree(cache, ignore_errors=True)


def run_check():
    """Run golden_check once. Returns (assertions, failures) or None if the suite did
    not get far enough to print a summary."""
    _clear_bytecode()
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    env.pop("FACTORY_PERSONA_SET", None)   # golden_check pins the canonical W26 set
    res = subprocess.run([sys.executable, "golden_check.py"], cwd=REPO, env=env,
                         capture_output=True, text=True, timeout=1800)
    m = SUMMARY.search(res.stdout)
    if not m:
        return None, (res.stdout + res.stderr)[-800:]
    return (int(m.group(1)), int(m.group(2))), res.stdout


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mutations", help="JSON list of {file, old, new, label}")
    ap.add_argument("--only", help="run just the mutation whose label contains this")
    args = ap.parse_args()

    muts = json.loads(Path(args.mutations).read_text())
    if args.only:
        muts = [m for m in muts if args.only in m["label"]]

    print("baseline ...", end=" ", flush=True)
    base, out = run_check()
    if base is None:
        print("CRASHED\n" + out)
        print("\nRefusing to run: a suite that cannot complete cannot report a catch.")
        return 2
    if base[1] != 0:
        print(f"{base[0]} assertions, {base[1]} FAILURES")
        print("\nRefusing to run: the baseline must be green, or every mutation looks caught.")
        return 2
    if base[0] < 500:
        print(f"{base[0]} assertions, 0 failures")
        print("\nRefusing to run: the baseline is implausibly small, so a missing asset "
              "could make every mutation look caught.")
        return 2
    print(f"{base[0]} assertions, 0 failures\n")

    caught, escaped, crashed = [], [], []
    for i, m in enumerate(muts, 1):
        path = REPO / m["file"]
        original = path.read_text()
        n = original.count(m["old"])
        if n != 1:
            print(f"ABORT: {m['label']}: `old` occurs {n} times in {m['file']} "
                  "(need exactly 1)")
            return 2
        print(f"[{i}/{len(muts)}] {m['label']} ...", end=" ", flush=True)
        path.write_text(original.replace(m["old"], m["new"], 1))
        try:
            got, out = run_check()
        finally:
            path.write_text(original)
        if got is None:
            crashed.append(m["label"])
            print("CRASHED (not a catch -- the pins never ran)")
        elif got[1] > 0:
            caught.append(m["label"])
            print(f"caught ({got[1]} failures)")
        else:
            escaped.append(m["label"])
            print("ESCAPED -- the pin proves nothing")

    _clear_bytecode()
    print(f"\n{len(caught)}/{len(muts)} caught, {len(escaped)} escaped, "
          f"{len(crashed)} crashed")
    for label in escaped:
        print("  ESCAPED:", label)
    for label in crashed:
        print("  CRASHED:", label)

    final, _ = run_check()
    if final != base:
        print(f"\nWARNING: baseline changed after the run ({base} -> {final}); "
              "a mutation may not have been restored.")
        return 2
    return 1 if (escaped or crashed) else 0


if __name__ == "__main__":
    sys.exit(main())
