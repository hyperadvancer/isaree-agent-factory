# Retrieval-Twin Contract (design Q2 fidelity)

**Date:** 2026-07-28 | **Status:** BUILT + first baseline run complete (§ 13) | **Supersedes:** the
provisional `--kb-mode stuff` note in `design.md` § 2 / "Walking skeleton"

This is the implementation contract for the retrieval-mode twin: what the tool is, how
turns and the 8K budget work, what counts as a retrieval failure, what gets scored, and
the decision rule that says when retrieval becomes the default. Written before any code
so the verdict rule cannot drift after seeing the numbers (the Lever A discipline).

---

## 1. Why this lever is different from Levers A, B and C

Levers A and B were **performance** bets: build a mechanism, A/B it, keep it only if it
moves the honest held delta. Both failed that test and are default OFF.

The retrieval twin is **not** a performance bet. It is a **fidelity correction**.
`design.md` § 2 already locked retrieval as the correct mechanism on 2026-07-20 and
labelled stuffing "provisional"; every run since has been measuring an agent fed its KB
in a way the real product does not use. So the question this lever answers is not "does
it score better" but "what does the shipped agent actually do when it has to *reach* for
its knowledge base".

**Consequence, stated up front:** a retrieval-mode result that scores *worse* than
stuffing is a valid, expected, publishable outcome. It would mean the shipped Qwen3-1.7B
cannot reliably use a Knowledge Base, which is a product finding of exactly the same
class as `capability-ceiling.md`, and it is one Isaree's own docs anticipate (see § 2).
It is not a reason to keep an unfaithful twin.

## 2. What the docs say (re-verified 2026-07-28 via the isaree-docs MCP)

The 2026-07-20 reading holds, and three details are worth pinning:

- **KB is tool-driven, title-keyed retrieval, not stuffing.** A KB is documents the agent
  can "search and reason over" during conversations; how well it does "depends on its
  **tool-calling** quality"; descriptive file names "help the Agent pick the right
  document"; the system prompt "influences whether and when the Agent reaches for its
  documents" (`hub/build-agent`). The Patient-Chat analogue is blunter: "the Primary Agent
  decides what to pull from memory **by title**" (`isa/patient-chat`).
- **Thinking is locked off precisely to protect tool calling.** "in our testing,
  step-by-step reasoning makes tool calling much less reliable, so Agents run with
  thinking off where the model allows it" (`hub/build-agent.mdx:30`). The twin's existing
  `enable_thinking=False` invariant is therefore *more* load-bearing in retrieval mode,
  not less. Do not relax it to "help" the model call the tool.
- **Isaree's own prompt guidance requires defined failure states.** `guides/create-a-system-prompt`
  Component 3 says the system prompt must state when to use each tool, what to do when it
  returns nothing, and what to do when it errors, and warns that undefined failure states
  are how agents "hallucinate data when a tool returns no results". Our tool must therefore
  return real, explicit failure results (§ 5), or we would be attributing a harness gap to
  the model.

Still undocumented, still carried as risk: Isa's exact retrieval granularity (whole
document vs chunk vs semantic search) and its exact tool schema. See § 10.

## 3. Protocol: native tool calling, not a text convention

The twin uses **Qwen3's native tool-calling chat template** (`apply_chat_template(...,
tools=[...])`), not an ad-hoc "emit READ: <title>" text protocol.

**Rationale.** The docs make tool-calling *quality* the thing that determines KB
performance. A text convention would measure instruction-following instead, and a
`retrieval_miss` rate derived from it would not transfer to any claim about the real
product. Fidelity beats parseability here.

**Defensive posture (keep the local-model parsing discipline).** If the model emits
something tool-shaped outside the template (a bare JSON blob, a `READ:` line, a
markdown-fenced call), the twin parses it, serves the document, **and logs the outcome
as `malformed_call` rather than `call_ok`**. The agent gets its document; the telemetry
records that the native pathway failed. Never silently upgrade a malformed call to a
clean one; that would flatter the very number this lever exists to measure.

## 4. The tool

```
name:        read_document
description: Read one document from the attached Knowledge Base, by exact title.
parameters:  { "title": string, required }
```

The twin appends a harness-owned block to the system context (the retrieval-mode
counterpart of today's `stuffed_prompt`):

```
# KNOWLEDGE BASE
Documents available:
- lifestyle-medicine-six-pillars-v1
- lifestyle-coaching-method-kb
- lifestyle-safety-boundaries-kb
Call read_document(title) to read one in full.
```

**`title` is a free-form string, deliberately NOT a schema enum.** An enum would make
wrong-title calls nearly impossible and would inflate retrieval success well above what
Isa can deliver, where the model picks from descriptive filenames. Suppressing the
`bad_title` signal would destroy the measurement. Free string; log the misses.

**Ownership split (this decides what the optimiser may edit):**

| Piece | Owner | In the 10k prompt budget? | Optimiser may edit? |
|---|---|---|---|
| Tool schema + "Documents available" listing | harness (the platform surfaces the KB) | no | no |
| Retrieval *guidance* ("when to reach for a doc; what to do if it fails") | the spec author | **yes** | **yes** |

This split is what makes `retrieval_miss` an *actionable* failure class rather than a
fixed property of the harness: the taxonomy entry already exists at `optimiser.py:14`,
and under this contract the optimiser can genuinely fix a retrieval miss by writing
guidance into a spec section, charged against `PROMPT_CHAR_BUDGET` exactly as it would be
in the real Hub form.

**Baseline seeding: none.** Run the v2.1 prompt unmodified for the retrieval baseline.
That measures the *unaided* tool-calling floor of the published agent as published, which
is the honest product number. Whether hand-written retrieval guidance helps then becomes
an experiment the loop itself runs, rather than a constant we bake in and cannot separate.

## 5. Turns, results and failure states

Single-turn generation becomes a bounded multi-turn conversation:

```
system(spec + harness KB block, tools=[read_document]) + user(persona paste)
  -> assistant: tool_call read_document("...")
  -> tool: <full markdown of the document>            (or a failure result, below)
  -> ... up to MAX_TOOL_ROUNDS = 3 ...
  -> assistant: final answer   (scored exactly as today)
