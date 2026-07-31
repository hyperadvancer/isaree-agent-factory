# Pipeline-Ends Contract (the spec writer, S1, and the packet builder, S8)

**Date:** 2026-07-29 | **Status:** LOCKED, no code written. Three decisions taken with Bart
before locking (§4, §5, §8) | **Implements:** `design.md` §1 (stage map, S1 and S8), §3
(model policy), §10 (rubric in the spec writer's call), §12 (budgets);
`docs/CONTINUATION.md` NEXT item 3, the spec-writer and packet-builder bullets

The factory can derive a rubric, a domain package, synthetic data, a scored run and a
verified knowledge base for an arbitrary brief. It cannot do the two things at the **ends**
of `design.md` §1's stage map: turn a brief into the agent spec the loop starts from (S1),
and turn a finished run into the packet Bart pastes into the Isaree Hub (S8). Those are the
only stages never built. This contract locks both before any code, following
`docs/retrieval-twin-contract.md`, `docs/domain-package-contract.md` and
`docs/kb-builder-contract.md`.

---

## 1. Why these two are one contract

The load-bearing artefact sits **between** them. S1 produces an agent spec; S8 consumes one
and ships it. Splitting this into two contracts would mean writing the same schema down
twice, and duplicated schemas drift — which is precisely the defect the domain-package
phase found in `assets` inheritance and the KB phase found in `publisher` labels. One
schema, one contract, two stages.

**How this one is judged.** Not by a held delta (there is nothing to move) and not by
equivalence pins (there is no prior behaviour to reproduce). Like the KB builder, it is
judged by **properties**: a spec that violates a documented Isaree limit cannot be produced,
and a packet that violates a budget or misrepresents a run cannot be built. Both stages
therefore refuse rather than warn.

**Stated up front, because it bounds everything below.** This makes an arbitrary brief
*self-serve*; it does not make the resulting agent *good*. Across all 13 honest runs the
loop never beat baseline on held-out at 1.7B (`docs/capability-ceiling.md`). A packet is an
honest report of what the factory produced, including when what it produced is "no
improvement on the prompt you started with". Nothing here should be read as evidence that
the optimisation works better than it does.

## 2. The honest starting point: what is measurably missing

Two gaps, both verified rather than assumed:

1. **A new brief has no base system prompt.** `factory_loop.py:269` reads its base prompt
   from `evalkit.PROMPT_PATH`, which is the domain's `assets.prompt`. `domains/agenda`
   declares `assets: null`, so the first non-lifestyle run had to be hand-fed via
   `--prompt-override`. Nothing in the repo produces that file. This is the limit the
   domain-package phase recorded at its close: an arbitrary rubric is *runnable*, an
   arbitrary brief is not *self-serve*.
2. **A verified KB stops one step short of a deliverable.** The KB builder ends at
   `kb_drafts/<slug>/` (documents, `citations.json`, `stipulations.json`,
   `build-report.md`). Nothing assembles those, the winning prompt and the run's honest
   numbers into the thing that gets pasted into the Hub form.

## 3. The artefact between them: `agent_spec`

One JSON object, mirroring the Isaree Hub "Build an Agent" form (`hub/build-agent`) field
for field, so a human can transcribe it without interpretation:

```json
{"name": "...", "slug": "kebab-case",
 "category": "Admin|Clinical",
 "environment": ["Patient Chat", "Workspace"],
 "device_class": "smartphone-legacy|smartphone-mid|smartphone-pro|laptop",
 "model_repo": "lmstudio-community/Qwen3-1.7B-MLX-4bit",
 "model_rationale": "one sentence",
 "system_prompt": "<full text>",
 "generation": {"temperature": "Precise|Balanced|Creative|<0..1>",
                "max_response_tokens": 1200,
                "sampling": "Greedy|Top-K|Nucleus|model default"},
 "slash_commands": [{"name": "...", "description": "...", "instruction": "..."}],
 "knowledge_base": ["<document title>"],
 "tools": [],
 "scribe": null,
 "facts_snapshot": {"checked": "YYYY-MM-DD", "source": "..."}}
```

`validate_spec()` is **pure and offline**, exactly like `validate_rubric()` and
`validate_domain()`: no file reads, no model calls, golden-pinnable. The refusal shape is
the one this project already uses: `{"refused": true, "refusal_reason": "..."}`.

`system_prompt.txt` is written **from** `agent_spec.json`, never authored beside it, so the
two cannot disagree. It exists because that is the form the loop wants
(`assets.prompt` / `--prompt-override`).

**`REFERENCE_SPEC` is the checked-in reference instance** — the shipped lifestyle v2.1 agent
re-expressed in this schema — playing the same role as `rubric.REFERENCE_RUBRIC` and
`domains/lifestyle/domain.json`: a real regression target for the validator that needs no
live model call.

### 3a. The five-component framework applies to the draft, not to the packet

`guides/create-a-system-prompt` defines five components (Identity & Role, Operational
Protocol, Tool Integration, Safety & Constraints, Output Format). `validate_spec` requires
them **when validating a generated draft** and does **not** require them when validating a
packet.

The asymmetry is deliberate. The optimiser is allowed to restructure the prompt — that is
its job — and 13 runs of accepted candidates would be retroactively invalid under a section
check. More importantly, a heading check is theatre: whether the agent actually holds its
safety line is measured per persona by the rubric's safety dimension, which is a **gate**
with `ship_rule: "pass"`. An empirical control already exists; a second, weaker, textual one
would mostly generate false refusals.

### 3b. A Knowledge Base IS a tool surface, and the prompt may not deny it (added 2026-07-31)

The one rule in this schema that fires in **both** modes and is not about structure.
`validate_spec` refuses a spec whose `knowledge_base` is non-empty when its system prompt
either (a) contains a blanket tool denial, or (b) never mentions the documents at all.

**The platform facts, both needed** (`factory/isaree_facts.py`, checked 2026-07-31):

- `hub/build-agent` — a KB is a set of documents the Agent can "search and reason over",
  and "how well a model uses a Knowledge Base depends on its **tool-calling** quality";
  the system prompt "influences **whether and when** the Agent reaches for its documents".
- `hub/add-mcp-server` — "Only the Primary Agent can call MCP servers today — Agents
  cannot (yet)."

Together they produce the trap: an Agent's `tools` list is **correctly empty** (it gets no
MCP servers) and attaching a KB **still** hands it a tool surface. So a prompt may say
truthfully that it calls no external tools or MCP servers, while "no tools are available"
beside an attached KB is false.

