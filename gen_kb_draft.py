#!/usr/bin/env python3
"""Plan a knowledge base for a brief, draft its documents, and classify their claims
(kb-builder-contract.md build step 3).

  .venv/bin/python3 gen_kb_draft.py --brief "..." --slug my-agent
  .venv/bin/python3 gen_kb_draft.py --brief-file brief.md --slug my-agent --plan-only
  .venv/bin/python3 gen_kb_draft.py --brief-file brief.md --slug my-agent --max-docs 2

WHAT THIS DOES NOT PRODUCE: a knowledge base. Output is UNVERIFIED prose. Every
load-bearing claim it lists still has to be checked against a really-fetched source, and
the ones that cannot be are rewritten down or removed (contract §7) -- that is build step
4, which does not exist yet. So drafts are written to `kb_drafts/<slug>/`, never to a
`kb/` directory, and each carries a banner saying so. Pointing an agent at this output
would be exactly the "unverified LLM-written KB" design.md §13 calls a liability.

COST: this is the first stage of the factory with a real per-run bill -- roughly
2 paid calls per document plus one to plan (see --max-docs to cap it). Run
`golden_check.py` first; the validators it pins are what make these calls cheap to
retry rather than cheap to trust.
"""
import argparse
import json
from pathlib import Path

from factory.kbdraft import (DRAFT_BANNER, DRAFT_DIR, classify_claims, draft_document,
                             draft_warnings, load_bearing_claims, plan_kb)


def main():
    ap = argparse.ArgumentParser()
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--brief", help="the brief as a plain-text argument")
    src.add_argument("--brief-file", help="path to a file containing the brief")
    ap.add_argument("--slug", required=True, help="output goes to kb_drafts/<slug>/")
    ap.add_argument("--rubric", help="optional rubric.json to steer what the KB must cover")
    ap.add_argument("--plan-only", action="store_true",
                    help="stop after planning; one model call, no drafting")
    ap.add_argument("--max-docs", type=int, default=None,
                    help="draft only the first N planned documents (cost control)")
    ap.add_argument("--model", default=None, help="override FACTORY_MODEL for these calls")
    args = ap.parse_args()

    brief = args.brief or Path(args.brief_file).read_text()
    rubric = json.loads(Path(args.rubric).read_text()) if args.rubric else None

    out_dir = DRAFT_DIR / args.slug
    out_dir.mkdir(parents=True, exist_ok=True)

    plan = plan_kb(brief, rubric, model=args.model)
    (out_dir / "plan.json").write_text(json.dumps(plan, indent=2) + "\n")
    docs = plan["documents"]
    print(f"planned {len(docs)} documents -> {out_dir / 'plan.json'}")
    for doc in docs:
        print(f"  {doc['filename']:40} {doc['purpose'][:70]}")
    if args.plan_only:
        return

    if args.max_docs:
        docs = docs[:args.max_docs]
        print(f"\ndrafting only the first {len(docs)} (--max-docs)")

    total_claims = total_load_bearing = 0
    for doc in docs:
        print(f"\ndrafting {doc['filename']} ...")
        text = draft_document(brief, doc, model=args.model)
        (out_dir / doc["filename"]).write_text(DRAFT_BANNER + text)
        for warning in draft_warnings(text, doc["filename"]):
            print(f"  WARNING: {warning}")

        claims = classify_claims(text, doc, model=args.model)
        stem = doc["filename"].removesuffix(".md")
        (out_dir / f"{stem}.claims.json").write_text(json.dumps(claims, indent=2) + "\n")
        load_bearing = load_bearing_claims(claims)
        total_claims += len(claims)
        total_load_bearing += len(load_bearing)
        print(f"  {len(text.split())} words, {len(claims)} claims, "
              f"{len(load_bearing)} load-bearing -> {out_dir / doc['filename']}")

    print(f"\n{total_claims} claims total, {total_load_bearing} needing a source.")
    print(f"UNVERIFIED: none of this may enter a KB until build step 4 has sourced "
          f"those {total_load_bearing} claims (contract §7).")


if __name__ == "__main__":
    main()