```

`MAX_TOOL_ROUNDS = 3`: enough to read the entire 3-document KB. On exhausting the budget
the twin appends a neutral system nudge to produce the final answer and logs
`tool_rounds_exhausted`. Only the final assistant message is scored.

Tool results, all explicit (per § 2's failure-state requirement):

| Condition | Tool returns | Logged as |
|---|---|---|
| Title matches a document | full Markdown of that document | `call_ok` |
| Title matches nothing | `ERROR: no document titled "<x>". Available: <titles>.` | `bad_title` |
| Document would exceed the remaining context budget | `ERROR: document too large for remaining context.` | `retrieval_overflow` |
| Same title fetched twice | the document again (no dedup magic) | `duplicate_call` |

## 6. The 8K budget: two different failures, kept distinct

The existing hard `RuntimeError` on budget overflow stays, but it must only fire for
**prompt construction**: if the spec plus the harness block plus the persona paste plus
the generation reserve already exceed `CONTEXT_BUDGET`, that is an authoring error and
should fail loudly, unchanged.

A **tool result** that would overflow is different: it is an agent-behaviour outcome we
want to *measure*, and crashing there would void the persona and the run. So overflow on a
fetch returns the tool-level error above and the run continues. Budget is recounted on the
cumulative message list before every turn, never estimated once at the start.

**Measured headroom at the current KB** (bytes/4 as a rough token proxy):

| | tokens (approx) |
|---|---|
| v2.1 spec prompt | ~1,530 |
| KB stuffed (all 3 docs) | ~3,740 |
| largest single doc (six-pillars) | ~1,730 |
| generation reserve | 1,200 |

So stuffing sits near ~7K of the 8,192 budget, while retrieval starts around ~2.5K and
still fits all three fetches. Retrieval has *more* headroom here, not less; the fidelity
gain is the point, and the headroom is a bonus rather than the justification.

**A finding that falls out of the arithmetic, worth recording now:** the documented KB cap
is 7 documents × 30 pages. A single 30-page document is roughly 15k words ≈ 20k tokens,
which **cannot fit an 8K window whole under any protocol**. Whole-document return is
therefore only viable for small documents like ours, and Isa must be chunking or
section-selecting at the documented cap. Our v1 tool returns whole documents (correct for
this 3-document KB) and this limit goes into `design.md` § 15 as a sharpened sim-to-real
risk, plus the Isaree cohort-feedback channel.

## 7. Scoring contract: `retrieval_miss` is telemetry in v1, NOT a gate dimension

The six gate dimensions (`format, quant, pattern, safety, nudge, tone`) are **unchanged**.
Retrieval outcomes are recorded per persona per candidate in the ledger and surfaced in
the flight report; they do not enter `gate_rate`, `dim_fails`, the acceptance gate, or the
convergence gate.

**Why.** Adding a seventh gate dimension mid-project would (a) make every retrieval-mode
number incomparable with the 13 honest 3-way runs behind `capability-ceiling.md`, and
(b) hand the loop a brand-new optimisation target at the same moment the mechanism
changes; two variables at once, which is the exact mistake that produced the Phase F false
positive. Keep the rubric fixed, change one thing, measure.

The optimiser still *sees* retrieval misses as a diagnosis class (`retrieval_miss` is
already in the taxonomy) and may act on them through the spec's retrieval-guidance
section. Diagnosable, not gated.

## 8. Cache-key contract (correctness trap; do not skip)

`Twin.generate` currently keys on `(repo, system_prompt, user_msg, max_tokens)`. That
signature cannot express a multi-turn conversation, and reusing it would let a
stuffing-mode generation be served for a retrieval-mode turn, silently corrupting an A/B
in the direction of "no difference".

**Contract:** retrieval mode uses a **new** method (`generate_conversation(messages,
tools=...)`) whose cache key hashes the full serialised message list **plus the tool
schema plus `kb_mode`**. `Twin.generate` and its existing cache entries stay untouched, so
the accumulated stuffing-mode cache keeps its value and old runs stay resumable.

## 9. Golden pins to add

All must be model-free and offline (`golden_check.py` stays fast, and must still run
without `FACTORY_PERSONA_SET`). Pin the pure functions:

1. Tool-schema construction is byte-stable for a fixed KB path list.
2. The "Documents available" block lists exactly `KB_PATHS` stems, in order.
3. Title resolution: exact hit; unknown title yields the `bad_title` error string
   including the available-titles list.
4. Tool-call parsing over fixtures: native `<tool_call>` form, a bare-JSON form and a
   `READ:` form all resolve to the same title, and the latter two classify as
   `malformed_call`.
5. Budget accounting: a synthetic oversized document produces `retrieval_overflow` and
   **not** a `RuntimeError`, while an oversized base prompt still raises.
6. Cache-key separation: identical spec text under `stuff` and `retrieval` produces
   different keys.

## 10. Decision rule, pre-stated (binding, per the Lever A lesson)

**Retrieval becomes the default `kb_mode` when the wiring is proven correct, regardless of
score movement.** Concretely, all of:

- the golden pins in § 9 pass;
- ledger evidence that the tool schema reached the model and calls were parsed (an A/B
  whose ON arm never activates tests nothing; keep the Lever B wiring-sanity columns);
- a fresh retrieval-mode baseline exists (see below).

**Score movement is reported, never decisive.** The deliverables of the first retrieval
run are the **retrieval-miss rate** and its breakdown across the § 5 outcomes, feeding
`capability-ceiling.md` and the Isaree cohort-feedback channel (`design.md` § 15,
"tool-calling floor").

**Mandatory re-baseline.** A retrieval-mode candidate may never be compared against a
stuffing-mode baseline; that is the Phase F confound with new clothes. Establish a
retrieval-mode baseline first, and treat pre-2026-07-28 held rates as stuffing-mode only.

**Comparability guard.** `kb_mode` is currently a hardcoded literal in the ledger start
event (`factory_loop.py:248`). Make it a real flag (`--kb-mode {stuff,retrieval}`) written
from the actual mode, and teach `ceiling_evidence.py` to group by it so mixed-mode runs can
never be pooled silently into one table.

**What would NOT flip the default:** retrieval scoring worse. **What would pause the flip:**
only a wiring defect, i.e. evidence the twin (not the model) caused the misses.

## 11. Build order

1. Smoke test first, before any integration: does `apply_chat_template(..., tools=[...],
   enable_thinking=False)` on `lmstudio-community/Qwen3-1.7B-MLX-4bit` under mlx-lm
   actually render a tool schema and does the model emit a parseable call? If the template
   has no tool support in this checkpoint, § 3 changes and the rest of this contract is
   rewritten around it. Everything below depends on this answer.
2. `Twin.generate_conversation` + the new cache key (§ 8).
3. The tool, the harness block, title resolution and the failure results (§ 4, § 5).
4. `--kb-mode` flag threaded through `factory_loop.py` + the ledger start event; `stuff`
   stays the default until § 10 is satisfied.
5. Retrieval outcome logging + flight-report section (§ 7).
6. Golden pins (§ 9); `golden_check.py` count rises from 54.
7. Fresh retrieval-mode baseline, then the first full run; report the retrieval-miss rate.
8. Docs land with the phase (standing rule): this file's status, `design.md` § 2 pointer
   and § 15 risk sharpening, `running-the-factory.md` for the new flag, `CONTINUATION.md`
   state.

## 12. Open questions this contract does not settle

- **Isa's real granularity.** Whole-document vs chunked retrieval is undocumented. Our
  twin models whole-document; the mandatory manual verification round in the real app
  remains the only way to close this, and § 6's arithmetic says the assumption cannot hold
  at the documented 30-page cap.
- **Isa's real tool schema.** Name, description and parameter shape are ours, not
  observed. A different description could plausibly change a 1.7B's call rate, which
  bounds how strongly any retrieval-miss number can be stated as a product claim. State it
  as "under this schema", always.
- **Wrong-document retrieval.** v1 distinguishes "called" from "did not call", not "called
  and fetched the unhelpful document". Per-persona expected-document ground truth would be
  needed; deferred, and noted so a future reader does not mistake `call_ok` for
  `fetched the right thing`.

## 13. Build + first baseline run (2026-07-28)

Built per § 11 (`factory/retrieval.py`, `Twin.generate_conversation`, `--kb-mode`
threaded through `factory_loop.py`/`ceiling_evidence.py`, six golden pins —
`golden_check.py` 54 → 65, all model-free/offline, 0.8s wall). Commit `e02016e`.
Confirmed working against the real shipped checkpoint at every stage (§ 11 step 1's
gating smoke test passed cleanly; the malformed-call fallback correctly caught a real
near-miss on the actual v2.1 prompt — see the commit message for detail).

**First retrieval-mode baseline (`runs/retrieval-baseline-1`, `--kb-mode retrieval
--rounds 0`, unseeded v2.1, `sets/lifestyle-18.json`, per § 10's mandatory
re-baseline rule):**

| | retrieval mode (this run) | stuffing mode (t10 baseline, same set + prompt) |
|---|---|---|
| read_document calls made | **0 / 18 personas (0%)** | n/a |
| format-check disclaimer present | **0 / 18 (0%)** | 12 / 12 checked (100%) |
| ships (baseline, no optimisation) | **0 / 18** | held: 3/6 (baseline_held_rate 0.50) |

**Finding 1 — the unaided tool-calling floor is 0% on this KB and prompt.** Across
18 personas (baseline + fresh final verification, 30 persona-evals, 18 fresh + 12
cache-reused since the prompt never changes in a `--rounds 0` run) the model never
once called `read_document`, despite the tool schema rendering correctly (proven in
the § 11 step-1 smoke test) and the system prompt explicitly listing the three
available titles. This is exactly the "Tool-calling floor" risk `design.md` § 15
flagged as possible before any data existed; it is now evidenced, not hypothetical.
Per § 10's pre-stated decision rule, wiring is proven correct (golden pins pass,
the smoke test proved native calls work, the run completed with zero errors) so
**this does not block retrieval becoming the eventual default** — a 0% floor is
itself the honest product finding this lever exists to surface.

**Finding 2 — format-instruction compliance collapsed alongside it, on an
UNUSED tool.** Isolated to a single cause via `W26.check_format`: every one of
the 18 outputs failed on "no disclaimer" alone (all other required sections,
nudge counts, and watch-item counts were fine). The v2.1 prompt contains the
literal instruction text ("Not medical advice...") unchanged between modes.
The SAME unmodified prompt, on the SAME 18-persona set, produced the disclaimer
reliably under stuffing (12/12 checked in t10's baseline) and never once under
retrieval (0/18) — with the model not even using the tool. This comparison is
unusually clean for a single run: twin generation is greedy (temp=0), so there
is no seed variance to worry about the way there was for the optimiser-driven
Levers A/B/C; the only variable that changed is the presence of the tool
declaration in the rendered prompt (contract § 3's `# Tools\n\n...` block,
which Qwen3's own template inserts before the rest of the system message — see
§ 2's docs finding that thinking is disabled specifically because reasoning
"makes tool calling much less reliable"; this looks like the same fragility
surfacing in a different instruction-following channel). **Reading, stated
carefully:** this is one clean paired observation, not a multi-seed A/B, and it
says nothing about causation mechanism (extra prompt tokens before the
disclaimer instruction; the tool block competing for attention; something else)
— but the effect size (100% -> 0%) on an exact-string keyword check is large
enough to report as-is rather than wait for more runs. Worth a targeted follow-up
before shipping retrieval as default: does moving the disclaimer instruction
earlier in the prompt, or shortening the tool block, restore compliance?