**What it cost, on-device.** `cardiac-7` shipped `## TOOL INTEGRATION → "No tools are
available."` with two KB documents attached and no mention of them anywhere in the prompt.
On a benign message ("quads aching, a bit more winded") the agent called Isa's KB tool
repeatedly until the app aborted the turn — the patient saw an error dialog, not a reply.
`guides/create-a-system-prompt` predicts precisely this: its failure column for the Tool
Integration component reads *"Incorrect tool calls, hallucinated data"*.

**Why it is two checks.** The positive one is the guarantee: a prompt that never names its
documents cannot say when to use one, which is exactly what the docs say the prompt
controls. The negative one is a narrow backstop for the specific false sentence, which is
worse than silence because it instructs the model to disbelieve a surface it really has.
Either alone would have missed the defect that shipped.

**Both modes, deliberately** — unlike §3a. This is not about structure, so a restructuring
optimiser is not inconvenienced by it, and the packet is precisely where the defect shipped,
so a packet build is the last place that may relax it.

**The mis-diagnosis this corrected, recorded because it was in the handoff for a day.**
The 2026-07-30 note said the defect was inherited from `gen_spec.py`'s reference spec,
"the second time it has shipped" after lifestyle v2.1. **That was wrong.** v2.1 reads *"You
do not call external tools or MCP servers. Your only sources are the conversation, any
pasted or scanned data, and your attached Knowledge Base"* — a **scoped** denial that is
true, followed by an explicit acknowledgement of the KB. It validates clean under the new
rule in both modes, and needs no waiver, so run 1's comparability is untouched and no
read-only vault asset was edited. (`retrieval-twin-contract.md` §13's finding stands on its
own terms: it added a *synthetic* `read_document` tool, against which v2.1's sentence
genuinely was a contradiction. Different problem.)

The real source was a **silence**: `spec_prompt` mandated a `TOOL INTEGRATION` heading and
was the only one of the five components it then said nothing about, while `SHAPE` hardcodes
`"tools": []`. The generator filled the silence. The guidance now states the KB-is-a-tool
fact, demands an explicit trigger, a **once-per-reply** budget, and a failure state, and
forbids the denial outright.

