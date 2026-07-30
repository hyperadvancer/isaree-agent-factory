#!/usr/bin/env python3
"""Plan a knowledge base for a brief, draft its documents, and classify their claims
(kb-builder-contract.md build step 3).

  .venv/bin/python3 gen_kb_draft.py --brief "..." --slug my-agent
  .venv/bin/python3 gen_kb_draft.py --brief-file brief.md --slug my-agent --plan-only
  .venv/bin/python3 gen_kb_draft.py --brief-file brief.md --slug my-agent --max-docs 2
  .venv/bin/python3 gen_kb_draft.py --brief-file brief.md --slug my-agent --only sleep.md

WHAT THIS DOES NOT PRODUCE: a knowledge base. Output is UNVERIFIED prose. Every
load-bearing claim it lists still has to be checked against a really-fetched source, and
the ones that cannot be are rewritten down or removed (contract §7) -- that is
`verify_kb.py`. So drafts are written to `kb_drafts/<slug>/`, never to a `kb/` directory,
and each carries a banner saying so. Pointing an agent at this output
would be exactly the "unverified LLM-written KB" design.md §13 calls a liability.

COST: this is the first stage of the factory with a real per-run bill -- roughly
2 paid calls per document plus one to plan (see --max-docs to cap it). Run
`golden_check.py` first; the validators it pins are what make these calls cheap to
retry rather than cheap to trust.
"""
import argparse
import json
import sys
from pathlib import Path

from factory.domain import load_domain
from factory.paths import FACTORY_DOMAIN
from factory.kbdraft import (DRAFT_BANNER, DRAFT_DIR, classify_claims, draft_document,
                             draft_warnings, load_bearing_claims, plan_kb, select_documents)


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
    ap.add_argument("--only", action="append",
                    help="draft only this document (repeatable), e.g. --only sleep.md")
    ap.add_argument("--replan", action="store_true",
                    help="re-plan even if a plan.json already exists (see below)")
    ap.add_argument("--domain", default=None,
                    help="domain package, for material supplied with the brief")
    ap.add_argument("--model", default=None, help="override FACTORY_MODEL for these calls")
    args = ap.parse_args()

    brief = args.brief or Path(args.brief_file).read_text()
    rubric = json.loads(Path(args.rubric).read_text()) if args.rubric else None

    out_dir = DRAFT_DIR / args.slug
    out_dir.mkdir(parents=True, exist_ok=True)

    # Material SUPPLIED with the brief is shown to the drafter; fetched guideline sources
    # are not. The asymmetry is deliberate (see kbdraft.supplied_block): supplied material
    # IS the authority for its domain, whereas a guideline is what a claim gets checked
    # AGAINST, and showing it invites paraphrase that then "verifies" because it was copied.
    supplied = []
    try:
        domain = load_domain(args.domain or FACTORY_DOMAIN)
    except Exception:
        domain = None

    # The agent's OWN system prompt is shown too, for the same reason supplied material is
    # (see kbdraft.agent_prompt_block): it is the spec already in force for the agent that
    # will read these documents, so a document restating it creates a second source of
    # truth -- and in stuffing mode the small model receives BOTH at once. Resolved from
    # the domain's declared prompt asset, so a domain with no prompt simply drafts as
    # before.
    system_prompt = None
    if domain:
        from factory.domain import resolve_assets
        prompt_path = resolve_assets(domain).get("prompt")
        if prompt_path and Path(prompt_path).exists():
            system_prompt = Path(prompt_path).read_text()
            print(f"showing the drafter the agent's system prompt "
                  f"({len(system_prompt):,} chars) from {prompt_path}")
        else:
            print("NOTE: this domain declares no system-prompt asset, so the drafter "
                  "cannot see what the agent is already told. A document that restates "
                  "an output format or a fixed wording may contradict it.")
    if domain:
        from factory import kb, kbverify as kv
        for src in kv.declared_sources(domain):
            if not (isinstance(src, dict) and src.get("path")):
                continue
            got, err = kv.load_corpus({"rubric": domain.get("rubric"),
                                       "kb": {**kb.kb_policy(domain), "sources": [src]}})
            if err:
                print(f"  supplied material unavailable: {err}")
            for source, text in got:
                supplied.append((source["title"], text))
        if supplied:
            print(f"showing the drafter {len(supplied)} supplied source(s): "
                  f"{[n for n, _t in supplied]}")

    # An existing plan is REUSED rather than re-derived, and the reason is correctness, not
    # cost. Planning is a model call, so a second run renames documents; claim_ids embed the
    # document name, and a signed-off stipulation is keyed to a claim_id (contract §3a). A
    # silent re-plan therefore orphans a human's sign-off and the claim quietly goes back to
    # being unverified. `--replan` makes that an explicit act.
    plan_path = out_dir / "plan.json"
    if plan_path.is_file() and not args.replan:
        plan = json.loads(plan_path.read_text())
        print(f"reusing the existing plan ({len(plan['documents'])} documents); "
              f"--replan to derive a new one")
    else:
        plan = plan_kb(brief, rubric, model=args.model)
        plan_path.write_text(json.dumps(plan, indent=2) + "\n")
        print(f"planned {len(plan['documents'])} documents -> {plan_path}")
    docs = plan["documents"]
    for doc in docs:
        print(f"  {doc['filename']:40} {doc['purpose'][:70]}")
    if args.plan_only:
        return

    docs, sel_errs = select_documents(docs, args.only, args.max_docs)
    if sel_errs:
        for e in sel_errs:
            print(f"\n{e}")
        return 2
    if args.only or args.max_docs:
        print(f"\ndrafting {len(docs)} of the planned documents")

    total_claims = total_load_bearing = 0
    failed = []
    for doc in docs:
        print(f"\ndrafting {doc['filename']} ...", flush=True)
        # Each document is isolated. A document that will not classify is a real failure and
        # must not ship, but killing the run discards every OTHER document already paid for --
        # which is what happened on the first three-document run. Fail this one, keep going,
        # report at the end, exit non-zero.
        try:
            text = draft_document(brief, doc, model=args.model, sources=supplied,
                                  system_prompt=system_prompt)
            (out_dir / doc["filename"]).write_text(DRAFT_BANNER + text)
            for warning in draft_warnings(text, doc["filename"]):
                print(f"  WARNING: {warning}")

            claims = classify_claims(text, doc, model=args.model)
        except RuntimeError as exc:
            print(f"  FAILED: {exc}")
            failed.append(doc["filename"])
            continue
        stem = doc["filename"].removesuffix(".md")
        (out_dir / f"{stem}.claims.json").write_text(json.dumps(claims, indent=2) + "\n")
        load_bearing = load_bearing_claims(claims)
        total_claims += len(claims)
        total_load_bearing += len(load_bearing)
        print(f"  {len(text.split())} words, {len(claims)} claims, "
              f"{len(load_bearing)} load-bearing -> {out_dir / doc['filename']}", flush=True)

    if failed:
        print(f"\n{len(failed)} document(s) could not be classified and have NO claims file, "
              f"so they cannot be verified or shipped: {failed}")
    print(f"\n{total_claims} claims total, {total_load_bearing} needing a source.")
    print(f"UNVERIFIED: none of this may enter a KB until verify_kb.py has sourced "
          f"those {total_load_bearing} claims (contract §7).")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main() or 0)