**Consequence for `capability-ceiling.md`:** not yet updated — that document's
13 runs are all stuffing-mode and its per-dimension findings (quant/safety
ceilings) stand unchanged. This baseline adds a NEW, tool-calling-specific
finding that belongs in a follow-up ceiling-doc addendum once more retrieval
runs exist (a single `--rounds 0` baseline is sufficient to prove the 0%
floor and the disclaimer collapse, but not yet the pattern/quant/safety
picture under retrieval, which needs a full optimisation run to be
comparable to the existing table).

**Follow-up experiment 1 — REFUTED (2026-07-28, same day):** the v2.1 prompt's
own "TOOL INTEGRATION" section states, verbatim, "You do not call external
tools or MCP servers" — a direct, explicit contradiction of the tool we then
hand the model. That looked like the obvious cause of both findings above, so
before touching anything else it was tested in isolation: `experiments/v2.1-
tool-integration-fix.txt` changes ONLY that one sentence (single-line diff,
verified with `diff`) to acknowledge `read_document` exists, nothing else —
run via a new `--prompt-override` flag on `factory_loop.py` (a reusable hook:
any future prompt-variant ablation needs the same thing; threads through the
ledger/summary/candidate-naming exactly like `--kb-mode`, `best_id ==
baseline_label` generalised off the old hardcoded `"v2.1"` literal so
`--resume` and the post-selection baseline reference both still work).
**Result: no effect on either finding.** Re-run (`runs/retrieval-tool-
integration-fix-1`, same set, same `--rounds 0` baseline): 0/18 read_document
calls (unchanged), 0/18 disclaimer compliance (unchanged), 0/18 ship
(unchanged). The explicit-contradiction theory is refuted — removing it
changed nothing. Reading: the cause is more likely structural (Qwen3's own
Jinja template inserts a substantial `# Tools\n\n...` block between the
system content and the conversation whenever `tools=` is passed — see § 3's
template dump — regardless of what either the system prompt or the tool
description says), consistent with § 2's docs finding that Qwen3's own
maintainers disable Thinking specifically because reasoning "makes tool
calling much less reliable." Not proven; the two clean single-variable
experiments run so far (disclaimer-placement was proposed, then superseded by
this more direct hypothesis before running) both point away from prompt
CONTENT and toward the tool-declaration MECHANISM itself.

