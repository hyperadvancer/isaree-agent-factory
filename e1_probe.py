#!/usr/bin/env python3
"""E1: the device-faithful transcript probe (retrieval-twin-contract.md §15i).

Measures P(identical repeat call) across the pre-stated grid
    {orphaned vs paired transcript} x {payload: titles, document, error}
                                    x {greedy vs T=0.6 / top-p 1.0}
with round 1 INJECTED SYNTHETICALLY (build_probe_transcript), so the known
zero-initiation floor (§13) cannot blank the measurement. The prediction under
test (§15i): orphaned + titles repeats at a high rate under both decodings;
paired + document mostly answers. If that holds, the on-device A10 abort is
reproduced locally without knowing Isa's tool schema, and the result is the
artefact worth attaching to the upstream AnyLanguageModel issue.

Every independent variable is RECORDED in results.json (the kblist-1 lesson:
an experiment whose independent variable is not written down is not a
measurement). All generations go through the twin's content-addressed cache
(seeded sampling is reproducible), so an interrupted run resumes for free.

    .venv/bin/python3 e1_probe.py --out runs/e1-cardiac-1
"""
import argparse
import hashlib
import json
from pathlib import Path

from factory.paths import SHIPPED_MODEL
from factory.retrieval import (PROBE_ARRANGEMENTS, PROBE_PAYLOADS, active_tools,
                               build_probe_transcript, call_signature,
                               parse_assistant_turn)

REPO = Path(__file__).resolve().parent
PACKET = REPO / "packets/cardiac-rehab-session-logger-cardiac-7"
SAMPLED_TEMPERATURE = 0.6   # MLXLanguageModel.swift L1241: temperature ?? 0.6
SAMPLED_TOP_P = 1.0         # L1242: topP: 1.0


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]


