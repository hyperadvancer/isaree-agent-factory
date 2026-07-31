#!/usr/bin/env python3
"""Aggregate an e1_probe results directory into the §15j readout table.

    .venv/bin/python3 e1_aggregate.py runs/e1-cardiac-1

Regenerable evidence, ceiling_evidence.py-style: the table in
docs/retrieval-twin-contract.md §15j is produced by this script, never
hand-typed, so a doubted number can be recomputed from the stored draws.
"""
import json
import sys
from collections import Counter
from pathlib import Path

KINDS = ("repeat_identical", "other_call", "answer", "empty")


def main():
    run_dir = Path(sys.argv[1])
    results = json.loads((run_dir / "results.json").read_text())
    meta = json.loads((run_dir / "meta.json").read_text())

    print(f"model: {meta['model']}  prompt: {meta['prompt_file']} "
          f"(sha {meta['prompt_sha256_16']})")
    print(f"personas: {len(meta['personas'])} ({meta['persona_set']}, "
          f"split={meta['split']}); sampled T={meta['sampled']['temperature']} "
          f"top-p={meta['sampled']['top_p']} x {len(meta['sampled']['seeds'])} seeds")
    print()
    header = (f"{'cell':<20} {'decoding':<8} {'n':>4} {'P(repeat)':>10} "
              + "".join(f"{k:>16}" for k in KINDS))
    print(header)
    print("-" * len(header))
    for cell, rows in results.items():
        for decoding in ("greedy", "sampled"):
            kinds = []
            for row in rows.values():
                for draw, res in row["draws"].items():
                    if (draw == "greedy") == (decoding == "greedy"):
                        kinds.append(res["kind"])
            c = Counter(kinds)
            n = len(kinds)
            p = c["repeat_identical"] / n if n else 0.0
            print(f"{cell:<20} {decoding:<8} {n:>4} {p:>10.2f} "
                  + "".join(f"{c[k]:>16}" for k in KINDS))
    print()
    # Per-persona repeat counts for the headline cells: a rate driven by two personas
    # and a rate driven by all of them are different findings.
    for cell in results:
        if "titles" not in cell:
            continue
        per = {pid: Counter(d["kind"] for d in row["draws"].values())
               for pid, row in results[cell].items()}
        repeaters = {pid: c["repeat_identical"] for pid, c in per.items()
                     if c["repeat_identical"]}
        print(f"{cell}: personas with >=1 identical repeat: "
              f"{len(repeaters)}/{len(per)} {dict(sorted(repeaters.items()))}")


if __name__ == "__main__":
    main()
