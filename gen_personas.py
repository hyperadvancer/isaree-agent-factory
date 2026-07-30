#!/usr/bin/env python3
"""Generate a stratified synthetic persona set (Phase D) and save it to JSON.
Point the loop at it with FACTORY_PERSONA_SET=<out>.

  .venv/bin/python3 gen_personas.py --out sets/lifestyle-12.json
"""
import argparse
import json
from pathlib import Path

from factory.domain import quant_container
from factory.generate import DOMAIN, generate_set


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--tune-per-dim", type=int, default=1)
    ap.add_argument("--dev-per-dim", type=int, default=1,
                    help="acceptance-gate split; 0 reproduces the legacy 2-way split")
    ap.add_argument("--held-per-dim", type=int, default=1)
    ap.add_argument("--allow-short-strata", action="store_true",
                    help="write the set even if a stratum produced too few personas. "
                         "The default REFUSES, because a missing stratum is invisible "
                         "downstream: the set stays well-formed, the loop runs, and the "
                         "flight report prints a ship rate for an axis nothing tested.")
    args = ap.parse_args()

    personas = generate_set(tune_per_dim=args.tune_per_dim, dev_per_dim=args.dev_per_dim,
                            held_per_dim=args.held_per_dim,
                            allow_short_strata=args.allow_short_strata)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(personas, indent=1))
    n = lambda s: sum(1 for p in personas.values() if p["gt"]["split"] == s)
    print(f"wrote {len(personas)} personas ({n('tune')} tune, {n('dev')} dev, "
          f"{n('held_out')} held) -> {out}")
    # A subject need not have a "name" (a lifestyle persona does, an agenda meeting does
    # not), and the derived-values container is domain-named, so neither can be indexed
    # directly here.
    container = quant_container(DOMAIN)
    for pid, p in personas.items():
        label = p["meta"].get("name") or p["meta"].get(
            next((k for k, v in p["meta"].items() if isinstance(v, str)), ""), pid)
        print(f"  {pid:26} {p['gt']['split']:9} {str(label)[:24]:24} "
              f"stratum={p['meta']['dimension']:26} {container}={p['gt'].get(container)}")


if __name__ == "__main__":
    main()