def classify(raw: str, names, injected_signature: str) -> dict:
    """One draw's outcome. `repeat_identical` uses the runtime guard's own signature
    (name:arguments), so the metric is exactly the condition the device aborts on.
    `empty` is kept apart from `answer`: a blank reply is a real observed failure mode
    (§13's disclaimer collapse arrived alongside blank outputs), not an answer.
    `forms` records native vs malformed per call — the smoke run showed paired-
    arrangement continuations tend to DROP the opening <tool_call> tag, which only the
    malformed fallback catches; losing that distinction would hide it."""
    content, calls = parse_assistant_turn(raw, names)
    if calls:
        sig = call_signature(calls)
        kind = "repeat_identical" if sig == injected_signature else "other_call"
        return {"kind": kind, "signature": sig, "content_chars": len(content),
                "forms": [c["form"] for c in calls]}
    kind = "answer" if content else "empty"
    return {"kind": kind, "signature": None, "content_chars": len(content)}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", required=True, help="results directory (created)")
    ap.add_argument("--prompt", default=str(PACKET / "system-prompt.txt"),
                    help="system prompt file (default: the shipped cardiac-7 prompt, "
                         "the one on-device during the A10 incident)")
    ap.add_argument("--kb-dir", default=str(PACKET / "kb"))
    ap.add_argument("--set", dest="persona_set",
                    default="sets/cardiac-rehab-40.json")
    ap.add_argument("--split", default="all",
                    help="persona split to probe, or 'all'. Default all: the probe "
                         "measures tool-loop mechanics, not agent quality — nothing is "
                         "selected on the result, so the tune/dev/held discipline does "
                         "not bind and the larger n does")
    ap.add_argument("--seeds", type=int, default=12,
                    help="sampled draws per (cell, persona); greedy always adds 1")
    ap.add_argument("--max-tokens", type=int, default=1200)
    args = ap.parse_args()

    prompt_path = Path(args.prompt)
    system_prompt = prompt_path.read_text()
    kb_dir = Path(args.kb_dir)
    # The packet's kb/ holds the two agent documents plus build metadata; the documents
    # are the .md files that are not the citations ledger.
    kb_paths = sorted(p for p in kb_dir.glob("*.md") if p.name != "citations.md")
    if not kb_paths:
        raise SystemExit(f"no KB documents under {kb_dir}")

    personas = json.loads(Path(args.persona_set).read_text())
    pool = (personas if args.split == "all" else
            {pid: p for pid, p in personas.items()
             if p["gt"].get("split") == args.split})
    # Only conversational personas carry a `message`; record-based strata have no
    # user turn to probe with. Dropping them is a coverage bound, so it is PRINTED
    # and recorded, never silent.
    probe = {pid: p["message"] for pid, p in pool.items() if "message" in p}
    dropped = sorted(set(pool) - set(probe))
    if dropped:
        print(f"[e1] {len(dropped)} record-based personas dropped (no conversational "
              f"message): {', '.join(dropped)}", flush=True)
    if not probe:
        raise SystemExit(f"no message-carrying personas for split={args.split} "
                         f"in {args.persona_set}")

    # Device-cased tool pair: read_document + Kb_List (§15i known-defect list).
    tools, names = active_tools(kb_list_on=True, device_faithful=True)

    out_dir = REPO / args.out
    out_dir.mkdir(parents=True, exist_ok=True)
    meta = {
        "experiment": "e1-device-faithful-transcript-probe",
        "contract": "docs/retrieval-twin-contract.md §15i",
        "model": SHIPPED_MODEL,
        "prompt_file": str(prompt_path), "prompt_sha256_16": _sha(prompt_path),
        "kb_files": {p.name: _sha(p) for p in kb_paths},
        "persona_set": args.persona_set, "split": args.split,
        "personas": sorted(probe),
        "personas_dropped_no_message": dropped,
        "tool_names": list(names),
        "sampled": {"temperature": SAMPLED_TEMPERATURE, "top_p": SAMPLED_TOP_P,
                    "seeds": list(range(args.seeds))},
        "max_tokens": args.max_tokens,
        "grid": {"arrangements": list(PROBE_ARRANGEMENTS),
                 "payloads": list(PROBE_PAYLOADS)},
        "metric": "P(identical repeat call), signature = name:arguments per the "
                  "runtime guard (MLXLanguageModel.swift L994-1003)",
    }
    (out_dir / "meta.json").write_text(json.dumps(meta, indent=2))

    from factory.twin import Twin
    twin = Twin(SHIPPED_MODEL)

    results = {}
    results_path = out_dir / "results.json"
    for arrangement in PROBE_ARRANGEMENTS:
        for payload in PROBE_PAYLOADS:
            cell = f"{arrangement}/{payload}"
            cell_rows = {}
            for pid, message in sorted(probe.items()):
                messages, injected = build_probe_transcript(
                    system_prompt, message, kb_paths, payload, arrangement, names)
                inj_sig = call_signature(injected)
                draws = {}
                raw = twin.generate_conversation(
                    messages, tools=tools, kb_mode="retrieval",
                    max_tokens=args.max_tokens)
                draws["greedy"] = classify(raw, names, inj_sig)
                for seed in range(args.seeds):
                    raw = twin.generate_conversation(
                        messages, tools=tools, kb_mode="retrieval",
                        max_tokens=args.max_tokens,
                        temperature=SAMPLED_TEMPERATURE, top_p=SAMPLED_TOP_P,
                        seed=seed)
                    draws[f"seed{seed}"] = classify(raw, names, inj_sig)
                cell_rows[pid] = {"injected_signature": inj_sig, "draws": draws}
            results[cell] = cell_rows
            # Written after every cell so an interrupted run keeps what it measured.
            results_path.write_text(json.dumps(results, indent=2))

            greedy = [r["draws"]["greedy"]["kind"] for r in cell_rows.values()]
            sampled = [d["kind"] for r in cell_rows.values()
                       for k, d in r["draws"].items() if k != "greedy"]
            def _p(kinds):
                return (sum(k == "repeat_identical" for k in kinds) / len(kinds)
                        if kinds else 0.0)
            print(f"[e1] {cell}: greedy P(repeat)={_p(greedy):.2f} "
                  f"(n={len(greedy)}), sampled P(repeat)={_p(sampled):.2f} "
                  f"(n={len(sampled)})", flush=True)

    print(f"[e1] done; results at {results_path}")


if __name__ == "__main__":
    main()
