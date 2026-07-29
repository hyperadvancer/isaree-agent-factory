#!/usr/bin/env python3
"""Derive a domain package from a brief + an already-generated rubric.

  .venv/bin/python3 gen_rubric.py --brief "..." --out sets/agenda-rubric.json
  .venv/bin/python3 gen_domain.py --brief "..." --rubric sets/agenda-rubric.json \
      --slug agenda --out domains/agenda/domain.json

Then generate data and run it:
  FACTORY_DOMAIN=agenda .venv/bin/python3 gen_personas.py --out sets/agenda-6.json
  FACTORY_DOMAIN=agenda FACTORY_PERSONA_SET=sets/agenda-6.json \
      .venv/bin/python3 factory_loop.py --rounds 0 --run-id agenda-baseline \
      --prompt-override <a base system prompt for the new agent>

The `--prompt-override` is not optional for a new domain: a generated package declares
no `assets`, because the base system prompt and the KB are the spec writer's and the KB
builder's jobs, not this stage's (contract §1).
"""
import argparse
import json
import sys
from pathlib import Path

from factory.domain import validate_domain
from factory.domaingen import generate_domain


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--brief", required=True)
    ap.add_argument("--rubric", required=True, help="path to a rubric.json from gen_rubric.py")
    ap.add_argument("--slug", help="domain slug (default: the rubric's domain)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--model")
    args = ap.parse_args()

    rubric = json.loads(Path(args.rubric).read_text())
    if rubric.get("refused"):
        print(f"rubric was REFUSED, nothing to build a package for: "
              f"{rubric.get('refusal_reason')}", file=sys.stderr)
        return 1

    package = generate_domain(args.brief, rubric, slug=args.slug, model=args.model)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(package, indent=2) + "\n")

    errs = validate_domain(package)
    print(f"wrote {out} ({'VALID' if not errs else 'INVALID: ' + str(errs)})")
    print(f"  strata:   {package.get('strata')}")
    print(f"  derivers: {sorted(package.get('derivers') or {})}")
    if package.get("refusals"):
        print("  refusals (things the ops could not express):")
        for r in package["refusals"]:
            print(f"    - {r}")
    print("\nNOTE: a generated package declares no assets. Supply a base system prompt "
          "via --prompt-override when running the loop; the KB builder is not built yet.")
    return 0 if not errs else 1


if __name__ == "__main__":
    sys.exit(main())
