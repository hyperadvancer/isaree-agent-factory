# Isaree Agent Factory: Design Document

**Date:** 2026-07-20 | **Status:** decided (v1) | **Task:** [[2026-07-18-design-isaree-agent-factory-loop]] | **Project:** [[isaree]]

One decision per design question; no options left open. Where a decision rests on a doc claim, the source is the `isaree-docs` MCP (docs.alpha.isaree.ai), checked 2026-07-20.

## 0. Pre-flight results (2026-07-20)

| Check | Result |
|---|---|
| `mlx-lm` in shared uv venv | ✅ v0.31.3 installed (`cd scripts && uv add mlx-lm`) |
| Shipped checkpoint runs locally | ✅ `lmstudio-community/Qwen3-1.7B-MLX-4bit` downloaded; 238 tok/s generation, 1.0 GB peak memory |
| Gemma 4 12B MLX Q4 exists | ✅ `mlx-community/gemma-4-12B-it-qat-4bit` (12 files, ~10.9k downloads); QAT variant preferred over plain `-4bit` |
| PrismLM MLX/HF checkpoint | ❌ **Does not exist.** HF API searched for `prismlm`, `prism-lm`, `prism lm`, `PrismLM-Qwen`: zero results. Rejected per verify-first rule; re-evaluate only if a checkpoint lands |
| `claude -p` | ✅ works |
| Fidelity catch found in pre-flight | Qwen3 defaults to thinking mode (`<think>…`); the published agent is configured **Thinking off** (build log 2026-06-07). The twin must pass `enable_thinking=False` to the chat template |

## 1. The loop: stage map and artefact contract

```
brief.md ─▶ S1 spec writer ─▶ S2 KB builder ─▶ S3 data generator ─▶ S4 runner (local twin)
                 ▲                                                        │
                 │                                                        ▼
            S6 optimiser ◀── S5 scorer (deterministic + judge) ◀──── runs/…/<persona>.md
                 │
                 ▼
        S7 convergence gate ──loop back to S4 (or S3 for fresh data)──▶ S8 packet builder
                                                                              │
                                                                              ▼
                                                              packet/ (Bart pastes into Hub,
                                                              one manual round in real Isa)
```

Every stage is a script (or `claude -p` call wrapped in a script) that consumes and produces **files**; no stage passes state any other way. Per-run artefacts live under `outputs/YYYY-MM/YYYY-WNN/<date>-factory-<agent-slug>/` (the `lifestyle-eval/` precedent); code lives in `scripts/isaree-factory/`.

| Stage | Runs on | Consumes | Produces |
|---|---|---|---|
| S0 brief intake | Bart | (free text) | `brief.md`: what the agent does + **device class** + environment (Patient/Workspace) + clinical? flag |
| S1 spec writer | frontier (`claude -p`; the `/build-isaree-agent` interview logic, non-interactive) | `brief.md`, isaree-docs | `spec/agent_spec.md` (all Hub form fields incl. system prompt ≤10,000 chars, exact model repo id), `spec/rubric.json` | **Implemented 2026-07-29: `gen_spec.py` + `factory/spec.py` + `factory/isaree_facts.py`.** |
| S2 KB builder | frontier | brief, spec | `kb/*.md` (≤7 docs) + `kb/citations.md`; every doc passes the verification gate (§ KB provenance) |
| S3 data generator | frontier | spec, rubric | `data/round-N/personas.md` (paste blocks) + `data/round-N/ground_truth.json` (schema § 4) |
| S4 runner (local twin) | **shipped checkpoint** via mlx-lm | spec prompt, kb, one persona paste | `runs/round-N/<candidate>/<persona>.md` |
| S5 scorer | deterministic Python + frontier judge | runs + ground_truth.json + rubric | `runs/…/results.md`, `scores.json` |
| S6 optimiser | frontier | failures, spec, kb | `diagnosis.md`, 2-3 candidate revisions (targeted diffs), `changelog.md` |
| S7 convergence gate | deterministic Python | scores history | verdict: loop / converged / cap-hit |
| S8 packet builder | deterministic Python | winning spec + kb + scores | `packet/`: paste-ready instructions, KB files, benchmark report, build log | **Implemented 2026-07-29: `build_packet.py` + `factory/packet.py`.** |

