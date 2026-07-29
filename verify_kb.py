#!/usr/bin/env python3
"""Verify a drafted KB's claims against the domain's curated sources, and decide whether it
ships (kb-builder-contract.md build step 4).

  .venv/bin/python3 verify_kb.py --slug my-agent
  .venv/bin/python3 verify_kb.py --slug my-agent --doc safety-and-escalation.md
  KB_JUDGE_BACKEND=lmstudio .venv/bin/python3 verify_kb.py --slug my-agent

Reads `kb_drafts/<slug>/` (the output of gen_kb_draft.py) and writes back
`citations.json`, `stipulations.json` and `build-report.md`. Exits non-zero when the build
FAILS, so it can gate a pipeline: a document that loses every load-bearing claim is refused
(§7 rung 5), and a KB with a refused document fails rather than shipping with a warning
(§7 rung 6).

Cost: one judged call per unique load-bearing claim, plus one extra for each `partial`
that gets rewritten. Sources are fetched, not searched, so finding them is free. See
contract §12a.
"""
import argparse
import json
import sys
from datetime import date
from pathlib import Path

from factory.domain import load_domain
from factory.paths import FACTORY_DOMAIN
from factory.kbdraft import DRAFT_DIR
from factory import kb, kbverify as kv


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--slug", required=True, help="reads kb_drafts/<slug>/")
    ap.add_argument("--domain", default=None, help="domain package (default: FACTORY_DOMAIN)")
    ap.add_argument("--doc", action="append",
                    help="verify only this document (repeatable; default: all)")
    ap.add_argument("--model", default=None, help="override the judge model")
    ap.add_argument("--no-promote", action="store_true",
                    help="verify only; leave the drafts in kb_drafts/ with their "
                         "UNVERIFIED banner and create no KB")
    ap.add_argument("--built-at", default=None,
                    help="ISO date recorded in the build record (default: today)")
    args = ap.parse_args()

    domain = load_domain(args.domain or FACTORY_DOMAIN)
    src_errs = kv.validate_sources(domain) + kb.validate_kb_policy(domain)
    if src_errs:
        print("the domain's KB policy is not usable:")
        for e in src_errs:
            print("  -", e)
        return 2

    out_dir = DRAFT_DIR / args.slug
    plan = json.loads((out_dir / "plan.json").read_text())
    wanted = set(args.doc or [])

    documents = []
    for doc in plan["documents"]:
        name = doc["filename"]
        claims_path = out_dir / f"{name.removesuffix('.md')}.claims.json"
        if (wanted and name not in wanted) or not claims_path.is_file():
            continue
        documents.append((doc, json.loads(claims_path.read_text())))
    if not documents:
        print("no drafted documents with classified claims found; run gen_kb_draft.py first")
        return 2

    print(f"loading {len(kv.declared_sources(domain))} curated sources ...")
    corpus, errs = kv.load_corpus(domain)
    for e in errs:
        print(f"  SOURCE UNAVAILABLE: {e}")
    if not corpus:
        print("no usable sources; a derived claim cannot be verified against nothing")
        return 2
    print(f"corpus ready: {len(corpus)} sources, "
          f"{sum(len(t.split()) for _s, t in corpus):,} words\n")

    build = kv.build_kb(documents, corpus, domain, model=args.model)

    (out_dir / "citations.json").write_text(json.dumps(build["citations"], indent=2) + "\n")
    (out_dir / "stipulations.json").write_text(
        json.dumps(build["stipulations"], indent=2) + "\n")
    report = kv.build_report(build)
    (out_dir / "build-report.md").write_text(report)

    print(report)
    print(f"-> {out_dir / 'build-report.md'}")
    if not build["ships"]:
        print("\nBUILD FAILED — nothing may enter the KB.")
        return 1

    if args.no_promote:
        print("\nBuild passed; not promoted (--no-promote). The drafts keep their "
              "UNVERIFIED banner and no KB exists yet.")
        return 0

    # Promotion is the only way a document loses its UNVERIFIED banner, and it is
    # reachable only from a build that ships. It is also the first point at which
    # design.md §12's PER-DOCUMENT budgets can be enforced: build_kb holds claims,
    # not text, so its budget check can only ever see the document count.
    record = kv.promote_kb(args.slug, build, out_dir,
                           built_at=args.built_at or date.today().isoformat())
    kb_dir = kv.KB_DIR / args.slug
    print(f"\nPROMOTED -> {kb_dir}")
    print(f"  {len(record['documents'])} documents, {record['citations']} citations, "
          f"{record['stipulations']} stipulations, {record['absorbed']} absorbed")
    for w in record["budget_warnings"]:
        print(f"  WARNING: {w}")
    if record["unsigned_stipulations"]:
        print(f"  {len(record['unsigned_stipulations'])} stipulation(s) still need a "
              "named human's sign-off; the packet builder will refuse until they have one:")
        for s in record["unsigned_stipulations"]:
            print(f"    - {s}")
    print(f"\nNext: wire_domain.py --domain <slug> --kb kb/{args.slug} to point the "
          "loop at it, then build_packet.py once a run has finished.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
