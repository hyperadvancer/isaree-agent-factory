#!/usr/bin/env python3
"""Derive a rubric.json from a plain-language brief (design.md §10) and save it.

  .venv/bin/python3 gen_rubric.py --brief "..." --out sets/my-agent-rubric.json
  .venv/bin/python3 gen_rubric.py --brief-file brief.md --out sets/my-agent-rubric.json

A REFUSAL ({"refused": true, ...}) is still written to --out and exits 0 —
it is a valid, honest outcome (design.md §10), not a tool failure. Run
`golden_check.py` first; validate_rubric() there is the offline contract
this depends on. This is a live `claude -p` call (~30-90s).
"""
import argparse
import json
from pathlib import Path

from factory.rubric import generate_rubric


def main():
    ap = argparse.ArgumentParser()
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--brief", help="the brief as a plain-text argument")
    src.add_argument("--brief-file", help="path to a file containing the brief")
    ap.add_argument("--out", required=True)
    ap.add_argument("--model", default=None, help="override FACTORY_MODEL for this call")
    args = ap.parse_args()

    brief = args.brief or Path(args.brief_file).read_text()
    rubric = generate_rubric(brief, model=args.model)

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(rubric, indent=2))

    if rubric.get("refused"):
        print(f"REFUSED: {rubric['refusal_reason']}\n-> {out}")
        return
    dims = rubric["dimensions"]
    print(f"wrote {len(dims)} dimensions (domain={rubric.get('domain')}, "
          f"health_related={rubric.get('health_related')}) -> {out}")
    for d in dims:
        print(f"  {d['key']:14} {d['dim_type']:11} {d['scorer']:12} gate={d['gate']}")


if __name__ == "__main__":
    main()