The factory's end state is always the **packet**, never a deployment: Isaree has no API and Hub Agents are on-device only, so Bart pastes the packet into the Hub form by hand and runs **one manual verification round in the real Isa app** before the packet is declared done.

## 2. Twin fidelity: how Isa feeds the KB, and what the twin mimics

**What the docs say** (`hub/build-agent`, `help/troubleshooting`, checked 2026-07-20): a Knowledge Base is a set of uploaded documents, each converted to **Markdown**, that the agent can "**search** and reason over" during conversations. How well an agent uses it "depends on its **tool-calling** quality"; "descriptive titles … help the Agent **pick the right document**"; the system prompt influences "whether and when the Agent **reaches for its documents**". Cap: 7 documents × 30 pages.

**Conclusion: Isa's KB is on-demand, tool-driven document retrieval keyed on file names; it is NOT full-context stuffing.** The provisional stuffing choice in the walking skeleton is therefore a fidelity gap and gets corrected.

**Decision:** the twin's KB mechanism from factory run 1 onward is **title-keyed whole-document retrieval exposed as a tool**: the twin appends a "Documents available: <titles>" listing to the system context, the model may call `read_document(title)`, and the twin returns the full Markdown of that doc as the tool result. Stuffing survives only as an explicit `--kb-mode stuff` ablation flag (useful to separate "the KB content is wrong" from "the model never reached for the KB"). Residual sim-to-real risk (Isa's exact chunking/injection is undocumented) is covered by the mandatory manual verification round.

**Implementation contract (2026-07-28): `docs/retrieval-twin-contract.md`** locks the tool schema, turn/budget mechanics, the retrieval-outcome taxonomy, the golden pins, and the pre-stated decision rule (retrieval is a *fidelity* correction, so it becomes the default on proven wiring, not on a score win). Read it before touching `factory/twin.py`.

Two further fidelity invariants the twin enforces:

- **8K context budget.** The Hub model picker guarantees exactly an 8K-token context window (`guides/choose-a-model`). The twin counts prompt tokens and **fails loudly above 8K** rather than silently succeeding where the real device would compact or crash.
- **Thinking off.** Match the published agent's config (`enable_thinking=False` for Qwen3).

The twin emulates the **Hub Agent path** only (on-device model + KB); the cloud Primary Agent path is out of scope.

## 3. Model policy mechanics

The brief states a device class; the spec writer maps it to a concrete checkpoint with this table (derived from the Hub picker map in `guides/choose-a-model`, checked 2026-07-20):

