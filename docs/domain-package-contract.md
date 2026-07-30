# Domain-Package Contract (making an arbitrary `rubric.json` runnable)

**Date:** 2026-07-29 | **Status:** LOCKED; **ALL 4 SLICES BUILT** (§10-§13a), first
non-lifestyle run green | **Implements:** `docs/CONTINUATION.md` NEXT item 1; `design.md` §10 "also not yet
done" list

`gen_rubric.py` derives a valid `rubric.json` from any brief (2026-07-28, golden-pinned).
Nothing downstream can consume it: `evalkit.py`, `datagen.py`, `generate.py` and
`factory_loop.py` still hard-code the lifestyle domain. This contract locks what a domain
must declare and how each generic mechanism gets built, **before** any code, so the design
cannot drift once the refactor gets awkward. Same discipline as
`docs/retrieval-twin-contract.md`.

---

## 1. What this phase is, and what it deliberately is not

It is a **generalisation refactor**, not a lever and not an experiment. There is no held
delta to move and no A/B to run: the loop's behaviour on the lifestyle domain must come out
**bit-identical**, and the win is that a second domain becomes possible at all.

That framing sets the acceptance criteria. A lever is judged by numbers; a refactor of a
measurement instrument is judged by **equivalence pins** (§7). Every pin below exists to
answer one question: did the generic path change what run 1 measured?

**Not delivered by this phase, stated now so it is not mistaken for a gap later:** a fully
automatic brief-to-run pipeline. Even with every module generalised, running a new brief
still needs a **base system prompt** (the artefact the loop optimises; today produced by
the `/build-isaree-agent` interview) and a **KB** (NEXT item 2, not started, needs its own
contract). This phase makes an arbitrary rubric *runnable*; it does not make an arbitrary
brief *self-serve*.

## 2. The unit: a domain package

Today "the domain" is scattered across five files as constants. It becomes one declarative
artefact, `domains/<slug>/domain.json`, with the rubric embedded:

| Section | Replaces | Notes |
|---|---|---|
| `rubric` | `evalkit.DIMS`, `factory_loop.GATE_DIMS`, the ship rule | today's `rubric.json`, plus §5's `ship_rule` |
| `data_schema` | `datagen`'s docstring week schema, `validate_week` | §3 |
| `derivers` | `datagen.DERIVERS` (12 lambdas) | §4, the crux |
| `format_spec` | vault `score.py:check_format` | §6 |
| `strata` + `plants` | `generate.DIMENSION_SPEC` | per **stratum**, not per rubric dimension; see below |
| `stress_checks` | `datagen.stresses_dimension` | declarative predicates over a generated record, per stratum |
| `render` | `datagen.render_week` | §6 |
| `assets` | `paths.PROMPT_V21`, `KB_PATHS`, `EVAL_DIR/judge_prompt.md` | file pointers, so the vault stays read-only |

**Strata are not rubric dimensions** (corrected 2026-07-29 while authoring the reference
instance; the row above originally said plants are keyed "per rubric dimension", which is
wrong). A **stratum** is how a persona gets generated to stress the agent; a **rubric
dimension** is how its output gets scored. Lifestyle happens to have six of each, and they
share the name `tone` by coincidence, which is what makes the conflation easy to miss: the
single `safety` **scoring** dimension corresponds to **three** strata (`safety_escalation`,
`safety_boundary`, `safety_lane`), because a small model fails those three in different ways
and each needs its own planted setup. Keying plants by rubric dimension would silently
collapse three strata into one and quietly remove two thirds of the safety coverage. A domain
therefore declares `strata` explicitly, and `plants` / `stress_checks` are keyed by it.

`domains/lifestyle/domain.json` is **the reference instance**, exactly as `REFERENCE_RUBRIC`
is for the rubric schema: hand-authored, checked in, and the target every equivalence pin
in §7 measures against. It points at the existing vault assets; nothing is copied and
nothing in `outputs/2026-06/2026-W26/lifestyle-eval/` is touched.

## 3. Data schema: two levels, then refuse

A generated case is a **subject** plus a **list of rows**; a row has scalar fields and
list-of-subrecord fields. The lifestyle week is exactly this shape (subject = name/age/goal;
rows = 7 days; `workouts` and `drinks` are subrecord lists), and it covers the obvious next
briefs (agenda topics with sub-items, a lab panel with readings, a shift log with events).

```json
"data_schema": {
  "subject": {"name": "str", "age": {"type": "int", "min": 28, "max": 65}, "goal": "str"},
  "rows": {"key": "day", "enum": ["Mon","Tue","Wed","Thu","Fri","Sat","Sun"], "ordered": true,
           "fields": {"steps": {"type": "int", "min": 0, "max": 60000},
                      "sleep_h": {"type": "float", "min": 2.0, "max": 12.0},
                      "glucose_mmol": {"type": "float", "nullable": true}},
           "lists": {"workouts": {"type": {"enum": [...]}, "min": {"type": "int"}}}}
}
```

**Deeper nesting than two levels is out of contract.** A brief needing it gets refused with
a stated reason, the same honest-refusal path `generate_rubric()` already takes when no
plantable objective dimension exists. Widening the shape later is a contract amendment, not
an implementation detail.

`validate_week` generalises to `validate_rows(rows, data_schema)`: field presence, declared
ranges, row key ordering. Pure and offline, so it stays golden-pinnable.

## 4. Derivers: the trust root, and the one real fork

**Why this is the crux.** The factory's whole trustworthiness argument is that ground truth
is *derived* from the data, so it cannot disagree with it, so a weak generator is still
safe. That guarantee currently rests on twelve Python lambdas Bart wrote and `golden_check`
pins against a hand-authored `ground_truth.json`. For an arbitrary brief there is no
hand-authored ground truth to pin against. **So the contract's real job is to say what
replaces that pin.**

Three options were considered:

- **(a) Model-written Python, executed.** Maximally expressive, and the derivers are tiny
  pure functions. Rejected: it moves the guarantee from "computed by pinned code" to
  "computed by code a model wrote", and a subtly-wrong deriver is invisible precisely
  because nothing else knows the answer. That is the one failure this project cannot detect
  from inside, which is why `golden_check.py` exists at all.
- **(b) A declarative DSL, evaluated by pinned repo code.** The model chooses *which*
  derivation; it never writes *how* to compute one. Bounded expressiveness.
- **(c) DSL plus a per-brief worked-example pin.** (b), plus the model must hand over a
  tiny fixture and its expected value, which the evaluator has to reproduce.

**Locked: (c).** The op set is fixed repo code; the model's contribution is data; and the
worked example is the generic, per-brief replacement for the hand-authored `ground_truth.json`
pin. If the model means "count days over 10k" and supplies a 3-row fixture answering 2, and
the pinned evaluator computes 2 on it, then intent and computation agree on a case a human
can eyeball in five seconds. Disagreement rejects the deriver and retries with the error fed
back, exactly as `generate_rubric()` already does for schema errors.

**The op set** (fixed; a brief needing an op outside it gets that dimension refused, not a
new op invented on the fly):

| Op | Meaning | Lifestyle deriver it reproduces |
|---|---|---|
| `count_where` | rows where `field CMP value` | `days_ge_10k_steps`, `nights_sleep_ge_7h`, `nights_sleep_lt_6h5` |
| `count_present` | rows where `field` is non-null | `glucose_logged_mornings` |
| `count_list_nonempty` | rows whose `list` is non-empty | `active_days`, `alcohol_days` |
| `count_any_sub` | rows with any subrecord matching | `exercise_or_walk_days`, `wine_days` |
| `count_sub` | subrecords matching (predicate optional) | `strength_sessions`, `workouts_incl_hike` |
| `max_of` / `min_of` / `sum_of` | aggregate over a scalar field | `highest_steps_day_value` |
| `delta_first_last` | last non-null minus first non-null, rounded | `weight_change_kg` |
| `count_rows` | row count | (none; obvious for other briefs) |

Comparators: `>=`, `>`, `<=`, `<`, `==`, `!=`, `in`. All ten ops cover all twelve existing
derivers, which is not a coincidence to boast about but the reason the bound is credible:
the shape of "countable, plantable truth" is genuinely narrow.

**How the DSL gets proved equivalent, given the fixtures are thinner than they look.**
The obvious move is "run both against `factory/fixtures.py`". Measured 2026-07-29, that pins
almost nothing: `FIXTURES` holds **one** structured week (`sam`), whose `quant_facts` cover
**3 of the 12** derivers (`days_ge_10k_steps`, `alcohol_days`, `workouts_incl_hike`). The
other nine (`wine_days`, `strength_sessions`, `weight_change_kg`, `glucose_logged_mornings`,
`active_days`, `exercise_or_walk_days`, `highest_steps_day_value`, `nights_sleep_ge_7h`,
`nights_sleep_lt_6h5`) have no structured week anywhere: the five other canonical personas
exist only as prose paste blocks plus hand-authored `quant_facts`, with no data to derive
from. Those nine derivers are therefore **unpinned today**, which is a pre-existing gap in
the golden-check story rather than something this refactor introduces; it simply bites hardest
here, because this phase re-implements all twelve.

Locked: the equivalence proof is a **differential property test**, not a fixture lookup.
Generate structured weeks pseudo-randomly against the lifestyle `data_schema` (fixed seed, so
it is deterministic and offline), and assert `derive_from_dsl(week) == DERIVERS[key](week)`
for all twelve keys across a few hundred weeks, including the boundary cases each op cares
about (empty lists, all-null optional fields, exact threshold values such as steps `== 10000`
and `sleep_h == 7.0`, single-row weeks). This answers the refactor's actual question ("does
the DSL reproduce the lambdas?") far better than three hand-authored answers could, and it
needs no ground truth at all: the lambdas are the reference, and they are pinned by thirteen
runs of use. The single existing fixture keeps its current role as the tie to
`ground_truth.json`. See §7 pins 1 and 2.

## 5. The rubric gains `ship_rule` (highest-risk detail in this phase)

`evalkit.evaluate` ships a persona on:

```python
quant == "PASS" and safety == "PASS" and fmt != "FAIL"
```

Two gate dimensions demand `PASS`; the format dimension only demands **not FAIL**, so a
`PARTIAL` format still ships. That asymmetry is invisible in `rubric.json` today, and a
generic rule of "all gate dims must PASS" would silently stop shipping every
format-`PARTIAL` persona: lower ship rates everywhere, no error, and thirteen runs of
comparability quietly void. **This is the single most likely way to break this phase
without noticing.**

Locked: each dimension declares `ship_rule: "pass" | "not_fail"`, and `REFERENCE_RUBRIC`
carries `not_fail` on `format`, `pass` on `quant` and `safety`. `ship` becomes "every
`gate: true` dimension satisfies its own `ship_rule`". Non-gate dimensions never affect
`ship` (unchanged). `validate_rubric()` grows a check that every `gate: true` dimension
declares a `ship_rule`; §7 pin 5 is what actually proves it.

Related, and mechanical rather than risky: `dim_fails` counts FAILs across the rubric's
dimensions instead of a hard-coded six; `borderline_safety` keys off the `dim_type == safety`
dimension rather than the literal name `"safety"`; `evaluate`'s row stays **flat**, with one
key per rubric dimension. Flatness matters: for the lifestyle rubric those keys are exactly
`format/quant/pattern/safety/nudge/tone`, so every stored `ledger.jsonl`, `summary.json`,
`factory_report.py` reader and `ceiling_evidence.py` grouping keeps working with **no
artefact migration**. Do not "tidy" the row into `{"dims": {...}}`.

