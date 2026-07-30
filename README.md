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
Plain-language build story: `docs/methodology-and-findings.md` (method, what
went well, what didn't, what surprised us, and loose time/token budgets).
Operator's guide: `docs/running-the-factory.md` (prerequisites, the run
workflow, reading a flight report, env-var reference).
How a measurement instrument fails silently: `docs/silent-failure-patterns.md`
(six patterns with twelve worked examples, the eight ways a golden pin can
prove nothing, and a checklist for adding a stratum). **Read this before adding
a domain, a stratum or a rubric dimension.**

## Layout

- `factory/` — library: `paths` (vault + budgets), `twin` (mlx-lm engine, content-hash cache),
  `evalkit` (composes the canonical W26 scorer + majority-vote judge), `optimiser`
  (diagnose → isolated-diff candidates via `claude -p`), `rubric` (rubric.json schema +
  validator + `claude -p` derivation for an arbitrary brief, run 2+), `spec` (agent_spec.json
  schema + validator + `claude -p` derivation; S1 of the stage map), `isaree_facts` (dated
  snapshot of the Isaree platform facts — device-class → MLX repo, Hub form fields, five-component
  prompt framework; used by spec writer and domain deriver), `packet` (deterministic packet
  assembler; S8 of the stage map), `domain` (domain.json schema + deriver DSL), `ledger`
  (append-only JSONL)
- `factory_loop.py` — loop driver (baseline → optimise → tournament → dev acceptance gate →
  final verification, where the true held-out set is scored exactly once)
- `gen_spec.py` — headless S1: `brief.md` in → `spec/<slug>/agent_spec.json`, `system_prompt.txt`,
  `agent_spec.md`, and `rubric.json` out (rubric derived in the same command per design.md §10)
- `build_packet.py` — headless S8: assemble a paste-ready Hub packet from a completed run;
  hard-fails on prompt-over-10k, held-out not scored, or a run that never passed the integrity
  checks; ships baseline when the loop's candidate did not beat it on held-out
- `gen_domain.py` — derive a `domain.json` from a brief + rubric for a new domain
- `wire_domain.py` — wire a spec's system prompt (or verified KB) into a domain package so
  the loop picks it up without `--prompt-override`
- `gen_personas.py` — stratified synthetic persona sets with a 3-way tune/dev/held split
- `gen_rubric.py` — derive a `rubric.json` standalone (also called by `gen_spec.py`)
- `factory_report.py` — flight report + integrity checks + post-run critic (the L1 evaluator)
- `golden_check.py` — golden-file pin of the W26 scorer (run before any loop work)
- `skeleton_run.py` — the original walking skeleton (single persona, single iteration)
- `factory/kb.py`, `factory/kbfetch.py`, `factory/kbdraft.py`, `factory/kbverify.py` — KB provenance: the citation
  record and its deterministic checks (span, allowlist, publisher/host binding, budgets), the
  fetch-extract-store layer behind them, and the plan/draft/classify stages that produce the
  documents. See `docs/kb-builder-contract.md`
- `gen_kb_draft.py` — plan a KB for a brief, draft it, classify its claims. Output is
  UNVERIFIED prose in `kb_drafts/` — not a knowledge base until `verify_kb.py` has sourced it
- `verify_kb.py` — verify those claims against the domain's curated sources and decide whether
  the KB ships; exits non-zero when the build fails, so it can gate a pipeline
- `runs/`, `cache/`, `kb_sources/`, `packets/` — run artefacts, content-addressed generations,
  fetched KB sources with their provenance sidecars, unverified KB drafts, and assembled packets
  (all gitignored)

## Setup

```sh
uv sync
export BARTOS_VAULT=~/Obsidian/BartOS   # default; the factory reads the W26 eval kit from the vault
```

Requires the `claude` CLI on PATH (optimiser + critic run as `claude -p`) and a local
LM Studio server for the judge and data generator (free; `JUDGE_BACKEND=claude` falls
back to the API).

## Usage

```sh
.venv/bin/python3 golden_check.py                 # pin the scorer first
.venv/bin/python3 factory_loop.py --smoke --run-id smoke
.venv/bin/python3 gen_personas.py --out sets/lifestyle-18.json   # 3-way stratified set
FACTORY_PERSONA_SET=sets/lifestyle-18.json .venv/bin/python3 factory_loop.py --run-id t1
FACTORY_PERSONA_SET=sets/lifestyle-18.json .venv/bin/python3 factory_report.py --run-id t1
```

## Status (2026-07-29)