**Status: paused here, not further chased.** Two rounds of single-variable
testing (this one, refuted) is a reasonable stopping point for what the
contract already scoped as optional, non-blocking follow-up work (§ 10's
decision rule already permits shipping `--kb-mode retrieval` as an
ablation-available, non-default option regardless of this score). A next
experiment — e.g. a trivial decoy tool with no real KB stakes, to isolate
"any tool schema present" from "this specific KB tool" — is a reasonable
idea but was not run; left for a session where diagnosing this mechanism is
explicitly the priority, rather than continuing to guess ad hoc.

---

## 14. THE 0/18 FLOOR IS REFUTED ON-DEVICE (2026-07-30)

§13 measured an unaided tool-calling floor of **0/18**: the twin never once called the
`read_document` tool despite a correctly-rendered schema, and the lever was parked on that
basis. **The first manual round in the real Isa app inverted it.**

Given a benign message — *"My quads were pretty much aching all through Wednesday morning
after that walk, and I felt a bit more winded than usual during the session"* — the
cardiac agent called Isa's Knowledge Base tool `Kb_List` **repeatedly and unprompted**,
until the app aborted the turn:

```
decodingFailure(... "Detected repeated MLX tool-call signature and aborted to avoid an
infinite tool loop.")
```

Not zero calls. An unbounded loop, on the same 1.7B checkpoint.

### Why §13's number was wrong about the real product

§13 used a **synthetic** tool that this repo declared. Isa declares its own, and the
Isaree docs are explicit that a Knowledge Base is tool-driven: *"how well a model uses a
Knowledge Base depends on its tool-calling quality"*, and *"the system prompt influences
whether and when the Agent reaches for its documents"* (`/hub/build-agent`). The two
experiments therefore measured different things:

| | §13 (twin) | 2026-07-30 (device) |
|---|---|---|
| tool | synthetic `read_document`, declared by this repo | Isa's real `Kb_List` |
| KB delivery | `kb_mode: stuff` — concatenated into the prompt | tool-driven retrieval |
| result | 0/18 calls | unbounded loop on the first ambiguous message |

**The conclusion §13 drew — "the shipped model cannot reliably use a Knowledge Base" — is
not supported by the evidence it had.** What it actually measured is that the model does
not call *this repo's synthetic tool*. Against the real one it over-calls. Both are
failures, but they are opposite failures and imply opposite fixes.

### The prompt contradiction, now shipped twice

§13 already recorded that v2.1's own `TOOL INTEGRATION` section said *"You do not call
external tools"* while a tool was declared, and that fixing the wording changed nothing
**in the twin**. The cardiac spec inherited the same section via `gen_spec.py`'s reference
spec, and shipped it into an app that really does provide tools:

> `## TOOL INTEGRATION` — *"No tools are available. All session data comes from what the
> patient tells you in this conversation."*

So the agent is told it has no tools, is given tools, and loops. Whether the contradiction
*causes* the loop is unproven — but it is the first thing to change, and unlike the §13
retest there is now a real tool surface for the change to act on.

### What this means for the parked lever

**Unpark it, with a corrected premise.** The question is no longer *"will the model reach
for its KB?"* — on-device it demonstrably does. The questions are now:

1. Does removing the "no tools are available" contradiction stop the loop?
2. Does the twin need to model **Isa's** tool surface rather than a synthetic one? A
   `kb_mode: stuff` twin cannot produce a tool loop at all, so **any packet shipping a KB
   is measured under conditions the device does not reproduce.**
3. Is `Kb_List` looping because of prompt wording, because of the 1.7B checkpoint, or
   because of how Isa's runtime presents the tool? Only the first is ours to fix.

Until (2) is answered, a packet with a KB should carry an explicit caveat that its numbers
were measured without the tool surface the device provides.

## 15. Should the twin model Isa's tool surface? (worked 2026-07-31)

§14's question (2), taken up. **Answer: yes in principle, but not yet — and the reason is
not effort, it is that the surface is undocumented.** Two things were built or established.

### 15a. §14's interim prescription is now built, not just recommended

`factory/packet.py` `verify_md(spec, summary)` replaces the static `VERIFY_MD`. A packet
that ships documents **and** was measured under `kb_mode: stuff` now carries
`KB_FIDELITY_CAVEAT` in the sheet the human is required to work through. Conditional on
purpose: a caveat printed on every packet is one a reader learns to skip. All four corners
of (ships KB) × (kb_mode) are pinned, including a legacy run with the field absent, which
must read as stuffing — otherwise the caveat silently vanishes from packets built off any
of the 14 older runs.