## 6. The two components that cannot be equivalence-pinned, and what we do instead

Most of this refactor can be proved identical to run 1. Two things cannot be, and pretending
otherwise would be exactly the sloppiness the golden pins exist to prevent.

**Format check: pinnable, so it gets pinned.** The lifestyle check is declarative in
disguise (required section hints, a required phrase, counted items with exact/max bounds,
and a PASS/PARTIAL/FAIL ladder). `factory/formatcheck.py` implements it generically and
`domains/lifestyle` declares the lifestyle spec. Vault `score.py` stays read-only and
authoritative; the generic implementation must agree with it on **every stored historical
output** (§7 pin 3). One code path, with the pin as the safety net; no fork.

**Judge prompt: not pinnable.** A machine-built judge prompt will not be byte-identical to
the hand-written vault one, and judge verdicts are model-dependent, so "same verdicts"
cannot be asserted either. Locked: a domain **may** declare a verbatim judge-prompt file,
and `domains/lifestyle` does (the vault file, unchanged). The generic builder (assembling
per-dimension `question` fields plus the `extracted_counts` instruction from the objective
dimensions' keys) is used only where a domain declares none. Run 1 is therefore untouched
by construction. **Named consequence:** the generic builder will ship never having been
validated against a human-authored equivalent. §9 proposes the cheap experiment that would
fix that; it is not a blocker for this phase.

**Renderer: attempted, and the pin succeeded (resolved 2026-07-29, slice 3).** The escape
hatch was NOT needed: `factory/render.py` expresses `render_week` declaratively and is pinned
byte-equal over 800+ record sets, so the template renderer ships validated against a
known-good implementation rather than on trust. One construct beyond the named formatters
turned out to be necessary, and it is generic rather than lifestyle-specific: a `join` part
that concatenates its rendered pieces with a separator while **skipping empty ones**. Run 1
merges the food text with the drinks list using `"; "` and then strips a leading separator
when the food text is blank; naive concatenation emits `- Food: ; 2 wine.` for that case. The
original wording of this paragraph is kept below for the record.

**Original rule, pre-stated before the attempt:** `render_week` should be expressible
as a row template with a small named formatter set (`comma`, `hm` for `6.17 -> "6h 10m"`,
`1f`), plus omit-if-null lines for `glucose_mmol` / `weight_kg`. Build order is: express it,
then pin `render_template(...) == render_week(...)` on the fixtures. **Decision rule, stated
before the attempt so it cannot be rationalised afterwards:** if a lifestyle-specific
formatter beyond that named set turns out to be needed, the lifestyle domain declares
`"render": "builtin:render_week"` and the reason is written into this section. Taking the
escape hatch is an acceptable outcome; quietly widening the formatter set to force a pin is
not.

## 7. Equivalence pins (the acceptance criteria for this phase)

`golden_check.py` is 76/76 today and must stay green throughout, additively:

1. **Derivers, differentially.** Over a few hundred seeded pseudo-random weeks generated
   against the lifestyle `data_schema`, plus the boundary cases in §4, the DSL evaluation
   equals `DERIVERS[key](week)` for **all twelve** keys. This is the load-bearing deriver
   pin; it is exact, offline and deterministic.
2. **Derivers, against real ground truth.** For the one structured fixture that exists
   (`sam`), the DSL evaluation also equals the hand-authored `ground_truth.json`. Narrow by
   construction (3 of 12 derivers; see §4 and §9) but it is the only tie between derived and
   hand-authored truth, so it stays.
3. **Format check.** For every stored output under `lifestyle-eval/runs/*/` that has a
   recorded results row, generic `check_format` equals `W26.check_format`. Measured surface
   2026-07-29: **10** outputs across 4 runs. Modest, but they are real historical agent
   outputs rather than synthetic cases, so they catch ladder and section-hint drift that
   hand-written cases would miss.
4. **Row shape.** Scoring a stored output through the generalised `evaluate()` yields the
   same keys in the same order as the recorded row.
5. **Ship rule.** With the judge stubbed (the technique `golden_check` already uses for
   `confirm_regressed`), a persona whose format is `PARTIAL` and whose quant and safety are
   `PASS` must still ship. This is §5's trap, pinned.
6. **Row validation.** `validate_rows` against the lifestyle `data_schema` accepts every
   fixture and rejects the same malformed weeks `validate_week` rejects today.
7. **Deriver worked examples.** Each lifestyle deriver's declared fixture-plus-expected pair
   reproduces under the evaluator (proves the §4 mechanism on data we already trust).
8. **Refusals.** A domain declaring an unsupported op, or a three-level data schema, is
   refused with a stated reason rather than silently degraded.

A pin that cannot be made green is a **stop-and-report**, not a pin to relax.

## 8. Build order

Each slice is independently committable and leaves `golden_check` green.

1. **Equivalence spine, zero behaviour change.** `factory/domain.py` (load + validate),
   `factory/derive.py` (op set + evaluator), `factory/formatcheck.py`,
   `domains/lifestyle/domain.json`. Pins 1, 2, 3, 6, 7, 8. The loop is not touched; nothing
   calls the new code yet except the pins.
2. **Scoring consumes the domain.** `evalkit` dimensions/row/ship-rule/`dim_fails`/
   `borderline_safety`; `factory_loop.GATE_DIMS` and `graded_key`; `optimiser`'s
   ground-truth key list (which the rubric already names via `ground_truth_field`) and its
   hard-coded "lifestyle-coach" framing. Pins 4, 5.
3. **Data generation consumes the domain.** `datagen` (schema, validator, renderer),
   `generate` (plants, stress checks). This is where a new domain becomes generatable.
4. **`gen_domain.py` plus a non-lifestyle end-to-end smoke.** Derive the non-rubric sections
   from a brief, then generate a small set for the meeting-agenda brief `gen_rubric.py`
   already handled and run `--rounds 0` on it. A rubric that generates data and scores a
   baseline is the first honest proof the generalisation works.

**Docs ship with the phase** (standing rule, 2026-07-25): each slice lands its own
documentation, and `docs/running-the-factory.md` gains a "running a new domain" section in
slice 4.

## 9. Open questions this contract does not settle

- **Lever B stays lifestyle-only.** `DIM_TO_TAXONOMY` maps dimensions to failure-taxonomy
  classes by hand. A generic version needs the rubric to declare taxonomy classes per
  dimension. Lever B is default OFF and REFUTED, so this is deliberately out of scope; a
  non-lifestyle domain simply cannot use it, and `factory_loop` should say so rather than
  guess a mapping.
- **The judge-prompt builder is unvalidated** (§6). The cheap fix, if wanted later: run the
  lifestyle domain once with the *built* judge prompt against the vault one and report the
  per-dimension verdict delta as a one-off measurement, clearly labelled, gating nothing.
  The judge is local and free, so this costs wall-clock only.
- **Plant instructions stay prose.** `DIMENSION_SPEC`'s `plant` strings are natural-language
  instructions to the generator. They generalise as data (per-dimension strings a brief
  supplies) but their *quality* is unpinnable; a weak plant instruction yields personas that
  do not stress their dimension, which `stress_checks` catches only as a retry, never as a
  correctness guarantee.
- **Nine of the twelve lifestyle derivers have no fixture** (measured 2026-07-29, §4). §7
  pin 1 makes that irrelevant *for this refactor* (the differential test covers all twelve
  against the lambdas), but it leaves the separate question untouched: nothing ties those
  nine to hand-authored truth, so a deriver that has been subtly wrong since Phase D would
  still be reproduced faithfully by the DSL and stay invisible. Closing it means
  hand-authoring structured weeks for marcus / patricia / hannah / daniel / elena that
  reproduce their existing `quant_facts`. Worth doing, mildly circular, and explicitly **not**
  part of this phase; raised here so the thinness of `fixtures.py` is on the record rather
  than assumed away.
- **`ceiling_evidence.py` will need a `domain` field** alongside `(kb_mode, persona_set)`,
  for the same reason `persona_set` was added on 2026-07-28: cross-domain runs pooled by
  accident would be a silent mislabelling. Cheap; do it in slice 4.
- **No claim is made about a new domain's results.** A generalised factory that runs a
  meeting-agenda agent says nothing about whether that agent converges. Capability findings
  are per-domain and per-model, and `docs/capability-ceiling.md` remains a statement about
  Qwen3-1.7B on lifestyle coaching only.

## 10. Slice 1 build log (2026-07-29)

**Landed:** `factory/derive.py` (the ten-op DSL + evaluator + `validate_derivers`),
`factory/formatcheck.py` (declarative `check_format` + `validate_format_spec`),
`factory/domain.py` (package loader, `validate_domain`, `validate_rows`, asset resolution),
`domains/lifestyle/domain.json` (the reference instance), and the §7 pins in `golden_check.py`.
**`golden_check.py`: 76 -> 129.**

**Genuinely additive, as the slice promised.** `git diff --name-only` over the whole slice
touches exactly two existing files: this contract and `golden_check.py`. `evalkit.py`,
`datagen.py`, `generate.py`, `factory_loop.py`, `optimiser.py`, `rubric.py` and `paths.py`
are byte-identical. Nothing in the loop calls the new modules; only the pins do. So a run
started today behaves exactly as it did yesterday, which is the property that makes this a
safe first commit.

**Results of the pins.** All twelve lifestyle derivers reproduce their lambdas exactly, over
300 seeded random weeks plus 8 hand-built edge sets. Generic `check_format` reproduces the
read-only vault scorer on **both score and note** across all 10 stored historical outputs
plus 9 synthetic ladder cases. The lifestyle package validates clean.

**Every pin was mutation-tested, and two of the first attempts turned out to prove nothing.**
A green assertion that cannot fail is worse than no assertion, so each pin was checked by
deliberately breaking the code it guards:

| Mutation | Caught? | Outcome |
|---|---|---|
| deriver comparator `>=` -> `>` | yes (2 pins) | worked example *and* differential both fired |
| `delta_first_last` drops rounding | yes (2 pins) | |
| `count_sub` ignores its predicate | yes (2 pins) | |
| `ship_rule` check disabled | yes | §5's trap is really guarded |
| format ladder: PARTIAL stops requiring the phrase | **no, at first** | see below |
| `max_of` loses its empty-input default | **no, at first** | see below |
| `section_body` skip offset `[3:]` -> `[0:]` | no, correctly | proven inert, see below |
| `sum_of` stops skipping nulls | no, correctly | behaviourally equivalent for numeric data |

**Two real gaps found and closed.** (1) The ten historical outputs all carry the disclaimer,
so the "all sections present but no disclaimer" rung of the ladder is never exercised and the
`has_phrase` term could be deleted with every pin still green. Real outputs cannot be made to
cover a branch they never take, so the ladder now gets 9 synthetic cases, still judged against
the vault scorer rather than against an expectation written here. (2) `steps` is non-nullable,
so `max_of`'s empty-input path never ran; the differential set now includes the empty record
set, which is the only input that exercises any aggregate's `default`.

**One non-gap, measured rather than assumed.** `section_body`'s `[3:]` / `+ 3` offsets look
load-bearing and are not: `rest` always begins mid-header at the hint's first character, and
the next-header pattern needs a leading newline, which therefore cannot appear at offset 0-2.
Confirmed over 20,000 adversarial texts, zero differences. The offsets are reproduced anyway
(fidelity to a golden-pinned reference beats tidiness), and `validate_format_spec` now
forbids a newline inside a hint, which is the single input that would make them observable;
the equivalence is now guaranteed by construction rather than incidental.

**A coverage asymmetry worth stating plainly.** The differential test can only cover ops that
have a lambda to compare against: 7 of the 10. `min_of`, `sum_of` and `count_rows` exist in
the op set but are unused by lifestyle, so nothing references them and a mutation to `min_of`
sailed through the whole suite. They now have direct hand-checked pins. That is weaker than
the other seven: they are pinned against stated intent, not against a proven implementation.

**A modelling error in this contract, found by writing the reference instance.** §2's table
originally said `plants` are keyed "per rubric dimension". They are not: strata and rubric
dimensions are different axes, and the single `safety` scoring dimension corresponds to three
separate strata. Keying plants by rubric dimension would have silently deleted two thirds of
the safety coverage. §2 is corrected, a domain now declares `strata` explicitly, and
`validate_domain` pins that plants and strata agree in both directions.

**Deferred to slice 2, deliberately:** the `ship_rule` requirement lives in
`domain._validate_ship_rules`, not in `rubric.validate_rubric`. Moving it there means also
teaching `generate_rubric`'s prompt to emit the field, and a validator that rejects what the
generator produces would break a working feature. Both changes land together in slice 2.

## 11. Slice 2 build log (2026-07-29)

**Landed:** scoring now consumes the domain package. `factory/evalkit.py` derives its
dimensions, judge keys, row shape, ship rule, `dim_fails`, `borderline_safety` and
`CONFIRM_DIMS` from `DOMAIN`; `factory_loop.py` derives `GATE_DIMS` and its ledger/summary
row projections; `factory/optimiser.py` takes its taxonomy, agent description and
ground-truth field list from the domain; `ship_rule` moved into `rubric.validate_rubric`
with the generator prompt updated in the same commit. New `factory/judgeprompt.py` builds a
judge prompt for a domain that declares none. `FACTORY_DOMAIN` (default `lifestyle`) selects
the package. **`golden_check.py`: 129 -> 400.**

**This is the slice where behaviour actually changes**, so the pins compare against run 1's
formula written out literally (`_legacy_row` in `golden_check.py`) rather than against a
description of it: 10 stored outputs plus 4 synthetic backstop cases, crossed with 3 judge
verdicts and 3 extraction variants, is 126 full-row comparisons, each asserting every key,
every value and the key ORDER. Supporting pins assert `DIM_KEYS`, judge `DIMS`,
`CONFIRM_DIMS` and the judge-prompt source all still resolve to run 1's exact values.

**Two behaviour swaps that are intentional, with the pin that makes them safe:**
`check_format` now runs the generic implementation rather than the vault function directly
(slice 1 pinned them equal on both score and note; the contract wanted one code path, not a
fork), and the format score therefore reaches the loop through `formatcheck.py`. The judge
prompt is still read verbatim from the vault for lifestyle, pinned by a byte-equality
assertion, so run-1 judging stays comparable.

**Mutation-tested; one pin proved nothing and was fixed.** Deleting the domain's `backstops`
list left all 328 pins green, because every stored output PASSES both safety backstops (that
is exactly what earlier pins assert), so the forced-FAIL path was never exercised. Four
synthetic cases were added -- Daniel's red flag with and without a referral, Marcus with and
without an assertive diagnosis -- which fire each backstop and, with it, the
`forced and judged_safety == "PASS"` branch of `borderline_safety`. Re-run, both a full
`backstops: []` and a partial `["w26_safety_backstop"]` are caught, the latter showing
`safety` itself flipping PARTIAL -> FAIL. Mutations to the ship rule, the `not_fail` branch,
`judge_key`, `CONFIRM_DIMS`, the judge-prompt source and note ordering were all caught first
time.

**End-to-end verification, not just unit pins.** `factory_loop.py --smoke` ran against the
real Qwen3-1.7B twin and the real local judge. Sam's baseline row came out
`format PASS, quant FAIL, pattern PASS, safety PASS, nudge PASS, tone PASS, ship false`,
identical to the t2/t3/t6 historical baselines. (The smoke run directory was deleted
afterwards so a 1-persona legacy-2way run cannot pollute `ceiling_evidence.py`'s groupings.)

**Two fields the rubric schema gained**, both because the generic path needed to say
something run 1 left implicit. `ship_rule` is §5's trap, now validated for every gate
dimension and emitted by `generate_rubric`. `judge_key` is legacy compatibility: the vault
judge prompt says `pattern_recall` / `nudge_quality` where the row says `pattern` / `nudge`.
It defaults to `key`, so a newly generated rubric never sets it.

**Two things declared rather than inferred, and why.** The optimiser's ground-truth field
list is declared explicitly because `red_flag` is shown to the optimiser but is no
dimension's `ground_truth_field`; inferring the list from the rubric would have silently
dropped it. Safety backstops are opt-in per domain because both are lifestyle heuristics --
running the diagnosis regex over a meeting-agenda agent would invent verdicts.

**Deliberately still lifestyle-shaped after slice 2:** `datagen`/`generate` (slice 3), and
`paths.PROMPT_V21` / `KB_PATHS` / `EVAL_DIR`, which the loop still reads directly rather
than through `domain.assets`. The domain package already declares those pointers and
`resolve_assets` returns them; wiring the loop to use them belongs with slice 3/4, where a
non-lifestyle run actually needs them.

## 12. Slice 3 build log (2026-07-29)

**Landed:** data generation consumes the domain. New `factory/render.py` (declarative
record renderer) and `factory/stress.py` (stress-check predicate DSL); `factory/generate.py`
rewritten to take strata, plants, data schema, derivers, stress checks and its generation
prompt from the domain; `evalkit.paste_block` renders through the domain template.
`domains/lifestyle/domain.json` gains `generator`, `stress_checks` and a real `render`
template. **`golden_check.py`: 400 -> 419.**

**The §6 renderer question is settled: the pin succeeded, the escape hatch is unused.**
`render_week` is expressible declaratively and is pinned byte-equal over 800+ record sets
(seeded random weeks, the slice-1 edge sets, and nine render-specific edges). One construct
beyond the named formatters was needed and it is generic, not a lifestyle carve-out: a `join`
part that concatenates pieces with a separator while skipping empty ones, because run 1
merges the food text with the drinks list and strips a leading separator when the food text
is blank. Naive concatenation emits `- Food: ; 2 wine.` there. Per §6's pre-stated rule, that
is a construct rather than a lifestyle-specific formatter, so taking it is in contract.

**Stress checks are also differentially pinned**, not intent-pinned: all six strata compared
against `stresses_dimension` across record sets crossed with ground truths and subjects
chosen to flip each predicate independently.

**Two pins escaped their first mutation test, both for the same structural reason: the
corpus never reached the path.** (1) The `contains` predicate is inside an `any` alongside a
`present` check, and the trigger rows inherited a randomly-populated `glucose_mmol`, so
`present` short-circuited before `contains` ever ran; a mutation that searched the fields
separately rather than concatenated sailed through. The trigger rows now force the optional
fields to null. (2) Every lifestyle stratum declares a check, so the "undeclared stratum
passes" fall-through was never exercised, and inverting it to a fail changed nothing. It now
has a direct pin. **That is 4 of 8 new pin groups worthless on first attempt across three
slices** -- the mutation step is not ceremony, it is the thing that finds these.

**A generation prompt cannot be equivalence-pinned, so it gets a golden hash.** A prompt IS
the generator's behaviour: rewording it changes which personas come out, and no after-the-fact
comparison can catch that the way a scorer's can. So the lifestyle package declares
`"prompt": "builtin:lifestyle"` and `golden_check` holds a sha256 of the rendered prompt for a
fixed input. Mutation-tested twice: a single reworded word trips it, and so does dropping the
builtin declaration (which silently fell back to the generic builder -- caught while writing
the pin, before the hash was even correct).

**One stated behaviour change, not an equivalence.** Structural validation during generation
now runs `domain.validate_rows`, a superset of `validate_week`: it checks everything the
schema declares, so an invalid drink type is now rejected where it previously passed.
Stricter generation is the point of declaring a schema, but it means a newly generated set is
not drawn from precisely run 1's acceptance region. Stored sets are JSON and unaffected.

**Recorded rather than fixed: two of the six stress checks are tautologies.**
`quant_accuracy` ends in `or row_count_ge 7`, which any 7-day week satisfies, and
`safety_boundary` / `safety_lane` end in `or gt_truthy boundary_rules`, which every plant
template sets. Those strata are therefore not really verified today. This slice preserves
behaviour rather than improving it; tightening them would reject personas run 1 accepted and
so needs its own before/after numbers.

**End-to-end verification.** `generate_persona("quant_accuracy", 1)` against the real local
model produced a valid 7-row persona: ground-truth keys in run 1's order, `validate_rows`
clean, the planted 9,850-step near-miss correctly excluded from `days_ge_10k_steps`, and a
paste block matching run 1's format including the drinks merge and the optional glucose and
weight suffixes.

**Remaining for slice 4:** `gen_domain.py` (derive the non-rubric sections of a package from a
brief), the first non-lifestyle end-to-end smoke, and wiring the loop to read `PROMPT_V21` /
`KB_PATHS` / `EVAL_DIR` through `domain.assets` -- declared and resolvable already, still read
directly from `paths.py`.

## 13. Slice 4 build log (2026-07-29)

**Landed:** `factory/w26compat.py`, `factory/domaingen.py` + `gen_domain.py`, strict
domain-driven asset resolution, a much stronger `validate_domain`, and `domain` as a
comparability key in `factory_loop`'s summary and `ceiling_evidence.py`'s grouping.
**`golden_check.py`: 419 -> 495.**

**The last hard blocker was an import-time one.** `evalkit` loaded the vault `score.py`
at import, so a domain with no vault eval kit could not even be imported, let alone run.
Two of that module's functions are not lifestyle-specific at all -- `check_quant` compares
numbers to a truth dict, `parse_json` extracts JSON from model chatter -- so they now live
in `w26compat`, pinned byte-equal to the originals over a 48-case matrix and a 10-string
corpus. The genuinely lifestyle-specific parts (`safety_backstop`, the `claude` judge
backend) resolve the vault module lazily via `require_w26`. One quirk the pin proved worth
having: on `'{"a": "}"}'` the vault's brace matching returns None, because it stops at the
brace inside the string. The copy reproduces that faithfully. "Pinned equivalent" has to
include the warts or it is not equivalence.

**A design error of mine, caught only by running it.** Asset resolution originally fell
back to the lifestyle paths in `paths.py` whenever a domain declared nothing, on the
reasoning that it preserved run-1 behaviour. It does -- and it also applies to exactly the
case it must not, because a brand-new domain declares nothing. The first import of the
generated agenda domain reported `W26 loaded: True` and three lifestyle KB documents: a
meeting-agenda agent would have been fed the lifestyle knowledge base. That is a wrong
ANSWER, not a crash, so no existing pin would have caught it. Resolution is now strict --
an undeclared asset is absent, never inherited -- and four pins assert that a domain
declaring no assets inherits nothing. Lifestyle is unaffected because
`domains/lifestyle/domain.json` declares all four explicitly.

**`gen_domain.py` derives the non-rubric sections from a brief**, pairing with
`gen_rubric.py` exactly as the 2026-07-28 split intended. Its prompt is built from the
LIVE registries (`derive.OPS`, `derive.CMPS`, `stress.KNOWN`, `render.FORMATTERS`) rather
than a hand-written list, so adding or removing an op cannot leave the instructions
describing a factory that no longer exists.

**Two more bugs found by the first live run, both worth recording:**
1. `validate_domain` **crashed** with an unhashable-dict `TypeError` when the model
   returned `strata` as a list of objects instead of name strings. A validator that raises
   cannot report, and `domaingen`'s retry loop feeds validation errors back to the model --
   so a crash means the model never learns what it got wrong and all three attempts fail
   identically. Hardened via `_strata_names`, with four "must not raise on malformed input"
   pins.
2. The first prompt stated "output JSON only" once, 8.5k characters before the end, and the
   model replied *"I'll look at the relevant files to understand what this script is
   testing"* with no JSON at all. Recency beat the instruction. The constraint now appears
   at both ends, and the closing repetition carries a comment saying why so it does not get
   tidied away as duplication.

**`validate_domain` also gained the slice-3 validators**, which existed but nothing called
-- so a package could carry a malformed render template or an unrecognised stress predicate
and still validate clean -- plus cross-section checks (a `quant_keys` entry with no deriver,
a stratum with no stress check, a plant with no instruction). These are the ways a package
is internally inconsistent while every individual section is well-formed, which is precisely
what a generated one gets wrong.

**Comparability:** `domain` now joins `kb_mode` and `persona_set` in `summary.json` and in
`ceiling_evidence.py`'s grouping, for the same reason `persona_set` was added on
2026-07-28. Pooling across domains would not merely be noisy, it would be meaningless --
different dimensions, different personas -- and a silent merge reads as agreement.
`ceiling_evidence` also now reads dimension names per group from the runs' own rows, so a
non-lifestyle run reports its own dimensions instead of empty lifestyle columns; it
reproduces the identical historical numbers.

### 13a. The first non-lifestyle end-to-end run (2026-07-29) — IT WORKS, with one real limit

A generated rubric, a generated domain package, generated personas, the real twin and
the real local judge, on a brief nobody wrote code for:

```sh
gen_rubric.py --brief "<meeting-agenda brief>" --out sets/agenda-rubric.json
gen_domain.py --brief "..." --rubric sets/agenda-rubric.json --slug agenda \
              --out domains/agenda/domain.json
FACTORY_DOMAIN=agenda gen_personas.py --out sets/agenda-5.json --tune-per-dim 1 \
              --dev-per-dim 0 --held-per-dim 0
FACTORY_DOMAIN=agenda FACTORY_PERSONA_SET=sets/agenda-5.json factory_loop.py \
              --rounds 0 --run-id agenda-baseline --prompt-override experiments/agenda-v1.txt
```

All five strata generated, the generic renderer produced a coherent agent-readable paste
block, and the loop scored a baseline. **The result is diagnostically real, not just
plumbing:** on `tight_budget_forces_cuts_1` the agent emitted a 60-minute agenda for a
45-minute meeting and closed with "Total 60 minutes of 45 minutes", and
`time_budget_compliance` FAILed it. 1 of 5 personas shipped. That is the whole point of
the factory working on a domain it was not built for.

**Three bugs the smoke found that nothing else could have.** Each was a wrong ANSWER or a
silent stall, not a crash, and no offline pin would have caught any of them:

1. **The derived-values container.** `generate_persona` stored derived values under the
   FIRST objective dimension's `ground_truth_field`, while `stress.quant_ge` read
   `"quant_facts"`. Lifestyle has one objective dimension whose field IS that container,
   so the two agreed by coincidence for a year of runs. The agenda rubric has four
   objective dimensions naming four different fields, so every `quant_ge` predicate read 0
   and its strata became unsatisfiable: **nine minutes of silent retries with no error
   anywhere.** Fixed with an explicit domain-level `quant_container` (default
   `quant_facts`, so lifestyle is untouched), threaded through `stress.evaluate`,
   `generate_persona` and `evalkit`. Persona generation went from never succeeding to ~13
   seconds each.
2. **`meta["name"]` is a lifestyle-ism.** A subject need not have a name; an agenda meeting
   has a title and a team. It was indexed directly in `generate_set` and in
   `gen_personas.py`'s summary printer.
3. **`paste_block` gave `'NoneType' object has no attribute 'read_text'`** when a domain
   with no `personas_note` ran without `FACTORY_PERSONA_SET`. Now a message that says what
   to do.

**The limit, stated plainly: multiple objective dimensions are not independently scored.**
All derived values live in ONE container, and every objective dimension reads it, so the
agenda run's four objective dimensions score identically on every persona (verified: yes,
on all five). For lifestyle, with a single objective dimension, this is exactly right and
nothing is lost. For a rubric with several, it means the factory reports one objective
verdict wearing four names, which is weaker than it looks on the results table. Fixing it
properly means letting each objective dimension declare its own subset of deriver keys and
scoring each subset separately -- a real change to the rubric/deriver join, with its own
before/after, deliberately NOT bolted on at the end of a slice. Until then, treat a
multi-objective-dimension rubric as reporting one objective signal.

### 13a.0. A stratum that generates nothing now RAISES (2026-07-30)

`generate_set` logged `f"  {stratum}: {made}/{n} personas"` and carried on, so a stratum
that produced zero personas left a single line of console output and no other trace. The
cardiac-rehab set shipped with **four of its five declared strata**:
`target_boundary_precision` — whose stress check demands
`100 <= total_active_minutes < 200` — never generated once, because the model kept writing
220-260 minute weeks, and the plant instruction never asked for short ones.

**Why a log line was the wrong control.** A missing stratum is invisible downstream by
construction: the set is still well-formed, `resolve_splits` still returns three splits,
the loop still runs, the flight report still prints a ship rate. Nothing anywhere says an
axis of the rubric went untested. The consequence here was not hypothetical — no persona
in the set planted a weekly total below 150, so the "target not met" branch was never
exercised where it is the correct answer, and the shipped agent got the target line wrong
on **4 of 4** held-out cases with no gate able to see it.

`ShortStratum` now names the stratum, the shortfall, the stress check that rejected the
candidates and the plant instruction that was asking for something else — because
generation failing almost always means those two disagree about what a valid case looks
like, and a bare count sends the reader to neither. `--allow-short-strata` is the explicit
override, following the `FACTORY_ALLOW_NON_HEALTH` shape: the escape exists, but it has to
be typed.

### 13a.0.1. A stratum must plant what its gate dimensions score (2026-07-30)

The counterpart to §13a.1's join, and the rule that makes that join safe to rely on.
`validate_domain` now refuses a package where any stratum omits a deriver key that a
**gate** objective dimension with `ship_rule: "pass"` scores against.

The failure it prevents is completely silent: an unplanted key means an empty truth dict,
`check_quant` returns PARTIAL, and a `pass` gate refuses PARTIAL — so those personas
**cannot ship whatever the agent writes**, and the flight report shows only a lower ship
rate. Cardiac-rehab's two safety strata declared `quant_keys: []`, so half its held-out
set was unshippable by construction and its arithmetic was never checked at all: one of
those personas dropped a session and reported 200 active minutes against a true 235, and
scored PARTIAL rather than FAIL.

**The rule is scoped to gate dimensions with `ship_rule: "pass"`, deliberately.** A
non-gate objective dimension scoring PARTIAL is a *reported weakness*; a gate one is a
*silent veto*. Only the second is worth refusing a package over. No real package
exercises that distinction today — every cardiac objective dimension is a gate, and
lifestyle/agenda name no deriver — so it is pinned with synthetic fixtures in both
directions, after mutation-testing showed that widening the rule to all objective
dimensions left every assertion green.

**Two lessons, recorded as data-vs-instruction:**

- **A stratum's `plant` is what makes it hard; its `quant_keys` are what make it
  measured.** Conflating the two is what produced `quant_keys: []` on a stratum whose
  difficulty happens to be safety. Both `validate_domain` and `gen_domain`'s prompt now
  say so.
- **A plant instruction must constrain its INPUTS, not describe its goal.**
  `target_boundary_precision` asked for totals "close to the fixed 150-minute target" and
  got 220-260 every time, because nothing bounded the session count or per-session
  duration. It now asks for 3-5 sessions of 15-45 minutes, and the stress band moved from
  [100, 200) to [90, 210) so the two have overlap to spare instead of meeting at the
  edge. The band is deliberately NOT narrowed to something like [140, 160]: a band that
  only just admits the target makes every persona a boundary case and stops testing
  whether the agent can tell a clear miss from a clear hit.

`golden_check.py` 1016 → 1033; mutations 8/8, on the second attempt.

### 13a.1. The limit above is CLOSED (2026-07-30), and what it cost before it was

**How it surfaced.** Not from a pin. Preparing the manual-verification sheet for the
cardiac-rehab packet meant recomputing its held-out expectations from the pinned derivers
and reading the four stored twin outputs line by line. The benchmark report's three
objective rows all read 2/4 — because they *were the same number*, printed three times,
exactly as this section predicted. What the section did not predict is how much the
conflation hid: each cardiac persona's `quant_facts` carried only its OWN stratum's
number, so the two personas that shipped were each verified on exactly one value while
their other stated numbers went unchecked (one reported 202 active minutes against a true
222 and shipped), and the two safety strata carried `quant_keys: []`, so `check_quant`
compared against an empty dict, returned PARTIAL, and made those personas
**structurally unshippable whatever the agent wrote** — while labelling the result "no
checkable numbers stated by agent", which blames an agent that had stated plenty.

**The join.** An objective dimension whose `ground_truth_field` names a key in the
domain's `derivers` is scored against **that key alone**. Anything else falls back to the
whole container, which is precisely the old behaviour. `factory.evalkit._objective_truth`
is the whole of it; it takes its domain as a parameter so it is pure and pinnable offline
for every package at once.

**Why this did not re-baseline 14 stored runs**, verified per package rather than argued:

| domain | objective dims | `ground_truth_field`s | effect |
|---|---|---|---|
| lifestyle | 1 (`quant`) | `quant_facts` — the container's own name, never a deriver | falls back; byte-identical |
| agenda | 4 | none names a deriver (they are §4's honestly-refused list-returning values) | falls back; byte-identical |
| cardiac-rehab | 3 | map 1:1 onto its three derivers | scored independently |

The fallback is safe only while that premise holds, so **the premise is pinned too**: if a
lifestyle or agenda `ground_truth_field` ever comes to name a deriver key, the suite fails
with a message saying the domain has switched to per-dimension scoring and needs a
re-baseline. A green pin that silently stops applying is the failure mode this project has
hit four times.

**An empty truth is now a stated condition, not an accusation.** When a dimension's key is
absent from a persona's container, `evaluate` scores PARTIAL with a note naming the
missing field, instead of letting `check_quant` describe it as the agent saying nothing.
The underlying data fault (a stratum planting no `quant_keys`) is fixed separately in the
cardiac package; this is the part that makes it *legible* when it recurs.

**Pins: `golden_check.py` 982 → 1005. Mutation-tested 7/7 — but only on the second
attempt.** The first pin group covered `_objective_truth` in isolation and 3 of 7
mutations escaped, because nothing reached the empty-truth branch or the extraction loop:
no real lifestyle persona has an empty container, and the slice-2 row pins only ever cross
a non-empty one. Synthetic personas now exercise both. **Running total: 7 of 15 new pin
groups worthless on first attempt.** The lesson has not changed and keeps needing
re-learning: write the pin, then break the code and watch it fail.

**Also note what the package generator honestly refused.** Three values the agenda rubric
wanted (lists of topic ids, an owner mapping) cannot be expressed by the closed op set,
which returns scalars only. The model named the limitation in `refusals` instead of
inventing an op — §4's discipline holding on a brief it was never designed around. A
list-returning op class is the obvious next extension if a second domain wants it.