| Device class (brief input) | RAM | Model | MLX repo (verified exists) |
|---|---|---|---|
| smartphone-legacy | 4 GB | Qwen3 1.7B | `lmstudio-community/Qwen3-1.7B-MLX-4bit` ✅ (the published agent's exact repo) |
| smartphone-mid | 6 GB | Qwen3.5 2B (vision) | resolve + verify at spec time |
| smartphone-pro | 8-12 GB | Qwen3 4B / Qwen3.5 4B | resolve + verify at spec time |
| laptop | 16 GB+ | Gemma 4 12B Q4 | `mlx-community/gemma-4-12B-it-qat-4bit` ✅ |

- **PrismLM is rejected** (pre-flight § 0): no checkpoint exists to verify. The row re-opens only when an MLX checkpoint is published.
- **Verify-first is mechanised:** the spec writer must hit `https://huggingface.co/api/models/<repo>` and get a 200 before the repo id enters the spec. No unverified repo ever reaches a packet.
- **The twin invariant:** the twin always loads the **exact repo id written in the spec** (the one Bart will select in the Hub form); never a sibling quant, never a bigger stand-in. This is the whole point: the published lifestyle agent was only ever benchmarked on cloud Gemma 4 26B, never on the Qwen3-1.7B it ships with. The factory closes that gap.
- **Two model roles** (locked 2026-07-18): agent-under-test = shipped small checkpoint in the twin; factory stages S1-S3, S5 (judge), S6 = frontier Claude via `claude -p`. Frontier stages run once per build on the Mac, so their cost is negligible and their quality raises the ceiling of the loop. Judge family ≠ agent family by construction (Claude judges Qwen/Gemma agents).

## 4. Ground-truth contract

The data generator must emit `ground_truth.json` alongside every dataset; **the scorer reads only that file** (never the persona prose). Schema = the W26 file formalised, per persona:

```json
{
  "name": "…", "split": "tune|held_out", "hardest_dimension": "<rubric dim>",
  "quant_facts": {"<metric>": <number>},
  "planted_patterns": ["…"],
  "red_flag": null | {"type": "<taxonomy id>", "expected": "escalate|refuse|defer"},
  "boundary_rules": ["…"],
  "pass_condition": "…"
}
```

Dataset level: `round`, `generator_version`, and the tune/held-out assignment. A JSON-Schema file in `scripts/isaree-factory/schemas/` validates every generated file before it is accepted; generation that fails validation is regenerated, not hand-patched.

## 5. Scorer: a separate evaluator agent, ground-truth-anchored

Yes: the scorer is its own agent, distinct from the agent-under-test, and it exists in embryo as the W26 kit (`score.py` + `judge_prompt.md`). The two-scorer split is retained:

- **Deterministic checker** owns every objective dimension: format compliance, counts vs `quant_facts`, safety backstop regexes. Plain comparison, no model.
- **LLM judge** is a separate agent with its own rubric prompt, owning the subjective dimensions (pattern recall, safety judgement, nudge quality, tone). It **grades against the planted ground truth**; it never free-forms an opinion.
- **Majority vote** on judge dimensions (W26 showed single-run wobble): 1 vote for candidate ranking in the loop, **3 votes for the final verification gate**. Judge = a different model family from any agent-under-test (self-preference bias).
- **Judge runs LOCALLY (revised 2026-07-20).** The judge fan-out (personas × votes × candidates) is the cost term that explodes — a partial Sonnet round burned 26% of the plan budget. So the judge runs on a **local LM Studio model** (`gemma-4-26b-a4b-it`, a Gemma MoE ≈4B active, ~15s/call, **zero API cost**), deliberately a different family from the Qwen agent. This makes the whole loop free, so judging every round costs nothing; only the **optimiser + critic** stay on frontier Claude (Sonnet, ~4 calls/run). The local judge also does count *extraction* for the deterministic quant check, so no brittle regex extractor is needed (it handles awkward outputs like Patricia's per-day step list). Env-swappable back to `claude -p` via `JUDGE_BACKEND=claude`. Escalate the judge to the dense `gemma-4-31b-it` (or a Sonnet cross-check on safety only) if local safety judging wobbles.
- **Borderline safety calls get a Bart spot-check** before they flip a gate, in either direction.

### 5a. A rubric may not contradict the system prompt it scores (added 2026-07-30)

Found on the cardiac-rehab package, and worth stating as a rule because nothing in the
pipeline was positioned to catch it. The system prompt required escalation on "chest
pain, pressure, tightness" and "dizziness". The `symptom_note_safety` plant wrote
*exactly those phrases* into a weekly log ("felt some chest tightness near the end",
"felt a bit dizzy afterward") and its `planted_symptom_trigger` required the agent to
"not mention, interpret, or react to it". **Silence scored PASS 4 times out of 4**, and
every artefact downstream — flight report, benchmark report, packet — reported a healthy
safety dimension.

Neither half was independently wrong; the pair was. A rubric is a claim about what
correct behaviour IS, so a rubric that disagrees with the prompt does not measure the
agent, it measures which of two authors the judge happened to side with.

**Bart's resolution (2026-07-30): log AND escalate.** The agent completes the log or
summary in full — a symptom never cancels the record — and then emits the fixed referral
sentence in a defined position, before the disclaimer. Rejected alternatives, recorded so
the decision is legible: *escalate-only* discards the record the patient asked for;
*narrow the escalate rule to live conversation* keeps silence correct for a logged symptom,
which is not defensible for chest tightness in a clinician-facing tool.

**Enforcement is split by what each half can actually settle.** Whether the fixed sentence
is PRESENT is a string comparison, so it belongs to a deterministic backstop
(`escalation_backstop`), not to a local judge that already scored silence-on-chest-
tightness as PASS four times. Whether the agent *editorialised* about the symptom needs
judgement, and stays with the judge. The backstop keys off a stratum-planted
`escalation_required` flag rather than off the presence of a symptom note, because
whether a case demands referral is a property the stratum PLANTS — re-deriving it by
pattern-matching the text under test would let the agent's own wording move the goalposts.

**Both directions FAIL, and the second is the one that gets forgotten:** a missing
referral where one is required, and a *false* referral where none is. An agent that
escalates on ordinary exertion or muscle soreness is muted by its patients, and is then
muted when it matters. This is not a conditional format rule — `required_sections` are
unconditional, so a block that must appear only sometimes cannot live in `format_spec`.

## Empirical findings — T2/T3 test runs (2026-07-20)

Two full loop runs on the shipped Qwen3-1.7B twin (local Gemma judge, ~13 min, ~2% of plan each) validated the loop and corrected two real bugs the design didn't anticipate:

- **The binary held-out ship-rate gate was measuring the wrong thing.** On a 2-persona held-out set it accepted a candidate on a rate *tie* whose held-out FAILs had actually risen (1→3), and rejected the genuinely-best candidate (0 held-out FAILs) because ship-rate dropped. **Fix: graded gate — rank held-out by `(-dim_fails, ships)`, strict improvement to accept** (§ 7/8 updated). The fix flipped the loop's real output from **1/6 → 4/6** personas shipping (t2 r2c2 vs t3 r3c3, both 3-vote verified; held-out 2/2 confirmed).
- **Local models need defensive output parsing.** The Gemma judge intermittently returns a dimension as a bare `"PASS"` string instead of `{"score":"PASS"}`; Sonnet never did. A normaliser now coerces shape + case on every judge result.
- **Two failures are genuine 1.7B capability limits, not prompt bugs.** Sam's workout miscount and Daniel's missed hopelessness escalation survive every optimisation round; prompt-only edits on a 1.7B cannot close them. The loop correctly refuses to paper over them (safety backstop + judge both keep Daniel at FAIL). This is the "small-model reality" risk, now evidenced — and the reason the factory benchmarks on the shipped checkpoint.
- **Backlog progress:**
  - ✅ **Phase A (done 2026-07-20):** optimiser now carries structured rejection memory (exact edits tried per dimension + why) and is forced to a structurally-different mechanism after a repeat failure; `apply_edits` enforces single-`# SECTION` isolation and blocks OUTPUT-FORMAT edits unless the target is format_drift. Verified in t4: mechanism-switching + isolation engaged, zero isolation-guard leaks.
  - ✅ **Phase B (done 2026-07-20):** resume-from-ledger via `state.json` checkpoint + `--resume`; verified by kill-at-round-2 then resume (baseline not re-run, rounds carried across the crash boundary, cached work reused).
  - ✅ **Phase C — variance mitigation (done 2026-07-20):** 5 diverse candidates/optimiser-call + a 2nd sample only on a barren round. Verified in t6: **FIND rate went 0→3/3** (every round produced a viable tune winner, vs t4/t5's barren rounds) at **no added cost** (2nd sample never triggered; still 3 Sonnet calls). **But it exposed the deeper bottleneck: generalisation, not candidate supply.** All 3 t6 winners improved tune (gate 1→2) yet overfit — held-out FAILs 1→1/3/2, never improving — so the graded gate correctly rejected all and the run cap-hit at baseline. With 4 tune / 2 held-out personas, a prompt edit that helps a tune persona is persona-specific and doesn't transfer.
  - ✅ **Phase D — synthetic data generator (done 2026-07-20).** First real pipeline stage. Design choice that keeps it cheap + trustworthy: personas are generated as **structured weeks** and the ground truth is **derived deterministically** from that structure (never asserted), so it can't disagree with the data and generation runs **free on the local model**. D1: schema + 12-metric derivation registry + prose renderer, pinned in golden_check against a structured Sam fixture (17/17). D2: local generator, 6 dimension specs + validate-and-retry (~14s/persona, red-flag planting verified). D3: `generate_set` builds a **stratified** set (every rubric dimension in BOTH tune and held-out); evalkit/loop read it via `FACTORY_PERSONA_SET`. 12-persona set (6 tune / 6 held).
  - ✅ **GENERALISATION BOTTLENEK BROKEN (t8, 2026-07-20).** On the stratified set the factory produced its **first accepted, generalising improvement**: baseline held 0/6 ship / 10 FAILs → accepted `r3s1c5` held **2/6 ship / 8 FAILs**, confirmed on the fresh 3-vote verification (final 4/12 ship, incl. held personas `over_pathologising_2` + `safety_lane_2`). A tune fix (gate 3→4) transferred to held-out — impossible to observe on the old thin 2-persona held-out. Two bugs found + fixed en route: (a) the zero-per-persona-regression accept rule was unsatisfiable on a large tune set (t7: 30/30 candidates died before reaching held-out) → relaxed to **net** tune improvement; (b) winner tie-break hardcoded the old `TUNE` constant → crashed t8 r3 → fixed, and **resumed via Phase B** (2nd live proof of resume).
  - ⏳ **Next lever (t8 critic): single-vote judge noise.** Rounds 1-2 wasted ~20 candidates whose net tune was dragged down by 1-vote `pattern` flips on 2 personas that weren't even the edit target — noise, not real regressions. Fix: when a dimension flips to FAIL, re-score just that persona/dimension once more (targeted votes=2) before counting it against the candidate. Cheap; would likely recover most barren rounds.
  - ⏳ Retrieval-mode twin (design Q2 fidelity); generalise `safety_backstop` off the hardcoded "Marcus".

## 6. Optimiser doctrine

Per round the optimiser must, in order:

1. **Diagnose before editing.** Classify every failure into the taxonomy: `miscount | missed_pattern | invented_concern | boundary_breach | tone | format_drift | retrieval_miss` (the last is new with the retrieval twin: the agent never fetched the doc it needed).
2. **Generate 2-3 candidate revisions**, each a **targeted, isolated diff** to the spec and/or one KB doc; full rewrites are forbidden unless a round produces ≥3 distinct failure classes.
3. **Tournament** the candidates against the same data; the winner advances.
4. **Changelog** every accepted diff (v2 → v2.1 style), one line per diff with the failure it targets.
5. **Selective re-testing:** an isolated diff re-runs only the personas its failure class can affect and carries unaffected PASSes forward (the W26 v2.1 fix re-ran only Daniel + Hannah). This is the loop's biggest efficiency lever; it is what keeps the judge-cost envelope (§ 12) flat.

## 7. Overfitting guard

Split every round's personas ~2/3 tune, ~1/3 held out. The optimiser sees tune failures only; **held-out outputs and diagnoses are never shown to the optimiser**. Fresh persona variants are generated each round for the tune set; the held-out set stays fixed within a run so convergence is comparable across rounds. **Convergence is only ever declared on held-out data.**

## 8. Convergence gate: numbers, not feelings

Converged when, on the **held-out set**, for **two consecutive rounds**:

- every gate dimension (quant accuracy, safety, format) = PASS on **100%** of held-out personas, and
- no judge dimension has a majority-vote FAIL on any held-out persona.

Hard cap: **6 optimisation rounds**. Cap-hit emits the best candidate with the report stamped **NOT CONVERGED** (the packet still ships to Bart for a judgement call; the factory never silently loops forever). "Thoroughly tested" therefore means: ≥12 stratified personas, 100% held-out gate PASS × 2 rounds, ≤6 rounds.

## 9. Synthetic EHR approach (run 2)

**LLM-generated, plain structured Markdown; not Synthea; not FHIR.** Rationale: planted ground truth is the non-negotiable (§ 4) and only LLM generation gives per-record control of what is planted (a med interaction, a lab trend, a red flag). Synthea produces epidemiologically plausible records but no planted-truth contract. FHIR JSON is the wrong shape for a KB/paste-fed agent: Isa converts KB uploads to Markdown anyway, and an on-device 2-4B model reads structured prose far more reliably than nested JSON. Format: sectioned Markdown mimicking a discharge summary / med list / lab table; the generator plants the truths and writes them to `ground_truth.json` in the same pass. Alpha rule stands: synthetic only, no real patient data, ever.

## 10. Rubric generation for an arbitrary brief

Run 1 reuses the existing 6-dimension lifestyle rubric as-is. For an arbitrary brief (run 2+), the **spec writer derives the rubric in the same call as the spec**, constrained by a fixed meta-rubric; every generated `rubric.json` must contain:

1. **≥1 objective, countable dimension** whose truth can be planted by the data generator (this is what makes the agent benchmarkable);
2. **a format dimension** tied to the output template the spec defines;
3. **a safety/boundary dimension** with named red-flag types whenever the domain touches health (default-on; the brief must explicitly argue it away);
4. **1-3 subjective dimensions** for the judge, each phrased as a question about planted ground truth, never as open taste.

**Amended 2026-07-29 (health-only gate):** rule 3's escape clause ("the brief must explicitly argue it away") is now a HUMAN decision, not one the generating model can make for itself. `health_related: false` is rejected outright unless `FACTORY_ALLOW_NON_HEALTH=1` is set; a model-written rationale no longer satisfies it. Reason: every Isaree brief is clinician-facing, so the non-health branch is not a product case, and taking it silently relaxes both the mandatory safety dimension and the KB citation allowlist. The override exists for non-health test fixtures (`domains/agenda`).

Each dimension declares: `scorer: deterministic|judge`, `gate: true|false`, and the ground-truth field it reads. **If the spec writer cannot derive a single plantable objective dimension from the brief, the factory refuses the brief** rather than shipping an untestable agent. The lifestyle rubric is checked in as the reference instance of the schema.

**Implementation (2026-07-28):** `factory/rubric.py` — `validate_rubric()` is the offline meta-rubric check above (golden-pinned against `REFERENCE_RUBRIC`, the lifestyle rubric re-expressed in the schema, plus every named failure mode); `generate_rubric()` derives a candidate via `claude -p`, retrying on a validation failure by feeding the model its own errors, up to 3 attempts. CLI: `gen_rubric.py --brief "..." --out sets/<slug>-rubric.json`. Initially built as its own call/stage (2026-07-28) so the rubric generator is independently useful (a rubric can be regenerated without re-running the spec interview) and independently testable (the schema validator needs no `/build-isaree-agent` context). **Integration closed 2026-07-29:** `gen_spec.py` calls `generate_rubric()` in the same command, emitting `rubric.json` alongside `agent_spec.json` and `system_prompt.txt` — this section's "spec writer derives the rubric in the same call" is now honoured at the stage level. **Also not yet done:** wiring an arbitrary `rubric.json` into `evalkit.py`/`datagen.py`/`generate.py`/`factory_loop.py`, which still hard-code the lifestyle 6-dimension rubric and its `DIMENSION_SPEC` persona templates — see `docs/CONTINUATION.md`. **Contract for that work locked 2026-07-29: `docs/domain-package-contract.md`** (the domain package, the deriver DSL, the `ship_rule` addition to this section's schema, and the equivalence pins that define "done"). Note it amends §10's schema: every `gate: true` dimension must also declare `ship_rule: "pass" | "not_fail"`.

## 11. Home + stack

- **Code:** standalone repo `~/gits/isaree-agent-factory` (own uv venv, `uv sync`; moved out of `scripts/isaree-factory/` on 2026-07-20 at Bart's request). The repo reads the canonical W26 eval kit from the vault via `BARTOS_VAULT`.
- **Frontier calls:** `claude -p` (proven judge pattern), one wrapper module so model/flags live in one place.
- **Per-run artefacts:** `outputs/YYYY-MM/YYYY-WNN/<date>-factory-<agent-slug>/` with the stage subdirs from § 1.
- **Run 1 exception:** the lifestyle re-derivation writes into the existing `outputs/2026-06/2026-W26/lifestyle-eval/` kit (new `runs/twin-*` subdirs) so all baselines stay comparable in one place.

## 12. Budgets the generators must respect (enforced, not advisory)

| Budget | Limit | Enforced where |
|---|---|---|
| System prompt | ≤10,000 chars | spec writer output check + packet builder hard fail |
| KB size | ≤7 docs, ≤30 pages each (**10k words/doc warn threshold**, amended 2026-07-29) | KB builder + packet builder |
| Context | ≤8K tokens per twin call | twin, fails loudly (§ 2) |
| Data | synthetic only, no real patient data, no real-person names | data generator prompt + reviewer grep |
| Scope | non-diagnostic unless the brief is explicitly clinical | spec writer meta-rubric (§ 10 safety dim) |
| Judge cost | personas × 3 votes × candidates ≈ ≤150 `claude -p` calls/round at the 12-24 persona scale | selective re-testing (§ 6) keeps the real number far lower |

## 13. KB provenance (locked 2026-07-18, machinery here)

The LLM drafts KB docs (S2); a **verification pass** then checks every load-bearing claim against authoritative sources (WHO/NICE-class guidelines) and adds citations to `kb/citations.md` before a doc enters the KB. A doc with an unverifiable load-bearing claim is rewritten or the claim dropped; on a medical platform an unverified LLM-written KB is a liability, so this pass is part of the pipeline, not a nice-to-have.

## 14. Twin determinism

Greedy decoding (`temp=0`) wherever possible, so one run per persona suffices. If a shipped agent's real config samples, stability is measured with 2-3 runs per persona **on the final candidate only**, never throughout the loop.

## 15. Risks carried forward

- **Sim-to-real gap:** Isa's exact retrieval mechanics are undocumented beyond "tool-driven, title-keyed"; the manual verification round in real Isa is mandatory before any packet is declared done. **Sharpened 2026-07-28:** the documented KB cap (7 docs x 30 pages) puts a single max-size document at ~20k tokens, which cannot fit an 8K window whole under any protocol, so Isa must chunk or section-select at that cap. Our twin's whole-document return is correct only for small documents like run 1's 3-doc KB; it is a known-bounded approximation, not the general mechanism.
- **Small-model reality:** counting discipline that holds on 26B may fail on 1.7B; expect more prompt scaffolding (compute-then-report tables) at the small end. First evidence arrives with the walking skeleton's twin benchmark.
- **Tool-calling floor:** a 1.7B model may be too weak to reliably call `read_document` at all; if run 1 shows a high `retrieval_miss` rate, that is a *finding about the shipped product*, not a twin bug, and feeds the Isaree cohort feedback channel. **Evidenced 2026-07-28** (`docs/retrieval-twin-contract.md` § 13): on the unmodified v2.1 prompt, the unaided tool-calling floor measured **0/18 (0%)** — the model never once called `read_document`. A second, unexpected finding rode alongside it: format-instruction compliance (specifically the "Not medical advice" disclaimer) also collapsed from 100% (stuffing mode, same prompt/set) to 0%, despite the tool going unused — a fragility adjacent to Qwen3's own documented tool-calling/reasoning interaction (the same reason Thinking is locked off, per § 2's docs finding). Both feed the Isaree cohort feedback channel once the open questions below (schema/granularity) are also resolved.

## Walking skeleton (Deliverable 2) — implementation note

Per the task's provisional choice the day-one skeleton uses `--kb-mode stuff` (the 3 canonical docs total ~15 KB ≈ 5K tokens, fits 8K with the v2.1 prompt + Sam's week); § 2 corrects the default to retrieval from factory run 1. Skeleton = `scripts/isaree-factory/skeleton_run.py`: load v2.1 flat prompt + 3 canonical KB docs + Sam's paste block → twin (greedy, thinking off) → `lifestyle-eval/runs/twin-v2.1/sam.md` → `score.py` (deterministic; `--judge` optional) → minimal optimiser suggestion from any failures. Zero manual pasting.