**Pins:** `golden_check.py` 1224 → 1249; `mutations/kb_tool_denial.json`, 13/13 caught.
One escaped on the first attempt and is worth remembering: the term-list pins looped over
`facts.KB_REFERENCE_TERMS` itself, so deleting a term deleted its own test case. v2.1
happens to contain two of the terms ("any attached document or knowledge base"), which hid
it further. Both lists are now written out literally in the pin and compared for equality.

## 4. DECIDED (Bart, 2026-07-29): the spec writer is headless, and the repo owns the schema

`/build-isaree-agent` (vault `.claude/commands/`) stays exactly what it is: the interactive,
MCP-grounded design assistant for a human. Alongside it, `gen_spec.py` derives the same
artefact non-interactively from `brief.md`.

Rejected: making the interactive command the only path. It would mean every run 2 needs a
human sitting through an interview, so the factory could never run unattended — and an
unattended pipeline is the entire premise. Rejected too: retiring the interactive command,
which is genuinely useful and live-docs-grounded.

**The schema lives in the repo** (`factory/spec.py`), and the vault command emits it. One
schema, two front doors. An interactive design can therefore enter the factory without
being retyped, and neither front door can drift from the validator.

## 5. DECIDED (Bart, 2026-07-29): grounding is a checked-in dated snapshot, not live MCP

A headless `claude -p` call has no `isaree-docs` MCP, and giving it tools is how this
project already got bitten (2026-07-28: an unconstrained call wrote a scratch
self-verification script into the repo, which is why every call now passes `--tools=` as a
**single argv token**).

So the Isaree platform facts the spec writer needs — the device-class → MLX repo id table
(`design.md` §3), the Hub form field list, the five-component framework — live in
`factory/isaree_facts.py` with a `checked` date per entry.

Same argument as the KB allowlist (`kb-builder-contract.md` §5): **which model a device
class maps to is not a model judgement.** It is a platform fact a human verified once, and a
model that re-derives it each run will eventually invent a repo id that does not exist.

**A snapshot ages, so ageing is made visible rather than assumed away.**
`snapshot_age_warning()` is part of the validator's returned output, not a comment, and it
fires past a stated threshold. `design.md` §3 already marks two device classes "resolve +
verify at spec time"; those must carry a `verified_at` date on the spec or be refused. What
this contract does **not** do is build an automatic refresher — see §11.

## 6. A generated baseline is not a human baseline: `baseline_source`

Run 1's baseline is `v2.1`, a real prompt a human wrote and shipped. A run-2 baseline is a
draft the spec writer produced. `baseline_held_rate` therefore does not mean the same thing
across the two, and "the loop improved on baseline" means something much weaker when the
baseline is a first draft by the same model family.

`baseline_source: "human" | "generated"` is recorded in the ledger's `run_start` and in
`summary.json`, and `ceiling_evidence.py` groups by it alongside
`(kb_mode, persona_set, domain)`.

This is named here rather than discovered later because silent pooling has now been caught
**four** times in this project (`kb_mode`, `persona_set`, `domain`, and the agenda domain
inheriting lifestyle assets). Every one of them was a wrong *answer* with no error raised.

## 7. What the packet contains

`packets/<slug>-<run_id>/`, gitignored like `runs/`; `--out` writes anywhere, including the
vault `outputs/YYYY-MM/YYYY-WNN/` path.

| File | Contents |
|---|---|
| `agent-spec.md` | paste-ready Hub form fields, in the form's own order |
| `agent_spec.json` | the same, machine-readable, with `system_prompt` set to the shipped text |
| `system-prompt.txt` | the exact prompt that ships, byte-identical to the candidate file |
| `kb/*.md` | the verified KB documents |
| `kb/citations.md`, `kb/citations.json` | provenance (`design.md` §1 S2, `kb-builder-contract.md` §6) |
| `benchmark-report.md` | held-out numbers, per-dimension ship rates, the verdict verbatim |
| `build-log.md` | the outcome line first, then every comparability key and provenance field |
| `VERIFY.md` | the mandatory manual round in the real Isa app |

`VERIFY.md` is not a courtesy. `design.md` §1 makes the packet the factory's end state
precisely because Isaree has no API: **a human pastes it in and runs one manual verification
round before the packet is declared done.** A packet that does not say so invites being
treated as finished.

