#!/usr/bin/env python3
"""Point a domain package at its base system prompt and its knowledge base.

  .venv/bin/python3 wire_domain.py --domain my-agent --spec spec/my-agent
  .venv/bin/python3 wire_domain.py --domain my-agent --kb kb/my-agent

Deterministic and offline: it edits ONLY the asset block of an existing
`domains/<slug>/domain.json`, so it can be re-run as each upstream stage
finishes without regenerating (and paying for) the package.

Why this is a separate step rather than part of gen_domain.py: the assets do not
exist when the package is generated. The order is brief -> spec -> rubric ->
domain -> KB, and the KB arrives last, after `verify_kb.py` has promoted a
SHIPPING build into `kb/<slug>/`. A generated package therefore starts with no
assets at all, which is correct — nothing is inherited from another domain
(2026-07-29: the agenda domain silently picked up the lifestyle eval kit AND the
lifestyle knowledge base, because resolution fell back when a domain declared
nothing).

Assets on a generated package are REPO-relative (`assets_root: "repo"`). Only the
lifestyle reference instance is vault-relative, because run 1's prompt, personas,
eval kit and KB are canonical read-only vault artefacts.
"""
import argparse
import json
import sys
from pathlib import Path

from factory.domain import DOMAINS, validate_domain
from factory.kbverify import BUILD_RECORD
from factory.paths import REPO
from factory.spec import SPEC_PROMPT_TXT, load_spec


def _rel(path: Path) -> str:
    """Repo-relative, so the package stays portable and no absolute path is ever
    baked into a checked-in artefact."""
    return str(Path(path).resolve().relative_to(REPO))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--domain", required=True, help="domain slug or path to domain.json")
    ap.add_argument("--spec", help="a spec/<slug> directory from gen_spec.py")
    ap.add_argument("--kb", help="a kb/<slug> directory promoted by verify_kb.py")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    if not (args.spec or args.kb):
        print("nothing to wire: pass --spec, --kb, or both", file=sys.stderr)
        return 2

    path = Path(args.domain)
    if not path.suffix:
        path = DOMAINS / args.domain / "domain.json"
    domain = json.loads(path.read_text())
    assets = dict(domain.get("assets") or {})
    changed = []

    if args.spec:
        spec_dir = Path(args.spec)
        spec = load_spec(spec_dir)          # refuses if the derived prompt has drifted
        if spec.get("refused"):
            print(f"that spec is a REFUSAL ({spec['refusal_reason']}); there is no "
                  "prompt to wire.", file=sys.stderr)
            return 1
        assets["prompt"] = _rel(spec_dir / SPEC_PROMPT_TXT)
        # A generated prompt is not a human one. Recorded here, at the moment the two
        # are joined, so the loop cannot later guess (contract §6).
        domain["baseline_source"] = "generated"
        changed.append(f"assets.prompt -> {assets['prompt']} (baseline_source=generated)")

    if args.kb:
        kb_dir = Path(args.kb)
        record_path = kb_dir / BUILD_RECORD
        if not record_path.is_file():
            print(f"{kb_dir} has no {BUILD_RECORD}: only a KB promoted from a SHIPPING "
                  "build may be wired in. Run verify_kb.py first.", file=sys.stderr)
            return 1
        record = json.loads(record_path.read_text())
        assets["kb"] = [_rel(kb_dir / name) for name in record["documents"]]
        changed.append(f"assets.kb -> {len(assets['kb'])} document(s) from a build "
                       f"dated {record['built_at']}")
        if record["unsigned_stipulations"]:
            print(f"NOTE: {len(record['unsigned_stipulations'])} stipulation(s) in this "
                  "KB still await a named human's sign-off. The loop will run against "
                  "it; the packet builder will refuse to ship it.")

    domain["assets"] = assets
    # Only a package that actually declares assets needs a root, and it must say so:
    # an unstated root is how one domain silently reads another's files.
    domain["assets_root"] = domain.get("assets_root") or "repo"

    errs = validate_domain(domain)
    if errs:
        print("wiring would make the package invalid:", file=sys.stderr)
        for e in errs:
            print("  -", e, file=sys.stderr)
        return 1

    # A generated format hint that never appears in the wired prompt is the
    # menopause-1 failure class: check_format matches hints as case-insensitive
    # substrings of the OUTPUT, and an agent that follows its prompt's literal
    # OUTPUT FORMAT emits exactly the prompt's headings — so a hint absent from
    # the prompt fails every compliant output (2026-08-03: 'mood recorded every
    # day' vs the prompt's 'Mood recorded every logged day' invalidated run
    # menopause-1's held-out). A warning rather than an error: a prompt need not
    # dictate literal output text, but when it does, drift here is silent and
    # fatal. cardiac-rehab and nutrition-logger both pass this check.
    if assets.get("prompt") and domain.get("assets_root") == "repo":
        prompt_path = REPO / assets["prompt"]
        sections = (domain.get("format_spec") or {}).get("required_sections") or []
        if prompt_path.is_file() and sections:
            text = prompt_path.read_text().lower()
            for s in sections:
                if s["hint"] not in text:
                    print(f"  WARNING: format hint '{s['hint']}' appears nowhere in the "
                          "wired prompt — every output that follows the prompt's literal "
                          "OUTPUT FORMAT will fail this required section.")

    for line in changed:
        print(" ", line)
    if args.dry_run:
        print("(dry run; nothing written)")
        return 0
    path.write_text(json.dumps(domain, indent=2) + "\n")
    print(f"-> {path}")
    if assets.get("prompt"):
        print("The loop no longer needs --prompt-override for this domain.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
