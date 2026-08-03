# Running the Factory

This is the public operator manual for the Isaree Agent Factory. It covers a fresh clone without a private vault. For the research record and internal chronology, see [`CONTINUATION.md`](CONTINUATION.md); it is not the recommended starting point.

## Scope and Safety

The factory produces research artefacts for Isaree Hub Agents. It does not provide clinical decision support, prove clinical safety or publish agents automatically. Work only with synthetic data. A packet is not ready to use until its `VERIFY.md` cases have been run in the real Isa app.

The v1 twin is **Mac-first**: it needs Apple silicon because it executes the shipped MLX checkpoint through `mlx-lm`. A future any-hardware twin would require a different runtime, fresh model-baseline measurements and new cache/comparability keys. It is not a simple endpoint configuration change.

## Prerequisites

- Apple-silicon Mac, Python 3.12 and `uv`
- The [`claude` CLI](https://docs.anthropic.com/) on `PATH` and authenticated, for spec generation, domain/rubric generation, optimiser rounds, KB drafting and the optional report critic
- An OpenAI-compatible chat-completions endpoint for synthetic data generation and judged dimensions
- Internet access on first use to download the MLX checkpoint from Hugging Face

The repository includes the full lifestyle reference corpus under `assets/lifestyle/`. You do **not** need BartOS or any other vault to run the factory.

## Install and Verify

```sh
git clone https://github.com/hyperadvancer/isaree-agent-factory.git
cd isaree-agent-factory
uv sync

# Must be green before a real run. It is offline and checks the vendored corpus.
env -u BARTOS_VAULT .venv/bin/python3 golden_check.py

# Proves the mutation pins are real rather than decorative.
env -u BARTOS_VAULT .venv/bin/python3 mutate_check.py mutations/wiring.json

# Verify every immutable reference asset.
(cd assets && shasum -a 256 -c CHECKSUMS.sha256)
```

Do not edit anything under `assets/lifestyle/`. The filenames and bytes are part of the historical comparison surface. If a reference corpus must change, create and document a deliberately new baseline rather than modifying this one.

## Choose a Judge Endpoint

The judge and synthetic-data generator speak standard OpenAI chat-completions. Configure the full endpoint URL with `JUDGE_URL`; `LMSTUDIO_URL` remains a deprecated compatibility alias.

| Server | Start or configure | Factory setting |
| --- | --- | --- |
| LM Studio | Start the local server after loading a judge model | `JUDGE_URL=http://localhost:1234/v1/chat/completions` |
| Ollama | `ollama serve` | `JUDGE_URL=http://localhost:11434/v1/chat/completions` |
| vLLM | Start its OpenAI-compatible server | `JUDGE_URL=http://localhost:8000/v1/chat/completions` |
| llama.cpp | Start `llama-server` with the chosen model | `JUDGE_URL=http://localhost:8080/v1/chat/completions` |

Example with Ollama:

```sh
export JUDGE_URL=http://localhost:11434/v1/chat/completions
export JUDGE_MODEL=your-judge-model
.venv/bin/python3 factory_loop.py --smoke --run-id smoke
```

Set `JUDGE_API_KEY` only when the endpoint requires a bearer token. Choose a judge from a **different model family** to the Qwen agent under test; otherwise model-family preferences can make a result less trustworthy. Judge votes should vary when temperature is non-zero. The factory records a warning and ledger event when all votes are byte-identical.

## Run the Reference Factory

```sh
# 1. Pin the reference corpus. Do this without FACTORY_PERSONA_SET.
.venv/bin/python3 golden_check.py

# 2. Generate a fresh synthetic 3-way persona set: tune / development / held-out.
.venv/bin/python3 gen_personas.py --out sets/lifestyle-18.json

# 3. Check the plumbing first, then run the full loop.
FACTORY_PERSONA_SET=sets/lifestyle-18.json \
  .venv/bin/python3 factory_loop.py --smoke --run-id smoke
FACTORY_PERSONA_SET=sets/lifestyle-18.json \
  .venv/bin/python3 factory_loop.py --run-id lifestyle-1

# 4. Produce the human-readable flight report. --no-critic avoids the paid critic call.
FACTORY_PERSONA_SET=sets/lifestyle-18.json \
  .venv/bin/python3 factory_report.py --run-id lifestyle-1 --no-critic
```

Run artefacts are local and Git-ignored: `runs/` holds the append-only ledger, candidates, outputs and summaries; `cache/` holds content-addressed twin and judge responses. A stopped run can resume safely with `factory_loop.py --run-id lifestyle-1 --resume`.

## From Brief to Hub Packet

```sh
# Pin the instrument before beginning.
.venv/bin/python3 golden_check.py

# Create the specification and rubric from a brief.
.venv/bin/python3 gen_spec.py --brief-file brief.md --slug my-agent

# Build and wire the domain package.
.venv/bin/python3 gen_domain.py --brief "$(< brief.md)" \
  --rubric spec/my-agent/rubric.json --slug my-agent \
  --out domains/my-agent/domain.json
.venv/bin/python3 wire_domain.py --spec spec/my-agent --domain my-agent

# Build a synthetic three-way set and run the loop.
FACTORY_DOMAIN=my-agent .venv/bin/python3 gen_personas.py \
  --out sets/my-agent-18.json
FACTORY_DOMAIN=my-agent FACTORY_PERSONA_SET=sets/my-agent-18.json \
  .venv/bin/python3 factory_loop.py --run-id my-agent-1

# Assemble the paste-ready Hub packet.
.venv/bin/python3 build_packet.py --run my-agent-1 --spec spec/my-agent
```

For a knowledge base, first run `gen_kb_draft.py`, then `verify_kb.py`. A draft is not a KB. Verification requires each load-bearing claim to quote a verbatim span from a content-addressed supplied or fetched source. Use `wire_domain.py --kb kb/my-agent` and `build_packet.py --kb kb/my-agent` only after verification succeeds.

## Environment Variables

| Variable | Default | Purpose |
| --- | --- | --- |
| `FACTORY_DOMAIN` | `lifestyle` | Domain package slug under `domains/` |
| `FACTORY_PERSONA_SET` | unset | Generated persona-set path; unset uses the reference lifestyle set |
| `FACTORY_MODEL` | `claude-sonnet-5` | Optimiser and report-critic model passed to `claude -p` |
| `JUDGE_BACKEND` | `lmstudio` | `openai`/`lmstudio` for any compatible endpoint, or `claude` for the legacy Claude judge |
| `JUDGE_URL` | LM Studio local URL | Full OpenAI chat-completions endpoint |
| `LMSTUDIO_URL` | unset | Deprecated alias used only when `JUDGE_URL` is unset |
| `JUDGE_API_KEY` | unset | Optional bearer token for the judge endpoint |
| `JUDGE_MODEL` | `gemma-4-26b-a4b-it-mlx` | Judge and synthetic-data generator model |
| `JUDGE_TEMP` | `0.4` | Judge sampling temperature; non-zero supports vote diversity |
| `KB_JUDGE_BACKEND` | `claude` | KB support-verdict backend: `claude`, `openai` or `lmstudio` |
| `FACTORY_ALLOW_NON_HEALTH` | `0` | Permit non-health test fixtures; do not set for product agents |
| `FACTORY_ALLOW_UNVERIFIED_KB` | `0` | Development-only packet escape hatch; do not use for a real packet |
| `FACTORY_COLLATERAL` | `0` | Historical Phase F lever; A/B-refuted, leave off |
| `FACTORY_DEV_SIGNAL` | `0` | Historical Lever A; A/B-null, leave off |
| `FACTORY_WORKED_EXAMPLE` | `0` | Historical Lever B; A/B-refuted, leave off |
| `FACTORY_KB_LIST` | `0` | Retrieval-twin experiment toggle, not a production mode |
| `FACTORY_DEVICE_FAITHFUL` | `0` | Reproduce a known device-runtime transcript defect for research |
| `BARTOS_VAULT` | maintainer-specific | Maintainer-only root for a domain that explicitly declares `assets_root: vault` |

`optimiser.py` and `factory_report.py` run `claude -p` without restricting its tool surface. Run them in a trusted working directory only, and inspect the generated artefacts before use.

## Read Results Honestly

- `converged` means two consecutive clean development-gate rounds, not clinical validation.
- `cap_hit_not_converged` is a measured capability limit, not a failure to hide.
- A negative held-out delta means prompt edits over-fitted. The packet builder ships the baseline where its veto applies.
- Do not compare different domains, persona sets, KB modes, device-fidelity modes, baseline sources or judges as if they are one experiment.
- Treat knowledge-base citation verification as attribution evidence, not proof that a clinical claim is true or applicable.

## Maintainer Appendix

The optional `BARTOS_VAULT` exists only for a deliberately vault-rooted domain package. It is not required by the public lifestyle workflow. To update the vendored lifestyle corpus, copy a reviewed source into `assets/lifestyle/`, regenerate `assets/CHECKSUMS.sha256`, update the provenance table in `assets/lifestyle/README.md`, and establish a fresh baseline. Never overwrite the reference corpus casually.
