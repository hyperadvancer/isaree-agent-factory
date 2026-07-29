# KB-Builder Contract (drafting a knowledge base you can stand behind)

**Date:** 2026-07-29 | **Status:** LOCKED; §2 DECIDED (Option A); **build step 1 of 5
BUILT** (§13) | **Implements:**
`design.md` §13 (KB provenance, locked 2026-07-18) and §12 (budgets);
`docs/CONTINUATION.md` NEXT item 2

The factory can now generate a rubric, a domain package, synthetic data and a scored run
for an arbitrary brief. It cannot produce the agent's **knowledge base**: the documents the
agent reasons over. `design.md` §13 says an LLM drafts them and a verification pass then
checks every load-bearing claim against authoritative sources before the doc enters the KB,
"because on a medical platform an unverified LLM-written KB is a liability". That pass has
never been built. This contract locks what it means, before any code, so the standard cannot
soften once the implementation gets awkward. Same discipline as
`docs/retrieval-twin-contract.md` and `docs/domain-package-contract.md`.

---

## 1. Why this one is different from the previous two contracts

The domain-package phase was a **refactor**: it had a known-good answer (run 1's behaviour)
and was judged by equivalence pins. The retrieval twin was a **fidelity correction**, judged
by a pre-stated decision rule on a number.

This is neither. It is a **liability gate**. The output is prose that a clinician-facing
agent will treat as fact, and the failure mode is not a lower score; it is an agent
confidently repeating something untrue with a citation that looks authoritative. There is no
held-out set that catches that. So the acceptance criteria here are not numbers but
**properties**: what cannot happen, and what is deterministically checkable.

**Stated up front, because it constrains everything below:** verification cannot establish
truth. It can establish **attribution** (this claim came from a named source, and the source
really says it). Anything that promises more than that is overclaiming, and the contract
should not pretend otherwise.

## 2. The honest starting point: today's KB has no provenance at all

Measured 2026-07-29. Run 1's KB is three hand-authored documents in the vault
(1,044 / 640 / 655 words), and **none of them contains a single citation**: no URL, no DOI,
no named guideline publisher, no reference marker. (A first grep suggested two documents had
citation-like markers; on inspection every hit was a substring false positive, `WHO` matching
"**who**le grains" and "person **who** logs". Checked by eye, not by pattern count.) There is
no `kb/citations.md` in the repo or the vault. So the standard this contract sets is one the
existing reference instance does not currently meet.

**That is a decision to make, not a detail to skip**, and it has a real cost either way:

- **Option A: leave run 1's KB as-is, labelled unverified.** The three docs stay byte-identical
  and every one of the 14 stored runs remains comparable. The KB provenance standard applies
  to newly-built documents only, and `docs/capability-ceiling.md` gains a sentence saying the
  run-1 KB was hand-authored and never source-checked.
- **Option B: retro-verify the three docs.** Honest, but verification will change wording (a
  dropped claim, a softened threshold), and **the KB is an input to every run**: changing it
  invalidates comparability across all 14 runs exactly as changing the scorer would. That is
  the same class of cost as the `ship_rule` trap, and it should not be paid by accident.

**Recommendation: A**, with the label made explicit rather than left implicit. Retro-verifying
is worth doing as a deliberate, separately-baselined exercise if the lifestyle agent ever
ships for real, not as a side effect of building the tool.

**DECIDED 2026-07-29: Option A.** Run 1's KB stays byte-identical and all 14 stored runs stay
comparable. The label is now carried where it can actually be seen rather than only here:
`docs/capability-ceiling.md` states in its opening that every run behind that finding used a
KB of three hand-authored, uncited documents, and that the findings are therefore statements
about the model *given this KB*, with nothing implied about the KB's own sourcing. The
verification standard below applies to newly-built documents. Retro-verifying the run-1 KB
remains available as a separate, separately-baselined exercise.

## 3. What a claim is, and which ones need a source

Verifying every sentence is neither affordable nor meaningful; most of a good KB document is
method, not fact. The existing docs show the split clearly: the coaching-method document is
almost entirely *how to coach* (structure, tone, how to phrase a nudge), while the six-pillars
document carries numeric targets and named risks.

A claim is **load-bearing** if the agent could act on it or repeat it to a user as fact:

- a **numeric threshold or target** ("7 to 9 hours", "150 minutes a week", "14 units");
- a **named risk, red flag or escalation trigger** ("hopelessness means refer");
- a **causal or epidemiological statement** ("poor sleep raises X");
- a **recommendation to do or avoid something**.

A claim is **not** load-bearing, and needs no source, if it is:

- **method or structure** ("open with the wins, then at most three watch items");
- **tone or framing** ("warm, never shaming");
- an **explicitly illustrative example** (marked as such);
- a **scope boundary the brief itself sets** ("this agent does not diagnose").

The classifier is a model call, so it is fallible in one direction that matters: missing a
load-bearing claim means shipping it unverified. Therefore the bias is asymmetric and stated
in the prompt: **when uncertain, classify as load-bearing.** An over-classified claim costs a
verification round; an under-classified one is the failure this whole pass exists to prevent.

## 4. The core fork: how to verify without the model marking its own homework

Three options, and the choice matters more than anything else here.

- **(a) The drafting model cites from memory.** It writes "(WHO, 2020)" from what it recalls.
  **Rejected outright.** Hallucinated provenance is worse than no provenance: it is
  unfalsifiable, frequently wrong in specifics, and it *looks* rigorous, so it defeats the
  human review that would otherwise catch the claim. This is the single worst outcome
  available and it is also the cheapest, which is exactly why it must be ruled out in writing.
- **(b) A second model call checks the first.** Better, but two models agreeing is not
  evidence when neither has read the source. It launders a guess into a verdict.
- **(c) Fetch, quote, then verify.** Sources are actually retrieved and stored; every citation
  must carry a **verbatim span** from the stored source; a **deterministic check** confirms
  that span literally appears in the stored text; and a separate judged step asks whether the
  span actually supports the claim.

**Locked: (c).** The reasoning is the same shape as the deriver DSL in the domain-package
contract: put a deterministic, pinnable gate wherever one is possible, and be explicit about
the part that remains model-judged.

What the deterministic half buys, precisely: **fabricated citations become structurally
impossible.** A citation that does not quote real text from a really-fetched document cannot
pass, no matter how plausible it reads. That is the highest-frequency and highest-liability
failure, and it is caught by string comparison rather than judgement.

What it does **not** buy, stated so nobody reads more into it: the span check cannot tell
whether the span *supports* the claim, whether the source is current, or whether the claim is
true. Support is a judged step (§6). Currency is a source-policy question (§5). Truth is not
in scope for any automated pass and the contract will not claim it.

## 5. Source policy: an allowlist, because "authoritative" cannot be model-judged

Asking a model "is this an authoritative source?" reintroduces exactly the problem (c) was
chosen to avoid. So the domain declares its acceptable sources, and the builder may cite
nothing else.

- **Health-related domains** (the rubric's existing `health_related` flag decides this, so
  there is no second switch to keep in step) require a **curated allowlist** of guideline-class
  publishers: WHO, NICE, NHS, CDC, Cochrane, and named national equivalents. The allowlist
  lives in the domain package, is hand-authored, and is the one part of KB provenance that is
  never model-generated.
- **Non-health domains** relax the requirement but not the mechanism. **Amended 2026-07-29:
  reaching this branch now requires an explicit human override** (`FACTORY_ALLOW_NON_HEALTH=1`,
  see `factory/paths.py` HEALTH_ONLY). Isaree builds clinician-facing agents, so
  `health_related: false` is not a product case, and it relaxes TWO protections at once and
  silently: the mandatory safety dimension and this allowlist. Leaving that decision to a
  model writing its own rationale is the accident waiting to happen; the override exists for
  non-health TEST FIXTURES (`domains/agenda`), not for briefs. A meeting-agenda agent
  has no WHO equivalent, and demanding one would produce theatre. Such a domain may cite the
  brief itself or material supplied with it, and must state a rationale, mirroring the pattern
  `validate_rubric` already enforces for `health_related: false`. **The no-fabrication rule
  and the budgets still apply in full**; only the publisher constraint relaxes.

**Fetched sources are stored, content-addressed**, exactly as the twin and judge caches are.
Three reasons: the span check must be reproducible offline; a run must be auditable after the
fact without re-fetching; and a source that changes under us must be detectable rather than
silently re-interpreted.

## 6. The citation record

One `kb/citations.md` per KB build, plus a machine-readable `kb/citations.json`. Each entry:

```json
{"claim_id": "six-pillars#sleep-target",
 "claim": "Adults should aim for 7 to 9 hours of sleep.",
 "doc": "lifestyle-medicine-six-pillars.md",
 "source": {"publisher": "NHS", "title": "...", "url": "...",
            "fetched": "2026-07-29", "sha256": "..."},
 "span": "<verbatim text from the stored source>",
 "support": {"verdict": "supports|partial|contradicts|absent", "why": "one sentence"}}
```

`span` is checked deterministically against the stored source. `support` is the judged step,
and it is a **four-way verdict on purpose**: a binary yes/no hides the two most interesting
outcomes. `partial` (the source is close but weaker or narrower than the claim) is the common
real case and should force a rewrite of the claim rather than a pass. `contradicts` is rare
and is the single most valuable thing this pass can find, so it must be a distinct outcome
that can be counted, not collapsed into "not supported".

## 7. What happens to a claim that does not verify: a ladder, not a judgement call

Deterministic, in this order, so the outcome does not depend on how the day is going:

1. **`supports`** with a valid span: the claim stays, with its citation.
2. **`partial`**: the claim is **rewritten down** to what the span actually supports, then
   re-verified once. Rewriting *up* is never allowed.
3. **`contradicts`**: the claim is **removed**, and the contradiction is recorded in the build
   report rather than silently dropped. A contradicted claim is a finding about the drafting
   model and should be visible.
4. **`absent`, or no allowlisted source found after N attempts**: the claim is **removed**.
5. After removals, the doc is re-checked against what the brief asked it to cover. **If the
   doc no longer covers its purpose, the doc is REFUSED**, not shipped gutted.
6. A KB where a required document is refused **fails the build**. It does not ship a partial
   KB with a warning, because a warning at the bottom of a build log is not a control.

This is the same honest-refusal path `generate_rubric` and `gen_domain` already take. The
factory has repeatedly chosen "refuse and say why" over "ship something weaker", and this is
the case where that choice matters most.

## 8. Budgets (design.md §12), enforced here rather than advised

Deterministic, offline, golden-pinnable: **≤7 documents**, **≤30 pages each**, with a
**10,000-word per-document warning threshold**. Enforced at build time and again by the
packet builder, per §12.

**The warn threshold must stay strictly below the hard cap.** As originally specified both
were 15,000 words (30 pages at the 500-words-per-page convention this contract adopts, since
Markdown has no pages), which made the warning unreachable: any document big enough to trip
it had already failed the cap and been rejected. A fuel gauge whose low-fuel light comes on
at empty. Amended 2026-07-29 to 10,000 words (20 pages), so it is a genuine early signal with
room before the wall; a golden pin now asserts the two numbers cannot silently converge
again.

One thing worth carrying over from `design.md` §15: at the documented cap, a single maximum
size document is roughly 20k tokens and **cannot fit an 8K context under any protocol**. So a
KB that satisfies the budget can still be unusable by the shipped model. The builder should
warn when a document exceeds what the twin can read whole, because "within budget" and
"readable" are different properties and only one of them is checked today.

## 9. What this contract explicitly does not promise

- **It does not make the KB useful to the shipped model.** The retrieval twin measured a
  **0% unaided tool-calling floor** at 1.7B: the model never once reached for a document.
  A perfectly cited KB may therefore never be read. Provenance and utility are separate
  problems, already separately measured, and neither excuses skipping the other. Do not let
  a good citation rate be reported as if it were evidence the agent uses the KB.
- **It does not establish truth**, only attribution (§1).
- **It does not audit the existing KB** unless Option B in §2 is chosen.

## 10. Golden pins to add

Everything here is offline and deterministic; the judged step is stubbed exactly as the judge
is stubbed elsewhere.

1. **Span check.** A citation whose span is not a literal substring of the stored source is
   rejected. Includes the near-miss cases: whitespace-normalised match, changed digits,
   a span spanning a paragraph break.
2. **Allowlist.** A citation to a publisher outside the domain's allowlist is rejected in a
   health-related domain, and a non-health domain with no rationale is rejected.
3. **The ladder.** Each of the four verdicts produces its stated outcome, `partial` rewrites
   downward and re-verifies once, and a rewrite that broadens the claim is rejected.
4. **Refusal propagates.** A doc that loses its purpose is refused, and a KB missing a
   required doc fails the build rather than warning.
5. **Budgets.** 8 documents fails; a 31-page document fails; a 16k-word document warns but
   passes; a document too large for the twin's context warns.
6. **Fabrication is impossible by construction.** A citation with a fabricated URL and a
   plausible span cannot pass without a stored source.

## 11. Build order

1. **The record + the deterministic checks.** `kb/citations.json` schema, span verification
   against stored sources, allowlist enforcement, budgets. No model calls at all; entirely
   golden-pinnable. This is the half that carries the guarantee.
2. **The fetch-and-store layer.** Content-addressed source cache, provenance metadata,
   re-fetch detection.
3. **The claim classifier and the drafting pass**, with the uncertain-means-load-bearing bias.
4. **The judged support step and the ladder**, including the build report that surfaces every
   `contradicts` and every removal.
5. **A real build**, on a non-health domain first (cheaper, lower stakes, and it exercises the
   relaxed path) and then the lifestyle domain if and only if §2 Option B is chosen.

**Docs ship with the phase**, per the standing rule.

## 12. Open questions this contract does not settle

- **§2's retro-fit decision is Bart's**, and nothing should be built on the assumption that
  run 1's KB will be re-verified.
- **Who curates the allowlist, and how often.** A guideline publisher list ages. There is no
  proposal here for review cadence.
- **Source currency.** The span check proves a source said something on the day it was
  fetched. It does not notice that a 2019 guideline has been superseded. Detecting
  supersession is a genuinely harder problem and is out of scope; the stored `fetched` date at
  least makes staleness visible to a human.
- **Cost.** Fetching and judging every load-bearing claim across 7 documents is the first part
  of this pipeline with a real per-run bill. It has not been estimated, and it should be before
  step 4 is built.
- **Whether a KB doc should be chunked at build time** to fit the twin's 8K window, or left
  whole and chunked at retrieval. §8 flags the tension; it does not resolve it.

## 13. Build step 1 log (2026-07-29) — the deterministic half is BUILT

**Landed:** `factory/kb.py`. Citation record schema, span verification against a
content-addressed source store, allowlist enforcement keyed off the rubric's existing
`health_related` flag, the ladder's verdict-to-action mapping, and the §12 budgets.
**No model calls anywhere in the module**, so all of it is golden-pinnable offline.
`golden_check.py`: 495 -> 528.

**The guarantee now holds mechanically.** A citation cannot pass unless it quotes a span
that literally appears in a source that was really fetched and stored, and the store is
re-hashed on every read so an entry edited after the fact is rejected rather than trusted.
Mutation-tested, and unusually for this project **all five mutations were caught on the
first attempt**: removing the minimum-span rule, normalising digits away, trusting a
tampered store entry, treating a missing source as empty text, and disabling the allowlist.

**Two decisions inside the span check worth stating**, because both are places where a
looser choice would have quietly hollowed out the guarantee:

- **Whitespace is normalised; nothing else is.** Line wrapping is formatting, so a span
  quoted across a line or paragraph break must still match. But every word and every digit
  must match exactly, so "7 to 9 hours" -> "6 to 9 hours" fails. Normalising case or
  punctuation would begin excusing real edits, so it stops there.
- **A span must be at least 40 characters.** Without a floor, a citation quoting "the"
  matches every source ever fetched and passes. That is the difference between a check and
  a ritual, and it is pinned.

**A collision in `design.md` §12's own numbers, found by writing the pin.** §12 states both
"<=30 pages" per document and a "~15k words/doc warn threshold". At the 500-words-per-page
convention this module adopts (Markdown has no pages, so the convention has to be stated),
30 pages IS 15,000 words. The two are the same number, so **the warn threshold is
unreachable**: anything that trips it has already failed the hard cap.

**RESOLVED 2026-07-29 (Bart's call): the warn moves down to 10,000 words** (20 pages),
leaving a real early signal before the 30-page wall. The pin inverted with it: instead of
recording the collision, it now asserts the warn threshold is strictly below the hard cap,
so the two can never silently converge again, and it exercises the case that was
unreachable before (a 12,000-word document that warns without erroring).

**Still to build:** step 2 (fetch-and-store layer), step 3 (claim classifier and drafting
pass), step 4 (the judged support step and the ladder applied, with a build report that
surfaces every `contradicts` and every removal), step 5 (a real build, non-health domain
first). The source store is gitignored alongside `runs/` and `cache/`, so the audit trail
is local to the machine that ran the build; publishing it would mean committing third-party
source text.