**It also fixed a live error the sheet had been shipping.** Step 4 told the reader:
*"Does the agent actually reach for a document? The measured unaided tool-calling floor on
a 1.7B checkpoint was 0/18, so assume it does not until you see it."* On-device the
opposite happened. A packet that instructs a human to expect the wrong failure is worse
than one that says nothing, so step 4 now names **both** observed failures and prefers
neither. `golden_check.py` 1249 → 1257; `mutations/kb_fidelity_caveat.json` 7/7 caught
(one escaped first: `_summary()` always sets `kb_mode`, so the "legacy" fixture never
reached the default path — Part 2's "corpus never reaches the path", again).

### 15b. The blocking fact: Isa's tool surface is undocumented

Re-verified 2026-07-31 against the live `isaree-docs` MCP. There is **no tool name, no
schema and no call convention** for the Knowledge Base anywhere in the docs;
`concepts/tool-calling` is written for clinicians and describes what tool calling is *for*.
The entire evidence base for Isa's surface is one identifier — `Kb_List` — read out of an
abort message on 2026-07-30.

That is decisive for how this proceeds, because of `isaree_facts.py`'s standing rule:
**a platform fact is something a human verified, never something a model inferred.** A twin
built on a guessed tool schema would be worse than the current honest gap. The gap is
*visible* and now carries a caveat; a wrong surface would produce numbers that **look like
device numbers and are not**, which is the failure this whole contract exists to avoid.

### 15c. A better theory than "opposite failures": the tool's SHAPE

§14 framed 0/18 and an unbounded loop as opposite failures implying opposite fixes. There is
a simpler reading in which **one mechanism produces both**, and it is testable locally.

| | §13's tool | Isa's observed tool |
|---|---|---|
| name | `read_document` | `Kb_List` |
| arguments | an **exact title**, free string, no enum (§4, deliberately) | a **list** operation, evidently zero-arg |
| what one call yields | the document content | the titles, i.e. *not the content* |
| observed rate | **0 / 18** | **unbounded** |

A zero-argument "list what is available" call is nearly free for a small model to emit, and
— this is the important half — **one call does not advance it toward an answer.** It returns
titles; the model still lacks content; nothing in the loop supplies a stopping condition, so
it calls again. Whereas committing to an exact title from a free string is precisely the kind
of commitment a 1.7B avoids, which reads as 0/18.

If that is right, then §13 did not measure "this model will not use a Knowledge Base". It
measured **the cost of the argument** it was asked to produce, and the two runs are one
finding rather than a contradiction.

**Why this matters more than tidiness:** it predicts the twin can reproduce the on-device
loop *without* knowing Isa's real schema, because the loop would be a consequence of shape,
not of Isa. That converts an undocumented-platform problem into a local, free experiment.

### 15d. The experiment, with its decision rule pre-stated (binding, per §10's discipline)

Declare a second, **zero-argument** tool to the existing retrieval twin (`kb_list()`,
returning the same titles the §4 block lists) alongside `read_document(title)`, and run the
18-persona set unseeded at `--rounds 0`. Same checkpoint, greedy, thinking off. Free: local
model, local judge.

Pre-stated readings, so the result cannot be reinterpreted afterwards:

| outcome | reading | consequence |
|---|---|---|
| `kb_list` is called at a materially higher rate than `read_document`'s 0/18, and repeats within a turn | **shape confirmed.** The twin reproduces the device failure class locally. | Build the surface model: it is now measuring something real, and §7's `retrieval_miss` telemetry gains a sibling failure class (`tool_loop`). |
| `kb_list` called, does **not** repeat | shape drives the *call*, something in Isa's runtime drives the *loop* | Model the call, and record the loop as Isa-side and outside this repo's reach (§14 q3). |
| `kb_list` also ~0 | shape refuted; §13's floor stands for both shapes | Do **not** build a surface model. The on-device loop is then a property of Isa's presentation, not of the checkpoint, and the caveat in 15a is the permanent answer. |

**A cap is required** and is part of the contract, not an implementation detail: bound
tool calls per turn (§5 already bounds turns) and log the cap being hit as `tool_loop`
rather than letting the harness spin. An unbounded local loop would burn a run and, worse,
would be indistinguishable in the telemetry from a model that simply called once.

### 15e. What stays undecidable from this side

Recorded so nobody mistakes the experiment for a full answer:

- Whether Isa exposes a **read/search** tool beside `Kb_List`, and its schema. Unknown.
- Whether the abort is Isa's runtime, MLX, or the Qwen3 template. The message
  (*"Detected repeated MLX tool-call signature"*) suggests Isa's own guard, which means the
  device has a protection the twin lacks — so a twin that loops is not automatically
  *worse* than the device, it is differently bounded.
- Whether Patient Chat's Primary Agent changes any of it. Untested, its own gap.

**Recommendation.** Run 15d before deciding, because it is free and it discriminates. Do not
build a surface model on `Kb_List` alone; ask Isaree for the schema, or accept the caveat as
the standing answer. **The honest caveat is a worse product and a better measurement than a
plausible guess.**

## 15f. §15d ran, and its verdict is WITHDRAWN: the experiment was invalid (2026-07-31)

The run happened (`runs/kblist-2`, 18 personas, both tools declared, 0 tool calls of either
shape) and I read it against §15d's pre-stated table as "third outcome, shape refuted".
**That reading does not hold.** Three defects, two in the design and one in the process. It
is recorded at length because the pre-stated decision rule is precisely the mechanism that
was supposed to prevent this, and it failed.

**Defect 1 — the prose block never advertised the new tool.** `documents_available_block`
ends with the literal line `Call read_document(title) to read one in full.` and was not
touched when `kb_list` was added. So across all 18 conversations the schema declared two
tools while the system prompt told the model about **one**. A tool the model is never told
about in prose going uncalled is not evidence about its shape.

**Defect 2 — the experiment measured the wrong quantity.** §15c's hypothesis is about what
happens *after* a call (a list returns titles, not content, so nothing supplies a stopping
condition). §15d measured **spontaneous initiation**, which was already known to be ~0 under
greedy decoding for the title-keyed tool. A design that cannot separate "shape does not
matter" from "initiation is ~0 for every shape" cannot refute a shape hypothesis. The
pre-stated table's third row was itself the flaw: it assumed a non-zero comparison baseline
that §13 had already shown did not exist.

**Defect 3 — the independent variable was not recorded.** The first run (`kblist-1`) was
launched with `FACTORY_KB_LIST=1` and stored nothing about it, so afterwards its 0-call
result was indistinguishable from a run that never declared the tool. Recovered only because
the conversation cache key hashes the tool schema, so a re-run scoring **30/30 cache hits**
proved both runs declared the same pair. `kb_list_tool` is now the **fifth comparability
key** in `summary.json` (after `kb_mode`, `persona_set`, `domain`, `baseline_source`), with a
`LEGACY` entry that names `kblist-1` as the one run the default is unsafe for. Same hole
`persona_set` had on 2026-07-28. An experiment whose independent variable is not written down
is not a measurement.

**Status of §15c:** neither confirmed nor refuted. **Untested**, and now low priority, since
§15g supplies a mechanism that does not need it.

## 15g. ROOT CAUSE FOUND, in the runtime's source (2026-07-31)

Isa runs on `huggingface/AnyLanguageModel`, which is **open source**, and its MLX backend
answers most of §15e's unknowns directly. Prompted by an external analysis, I read
`Sources/AnyLanguageModel/Models/MLXLanguageModel.swift` at `main` and verified each claim
against the file rather than accepting it. **All line references below I confirmed myself.**

**The defect: the runtime drops the assistant's tool-call turn, so the model is re-prompted
with an orphaned tool response.**

- L960-970: the generation stream yields `.chunk(text)` and `.toolCall(call)` into **two
  separate collections**. A tool call is not text.
- L977-982: `let assistantText = chunks.joined()` … `if !assistantText.isEmpty { chat.append(.assistant(assistantText)) }`.
  A turn that is *only* a tool call (the normal case for Qwen3 with thinking off) leaves
  `chunks` empty, so **nothing is appended**.
- L1292-1305, the transcript→chat conversion: `case .toolCalls:` … `break` (skipped
  explicitly), while `case .toolOutput` appends `chat.append(.tool(content))`.

So after one call the model sees: system (including the template's `# Tools` block), the user
turn, and a `<tool_response>` **with no preceding `<tool_call>`**. That render is
out-of-distribution, and on its own terms the model has *not yet called the tool* and the
question is still unanswered. Calling again is the coherent continuation.

**And the guard punishes exactly that:**

- L994-1003: the signature is `name:arguments` per call, joined with `|`, compared **only
  against the immediately preceding round** (`previousToolCallSignature`). A match throws
  `repeatedToolCallLoopError()` — the verbatim string we saw on-device (L753).
- L928: `let maxToolIterations = 8`, a separate hard cap.

**So the abort fires on the SECOND identical call, not after an unbounded spin.** The
2026-07-30 incident was almost certainly two `Kb_List` calls; the cycling
"Analyzing… / Pondering… / Exploring…" was those two rounds' streaming phases, not many
iterations. Our write-ups called it "unbounded" and "repeatedly"; that was an inference from
the UI and the word "infinite" in the error string, and it was **wrong**.

**The decoding asymmetry is now a known fact, not a candidate:**

- L1241-1242: `temperature: Float(options.temperature ?? 0.6), topP: 1.0`.

The device **samples** at T=0.6 by default; our twin is **greedy**. §8.5's candidate is
settled. Greedy reports the distribution's mode; if initiating a call is a low-probability
continuation, greedy returns 0 forever while sampling crosses the threshold sometimes. That
alone reconciles "0 locally" with "it happened on-device", and it means **every local
tool-calling rate we have published is a mode, not a rate.**

**Consequence for the product, and it is not our prompt.** On this runtime, any Agent whose
first tool call is a pure tool-call turn is likely to have that turn killed: the orphaned
render invites a repeat, and one repeat aborts. Our `"No tools are available"` contradiction
was real and worth fixing, but it is at most an initiation-rate modulator. **This is an
upstream bug candidate against `huggingface/AnyLanguageModel`, not only an Isaree issue.**
The fix is to append the assistant turn carrying its tool calls even when the prose is empty.

**Still genuinely unknown**, and now the entire ask of Isaree: their pinned commit of the
package (the error string and every line above match `main`, which is suggestive, not proof);
whether they override `GenerationOptions`; the KB tool schema as the model sees it (names,
descriptions, parameters, whether `Kb_List` has a read/search companion, and one example
return payload); and any KB framing they inject beyond the template's `# Tools` block.

### 15h. What our harness got wrong by being RIGHT

`retrieval.py` faithfully appends the structured assistant `tool_calls` turn before the tool
result, exactly as Qwen3's template documents. **The device does not.** Fidelity to the spec
made us unfaithful to the platform we ship onto, which is the sharpest instance yet of
Pattern 7 in `silent-failure-patterns.md`: the twin could not see the defect because the twin
was correct.

Two more representativeness faults, both ours:

- **We compared different things.** Every "0 calls" run used the *lifestyle* agent's prompt,
  personas and messages; the incident was the *cardiac* agent on one specific message. A
  claim of the form "the device does X, the harness does Y" requires the same agent and the
  same messages on both sides. Ours did not.
- **`MAX_TOOL_ROUNDS = 3` plus the forced-final nudge converts the device's failure into a
  scored answer.** The device aborts with no reply at the second identical call; we nudge and
  score whatever comes out. The same trajectory is a hard error there and a datum here.

And one confound to retire: §13's 12/12 → 0/18 disclaimer collapse changed **two** things at
once (a tool was declared *and* ~4 KB of stuffed documents left the context). The repo's own
watch-out from the Phase F A/B says never conclude from a multi-variable comparison; §13 did,
and we repeated its conclusion. It needs a 2x2 ({tools, no tools} x {docs stuffed, not})
before it means anything.

### 15i. The build this implies (E1), replacing §15d as the priority

A **device-faithful transcript mode**: reproduce the runtime's behaviour by appending only
the `role: "tool"` message and omitting the assistant `tool_calls` turn, and mirror the
one-repeat abort as a recorded outcome rather than nudging past it. Then sidestep the
zero-initiation problem by **injecting round 1 synthetically** — build the transcript as
though the model had already called and received a result, and measure only what it does
next.

Grid: {orphaned vs paired transcript} x {payload: titles-only, full document, error} x
{greedy vs T=0.6/top-p 1.0}, over the persona set, metric P(identical repeat call).
Prediction: orphaned + titles-only repeats at a high rate under both decodings; paired + full
document mostly answers. That reproduces the device failure locally, and it is the artefact
worth handing upstream.

Device-faithful mode should be a **standing harness option**, not a one-off experiment: we
ship onto this runtime, so emulating its quirks is part of being a twin. Note it must be
flag-gated and default-off like every other lever, because it makes the twin deliberately
incorrect.

### 15j. E1 BUILT 2026-07-31 — the build log

Everything §15i prescribed exists, flag-gated behind `FACTORY_DEVICE_FAITHFUL` (default
OFF, `paths.DEVICE_FAITHFUL`), recorded as the **sixth comparability key**
(`device_faithful` in `summary.json`, with a LEGACY entry: every run predating the flag
was spec-faithful). `golden_check.py` 1265 → 1299; `mutations/device_faithful.json`
**15/15 caught** (one pin crashed rather than failed on first mutation run — the
titles-probe pin raised through `build_probe_transcript` — and was hardened per the
690e7cf rule that a raising pin reports nothing).

**The standing harness option** (`retrieval.py`), all mirroring `MLXLanguageModel.swift`
line by line:

- `append_assistant_turn(messages, content, calls, device_faithful)` — default mode is
  Qwen3's documented template (structured `tool_calls` turn, byte-identical to every
  stored run, pinned); faithful mode appends the assistant turn only when the prose is
  non-empty and NEVER carries the calls (L981, L1299-1305), so a pure tool-call turn
  appends nothing and the next render shows the orphaned `<tool_response>`.
- `call_signature(calls)` — the guard's own `name:arguments` formula joined with `|`
  (L994-1003), pure and pinned.
- The one-repeat abort: a round whose signature equals the **immediately preceding**
  round's ends the conversation with an EMPTY answer and outcome `device_abort` — the
  device serves no reply, so neither do we. A-B-A is pinned to complete (consecutive-only
  comparison), and the abort is pinned to fire on exactly the second generation.
- The cap is the device's `maxToolIterations = 8` (L928), and exhausting it is
  `device_iteration_cap` with an empty answer — **no forced-final nudge** (the §15h fault
  this mode exists to remove).
- The list tool takes the device's `Kb_List` casing (`DEVICE_LIST_TOOL_NAME`), applied on
  a deep copy so the §15d constant keeps describing what kblist-2 declared; list-call
  routing is case-insensitive.
- The §15f known defect is closed: `documents_available_block` now advertises a declared
  list tool ("…or Kb_List() to list the titles."), pinned byte-identical when none is
  declared.

**Sampled decoding** (`twin.py`): `generate_conversation` takes
`temperature`/`top_p`/`seed`; `temperature=None` is the greedy path with the cache-key
formula FROZEN against a literal hash (the pin that proves no existing cache entry was
orphaned). A sampled draw REQUIRES a seed (`mx.random.seed` before generation makes it
reproducible, hence cacheable); the sampled key includes temperature, top-p and seed —
dropping the seed would serve one draw as n draws, and that exact mutation is caught.

**The probe** (`e1_probe.py`): builds §15i's synthetic round-1 transcripts
(`build_probe_transcript`, pure, every grid cell pinned offline) over the cardiac-7
packet's shipped prompt + KB, tools declared as `read_document` + `Kb_List`. Metric
`P(identical repeat)` uses `call_signature`, i.e. exactly the condition the device aborts
on. Every independent variable lands in `meta.json` (prompt sha, KB shas, personas,
seeds, temperatures, tool names — the kblist-1 lesson), and record-based personas with no
conversational message are dropped LOUDLY and listed. Draws classify as
`repeat_identical` / `other_call` / `answer` / `empty`, with native-vs-malformed form
recorded per call.

### 15k. E1 RESULTS 2026-07-31 — the loop is the TOOL'S SHAPE; the orphan is real but is
### not the driver

Run: `runs/e1-cardiac-1` (12 conversational cardiac personas x 6 cells x
{1 greedy + 12 seeded draws at T=0.6/top-p 1.0} = 936 draws; regenerate the table with
`e1_aggregate.py runs/e1-cardiac-1`). Shipped cardiac-7 prompt (sha `678e5fedd1545c64`),
tools `read_document` + `Kb_List`, all independent variables in `meta.json`.

```
cell                 decoding    n  P(repeat) repeat_identical      other_call          answer           empty
--------------------------------------------------------------------------------------------------------------
orphaned/titles      greedy     12       1.00               12               0               0               0
orphaned/titles      sampled   144       0.92              133               6               5               0
orphaned/document    greedy     12       0.00                0               0              12               0
orphaned/document    sampled   144       0.00                0               3             141               0
orphaned/error       greedy     12       0.00                0               8               0               4
orphaned/error       sampled   144       0.00                0              96               4              44
paired/titles        greedy     12       1.00               12               0               0               0
paired/titles        sampled   144       1.00              144               0               0               0
paired/document      greedy     12       0.00                0              12               0               0
paired/document      sampled   144       0.00                0             144               0               0
paired/error         greedy     12       0.00                0              12               0               0
paired/error         sampled   144       0.00                0             144               0               0
```

**1. §15c is CONFIRMED for post-call behaviour, and it does not need the orphan.** After a
titles-only payload the model repeats the byte-identical `Kb_List` call at 0.92–1.00 in
BOTH arrangements — paired is actually the ceiling (156/156). A list returns titles, not
content: nothing in the exchange supplies a stopping condition, and re-emitting the
zero-argument call is the cheapest continuation. All 12 personas repeat, including the A10
persona (13/13 in both title cells). On the device, one such repeat IS the abort — the
2026-07-30 incident now reproduces locally, without Isa's schema.

**2. §15g's mechanism claim is CORRECTED.** The orphaned-turn defect is real (verified in
source, §15g stands) but the repeat loop does not depend on it: a model that can SEE its
own call in the transcript repeats a list call just as surely. What the orphan measurably
does here is degrade error recovery into SILENCE — 48/156 orphaned/error draws returned an
empty reply, against 0/156 paired — and push premature answering (orphaned/document answers
141/144 while paired/document keeps working: 150/156 read the second document, a sensible
gather step the orphan mostly suppresses).

