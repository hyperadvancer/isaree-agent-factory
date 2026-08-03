# Isaree Agent Factory

![Isaree Agent Factory: building better agents for better care](docs/assets/isaree-agent-factory-cover.png)

Turn a plain-language brief into a measured, paste-ready [Isaree](https://docs.alpha.isaree.ai) Hub Agent packet. The factory builds a specification, synthetic test cases with planted ground truth, a local twin of the on-device environment, and an auditable evaluation loop before assembling the Hub form fields.

> [!important]
> **Mac-first v1.** The twin uses `mlx-lm` and the exact Apple-silicon MLX checkpoint shipped to the agent, so running the twin requires an Apple-silicon Mac. An any-hardware twin is deliberately out of scope for v1; see the operator guide for why it is not a trivial swap.

This is research and builder infrastructure, not clinical software and not medical advice. Use synthetic data only. Isaree Hub Agents are research tools and must be independently validated before any real-world use.

## What It Does

1. `gen_spec.py` turns a brief into a Hub-compatible agent specification, system prompt and rubric.
2. `gen_domain.py` creates the domain package that declares ground-truth derivations, stress cases and output checks.
3. `gen_personas.py` generates synthetic personas split into tune, development and held-out sets.
4. `factory_loop.py` runs the exact on-device model locally, scores outputs and proposes isolated prompt edits.
5. `build_packet.py` emits the system prompt, form fields, benchmark record and manual verification sheet for the Isaree Hub.

The lifecycle is intentionally more like a test harness than a prompt generator. Held-out cases are scored only after model selection, every run has an append-only ledger, and the factory refuses to label a regressing candidate as an improvement.

## Quick Start

Requirements:

- Apple-silicon Mac with Python 3.12 and [`uv`](https://docs.astral.sh/uv/)
- A local or remote OpenAI-compatible chat-completions server for the judge and synthetic-data generator
- The `claude` CLI, authenticated, for spec/rubric/domain generation and prompt optimisation

```sh
git clone https://github.com/hyperadvancer/isaree-agent-factory.git
cd isaree-agent-factory
uv sync

# Start an OpenAI-compatible local judge, then pin the bundled reference corpus.
.venv/bin/python3 golden_check.py

# Free local plumbing test once the MLX model and judge model are available.
.venv/bin/python3 factory_loop.py --smoke --run-id smoke
```

The reference lifestyle corpus is vendored in `assets/lifestyle/` and checksum-pinned, so the clone does not need any private vault or historical run directory. `golden_check.py` must report zero failures before a real run.

See [`docs/running-the-factory.md`](docs/running-the-factory.md) for server setup, a full brief-to-packet command sequence, cost boundaries and the complete environment-variable reference.

## Design Constraints

- **Exact model, not a convenient proxy.** The twin uses `lmstudio-community/Qwen3-1.7B-MLX-4bit`, the checkpoint selected for the Hub agent. A sibling model would make the numbers look more precise than they are.
- **Synthetic, computed ground truth.** The generator invents data, but deterministic code derives the quantitative answers and validates each planted stress condition.
- **Separate evaluator family.** Use a judge from a different family to the Qwen agent under test. The default Gemma judge is local and free; OpenAI-compatible endpoints are supported through `JUDGE_URL`.
- **No held-out selection.** Tune cases guide prompt edits, development cases choose candidates and held-out cases test the selected result exactly once.
- **Evidence before claims.** The factory records capability ceilings and negative A/B results instead of interpreting activity as improvement.
- **Citation provenance.** Knowledge-base claims must quote a span from a content-addressed source. Verification proves attribution, not clinical truth.

## Current Findings

The factory is operational across lifestyle, cardiac rehabilitation, nutrition logging and menopause logging domains. Its most important result is also its most limiting: in the measured configuration, the Qwen3 1.7B agent does not reliably generalise arithmetic or safety-escalation behaviour from prompt optimisation alone. Format, scope and tone can be strong; arithmetic and escalation should sit behind deterministic application-side controls rather than being entrusted to the model.

Read [`docs/capability-ceiling.md`](docs/capability-ceiling.md) before treating an optimised prompt as evidence of a deployable clinical workflow. Read [`docs/silent-failure-patterns.md`](docs/silent-failure-patterns.md) before extending the measurement instrument.

## Repository Layout

- `assets/lifestyle/` - immutable reference prompt, synthetic personas, KB and evaluation corpus; checksum-pinned
- `factory/` - twin, evaluator, optimiser, domain schema, KB provenance and packet builder libraries
- `domains/` - declarative domain packages
- `sets/` - generated or checked-in synthetic persona sets
- `docs/` - public operating guides, contracts, methodology and empirical findings
- `golden_check.py` - offline reference-corpus and implementation regression suite
- `mutate_check.py` - mutation harness proving that golden checks catch intended defects
- `factory_loop.py` - optimisation loop
- `gen_spec.py`, `gen_domain.py`, `gen_personas.py`, `gen_kb_draft.py`, `verify_kb.py` - pipeline stages
- `build_packet.py` - paste-ready Isaree Hub packet assembler

Local run artefacts, caches, fetched source text and packets are ignored by Git.

## Documentation

- [`docs/running-the-factory.md`](docs/running-the-factory.md) - fresh-clone quick start and full operator manual
- [`docs/methodology-and-findings.md`](docs/methodology-and-findings.md) - plain-language method, findings and costs
- [`docs/capability-ceiling.md`](docs/capability-ceiling.md) - evidence for the current model ceiling
- [`docs/kb-builder-contract.md`](docs/kb-builder-contract.md) - KB provenance and verification contract
- [`docs/pipeline-ends-contract.md`](docs/pipeline-ends-contract.md) - brief-to-packet pipeline contract
- [`docs/CONTINUATION.md`](docs/CONTINUATION.md) - chronological internal handoff journal retained for provenance; start with this README and the operator manual

## Licence

MIT. See [`LICENSE`](LICENSE).