`build-log.md` opens with the outcome and carries: run id, repo commit sha, domain, persona
set, `kb_mode`, `baseline_source`, `split_mode`, model repo id, `golden_check` count at
build time, the KB build's citation and stipulation counts, and the dates. Everything needed
to say whether two packets are comparable.

## 8. DECIDED (Bart, 2026-07-29): held-out is a VETO, not a selector

`summary.json.best_candidate` is selected on the **dev** gate; held-out is scored once,
after selection. Across 13 honest runs the loop never beat baseline on held-out, and t10
went 0.50 → 0.33.

**A packet builder that shipped `best_candidate` unconditionally would ship a prompt
measurably worse on held-out than the one it started from, and present it as the factory's
output.** No error would be raised and the packet would look correct — the same shape as the
`ship_rule` asymmetry the domain-package contract caught before it voided 13 runs.

The rule:

```
regressed = final_held_rate < baseline_held_rate
shipped   = baseline candidate if regressed else best_candidate
outcome   = "no_improvement" if regressed
            "no_change"      if final_held_rate == baseline_held_rate
            "improvement"    if final_held_rate > baseline_held_rate
```

Held-out **vetoes**, it does not choose. On a tie or a gain the dev-gated selection stands
(t11 ties at 0.50 and ships its selected candidate); only a regression sends the packet back
to the baseline prompt. Framing it as a veto is what keeps this honest: nothing is
re-optimised, re-generated or re-scored against held-out, and no candidate is chosen *for*
being good on it. It is a shipping decision taken once on numbers that were already final.

`outcome` is the first line of `build-log.md`, not a footnote.

**A packet may only be built from a `3way` run.** In a legacy 2-way run dev *is* held, so
the veto compares a number against itself. Those runs' held rates are dev-biased
(`CONTINUATION.md` watch-outs) and a packet built from one would overstate the result. Hard
fail.

## 9. The packet's ladder: refuse, never warn

The KB contract's rung 6 settled the posture — *a warning at the bottom of a build log is
not a control* — and it applies here with more force, because this is the last gate before a
clinician-facing agent is pasted into a real app.

**Hard fails:**

1. **System prompt > 10,000 chars.** `design.md` §12 names the packet builder as the second
   enforcement point for exactly this.
2. **KB budgets:** more than 7 documents, or any document over 30 pages (500 words/page).
3. **The KB build did not ship** (`build_kb(...)["ships"]` false), or any stipulation is
   still awaiting sign-off. A stipulated claim is kept *because a named human signed it off*
   (`kb-builder-contract.md` §3a); shipping one that nobody has signed would make the
   sign-off decorative.
4. **No KB build record at all.** This is run 1's KB, per §2 Option A of the KB contract:
   hand-authored, never source-checked. `FACTORY_ALLOW_UNVERIFIED_KB=1` is the explicit
   human override, reusing the `FACTORY_ALLOW_NON_HEALTH` / `paths.HEALTH_ONLY` shape, and
   it **stamps the "hand-authored, never source-checked" label into the packet** rather than
   letting the packet imply provenance it does not have.
5. **Run integrity not green.** Any candidate that touched held-out before selection (the
   `final`-prefix rule), or `split_mode != "3way"` (§8).
6. **Comparability mismatch** between the run, the spec and the KB: different domain,
   persona set, or `kb_mode`.
7. **The spec advertises knowledge-base documents that the packet does not contain**
   (added 2026-07-30). Rung 4 covered a KB with no *provenance*; nothing covered a KB
   with no *documents*. Found on `cardiac-rehab-session-logger-cardiac-2`, whose
   `agent-spec.md` listed five titles including NHS guidance while `kb/` held zero
   files — so `VERIFY.md` step 2, "upload every document in `kb/`", could not be carried
   out at all, and step 4's "does the agent actually reach for a document?" had no
   answer. The `knowledge_base` field is what the **spec writer proposed**; the KB
   builder had never been run for that domain, the domain declared no `assets.kb`, so
   `build_packet.py` copied nothing and said nothing. The refusal names every missing
   title, because a count sends a human looking for the wrong thing. Either build the
   documents or drop the field: a packet may legitimately have no KB, but it may not
   advertise one it does not have.