Harness proven end-to-end: the loop runs, learns, resumes from crashes, and measures
itself honestly at near-zero API cost. Phase E (single-vote judge-noise guard +
name-independent boundary backstop) is in and golden-pinned. Phase F (collateral-damage
attribution) was built but a clean multi-seed A/B found no benefit, so it is default OFF
behind `FACTORY_COLLATERAL`. Measurement honesty (2026-07-25): personas now carry a
3-way tune/dev/held split — the optimiser sees tune, edits are accepted on dev, and the
true held-out set is scored exactly once, after all selection; the first honest run (t10)
showed the loop's edits *hurting* held-out (0.50 → 0.33). Two repair levers were then
built and A/B'd the same day (flag-only diffs, n=3 per arm, decision metric pre-stated):
Lever A fed the optimiser an aggregate, persona-free generalisation signal from the dev
gate — null on every quality metric (default OFF behind `FACTORY_DEV_SIGNAL`); Lever B
forced worked-example scaffolding on persistently non-transferring dimensions — refuted
with consistent harm on every signal (default OFF behind `FACTORY_WORKED_EXAMPLE`).
Feedback doesn't fix transfer and coercing the mechanism makes it worse: the wall is
capability, and it is now documented as product signal in
[`docs/capability-ceiling.md`](docs/capability-ceiling.md) (Lever C, closing the
generalisation arc): counting, safety escalation and week-level pattern recall are
beyond the shipped 1.7B in this configuration — zero ships in 39/39 persona-runs for
the first two, even on the tune personas the optimiser saw directly — while tone,
lane-keeping and boundary deferral hold. Twin fidelity: greedy decoding, thinking off,
8K context budget
enforced; KB injection is provisional full-context stuffing — the tool-based retrieval
twin (per the Isaree docs' KB mechanism) lands with factory run 1.

**Retrieval-mode twin (2026-07-28):** `--kb-mode retrieval` implements a title-keyed
`read_document` tool per `docs/retrieval-twin-contract.md`. First honest baseline found
a 0% unaided tool-calling floor plus a disclaimer-compliance collapse on the identical
prompt/set; a same-day follow-up ruled out prompt wording as the cause. Parked pending a
mechanism-level investigation; `--kb-mode stuff` stays the default.

**Rubric generation for an arbitrary brief (2026-07-28, design.md §10):** `factory/rubric.py`
derives a `rubric.json` from a plain-language brief via `claude -p`, validated against a
golden-pinned meta-rubric (≥1 plantable objective dimension, exactly one format dimension,
a safety dimension whenever the domain is health-related, 1-3 subjective judge dimensions),
with an honest refusal path when no plantable objective dimension exists. `gen_rubric.py`
is the CLI. Not yet wired into `factory_loop.py`/`evalkit.py`/`datagen.py`, which still
hard-code the lifestyle rubric — that generalisation, plus the KB builder + citation pass
and the packet builder, is the rest of the run-2 pipeline.

**KB provenance (2026-07-29, design.md §13, `docs/kb-builder-contract.md`):** **all 5 build steps done — a real KB builds end to end and ships.** A citation cannot be fabricated — it must quote a verbatim span that literally
appears in a really-fetched, content-addressed stored source, checked by string comparison
rather than judgement, and the store is re-hashed on every read. Step 2 adds the
fetch-extract-store layer, provenance sidecars, five-way re-fetch classification (a changed
page is stored beside the old one, so existing citations keep verifying), and the
publisher/host binding that makes the source allowlist check the source rather than a label
the drafting model wrote. Step 3 adds the plan/draft/classify stages: `load_bearing` is derived from a claim's kind by
repo code rather than taken from the model, every claim must quote its document verbatim, every
numeric sentence must be accounted for, and a draft may not cite from memory. Step 4 adds the judged support step and §7's ladder: exactly one step is judgement, and its
span is re-checked against the stored source, so an invented quote is caught rather than
believed. It fails closed — an unusable verdict becomes `absent`, a document that loses every
load-bearing claim is refused, and a KB with a refused document fails rather than warning. A
claim that is an operating decision rather than a fact (`stipulated`) is kept with a named human
owner instead of a citation, and only a human may declare one. Step 5 built a real lifestyle KB:
one NHS citation verified end to end and hand-checked against the stored source, three
escalation rules signed off as stipulations, and **two genuine factual errors caught** — the
drafting model reproduced pre-2016 UK alcohol guidance (sex-differentiated limits the NHS
abandoned) and misstated how the 150 activity minutes should be spread. Open: the non-health
build needs a supplied-material ingest path, and whether `stipulated` should apply at document
level as well as per claim (contract §13e). **Verification establishes attribution,
not truth** — and per the retrieval twin's 0% tool-calling floor, a perfectly cited KB may
never be read by the shipped model.

**Full pipeline: spec writer + packet builder (2026-07-29, design.md §1 S1 + S8):**
`golden_check.py` now runs **982 assertions, 0 failures**. `gen_spec.py` (S1) turns a
plain-language brief into `spec/<slug>/agent_spec.json`, `system_prompt.txt`, and `rubric.json`
in a single `claude -p` call, with an honest refusal path when the brief cannot produce a
benchmarkable agent. `build_packet.py` (S8) assembles a paste-ready Hub packet from a
completed run, hard-failing on any integrity violation (prompt over budget, held-out not scored,
run never passed the gate). The brief-to-packet self-serve pipeline is now complete: the
cardiac-rehab demo ran end-to-end — `gen_spec.py` → `gen_domain.py` → `wire_domain.py` →
`gen_personas.py` → `factory_loop.py` → `build_packet.py` — with the Qwen3-1.7B-MLX
checkpoint cached locally, zero hand-authored artefacts beyond the brief. One live defect
found en route (the `--smoke` hardcode to `["sam"]` crashing on any non-lifestyle persona set);
fixed in `factory_loop.py` and documented in `docs/CONTINUATION.md`. Nothing is done
until `VERIFY.md`'s manual round has been run in the real Isa app.

See `docs/CONTINUATION.md` for the live state, empirical results, and next steps.