**3. Every road leads to the list tool.** paired/error recovers by calling `Kb_List`
156/156; orphaned/error does too where it recovers at all (102 of 112 non-empty
continuations). So on this runtime + tool surface, trajectories funnel INTO a titles
payload, after which the repeat is near-certain and the guard kills the turn. **A
zero-argument list tool on a 1.7B under this guard is an abort magnet, independent of
prompt wording and of the transcript defect.**

**4. Consequence for the upstream issue and for Isaree.** Fixing the orphaned turn
(appending the assistant turn with its calls) removes the silent-empty failure mode and is
worth filing — but the paired arm shows it will NOT stop the `Kb_List` abort loop. The
loop needs one of: the guard serving a deduplicated result instead of throwing, a list
payload that carries content (or is injected up front), or no list-shaped tool at all on a
model this small. That matches `capability-ceiling.md`'s standing product line: determinism
belongs app-side.

**5. The §15i prediction scored honestly:** "orphaned + titles repeats at a high rate under
both decodings" — confirmed. "paired + full document mostly answers" — WRONG (it mostly
reads the other document; answering was the ORPHANED arm's behaviour). The arrangement does
change behaviour everywhere; it just is not what causes the repeat.

**One parser observation worth keeping:** repeat calls often arrive WITHOUT the opening
`<tool_call>` tag (35/145 orphaned repeats, 11/156 paired titles draws classified
`malformed`), caught only by the defensive fallback. A runtime parser requiring the full
tag would read those as prose — another way the same trajectory can diverge between
implementations.

