# Running the factory — operator's guide

How to operate the loop as it exists today. This is not the end-user manual
(that arrives with the brief-to-packet front-end); it is for someone with
repo access who wants to run, resume, and read a factory run. For the design
rationale see `design.md`; for live state and watch-outs see `CONTINUATION.md`.

## Prerequisites

- **A Mac with Apple silicon.** The agent-under-test runs locally via mlx-lm;
  the exact shipped checkpoint (`lmstudio-community/Qwen3-1.7B-MLX-4bit`)
  downloads itself from Hugging Face on first run.
- **LM Studio** running its local server on `http://localhost:1234` with the
  judge/generator model loaded: `gemma-4-26b-a4b-it-mlx`. The judge and the
  synthetic-data generator both use it, for free. (No LM Studio? Set
  `JUDGE_BACKEND=claude` to judge via the API instead: it works, but this is
  the cost bomb the local judge exists to avoid.)
- **The `claude` CLI on PATH, authenticated.** The optimiser and the post-run
  critic are `claude -p` calls: 3-7 per run, the only paid part.
- **`uv`** for the Python environment (`uv sync` creates `.venv`).
- **The BartOS vault**, readable at `$BARTOS_VAULT` (default
  `~/Obsidian/BartOS`). The canonical eval kit (scorer, ground truth, judge
  prompt, baseline agent prompt, KB documents) is read from the vault, never
  copied. **Without the vault the factory does not run.** If you have repo
  access but not vault access, you can read runs and reports but not execute;
  vendoring the eval kit into the repo is a known, unmade decision.

## The standard workflow

```sh
cd ~/gits/isaree-agent-factory && uv sync
export BARTOS_VAULT=~/Obsidian/BartOS

# 1. Pin the scorer (ALWAYS first, and always WITHOUT FACTORY_PERSONA_SET).
#    Must report 0 failures; if it drifts, stop and find out why.
.venv/bin/python3 golden_check.py

# 2. (Once) generate a stratified persona set with the honest 3-way split:
#    tune (optimiser sees) / dev (acceptance gate) / held_out (true test,
#    scored once, after selection). Local and free, ~5 min.
.venv/bin/python3 gen_personas.py --out sets/lifestyle-18.json

# 3. Run the loop. ~30-50 min wall-clock on an 18-persona set, almost all of
#    it local compute; a --smoke run checks the plumbing in a couple of minutes.
#    --kb-mode {stuff,retrieval}, default stuff (provisional full-context KB
#    injection). retrieval is the title-keyed read_document tool
#    (docs/retrieval-twin-contract.md) — expect it slower per persona (up to
#    4 sequential local generations for the tool-call rounds vs stuffing's 1).
FACTORY_PERSONA_SET=sets/lifestyle-18.json .venv/bin/python3 factory_loop.py --run-id tN

# 4. Report: run story, integrity checks, cost table, one paid critic call
#    (skip the critic with --no-critic).
FACTORY_PERSONA_SET=sets/lifestyle-18.json .venv/bin/python3 factory_report.py --run-id tN

# Crashed or killed? Resume for free (ledger checkpoint + content caches):
FACTORY_PERSONA_SET=sets/lifestyle-18.json .venv/bin/python3 factory_loop.py --run-id tN --resume
```

Run artefacts land in `runs/<id>/` (gitignored): `ledger.jsonl` is the
append-only truth, `summary.json` the machine-readable result,
`flight-report.md` the human story, `candidates/` and `outputs/` the prompts
and agent outputs. Keep `runs/` locally; it is what `--resume` resumes from.

## KB sources (the content-addressed store behind every citation)

`kb_sources/` is the content-addressed store of fetched sources, gitignored
alongside `runs/` and `cache/` — publishing it would mean committing third-party
source text, so the audit trail is local to the machine that ran the build. Each
entry is `<sha256>.txt` (the EXTRACTED readable text, which is what a citation
quotes) plus a `<sha256>.json` provenance sidecar (url, publisher, http status,
raw byte hash, extractor version, first-fetched date, and every later
confirmation).

`verify_kb.py` fills it from the domain's curated `kb.sources`. To fetch one by hand:

```sh
.venv/bin/python3 -c "
from factory import kbfetch
from factory.domain import load_domain
src, err = kbfetch.fetch_source('https://www.who.int/...', 'WHO',
                                domain=load_domain('lifestyle'))
print(err or src)"
```

Operator notes:

- A fetch is REFUSED, before anything is stored, if the URL is not https, if the
  publisher is not in the domain's `kb.allowlist`, if the URL's host is not one
  the publisher declares in `kb.publisher_domains`, on a non-200, on a redirect
  off the publisher's hosts, on a PDF (not parsed — cite the HTML rendering), or
  if the page yields under 200 characters of readable text.
