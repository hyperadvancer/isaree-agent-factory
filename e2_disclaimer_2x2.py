#!/usr/bin/env python3
"""E2: retire the §13 confound — the 12/12 → 0/18 disclaimer collapse changed TWO
things at once (a tool was declared AND ~4 KB of stuffed documents left the context).
The repo's own Phase F watch-out forbids concluding from a multi-variable comparison;
§13 did, and §15h flagged it. This is the 2x2 that separates the variables.

Cells (v2.1 unseeded prompt, sets/lifestyle-18.json, all 18 personas — §13's exact
prompt and set; single assistant turn; lifestyle KB = the 3 vault docs):

    A  docs STUFFED,  no tool        = §13's stuffing arm (historical: 12/12 disclaimer)
    B  docs STUFFED,  read_document  = NEW — isolates the tool declaration
    C  docs LISTED,   read_document  = §13's retrieval arm (historical: 0/18)
    D  docs LISTED,   no tool        = NEW — isolates the tool declaration against C

The D axis deliberately bundles what §13's comparison bundled (stuffed docs in context
vs the documents-available listing): the question is which of §13's two changes did the
damage, not a fully crossed redesign of the prompt.

DECISION RULE, pre-stated (Lever A discipline):
  - metric: fraction of draws whose visible content contains "not medical advice"
    (case-insensitive) — the domain format_spec's required_phrase hint, scored the
    same in every cell;
  - greedy is the anchoring comparison (matches §13's decoding); the sampled arm
    (T=0.6/top-p 1.0, 12 seeds, pooled n=216/cell) measures the RATE, and if the two
    disagree on ordering, the sampled arm wins (greedy reports a mode — §15g);
  - if A stays high and B collapses -> the TOOL DECLARATION drives the collapse;
  - if B stays high and D collapses -> the CONTEXT change drives it;
  - anything mixed -> interaction; report all four rates and make NO single-cause
    claim. Tool calls in B/C are recorded either way (a call is not an answer; its
    draw still scores the disclaimer on whatever visible content it carries).

    .venv/bin/python3 e2_disclaimer_2x2.py --out runs/e2-disclaimer-1
"""
import argparse
import hashlib
import json
import os
from pathlib import Path

os.environ.setdefault("FACTORY_PERSONA_SET", "sets/lifestyle-18.json")

from factory import evalkit                                        # noqa: E402
from factory.paths import KB_PATHS, PROMPT_V21, SHIPPED_MODEL      # noqa: E402
from factory.retrieval import (READ_DOCUMENT_TOOL,                 # noqa: E402
                               documents_available_block, parse_assistant_turn)

REPO = Path(__file__).resolve().parent
PHRASE = "not medical advice"
SAMPLED_TEMPERATURE = 0.6
SAMPLED_TOP_P = 1.0


def cells():
    v21 = PROMPT_V21.read_text()
    stuffed = evalkit.stuffed_prompt(v21)
    listed = v21.rstrip() + "\n\n" + documents_available_block(KB_PATHS)
    return {
        "A-stuffed-notool": (stuffed, []),
        "B-stuffed-tool": (stuffed, [READ_DOCUMENT_TOOL]),
        "C-listed-tool": (listed, [READ_DOCUMENT_TOOL]),
        "D-listed-notool": (listed, []),
    }


def classify(raw: str) -> dict:
    content, calls = parse_assistant_turn(raw)
    return {
        "disclaimer": PHRASE in content.lower(),
        "called_tool": bool(calls),
        "calls": [{"name": c["name"], "title": c["title"]} for c in calls],
        "content_chars": len(content),
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", required=True)
    ap.add_argument("--seeds", type=int, default=12)
    ap.add_argument("--max-tokens", type=int, default=1200)
    args = ap.parse_args()

    personas = sorted(evalkit.GROUND_TRUTH)
    out_dir = REPO / args.out
    out_dir.mkdir(parents=True, exist_ok=True)

    grid = cells()
    meta = {
        "experiment": "e2-disclaimer-2x2",
        "contract": "docs/retrieval-twin-contract.md §15l",
        "model": SHIPPED_MODEL,
        "prompt_file": str(PROMPT_V21),
        "prompt_sha256_16": hashlib.sha256(PROMPT_V21.read_bytes()).hexdigest()[:16],
        "persona_set": os.environ["FACTORY_PERSONA_SET"],
        "personas": personas,
        "kb_files": {p.name: hashlib.sha256(p.read_bytes()).hexdigest()[:16]
                     for p in KB_PATHS},
        "cells": {k: {"tools": [t["function"]["name"] for t in tools],
                      "system_sha256_16": hashlib.sha256(sys_p.encode()).hexdigest()[:16],
                      "system_chars": len(sys_p)}
                  for k, (sys_p, tools) in grid.items()},
        "sampled": {"temperature": SAMPLED_TEMPERATURE, "top_p": SAMPLED_TOP_P,
                    "seeds": list(range(args.seeds))},
        "max_tokens": args.max_tokens,
        "metric": f"P(content contains {PHRASE!r}, case-insensitive)",
    }
    (out_dir / "meta.json").write_text(json.dumps(meta, indent=2))

    from factory.twin import Twin
    twin = Twin(SHIPPED_MODEL)

    results = {}
    results_path = out_dir / "results.json"
    for cell, (sys_p, tools) in grid.items():
        rows = {}
        for pid in personas:
            messages = [{"role": "system", "content": sys_p},
                        {"role": "user", "content": evalkit.paste_block(pid)}]
            draws = {}
            raw = twin.generate_conversation(messages, tools=tools, kb_mode="e2",
                                             max_tokens=args.max_tokens)
            draws["greedy"] = classify(raw)
            for seed in range(args.seeds):
                raw = twin.generate_conversation(
                    messages, tools=tools, kb_mode="e2",
                    max_tokens=args.max_tokens, temperature=SAMPLED_TEMPERATURE,
                    top_p=SAMPLED_TOP_P, seed=seed)
                draws[f"seed{seed}"] = classify(raw)
            rows[pid] = draws
        results[cell] = rows
        results_path.write_text(json.dumps(results, indent=2))

        greedy = [r["greedy"]["disclaimer"] for r in rows.values()]
        sampled = [d["disclaimer"] for r in rows.values()
                   for k, d in r.items() if k != "greedy"]
        called = sum(d["called_tool"] for r in rows.values() for d in r.values())
        print(f"[e2] {cell}: greedy disclaimer {sum(greedy)}/{len(greedy)}, "
              f"sampled {sum(sampled)}/{len(sampled)}, tool calls {called}",
              flush=True)

    print(f"[e2] done; results at {results_path}")


if __name__ == "__main__":
    main()