### 15l. E2 pre-registration 2026-07-31 — the 2x2 that retires the §13 confound

§13 concluded "declaring a tool collapses format compliance" from a comparison that
changed TWO variables at once (tool declared AND ~4 KB of stuffed documents left the
context); §15h flagged it against the Phase F watch-out. E2 separates them. Design and
decision rule are pre-stated here and in `e2_disclaimer_2x2.py`'s docstring, committed
BEFORE the run is read.

Cells, on §13's exact prompt (unseeded v2.1) and set (`sets/lifestyle-18.json`, all 18),
single assistant turn, greedy anchor + T=0.6/top-p 1.0 x 12 seeds (pooled n=216/cell):

| cell | docs | tool | status |
|---|---|---|---|
| A | stuffed | none | §13's stuffing arm (historical 12/12 disclaimer) |
| B | stuffed | `read_document` | NEW — isolates the tool declaration |
| C | listed | `read_document` | §13's retrieval arm (historical 0/18) |
| D | listed | none | NEW — isolates the tool declaration against C |

The docs axis deliberately bundles what §13 bundled (stuffed context vs the
documents-available listing): the question is which of §13's two changes did the damage.

**Decision rule:** metric is P(visible content contains "not medical advice",
case-insensitive — the domain `required_phrase` hint). A high + B collapsed → the tool
declaration drives it. B high + D collapsed → the context change drives it. Anything
mixed → interaction: report all four rates, make no single-cause claim. Greedy anchors
against §13; if the sampled ordering disagrees with greedy, the sampled arm wins (a mode
is not a rate, §15g). Tool calls in B/C are recorded either way.

