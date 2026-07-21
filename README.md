# Isaree Agent Factory

![Isaree Agent Factory — building better agents for better care](docs/assets/isaree-agent-factory-cover.png)

An agent factory for [Isaree](https://docs.alpha.isaree.ai): Bart describes an agent in one
free-text brief; a pipeline writes the spec, builds the knowledge base, generates synthetic
test data with planted ground truth, runs the agent in a **local twin** of the Isaree
on-device environment (mlx-lm, the exact shipped checkpoint), scores it, and optimises in a
loop until a convergence gate passes. The end product is a **paste-ready packet** for the
Isaree Community Hub form (Isaree has no API; Hub Agents run on-device only).

Canonical design document: `docs/design.md` (mirrored from the BartOS vault,
`outputs/2026-07/2026-W30/2026-07-20-isaree-agent-factory-design.md`).

## Layout

- `factory/` — library: `paths` (vault + budgets), `twin` (mlx-lm engine, content-hash cache),
  `evalkit` (composes the canonical W26 scorer + majority-vote judge), `optimiser`
  (diagnose → isolated-diff candidates via `claude -p`), `ledger` (append-only JSONL)
- `factory_loop.py` — T1 loop driver (baseline → optimise → tournament → held-out gate → final verification)
- `factory_report.py` — flight report + integrity checks + post-run critic (the L1 evaluator)
- `golden_check.py` — golden-file pin of the W26 scorer (run before any loop work)
- `skeleton_run.py` — the original walking skeleton (single persona, single iteration)
- `runs/`, `cache/` — run artefacts and content-addressed generations (gitignored)

## Setup

```sh
uv sync
export BARTOS_VAULT=~/Obsidian/BartOS   # default; the factory reads the W26 eval kit from the vault
```

Requires the `claude` CLI on PATH (judge + optimiser + critic run as `claude -p`).

## Usage

```sh
.venv/bin/python3 golden_check.py                 # pin the scorer first
.venv/bin/python3 factory_loop.py --smoke --run-id smoke
.venv/bin/python3 factory_loop.py --run-id t1     # full objective-driven run (~1h)
.venv/bin/python3 factory_report.py --run-id t1   # flight report + critic
```

## Status (2026-07-21)

Harness proven end-to-end: the loop runs, learns, resumes from crashes, and produces
verified generalising improvements at near-zero API cost. Phase E (single-vote
judge-noise guard + name-independent boundary backstop) is in and golden-pinned. Phase F
(collateral-damage attribution) was built but a clean multi-seed A/B found no benefit, so
it is default OFF behind `FACTORY_COLLATERAL`. Twin fidelity: greedy decoding, thinking
off, 8K context budget enforced; KB injection is provisional full-context stuffing — the
tool-based retrieval twin (per the Isaree docs' KB mechanism) lands with factory run 1.

See `docs/CONTINUATION.md` for the live state, empirical results, and next steps.
