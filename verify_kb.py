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
    print("\nBuild passed. Stipulations still need Bart's sign-off before this ships.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