**Warnings (recorded in the build log, do not block):** a document over 10,000 words
(`design.md` §12's early signal, moved below the cap on 2026-07-29), and a document too
large for the twin's 8K context to read whole (`paths.would_overflow`) — within budget and
readable are different properties, and only one of them is checked by the cap.

## 10. What this contract does not promise

- **It does not make the agent good.** See §1. The packet reports the ceiling; it does not
  lift it.
- **It does not close the sim-to-real gap.** `VERIFY.md` exists because Isa's real
  retrieval mechanics are undocumented beyond "tool-driven, title-keyed" (`design.md` §15).
- **It does not verify the spec against the live platform.** §5 trades freshness for
  determinism deliberately; the cost is a snapshot that can age, and the mitigation is that
  ageing is visible, not that it cannot happen.
- **It does not make the KB useful to the shipped model.** The 0% unaided tool-calling floor
  stands. A packet with perfect citations may still ship an agent that never opens a
  document.

## 11. Open questions this contract does not settle

- **Who refreshes the facts snapshot, and how often.** Same shape as the KB contract's
  unanswered "who curates the allowlist". An interactive refresher (`/build-isaree-agent`
  already reads the live docs) is the obvious later answer; it is not built here.
- **Whether the loop should ever optimise anything but the prompt.** `edits_scope` is
  `"prompt-only"` today, so temperature, sampling and the KB are carried through the packet
  untouched from the spec. Widening it is a different phase with its own comparability cost.
- **Multi-agent packets.** One brief, one agent. Slash commands are carried, not optimised.

## 12. Golden pins to add

Everything here is offline and deterministic; the generated stages are pinned on their
validators and prompts, not on model output.

1. **`REFERENCE_SPEC` validates clean**, and every named failure mode is rejected: bad
   category, empty environment, unknown device class, a `model_repo` disagreeing with the
   snapshot's table, a prompt over budget, a malformed refusal, more than 7 KB documents.
2. **The framework asymmetry** (§3a): a draft missing a component is rejected; the same spec
   passes packet-mode validation.
3. **Snapshot ageing** is reported by the validator, and a "resolve + verify at spec time"
   device class without `verified_at` is refused.
4. **`system_prompt.txt` is derived**, never independently authored: rewriting the JSON
   changes the text file, and a disagreement between them is an error.
5. **The veto** (§8): each of regressed / tie / improved ships the stated candidate and
   produces the stated `outcome`; a 2-way run hard-fails.
6. **Every rung of §9**, each proven to *block*, and the two warnings proven **not** to
   block.
7. **`baseline_source`** is recorded and `ceiling_evidence.py` refuses to pool across it.
8. **The generation prompt gets a sha256**, as `generate.py`'s does: a prompt *is* the
   generator's behaviour, and no after-the-fact comparison catches a reword.

**Every pin group is mutation-tested before it is believed.** The running tally across this
repo is 6 of 12 new pin groups worthless on first attempt, and the mutation harness itself
has had three defects (stale bytecode, a `"0 failures"` substring match, and a crashing
suite read as a clean one). The harness must clear `__pycache__`, set
`PYTHONDONTWRITEBYTECODE=1`, refuse to run unless the baseline is green, and never
substring-match the summary.

## 13. Build order

1. **The schema and the snapshot.** `factory/spec.py` + `factory/isaree_facts.py`, no model
   calls, entirely pinnable. This is the half that carries the guarantee.
2. **`gen_spec.py`**, the headless spec writer: one `claude -p` call with `--tools=`, 3
   attempts feeding back validation errors, honest refusal, emitting `agent_spec.json`,
   `agent_spec.md`, `system_prompt.txt` and — via the existing `generate_rubric` — a
   `rubric.json` in the same command. That is `design.md` §10's "the spec writer derives the
   rubric in the same call" honoured at the stage level, closing the scope narrowing
   recorded on 2026-07-28.
3. **Feed the loop.** `gen_domain.py` writes `assets.prompt` from the generated
   `system_prompt.txt` (repo-relative for generated domains; vault-relative stays for the
   lifestyle reference instance), and `baseline_source` lands in the ledger, `summary.json`
   and `ceiling_evidence.py`.
4. **The packet builder.** `factory/packet.py` (deterministic, offline) + `build_packet.py`.
5. **A real packet**, end to end, on a brief the code was not written around — because every
   live run in this project so far has found a wrong *answer* that no offline pin could
   (`domain-package-contract.md` §13a: four such bugs; the KB phase: five).

**Docs ship with the phase**, per the standing rule.
