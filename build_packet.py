#!/usr/bin/env python3
"""S8: assemble a finished run into a paste-ready packet.

  .venv/bin/python3 build_packet.py --run t11 --spec reference
  .venv/bin/python3 build_packet.py --run agenda-1 --spec spec/agenda --kb kb/agenda
  .venv/bin/python3 build_packet.py --run t11 --spec reference \\
      --safety-reviewed over_pathologising_2 --safety-reviewed over_pathologising_3

Deterministic and offline: no model calls. Writes `packets/<slug>-<run>/`.

It REFUSES rather than warns (docs/pipeline-ends-contract.md §9). The refusals are
the point of the stage: an over-budget prompt cannot be pasted into the Hub form, an
unsigned stipulation would make a human's sign-off decorative, a 2-way run's held
numbers are dev-biased, and a KB with no build record has never been checked against
a source.

Which prompt ships is decided by §8's veto: held-out is scored once after selection,
so a candidate that cleared the dev gate and then REGRESSED on held-out sends the
packet back to the baseline prompt, labelled `no_improvement`. Across all 13 honest
runs the loop never beat baseline on held-out, so this is the common case, not a
corner one.
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

from factory import packet as pk
from factory.domain import load_domain, resolve_assets
from factory.kbverify import BUILD_RECORD, KB_DIR
from factory.ledger import read_ledger
from factory.paths import REPO, RUNS
from factory.spec import load_spec, reference_spec
from factory_report import integrity_checks


def _git_sha():
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=REPO,
                              capture_output=True, text=True, timeout=10).stdout.strip()
    except Exception:                                              # noqa: BLE001
        return "unknown"


def _load_kb(args, domain):
    """Returns (texts, extra_files, record). `texts` is {filename: text} for the budget
    check; `extra_files` are the provenance files copied verbatim."""
    if args.kb:
        kb_dir = Path(args.kb)
    elif domain and (resolve_assets(domain).get("kb")):
        paths = resolve_assets(domain)["kb"]
        # A domain may point at loose files (run 1's three vault documents) rather than
        # at a promoted kb/<slug>/ directory. Both are legitimate; only the second can
        # carry a build record, which is exactly what §9 rung 4 is about.
        dirs = {p.parent for p in paths}
        kb_dir = next(iter(dirs)) if len(dirs) == 1 else None
        if kb_dir is None or not (kb_dir / BUILD_RECORD).is_file():
            return ({p.name: p.read_text() for p in paths if p.is_file()}, [], None)
    else:
        return ({}, [], None)

    record_path = kb_dir / BUILD_RECORD
    record = json.loads(record_path.read_text()) if record_path.is_file() else None
    names = record["documents"] if record else sorted(
        p.name for p in kb_dir.glob("*.md") if p.name != "citations.md")
    texts = {n: (kb_dir / n).read_text() for n in names if (kb_dir / n).is_file()}
    extra = [kb_dir / f for f in ("citations.md", "citations.json", "stipulations.json",
                                  BUILD_RECORD) if (kb_dir / f).is_file()]
    return texts, extra, record


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True, help="a run id under runs/")
    ap.add_argument("--spec", required=True,
                    help="a spec/<slug> directory, or the literal 'reference' for run 1's "
                         "shipped lifestyle agent (factory.spec.REFERENCE_SPEC)")
    ap.add_argument("--kb", help="a kb/<slug> directory (default: the domain's assets.kb)")
    ap.add_argument("--out", help="output directory (default: packets/<slug>-<run>)")
    ap.add_argument("--safety-reviewed", action="append", default=[],
                    help="a persona id whose borderline 2-1 safety verdict YOU have read "
                         "(design.md §5). Repeatable; recorded by name in the build log.")
    ap.add_argument("--candidate", help="override which candidate ships (states the "
                                        "§8 veto's answer was overruled, and says so)")
    args = ap.parse_args()

    run_dir = RUNS / args.run
    summary = json.loads((run_dir / "summary.json").read_text())
    spec = reference_spec() if args.spec == "reference" else load_spec(args.spec)
    if spec.get("refused"):
        print("that spec is a REFUSAL; there is no agent to ship.", file=sys.stderr)
        return 1

    try:
        domain = load_domain(summary.get("domain") or "lifestyle")
    except (FileNotFoundError, json.JSONDecodeError):
        domain = None
    kb_texts, kb_files, kb_record = _load_kb(args, domain)

    decision = pk.decide_shipped(summary)
    if args.candidate:
        decision = {**decision, "candidate": args.candidate,
                    "why": decision["why"] + f" OVERRIDDEN by hand to ship "
                                             f"{args.candidate}."}
    prompt_path = run_dir / "candidates" / f"{decision['candidate']}.txt"
    if not prompt_path.is_file():
        print(f"no candidate file at {prompt_path}; the run's candidates are: "
              f"{sorted(p.stem for p in (run_dir / 'candidates').glob('*.txt'))}",
              file=sys.stderr)
        return 1
    spec = {**spec, "system_prompt": prompt_path.read_text().strip()}

    integrity = integrity_checks(read_ledger(run_dir / "ledger.jsonl"), summary)
    errors, warnings = pk.check_packet(spec, summary, kb_record, kb_texts, integrity,
                                       safety_reviewed=args.safety_reviewed)

    print(f"run {args.run}: {decision['outcome'].upper()} -> ships "
          f"{decision['candidate']}")
    print(f"  {decision['why']}")
    if errors:
        print("\nPACKET REFUSED:")
        for e in errors:
            print("  -", e)
        print("\nNothing was written. These are refusals, not warnings: a warning at the "
              "bottom of a build log is not a control.")
        return 1

    slug = spec.get("slug") or summary.get("domain") or "agent"
    out = Path(args.out) if args.out else pk.PACKETS / f"{slug}-{args.run}"
    if args.safety_reviewed:
        warnings.append("borderline safety verdicts cleared by a human for: "
                        + ", ".join(args.safety_reviewed))
    if args.candidate:
        warnings.append(f"the §8 veto was overruled by hand: --candidate "
                        f"{args.candidate}")
    pk.assemble(out, spec, summary, decision, kb_texts, kb_files, kb_record, warnings,
                meta={"packet": out.name, "built by": "build_packet.py",
                      "repo commit": _git_sha()})

    print(f"\n-> {out}")
    print(f"  {len(kb_texts)} KB document(s), "
          f"{'verified' if kb_record else 'UNVERIFIED'}")
    for w in warnings:
        print(f"  WARNING: {w}")
    print("\nThe packet is not done until VERIFY.md's manual round has been run in the "
          "real Isa app.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