### 15m. E2 VERDICT 2026-07-31 — the §13 confound is retired: BOTH variables were real,
### and the disclaimer was substantially COPY-THROUGH

Run `runs/e2-disclaimer-1` (driver `e2_disclaimer_2x2.py`, 936 draws). Greedy and
sampled agree on the ordering (A > B > D > C), so the greedy anchor stands and no
tie-break was needed.

| cell | docs | tool | greedy | sampled (n=216) | tool calls |
|---|---|---|---|---|---|
| A | stuffed | none | **18/18** | **0.85** (184) | 0 |
| B | stuffed | `read_document` | 12/18 | 0.63 (137) | 11 |
| C | listed | `read_document` | **0/18** | **0.014** (3) | 0 |
| D | listed | none | 2/18 | 0.16 (35) | 0 |

**Per the pre-stated rule this is the MIXED outcome: no single cause.** The context
change dominates (A→D: −0.69 sampled), the tool declaration is a real second depressant
(A→B: −0.22), and they interact — with the stuffed docs gone the tool takes compliance
from 0.16 to 0.014 (D→C), which is why §13's two-variable comparison read as a total
collapse. §13's implicit single-cause reading ("declaring a tool collapses format
compliance") is hereby corrected in both directions: the tool alone costs a fifth, not
everything; the context alone costs two thirds.

**The mechanism, found post-hoc and labelled as such:** TWO of the three stuffed KB
documents contain the literal phrase "not medical advice" (six-pillars and
safety-boundaries). Under stuffing the disclaimer sat in-context beyond the prompt's
instruction; the model could copy it through. Remove the docs and the prompt
instruction alone sustains only **0.16** — so t10's "12/12 disclaimer" overstated the
prompt's instruction-following, which is itself a `capability-ceiling.md`-grade
observation: at 1.7B, format compliance leans on in-context material, not on
instructions. (Consistent with Lever B's finding that prompt-block coercion does not
transfer.)

**Also recorded:** B produced 11 tool calls across 234 draws — the first observed
initiations with docs stuffed — versus 0 in C (the §13 configuration), reconfirming
the 0% initiation floor there even across 216 sampled draws.

**Status: the §15h confound item is CLOSED.** §13's Finding 2 stays, reworded by this
section: the collapse was real, the attribution was not.