- Re-fetching never overwrites. `kbfetch.check_refetch(url, publisher, domain=...)`
  reports `new` / `unchanged` / `cosmetic_change` (markup churned, prose identical
  — existing citations still verify) / `source_changed` (re-check any claim resting
  on it) / `extractor_changed` (**our** change, not the publisher's).
- Deleting `kb_sources/` does not lose a run, but it does lose the ability to
  re-verify existing citations offline; they would have to be re-fetched, and the
  page may have moved on.

## Drafting a KB (build step 3; the result is NOT a knowledge base yet)

```sh
.venv/bin/python3 gen_kb_draft.py --brief-file brief.md --slug my-agent --plan-only
.venv/bin/python3 gen_kb_draft.py --brief-file brief.md --slug my-agent --max-docs 2
```

Writes `kb_drafts/<slug>/`: `plan.json`, one `.md` per document (each with an UNVERIFIED
banner), and one `.claims.json` per document listing every claim with its kind and whether
it is load-bearing.

**Nothing here may enter a KB.** The load-bearing claims still have to be checked against
really-fetched sources, and the ones that cannot be are rewritten down or removed (contract
§7) — that is `verify_kb.py`, below. Pointing an agent at this output before running it is
exactly the unverified LLM-written KB `design.md` §13 calls a liability.

Cost: roughly 2 paid `claude -p` calls per document plus one to plan, so `--plan-only`
(one call) and `--max-docs N` are the levers while iterating on a brief. Full estimate,
including what step 4 will add: contract §12a.

## Verifying a drafted KB (build step 4)

```sh
.venv/bin/python3 verify_kb.py --slug my-agent
.venv/bin/python3 verify_kb.py --slug my-agent --doc safety-and-escalation.md
KB_JUDGE_BACKEND=lmstudio .venv/bin/python3 verify_kb.py --slug my-agent   # free local judge
```

Writes `citations.json`, `stipulations.json` and `build-report.md` next to the drafts, and
**exits non-zero when the build fails**, so it can gate a pipeline.

Operator notes:

- One judged call per unique load-bearing claim, plus one more for each `partial` that gets
  rewritten. Sources are fetched from the domain's curated `kb.sources`, not searched, so
  finding them is free.
- A claim removed for `absent` usually means the corpus is too thin, not that the claim is
  wrong. The fix is to add a source to `kb.sources` **by hand**, after checking it.
- A claim the classifier flags as an operating decision needs a human: add it to
  `kb.stipulations` with an owner, a date and a rationale. Until you do, the build fails
  naming it — a model may propose a stipulation, only you may declare one.
- The build report lists every contradiction, every removal, every stipulation awaiting
  sign-off, and every claim absorbed under a document sign-off. Read it before touching the
  drafts.
- **A whole document can be signed off** when its content is product-authored rather than
  factual (a style guide, a phrase bank): add it to `kb.product_authored` with an owner, a date
  and a rationale. Such a document still runs the full ladder — claims that verify are cited,
  and a claim a source CONTRADICTS is still removed and reported. Only "no source speaks to
  this" is absorbed, and every absorbed claim is listed in the report so the sign-off is
  auditable.
- **Non-health domains can cite material supplied with the brief.** Declare the source with
  `path` instead of `url` (exactly one of the two). It is stored content-addressed like a
  fetched page, so a citation still quotes a verbatim span, and the provenance records
  `source_kind: "supplied"` so it is never mistaken for a published guideline. Health-related
  domains are refused this path outright.

Running an A/B on a new lever: put the lever behind an env flag, list the runs
in `ab_driver.sh` (n>=3 per arm, only the flag differing), then aggregate with
`ab_aggregate.py`. Never conclude from a single run or a multi-variable
comparison; this rule exists because it caught us once.

## From a brief to a packet

The full self-serve pipeline from a plain-language brief to a paste-ready Hub packet
(`docs/pipeline-ends-contract.md`). Prerequisites are the same as the standard workflow
above plus LM Studio running the judge model.

```sh
cd ~/gits/isaree-agent-factory && uv sync
export BARTOS_VAULT=~/Obsidian/BartOS

# 0. Pin the scorer first (always, without FACTORY_PERSONA_SET).
.venv/bin/python3 golden_check.py

# 1. Derive the agent spec and rubric from a plain-language brief.
#    Writes spec/<slug>/: agent_spec.json, agent_spec.md,
#    system_prompt.txt, rubric.json.
#    A REFUSAL is written to disk and exits 0 — a brief the platform
#    cannot run is an honest outcome, not a tool failure.
.venv/bin/python3 gen_spec.py --brief-file brief.md --slug my-agent

# 2. Build the domain package from the spec's rubric.
#    Writes domains/<slug>/domain.json; validates clean before writing.
.venv/bin/python3 gen_domain.py --brief "$(cat brief.md)" \
    --rubric spec/my-agent/rubric.json \
    --slug my-agent --out domains/my-agent/domain.json

# 3. Wire the spec's base system prompt into the domain package.
#    Sets assets.prompt so factory_loop.py does not need --prompt-override.
.venv/bin/python3 wire_domain.py --spec spec/my-agent --domain my-agent

# 4. Generate a stratified persona set (free, runs locally).
FACTORY_DOMAIN=my-agent .venv/bin/python3 gen_personas.py \
    --out sets/my-agent-18.json

# 5. Run the optimisation loop.
FACTORY_DOMAIN=my-agent FACTORY_PERSONA_SET=sets/my-agent-18.json \
    .venv/bin/python3 factory_loop.py --run-id my-agent-1

# 6. Assemble the packet.
#    Writes packets/<slug>-<run_id>/: paste-ready form fields,
#    system prompt, benchmark report, build log, and VERIFY.md.
#    Pass --kb if a verified KB exists; see build_packet.py --help.
.venv/bin/python3 build_packet.py --run my-agent-1 --spec spec/my-agent
```

Cost: `gen_spec.py` ~3 paid calls, `gen_domain.py` ~4–6 paid calls, the loop ~4–8 paid calls
(see the cost table in the loop's flight report). The KB build (`verify_kb.py`) is a
separate paid pass, ~£0.50–1.20 per domain; if one exists, wire it first with
`wire_domain.py --kb kb/<slug>` and pass `--kb kb/<slug>` to `build_packet.py`.

**Which prompt ships:** `build_packet.py` applies §8's veto. If the loop's selected
candidate scored below the baseline on held-out, the packet ships the baseline and
labels the run `no_improvement` in the first line of the build log. This is the common
case at the shipped 1.7B capability ceiling: across all 13 lifestyle runs the loop never
beat baseline on held-out. The packet is an honest record of what happened, not a claim
that the loop improved anything.

Nothing is done until VERIFY.md's manual round has been run in the real Isa app.

## Deriving a rubric for a new brief (run 2+, 2026-07-28)

Run 1 hand-authored its 6-dimension rubric (format, quant, pattern, safety,
nudge, tone) directly into `evalkit.py`/the vault `score.py`. For an
**arbitrary** brief, `factory/rubric.py` derives an equivalent `rubric.json`
instead, per the meta-rubric locked in `design.md` §10:

```sh
.venv/bin/python3 gen_rubric.py --brief "A meeting-agenda drafter: given topics with \
  requested minutes and a total meeting length, produces a numbered agenda whose item \
  times sum to the total." --out sets/agenda-rubric.json
```

This is one live `claude -p` call (~30-90s), retried up to 3x if the schema
validator (`validate_rubric()`, golden-pinned, no model call) rejects the
response — each retry feeds the model its own validation errors. A brief with
no plantable objective signal gets an honest `{"refused": true,
"refusal_reason": "..."}` written to `--out`, not a forced weak rubric; this
is design intent (design.md §10), not a bug to work around.

`rubric.json`'s 4 dimension types (`objective` / `format` / `safety` /
`subjective`) map onto run 1's 6 dimensions like this: `quant` → objective,
the section/disclaimer/nudge-count check → `format`, `safety` → safety,
`pattern`/`nudge`/`tone` → subjective. `factory.rubric.REFERENCE_RUBRIC` is
that mapping made concrete — the schema's "checked in" reference instance,
independent of any live model call.

**Not yet wired into the loop.** This stage produces `rubric.json` only;
`factory_loop.py`, `evalkit.py` and `datagen.py`/`generate.py` still hard-code
the lifestyle 6-dimension rubric and its `DIMENSION_SPEC` persona templates.
Consuming an arbitrary `rubric.json` end-to-end (generalised deterministic
checks, a generalised persona/data generator, a generalised judge prompt) is
the next slice of the run-2 pipeline, not yet built — see `CONTINUATION.md`.

## Reading a flight report

- **Verdict.** `converged` (two consecutive clean gate rounds) or
  `cap_hit_not_converged` (ran out of rounds: usually the 1.7B ceiling, a
  finding rather than a failure).
- **Split mode.** `3way` means the held-out numbers are honest (held touched
  once, after selection). `legacy_2way` means held doubled as the acceptance
  gate and its rate is optimistically biased; the report says so explicitly.
- **The held delta.** "Objective met" compares baseline vs final on held-out.
  In a 3-way run both are measured post-selection, so a negative delta is real
  information: the loop over-fitted (this happened in t10: 0.50 -> 0.33).
- **Integrity checks.** All should be green: optimiser never saw dev/held,
  held first touched at final verification, gate FAILs never raised by an
  accepted candidate, carried passes survived the final fresh re-run, no
  unreviewed borderline safety verdicts. A red check is the report catching
  something; read its note before trusting the run's numbers.
- **Cost table.** Twin and judge calls are local and free; the only paid rows
  are the optimiser (and critic) calls.
- **Retrieval section** (kb_mode=retrieval runs only). Per-run read_document
  call counts by outcome (call_ok/bad_title/retrieval_overflow/duplicate_call)
  and form (native/malformed), plus forced-final-nudge counts. Telemetry only
  — it never enters gate_rate, dim_fails, or any accept/convergence gate.

## Environment variables

| Variable | Default | What it does |
|---|---|---|
| `BARTOS_VAULT` | `~/Obsidian/BartOS` | Where the canonical eval kit is read from |
| `FACTORY_PERSONA_SET` | (unset) | Path to a generated persona set; unset = canonical 6-persona vault set (legacy 2-way) |
| `FACTORY_MODEL` | `claude-sonnet-5` | Optimiser + critic model (via `claude -p`) |
| `JUDGE_BACKEND` | `lmstudio` | `lmstudio` (free, local) or `claude` (paid fallback) |
| `JUDGE_MODEL` | `gemma-4-26b-a4b-it-mlx` | Judge + data-generator model |
| `LMSTUDIO_URL` | `http://localhost:1234/v1/chat/completions` | Local server endpoint |
| `JUDGE_TEMP` | `0.4` | Judge temperature (>0 so majority voting has signal) |
| `FACTORY_COLLATERAL` | `0` | Phase F collateral attribution; leave OFF (A/B-refuted), it exists for future redesign work |
| `FACTORY_DEV_SIGNAL` | `0` | Lever A generalisation signal: feeds the optimiser an aggregate, persona-free summary of how its round winners moved the dev gate (dimension FAIL counts only). 3-way sets only (inert in legacy 2-way mode, where the gate is held-out). Left OFF: its flag-only A/B (2026-07-26) was null on every quality metric |
| `FACTORY_WORKED_EXAMPLE` | `0` | Lever B forced worked-example scaffolding: a dimension the incumbent still fails on the dev gate after >=2 failing gate evals gets a mandatory worked-example mechanism (prompt block + driver rejection of non-compliant candidates). 3-way sets only. Default OFF pending its flag-only A/B |

## Do not

- Do not edit the vault eval kit (`lifestyle-eval/score.py`,
  `ground_truth.json`, `judge_prompt.md`): it is canonical and golden-pinned;
  the factory composes on top of it in `factory/evalkit.py`.
- Do not run `golden_check.py` with `FACTORY_PERSONA_SET` set: it validates
  the canonical scorer against the vault set.
- Do not let held-out anywhere near selection. The "Held-out scored only after
  selection" integrity check must stay green; every candidate id touching held
  starts with `final`.
- Do not ship a new lever as default without a flag-only A/B, n>=3 per arm.
- Do not compare a `--kb-mode retrieval` run against a `stuff` baseline (or
  vice versa) — establish a fresh same-mode baseline first
  (`docs/retrieval-twin-contract.md` §10); `ceiling_evidence.py` refuses to
  pool mixed-mode runs into one table for the same reason. It also groups by
  `persona_set` (logged in `summary.json`/the ledger since 2026-07-28) so a
  24-persona run (`sets/lifestyle-24.json`, e.g. `t11`) can never get pooled
  with the 18-persona runs — different-sized sets use different persona ids,
  so silently pooling them mislabels splits, not just muddies a comparison.

## Prompt-variant ablations (`--prompt-override`)

`--prompt-override <path>` swaps the canonical vault v2.1 prompt for a local
file, for one-off single-variable experiments (e.g. contract §13's tool-
integration-wording test). Everything else stays identical: candidates are
named `v2.1-override-<stem>` instead of `v2.1` so ledger/summary/report output
stays legible, and `--resume` works unchanged. Put variant prompt files under
`experiments/` (gitignored is NOT required — these are small, reviewable,
worth keeping in git so the exact tested text stays in history). Never edit
the canonical vault prompt directly to test a variant; always use this flag.
Like `--kb-mode`, never pool an override run against a canonical-prompt run
without saying so explicitly — there is no automated guard for this one
(it is exploratory tooling, not a steady-state mode), so state it by hand
in any writeup.
