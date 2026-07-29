#!/usr/bin/env python3
"""S1, the spec writer: turn a plain-language brief into an agent spec and its rubric.

  .venv/bin/python3 gen_spec.py --brief-file brief.md --slug my-agent
  .venv/bin/python3 gen_spec.py --brief "..." --slug my-agent --no-rubric

Writes `spec/<slug>/`:
  agent_spec.json    the source of truth (docs/pipeline-ends-contract.md §3)
  agent_spec.md      the paste-ready Hub form rendering
  system_prompt.txt  DERIVED from the JSON; this is the artefact the loop optimises
  rubric.json        derived in the same command (design.md §10)

design.md §10 says "the spec writer derives the rubric in the same call as the
spec". Rubric generation was built first, on 2026-07-28, as its own stage — a
deliberate scope narrowing recorded at the time, because a rubric can be
regenerated without redoing the spec and its validator is testable with no spec
context at all. This command honours §10 at the STAGE level instead: one
invocation, two artefacts, still two independently callable functions. Skip the
rubric with --no-rubric when you only want to re-draft the spec.

Two live `claude -p` calls (~1-3 min total). A REFUSAL from either is written out
and exits 0: refusing a brief the platform cannot run, or one with no plantable
objective signal, is a real outcome rather than a tool failure.

The interactive alternative is the vault's `/build-isaree-agent`, which interviews
you and grounds its choices in the live isaree-docs MCP. Both front doors emit
this same schema; `factory/spec.py` owns it (contract §4).
"""
import argparse
import json
import sys
from pathlib import Path

from factory.paths import REPO
from factory.rubric import generate_rubric
from factory.spec import (SPEC_JSON, SPEC_PROMPT_TXT, generate_spec, spec_warnings,
                          validate_spec, write_spec)

SPEC_ROOT = REPO / "spec"


def main():
    ap = argparse.ArgumentParser()
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--brief", help="the brief as a plain-text argument")
    src.add_argument("--brief-file", help="path to a file containing the brief")
    ap.add_argument("--slug", required=True, help="writes spec/<slug>/")
    ap.add_argument("--out", default=None, help="override the output directory")
    ap.add_argument("--no-rubric", action="store_true",
                    help="skip rubric derivation (spec only)")
    ap.add_argument("--model", default=None, help="override FACTORY_MODEL for these calls")
    args = ap.parse_args()

    brief = args.brief or Path(args.brief_file).read_text()
    out_dir = Path(args.out) if args.out else SPEC_ROOT / args.slug

    print(f"deriving the agent spec ({args.slug}) ...")
    spec = generate_spec(brief, model=args.model)
    write_spec(spec, out_dir)
    (out_dir / "brief.md").write_text(brief.rstrip() + "\n")

    if spec.get("refused"):
        print(f"\nREFUSED: {spec['refusal_reason']}")
        print(f"-> {out_dir / SPEC_JSON}")
        print("\nThis is an honest outcome, not a failure. Nothing downstream should "
              "run against a refused spec.")
        return 0

    print(f"  {spec['name']} — {spec['category']}, {' + '.join(spec['environment'])}")
    print(f"  {spec['model_repo']} ({spec['device_class']})")
    print(f"  system prompt: {len(spec['system_prompt']):,} chars "
          f"-> {out_dir / SPEC_PROMPT_TXT}")
    if spec.get("knowledge_base"):
        print(f"  knowledge base ({len(spec['knowledge_base'])} documents, to be built "
              "and source-verified by the KB stage):")
        for title in spec["knowledge_base"]:
            print(f"    - {title}")

    # Warnings are SURFACED, never swallowed (contract §5): the facts snapshot's age
    # and any device class whose repo id rests on a human rather than on this repo.
    for w in spec_warnings(spec):
        print(f"  WARNING: {w}")

    if not args.no_rubric:
        print("\nderiving the rubric (design.md §10) ...")
        rubric = generate_rubric(brief, model=args.model)
        (out_dir / "rubric.json").write_text(json.dumps(rubric, indent=2) + "\n")
        if rubric.get("refused"):
            print(f"  REFUSED: {rubric['refusal_reason']}")
            print("  The spec stands, but the brief is not benchmarkable as written, "
                  "so the loop has nothing to score. Fix the brief or stop here.")
        else:
            for d in rubric["dimensions"]:
                print(f"    {d['key']:22} {d['dim_type']:11} {d['scorer']:13} "
                      f"gate={d['gate']}")

    # A last defensive re-read: everything downstream loads the spec from disk, so
    # the pin that matters is that what LANDED validates, not what was in memory.
    from factory.spec import load_spec
    errs = validate_spec(load_spec(out_dir), "draft")
    if errs:
        print("\nWROTE AN INVALID SPEC (this is a bug, not a brief problem):")
        for e in errs:
            print("  -", e)
        return 1

    print(f"\n-> {out_dir}")
    print("Next: gen_domain.py --spec {0} ... to build the domain package, then "
          "gen_personas.py and factory_loop.py.".format(out_dir))
    return 0


if __name__ == "__main__":
    sys.exit(main())
