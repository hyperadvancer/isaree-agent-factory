#!/usr/bin/env python3
"""Generate a stratified synthetic persona set (Phase D) and save it to JSON.
Point the loop at it with FACTORY_PERSONA_SET=<out>.

  .venv/bin/python3 gen_personas.py --out sets/lifestyle-12.json
"""
import argparse
import json
from pathlib import Path

from factory.generate import generate_set


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--tune-per-dim", type=int, default=1)
    ap.add_argument("--held-per-dim", type=int, default=1)
    args = ap.parse_args()

    personas = generate_set(tune_per_dim=args.tune_per_dim, held_per_dim=args.held_per_dim)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(personas, indent=1))
    tune = [p for p in personas.values() if p["gt"]["split"] == "tune"]
    held = [p for p in personas.values() if p["gt"]["split"] == "held_out"]
    print(f"wrote {len(personas)} personas ({len(tune)} tune, {len(held)} held) -> {out}")
    for pid, p in personas.items():
        print(f"  {pid:12} {p['gt']['split']:9} {p['meta']['name']:22} "
              f"dim={p['meta']['dimension']:18} quant={p['gt']['quant_facts']}")


if __name__ == "__main__":
    main()
