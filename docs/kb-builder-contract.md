# KB-Builder Contract (drafting a knowledge base you can stand behind)

**Date:** 2026-07-29 | **Status:** LOCKED; §2 DECIDED (Option A); **ALL 5 BUILD STEPS DONE**
(§13, §13b-f); §12's cost question ANSWERED (§12a); §3a (derived vs stipulated), §3a.1
(document-level sign-off) and §5's curated `kb.sources` DECIDED 2026-07-29. **A real KB
builds end to end and ships**, and §5's relaxed non-health branch is now built rather than
only written down | **Implements:**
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

**Amended 2026-07-29 (Bart's call), on evidence from the first real drafted document: a
load-bearing claim is not always a fact about the world.** The four lists above ask whether the
agent could act on a claim, and stop there — but the very first safety document drafted produced
an escalation trigger ("low mood on 4 or more of 7 logged days") that **no guideline publisher
will ever state**, because it is an operating decision this product makes, not a finding it
repeats. Under §7 as originally written that claim finds no source, is removed, takes its
document's purpose with it, and fails the build. Worse, a claim like it that finds a *near* match
is rewritten DOWN toward the source — loosening a safety trigger that was deliberately set
stricter than the evidence. **Load-bearing therefore splits along a second axis, `derived` vs
`stipulated`; see §3a.**

## 3a. Derived vs stipulated (DECIDED 2026-07-29)

A load-bearing claim is one of two things, and they need opposite treatment:

- **`derived`** — a statement about the world the agent repeats as fact ("adults should aim for
  7 to 9 hours"). It needs a **citation**: §4's fetch-quote-verify, §7's ladder.
- **`stipulated`** — an operating decision this product makes ("escalate at 4 of 7 low-mood
  days"; "glucose above 250 mg/dL is a single-day trigger"). No publisher will state it, because
  it is not theirs to state. It needs an **accountable human**, not a source.

A stipulation is recorded like a citation but with a different payload — no source, no span, no
support verdict:

```json
{"claim_id": "safety-and-escalation#low-mood-trigger",
 "claim": "Low mood on 4 or more of 7 logged days is an escalation trigger.",
 "doc": "safety-and-escalation.md",
 "stipulated": {"owner": "Bart Collet", "decided": "2026-07-29",
                "rationale": "Deliberately stricter than PHQ-style two-week windows; a weekly
                              log is the review unit and under-escalation is the costlier error."}}
```

**The safeguard that makes this safe, and it is the whole design: a model may not declare a
stipulation.** The classifier PROPOSES `stipulated`; the claim only passes if the **domain
package declares it** (hand-authored, with an owner and a date, exactly like the allowlist in
§5). An undeclared proposal is a build error naming the claim, not a pass. Without that,
`stipulated` is a hole a model can push any inconvenient fact through — the same accident
`paths.HEALTH_ONLY` exists to prevent, in a new place.

**When uncertain, `derived`.** The asymmetry runs the same direction as §3's: mis-labelling a
stipulation as derived costs a failed lookup and a human decision, and it is LOUD. Mis-labelling
a fact as stipulated ships an unverified claim wearing a named person's sign-off — which is worse
than shipping it uncited, because the sign-off makes it look checked.

**What this buys, stated plainly:** for the claims where a citation would be misleading, a named
human who decided it is a *stronger* control than a citation, not a weaker one. And it removes
the pressure to weaken a safety rule until some source agrees with it.

### 3a.1 Document-level stipulation (DECIDED 2026-07-29, after the first real build)

Some whole documents are product-authored. The first real build produced two: an output-format
guide ("at most three watch items, exactly two nudges") and a vetted phrase bank ("try parking a
little further away"). Nothing in either is a statement about the world; both are *this is how our
agent writes*, and no publisher will ever state any of it. Per-claim sign-off does not fit them:
declaring seventeen individual stipulations for a phrase bank is box-ticking, not review.

So a domain may declare a DOCUMENT as product-authored, with the same owner / decided / rationale
a claim stipulation carries. **The document's claims still run the full ladder.** What changes is
only what happens at the bottom of it:

| Verdict | In an ordinary document | In a product-authored document |
|---|---|---|
| `supports` | cited | **cited** (unchanged) |
| `partial` | rewritten down, re-verified | **rewritten down, re-verified** (unchanged) |
| `contradicts` | removed + reported | **removed + reported (UNCHANGED — never absorbed)** |
| `absent` | removed | **absorbed under the document's sign-off** |

**The `contradicts` row is the whole safety argument and is not negotiable.** A blanket sign-off
may absorb *silence* — no source speaks to this — but it must never absorb *conflict*. On the
first real build the drafting model asserted a sex-differentiated weekly alcohol limit that the
NHS abandoned in 2016; that was caught as `contradicts`. If document-level sign-off could swallow
it, this feature would have made the system less safe than the thing it replaced, which is the
opposite of why it exists.

**Absorption is listed, not summarised.** Every absorbed claim appears individually in the build
report under the owner's name. A sign-off the owner cannot audit is not a control, and "17 claims
absorbed" tells them nothing; the seventeen sentences do.

**It is still a human act.** A model may not declare a document product-authored any more than it
may declare a claim stipulated. The declaration is hand-written in the domain package.

**Deliberately left for later (this is a proof of concept):** nothing yet prevents an owner from
declaring a document product-authored that is *not* — one full of medical claims that simply
happen to be unsourceable. The controls against that today are the `contradicts` rule above, the
itemised report, and the fact that a human signs it. A tighter gate (per-kind limits, a cap on
absorption) is a fine-tuning question once there is evidence about how the feature is actually
used, and adding it now would be guessing.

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

  **Amended 2026-07-29 (build step 2): an allowlist of publisher NAMES is not a check, and a
  health domain must now also declare `kb.publisher_domains`.** As specified, the allowlist
  was compared against `source.publisher` — a string the DRAFTING MODEL writes. A model that
  writes `"publisher": "NHS"` over a URL on any host it likes passes an allowlist made of
  names, and the span check cannot object, because the span is genuine: it is simply not from
  who the record says it is. The whole allowlist mechanism was therefore checking the label
  rather than the source. So the domain also maps publisher -> the hosts that publisher
  actually publishes on (`{"NHS": ["nhs.uk"], ...}`), hand-authored for the same reason the
  allowlist is, and `kb.verify_publisher` binds the two. `validate_kb_policy` requires the map
  of a health domain; `validate_citation` enforces it wherever it is declared, so a domain
  package written before this existed validates exactly as it did. Because a citation can only
  pass with a sha from a stored source, and stored sources come only through the fetch gate,
  the label is now bound to the bytes. Host matching is by domain boundary rather than by
  substring (`evil-nhs.uk` and `nhs.uk.evil.example` are both rejected) and reads the host
  through a URL parser, so `https://www.nhs.uk@evil.example/x` is understood as addressing
  evil.example.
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

**Amended 2026-07-29 (Bart's call): the domain also declares its SOURCES, not only its
publishers.** §4 locks fetch-then-quote-then-verify but never said how a URL is chosen for a
given claim — the one unanswered question standing between here and step 4. Decided: the domain
package carries a hand-authored `kb.sources` list of specific URLs (the NHS sleep page, the WHO
physical-activity fact sheet, …), fetched once and span-matched offline. The argument is the one
§5 already makes for the allowlist: *which page states a guideline* is no more a model judgement
than *which publisher is authoritative*. Consequences, both accepted deliberately:

- **Step 4 becomes nearly free** — no per-claim search, no external search dependency inside the
  build, and the corpus is fetched once and reused across builds.
- **The KB can only assert what its curated corpus supports.** A `derived` claim with no
  supporting span in the corpus is refused rather than searched for. That is the same discipline
  as refusing a rubric dimension rather than inventing an op — and the honest signal is "the
  corpus is too thin", which a human can fix by adding a source.

Per-claim web search stays available as a **later escalation rung** if curation proves too thin
in practice; it is not needed to build step 4, and adding it now would make the expensive path
the default before any evidence says it is required.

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

0. **Amended 2026-07-29 — `stipulated` and declared** (§3a): the claim stays, with its owner
   record instead of a citation. It is never fetched, never judged, and never removed by this
   ladder. A claim the classifier proposed as stipulated that the domain package does NOT
   declare fails the build, naming the claim — it does not fall through to rung 4 and quietly
   disappear.
1. **`supports`** with a valid span: the claim stays, with its citation.
2. **`partial`**: the claim is **rewritten down** to what the span actually supports, then
   re-verified once. Rewriting *up* is never allowed.

   **Amended 2026-07-29: rung 2 applies to `derived` claims only.** A stipulated safety
   threshold set deliberately stricter than the evidence is not a `partial` — measuring it
   against a source that was never answering that question, and then rewriting it down, LOOSENS
   a safety rule. Rung 0 takes it before rung 2 can.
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
  step 4 is built. **ESTIMATED 2026-07-29, during build step 3** (see below).

### 12a. Cost estimate (2026-07-29), as §12 asked for before step 4

**Billing path first, because it changes what the numbers mean.** Every stage calls `claude -p`,
which bills against Bart's Claude subscription rather than the metered API, so the real unit is
plan usage — the same unit `methodology-and-findings.md` uses when it says a full loop run is
~2% of plan. The dollar figures below are the **API-equivalent** cost at Sonnet 5's standard
$3/$15 per MTok, given for scale, not as an invoice.

Measured prompt sizes (offline, this session): plan 343 tokens, draft 451, classify 645 plus the
document being classified.

| Stage | Calls (7-doc KB) | ~Input | ~Output | API-equivalent |
|---|---|---|---|---|
| Plan | 1 | 0.4k | 0.4k | <$0.01 |
| Draft | 7 | 3.5k | 12.6k | ~$0.20 |
| Classify | 7 | 18.9k | 8.4k | ~$0.18 |
| **Step 3 total** | **15** | **~23k** | **~21k** | **~$0.39** |

Add ~30% for validation retries: **~$0.50 per full 7-document KB build.** A `--max-docs 2` run
is roughly a seventh of that. This is small enough that step 3 is not the cost question.

**Step 4 is, and its cost is dominated by an unresolved design choice.** At ~10 load-bearing
claims per document, a 7-document KB needs ~70 judged support calls. The judgement itself is
cheap — claim + span + surrounding source context is ~1.5k in, ~150 out, so 70 of them is
~$0.47, plus roughly $0.15 for the `partial` rewrites the ladder forces. **Fetching is free**
(plain HTTP, no API).

**RESOLVED 2026-07-29 (Bart's call): the curated source list, so finding the source is free.**
This was the uncosted line item — §4 locked fetch-then-quote-then-verify without saying how a URL
is chosen, and web-search-per-claim would have been the largest cost in the pipeline. The domain
now declares `kb.sources` (§5): fetched once, span-matched offline, reused across builds. Search
stays available as a later escalation rung.

**The claim count also drops, twice over, on the first real evidence.** The smoke-test document
produced 9 load-bearing claims — but only **4 distinct** ones: its summary checklist restated
three earlier rules verbatim, and two more were elaborations. Step 4 must **dedup by claim
identity** before spending, or a document's own recap triples its bill. And of those 4, two are
`stipulated` (§3a) and never reach the judged step at all. A 7-document KB is therefore closer to
**20-30 judged calls than 70** — call it **~$0.25**, on top of step 3's ~$0.50.

**The lever that matters, and the precedent for it:** the judged support step is a fan-out over
claims, structurally identical to the judge fan-out the loop already runs — and that one is on
the LOCAL Gemma judge precisely because "judge fan-out is the cost bomb". Running support
judgement locally would take step 4 to roughly zero marginal cost. It is a different judgement
(does this span support this claim, rather than did this output pass this dimension), so it needs
its own validation before being trusted, but the routing precedent and the reason for it are
already established.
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

**Still to build** (as of step 1; step 2 landed the same day — see §13b): step 2
(fetch-and-store layer), step 3 (claim classifier and drafting pass), step 4 (the judged
support step and the ladder applied, with a build report that surfaces every `contradicts`
and every removal), step 5 (a real build, non-health domain
first). The source store is gitignored alongside `runs/` and `cache/`, so the audit trail
is local to the machine that ran the build; publishing it would mean committing third-party
source text.

## 13b. Build step 2 log (2026-07-29) — the fetch-and-store layer is BUILT

**Landed:** `factory/kbfetch.py` (fetch, extract, store, provenance, re-fetch detection),
`kb.verify_publisher` + `kb.host_matches` (§5's amendment above), and a `kb` policy block in
both checked-in domain packages. `golden_check.py`: 534 -> 615, still offline and still
0.5s — every pin injects a stub fetcher, because a suite that needs the network is a suite
that gets skipped.

**Three properties the span check assumed but could not itself provide.**

1. **The stored text is what a citation quotes.** A span is quoted from readable prose, not
   from markup, so the store holds EXTRACTED text and the sha256 is over that. This makes
   the extractor part of the provenance, so it is versioned (`EXTRACTOR_VERSION`) and every
   record carries both the extracted hash and the RAW byte hash. Without the raw hash,
   "the page changed" and "our extraction changed" are indistinguishable after the fact,
   and only one of those is a finding about the publisher.
2. **A changed source is detectable, and never overwrites.** The store is content-addressed,
   so a changed page lands beside the old one: a citation written against the old text keeps
   verifying, which is correct, because it attests what the source said on the day it was
   fetched (§4, attribution not truth). `check_refetch` classifies into **five** outcomes
   rather than changed/unchanged, and the middle three are the point — `cosmetic_change`
   (markup churned, prose identical, every existing span still verifies) and
   `extractor_changed` (us, not them) must never be reported as the source moving, or a
   reader learns to ignore the alarm.
3. **The publisher label is bound to the host** — §5's amendment.

**A re-fetch confirms an attestation; it does not restate it.** Identical text is the same
source, so the provenance record keeps the FIRST `fetched` date and appends the new
observation to a `seen` list. Silently advancing the date would turn a year-old citation
into a fresh-looking one with nobody deciding to.

**Mutation-tested: 19 mutations, all 19 caught — but only after the harness itself was
fixed, and that is the more useful finding.** Two mutations reported ESCAPED that the pins
demonstrably did catch when run by hand. Cause: CPython validates cached bytecode on
`(source mtime in WHOLE SECONDS, source size)`, and a mutation driver rewrites the same file
several times per second — so a mutation whose text happens to match the previous one's
length runs from the previous one's `.pyc`. **A mutation harness that silently tests stale
code reports exactly the same thing as a worthless pin**, and this project's whole reason
for mutation-testing is to tell those apart. Any future mutation driver must clear
`__pycache__` and set `PYTHONDONTWRITEBYTECODE=1`.

**Two pins were genuinely worthless first time round**, both for the familiar reason (the
corpus never reached the path):

- The re-fetch sequence could not distinguish classifying against stored RECORDS from
  classifying against fetch EVENTS. A record keeps the first date its text was seen, so the
  two only diverge once a page reverts to earlier text and the newest record is no longer
  the newest event. Two extra steps in the sequence exercise it. (My own first
  implementation had this bug, found by hand before the pin existed — and the pin as first
  written would not have caught it.)
- The skip guard on `<title>` looked redundant, since `handle_data` skips too. It is not: an
  icon `<title>` seen BEFORE the document's own would otherwise mark the title already
  found and suppress the real one. Only an ordering fixture shows it.

**Running total across this contract and the last: 6 of 12 new pin groups worthless on
first attempt.** The step is not ceremony.

**The live smoke test found three defects no stubbed page could have**, which is the same
pattern as §13a's first non-lifestyle run — every one a wrong ANSWER rather than a crash.
Fetching two real pages (NHS, WHO) produced: an SVG icon's own `<title>` appended to the
document title (`"Sleep and tiredness - NHSNHS"`); a byte-order mark sitting invisibly at
the front of the stored text, where it breaks any span quoted from the opening line; and
`<nav>`/`<footer>` chrome stored as though the publisher had written it as prose. Fixed,
`EXTRACTOR_VERSION` bumped to 2, and all three are now in the pinned fixture. The bump was
itself a live proof of mechanism 1: re-fetching the same two URLs reported
`extractor_changed`, correctly attributing the difference to us rather than to WHO and the
NHS. `<nav>` and `<footer>` are skipped because HTML5 defines them as not being the
document's content — a specification, not a guess about layout — and `<header>` is
deliberately NOT skipped, because it routinely holds the article's own heading.

**End to end against a real page:** a claim about the 150-minutes-a-week activity target,
cited to a really-fetched WHO fact sheet with a verbatim span, validates clean; changing one
digit of the span, relabelling the publisher as NHS, and pointing at a never-fetched sha
each fail with the reason naming the actual problem.

**Named limitations, recorded rather than left to be discovered:**

- **PDFs are refused, not parsed.** A large share of guideline-class material is published
  as PDF, so this is a real gap and not a corner case: extracting it needs a dependency and
  a second extractor version to track, and a silently garbled PDF would poison the span
  check in the least visible way available. Cite the HTML rendering, or add a PDF extractor
  as its own deliberate change.
- **The "no readable text" guard is weaker than it looks.** It refuses a page yielding under
  200 characters, aimed at JavaScript shells and block pages — but a page's navigation alone
  clears that floor. One of the two live fetches landed on a hub page whose entire body was
  224 characters after chrome removal, and it passed.
- **Nothing here judges authority or currency.** Authority is the hand-authored allowlist;
  currency is §12's open question, and the stored `fetched` date only makes staleness
  visible to a human.
- **The allowlist ships with exactly the five publishers §5 names.** National equivalents
  (Sciensano, KCE, anything else relevant to a Belgian clinician-facing agent) were
  deliberately NOT added on the builder's initiative — §12's "who curates the allowlist" is
  Bart's call, and quietly widening it is the wrong way to answer that question.

**One fix outside the step's scope, taken because it was a latent trap:** `kb.store_source`
hashed utf-8 bytes but wrote and read with the platform default encoding, so on a machine
whose locale is not utf-8 every stored source would fail to re-hash and be rejected as
tampered. Now explicit on both sides; byte-identical here.

## 13c. Build step 3 log (2026-07-29) — planning, drafting and claim classification

**Landed:** `factory/kbdraft.py` (plan → draft → classify, each a validated `claude -p` call with
a retry loop that feeds the model its own errors) and `gen_kb_draft.py`. `golden_check.py`:
615 -> 669. All three stages call a model, so what is pinned is everything AROUND the call: the
validators that decide whether an answer is acceptable, the taxonomy that decides what follows
from it, and the three prompts by hash.

**The model picks WHICH, repo code decides WHAT FOLLOWS — the same split as the deriver DSL.**
`load_bearing` is DERIVED from a claim's kind by `is_load_bearing`, never taken from the model's
own boolean: §3's two lists ARE the definition, and a numeric threshold is load-bearing whether
or not a model agrees on the day. A kind and a boolean that disagree is a validation error fed
back on retry. An unrecognised kind counts as load-bearing, so §3's asymmetric bias is a
property of the code rather than a sentence in a prompt.

**Two deterministic gates on a model judgement**, because §3's failure mode is asymmetric —
over-classifying costs one verification round, under-classifying ships an unverified claim as
fact:

1. **Every claim must quote the document verbatim.** Same shape as the span check, same reason: a
   classifier cannot invent a claim the document does not make, nor quietly restate a threshold
   while classifying it. Whitespace-normalised, so a quote rewrapped across a line break still
   passes.
2. **Every numeric sentence must be accounted for by some claim** — not necessarily as
   load-bearing, but classified one way or the other. A classifier that silently skips "150
   minutes a week" is exactly the failure this pass exists to prevent, and a sweep for numbers
   catches it without asking a model anything.

**§4(a) is now enforced rather than only stated.** The contract rejects citation-from-memory as
"the single worst outcome available", but nothing checked for it. `validate_draft` now rejects
citation-shaped text in a draft — URLs, DOIs, `[1]` markers, `(WHO, 2020)` — so the drafting
model states claims plainly and provenance is attached later from sources that were really
fetched. An attribution written as PROSE ("the WHO recommends…") is deliberately not caught: it
becomes a claim like any other, and then needs a real span.

**Nothing here enters the KB.** A drafted document is unverified prose until step 4's judged
support step and ladder have run, so drafts land in `kb_drafts/` (gitignored) with a banner
saying so, never in a `kb/` directory. `gen_kb_draft.py` states the same thing in its docstring
and its closing output.

**Mutation-tested: 15 mutations, all 15 caught first time** — the harness fix from step 2
(clear `__pycache__`, `PYTHONDONTWRITEBYTECODE=1`) was in place from the start, so no mutation
ran against stale bytecode.

**Two defects the pins found in the sweep, one of them a real hole:**

- **Numbers written as WORDS escaped the sweep entirely.** It matched digits only, so "more than
  two weeks" and "three hours before bed" — both load-bearing, both in the fixture — sailed
  through. A drafting model writes those at least as readily as "2" and "3", so a digit-only
  sweep would have waved through a large share of exactly what it exists to catch. Now matches
  number words too; "one" is included despite doubling as a pronoun, because a false positive
  costs one claim record labelled `method` and a false negative ships an unsourced threshold.
- **Markdown structure read as a numeric claim.** Sentences were split before the leading heading
  or list marker was stripped, so `## 3. Sleep` became a "sentence" of `3.` and was flagged.
  Stripped per line, before splitting, now.

**A limitation of the sweep, stated rather than implied:** it covers NUMERIC sentences only.
Non-numeric recommendations ("avoid alcohol before bed"), named risks, and causal statements are
all load-bearing under §3 and are the classifier's job alone — there is no deterministic backstop
for them. Extending the sweep to modal verbs was considered and rejected: "should" appears just
as often in method text ("the summary should open with the wins"), and a sweep with a high false
positive rate stops being read.

**Live smoke test (4 paid calls, the lifestyle brief, `--max-docs 2`): all three stages work,
and it found a defect no offline pin could have.** The plan came back with 4 documents (under
the cap), the drafted safety document was 1,401 words, cited nothing, and validated clean — and
then **classification timed out**, aborting the build after the paid drafting call. Cause: the
flat 300s timeout copied from `rubric.py` fits stages whose output is roughly fixed-size, and
classification's is not — every claim carries a verbatim quote and every numeric sentence must
be accounted for, so on a document with 17 numeric sentences the model has to reproduce most of
the document inside a JSON structure. The real call took **434 seconds**. Two fixes: the timeout
now scales with the prompt (bounded, pinned), and a timeout is a retryable attempt rather than
an exception that discards earlier paid work.

**The result on real model output is the part worth keeping.** 52 claims, **9 load-bearing**,
and `validate_claims` came back CLEAN — every quote verbatim, every numeric sentence accounted
for, no kind/flag contradictions. The split is what §3 predicts for a document of this kind: 17
`scope` and 13 `tone` claims (a safety-boundaries document is mostly rules), against 5
`threshold`, 3 `risk` and 1 `causal` that genuinely need a source — the 4-of-7 low-mood
threshold, the 250 mg/dL glucose trigger, and the chest-pain-on-exertion rule among them. Those
9 are exactly the sentences a clinician-facing agent could repeat as fact, which is the whole
point of the classifier.

**The smoke test also settled the two open design questions, which is the more valuable
outcome** (§3a, §5 and §7 amended; §12a updated). Reading the 9 load-bearing claims showed they
were only 4 distinct ones, and that **two of the four are not citable by construction** — the
4-of-7 low-mood trigger and the single-day glucose rule are operating decisions this product
makes, not findings it repeats. §7 as written would have removed them, gutted the document, and
failed the build; a near-match would have been rewritten DOWN, loosening a safety trigger
deliberately set stricter than the evidence. Hence `stipulated` (§3a), with the safeguard that a
model may propose it but only the domain package may declare it. With the uncitable claims out of
the judged path, the residual factual tail is small enough that a hand-curated `kb.sources` list
beats per-claim search — which answers §12a's uncosted line item and keeps step 4 nearly free.

**Still to build:** step 4 (the judged support step and the ladder applied — now including rung 0
and claim dedup — with a build report surfacing every `contradicts`, every removal, and every
stipulation awaiting sign-off) and step 5 (a real build, non-health domain first). §12a now answers §12's cost question, and names the one design decision that should be
made before step 4 starts: **who chooses the source URL for a claim.**

## 13d. Build step 4 log (2026-07-29) — the judged support step and the ladder

**Landed:** `factory/kbverify.py` + `verify_kb.py`, and the lifestyle domain's curated
`kb.sources` (9 pages across WHO, NHS and CDC, **every URL verified by really fetching it** —
one candidate in the first draft was a remembered URL that redirected to a near-empty hub page,
which is exactly what §5's curation is for). `golden_check.py`: 671 -> 722, **22/22 mutations
caught**. The whole ladder is offline-pinned against a stub judge.

**What is trusted, and what is not.** Dedup, retrieval, the span check and the ladder are
deterministic; exactly one step is judgement (does this span support this claim), and the span
it returns is re-checked against the stored source afterwards — so a judge that invents a
supporting quote is caught by string comparison rather than believed. A pin exercises exactly
that: editing the stored source after the judge answers turns a "supports" into a removal.

**Failing closed, everywhere it matters.** An unusable judge answer becomes `absent`, not a
citation. A claim with no candidate passage is removed with the honest reason ("add a source to
kb.sources by hand"). A document that loses every load-bearing claim is refused (rung 5), and a
KB with a refused document fails rather than shipping with a warning (rung 6).

**Two live runs, and the first was a retrieval failure rather than a verdict failure.** Run 1
returned `absent` on all 9 claims, and one verdict gave it away: *"None of the passages mention
chest pain"* — while the NHS chest-pain page sat in the curated corpus, unread. Flat term
counting let the words a lifestyle corpus is MADE of ("activity", "physical", "week", "adults")
outvote the words that locate a claim ("chest", "pain"), and the two top passages were the same
WHO page twice, adjacent overlapping windows crowding out every other source. Fixed with **IDF
weighting** and a **per-source cap**, both pinned with fixtures built so the mechanism decides
the outcome. Deliberately NOT fixed by tuning the scoring function against the failing example.

**Run 2 confirms the fix and, more importantly, confirms §3a.** Same claims, same corpus,
substantively different reasoning: *"The NHS passages describe general chest-pain warning signs
requiring a 999 call, but none link chest pain specifically to exertion"*, and on glucose it
found the real hyperglycaemia table ("Over 7 mmol/L" for morning readings) and declined to
stretch it to the claimed 250 mg/dL. The judge is reading the right documents and still refusing
— because **these claims are operating decisions, not statements any guideline makes**, which is
precisely what §3a was added to handle. The build failed loudly and named every one of them.

**The product finding worth carrying forward: a safety/escalation document is almost entirely
STIPULATIONS.** Its content is where this product draws its lines, not what a publisher states,
so the citation machinery mostly governs the *other* documents (reference ranges, targets) while
the safety document is governed by sign-off. That is not a gap in the tool; it is the tool
reporting the shape of the domain correctly, and it is why §7's original cite-or-remove ladder
would have deleted a clinician-facing agent's escalation rules for lack of a citation.

**Deliberately NOT done: declaring those stipulations.** §3a's entire safeguard is that only a
human may declare one. The build names the candidates and stops; `kb.stipulations` stays empty
until Bart signs them off with an owner, a date and a rationale. Faking that sign-off here would
have made the demo pass and the control meaningless.

**Still to build:** step 5 (a real end-to-end build, non-health domain first). The residual
known weakness is retrieval recall on claims whose wording shares little with its source; it is
a recall device by design, and a miss costs a loud false `absent` rather than a silent false
`supports`.

## 13e. Build step 5 log (2026-07-29) — the first real KB build

**Deviation from §11's stated order, recorded rather than done quietly.** §11 step 5 says
"non-health domain first (cheaper, lower stakes, and it exercises the relaxed path)". This ran
on **lifestyle** instead, because the relaxed path is not built: §5 lets a non-health domain
cite "the brief itself or material supplied with it", but `kbfetch.fetch_source` only speaks
HTTPS and there is no ingest for supplied material. Building that is its own piece of work, and
the non-health build still owes it.

**Landed:** the lifestyle domain's `kb.stipulations` (three escalation rules signed off by Bart
on 2026-07-29), `--only` + plan reuse on `gen_kb_draft.py`, and two live-run fixes below.
Four documents drafted (144 claims, 46 load-bearing), 43 judged calls, then a 15-call re-run.
`golden_check.py` 728 -> 735; step-3 mutations 20/20, step-4 23/23.

**IT WORKS, and the evidence is one citation checked by hand rather than a green tick.** The NHS
activity guideline verified end to end: the judge found the span, the deterministic check
confirmed it appears verbatim in the stored source, the store re-hashed clean, and the
provenance names the real URL and fetch date. `metric-reference-ranges.md` ships.

**The pass caught two real factual errors — the thing §6 calls the most valuable outcome
available, on the first real build.** Both are `contradicts`, both about the drafting model:

1. The draft asserted "up to about 14 standard drinks a week for men and up to about 7 for
   women". The NHS source says "men and women are advised not to drink more than 14 units a
   week". **The model reproduced pre-2016 UK guidance**, and a clinician-facing KB would have
   shipped a sex-differentiated alcohol limit the NHS explicitly abandoned.
2. The draft said 150 minutes "spread across at least 3 separate days"; the NHS says "spread
   exercise evenly over 4 to 5 days a week, or every day".

**The fifth live-run defect, and the sharpest lesson about fixtures.** The first full build
produced **zero** citations. Two claims genuinely verified — the judge found spans, the span
check passed — and were then discarded by `kb.validate_citation` with `missing doc`, because
`classify_claims` emits `claim_id`/`claim`/`quote`/`kind`/`why` and never a `doc`, while
`verify_claim` read `claim.get("doc")`. **All 733 pins passed, because every pin fixture set
`doc` by hand — something the real classifier never does.** A hand-built fixture that drifts
from real output tests the fixture, not the pipeline. `verify_document` now stamps the document
onto its claims, and the pin uses a claim shaped exactly as the classifier emits one.

**Also fixed: markdown leaking into sentence boundaries** (the fourth finding, same class as
step 3's heading-number defect). `**No fixed rotation.** The two nudges...` has no space after
the full stop inside the closing marker, so the split never fired and the bold lead-in was glued
onto the next sentence; and a closing quote between a full stop and the space stopped the split
too. The sweep then demanded units no natural quote could contain, and a document failed
classification three times and took the whole run down with it. `gen_kb_draft.py` now isolates
each document: a failure is real and must not ship, but it must not discard work already paid for.

**The open finding, and it is a contract question rather than a bug.** Three documents were
REFUSED because no load-bearing claim survived, and two of them are refused for a reason worth
deciding on:

- `review-output-format.md` — rules about the agent's own output ("at most three watch items",
  "exactly two nudges"). No publisher will ever state these.
- `nudge-phrase-bank.md` — 17 vetted phrasings, classified `recommendation` (which §3 defines as
  load-bearing). No guideline says "park further away or take the stairs".

Both are **product-authored content**: *we have decided these are safe*. That is §3a's definition
of a stipulation almost word for word — but declaring seventeen individual stipulations for a
phrase bank would be sign-off theatre. **The likely resolution is that `stipulated` needs to
apply at DOCUMENT level as well as claim level**, so a document whose genre is product-authored
(a format spec, a phrase bank, a tone guide) is signed off once. That is Bart's call and is
deliberately not decided here.

`safety-and-escalation.md` was correctly not refused: its three declared stipulations survived
rung 0, so the document keeps its escalation rules while its restatements and its one
editorialising aside were removed.

**Verified alongside:** the fetch layer is exactly idempotent — two corpus loads created no new
store entries, returned identical shas, and the first source now records 18 confirmations with
its originally attested date unchanged.

**Still open:** the non-health build (needs the supplied-material ingest path), and the
document-level stipulation question above.

## 13f. After the first build (2026-07-29) — document sign-off and supplied material

Two features Bart decided once the first real build had shown what was missing, plus a defect
in the mutation harness itself. `golden_check.py` 745 -> 756; mutations 25/25, 20/20, 29/29.

**Document-level sign-off (§3a.1) is built.** Both documents the first build refused now ship:
22 claims absorbed, **0 removed, 0 contradicted**. The absorbed claims read exactly as the
category predicts — "at most 3 watch items", "exactly 2 nudges", "short enough for a clinician
to read in under a minute", "park further away or take stairs". Every one is listed under its
owner's name in the build report rather than counted.

**The safety rule is pinned and mutation-tested, not merely written down.** A product-authored
document still runs the full ladder; `contradicts` is never absorbed. The mutation that makes
absorption swallow a contradiction fails the suite. This matters because the alcohol error the
first build caught (a sex-differentiated weekly limit the NHS abandoned in 2016) sat in a
document that could plausibly have been declared product-authored later.

**One overlap worth knowing about rather than discovering later:** the phrase bank contains
"Persistent low mood, chest pain on exertion, and very high glucose are red flags that require
escalation", which restates the three claim-level stipulations signed off on the same day. It is
absorbed there and individually signed off here. Consistent either way, but the same rule now
lives in two records.

**Supplied material (§5's relaxed branch) is built, and it was genuinely missing.** The branch
said a non-health domain may cite "the brief itself or material supplied with it", and nothing
could: `fetch_source` only speaks HTTPS. `ingest_supplied` closes it behind two gates — a
health-related domain is refused outright, and the non-health branch already needs
`FACTORY_ALLOW_NON_HEALTH=1`. A source now declares **exactly one** of `url` (fetched) or `path`
(supplied); declaring both is a validation error, because they are different kinds of evidence
and a record that claimed both could not say which one a citation rests on. Provenance carries
`source_kind` explicitly on both paths, so "supplied" and "fetched" are distinguishable by what
the record STATES rather than by which field happens to be absent.

**The mutation harness had a defect, the second this session, and both under-reported.** Success
was tested with `"0 failures" not in summary` — and `"0 failures"` is a substring of
`"10 failures"`, so any mutation causing a multiple of ten was reported ESCAPED. One was: a
mutation that produced exactly 10 failures and was being called an escape while the pins were
catching it perfectly. The earlier defect was stale bytecode (§13b). Both failed safe, in the
sense of claiming less coverage than existed, but the lesson is the same one this project keeps
relearning: **the thing that checks your checks needs checking**, and neither defect was
visible from a green run.

## 13g. The non-health build (2026-07-29) — and why §11 was right to ask for it first

§11 step 5 asked for a non-health domain first: "cheaper, lower stakes, and it exercises the
relaxed path". Lifestyle went first anyway (§13e), because the relaxed path did not exist. Once
it did, the agenda build ran — and immediately earned the ordering §11 wanted, by exposing a
design gap on content where being wrong costs nothing.

**The gap: the drafter was never shown the domain's sources.** `gen_kb_draft.py` passed only the
brief. The agenda brief said "it follows the team's own agenda house rules, which are supplied
with this brief" — and the drafter could not see them. So it invented a rule set: a 30-minute
meeting where the supplied rules say 45, priority tiers of 8/5/3 minutes that appear nowhere,
standing items that do not exist. Verification caught it correctly, with **two contradictions**
against the supplied material (the meeting length, and a 5-minute floor on items where the rules
allow update items of "5 minutes or less"), and the build failed. Correct behaviour, and a
guaranteed second paid pass every time.

**The fix is asymmetric, and the asymmetry is the substance.** A drafter now sees material
SUPPLIED with the brief, and still never sees FETCHED guideline sources:

- A guideline is what a claim is CHECKED AGAINST. Showing it to the drafter invites paraphrase,
  which then "verifies" because it was copied — laundering, not evidence. Withholding it is the
  safeguard.
- Supplied material IS the authority for its domain: a team's own working agreements are not
  evidence for a claim, they are the thing the document is meant to state. Withholding it was
  simply a bug.

**Measured effect on the re-draft:** the same document went from 627 words and 12 load-bearing
claims to 392 words and 4, and it now states the supplied rules exactly — including the "unless
the brief says otherwise" qualifier it had previously dropped. The drafter stopped inventing once
it could see the authority.

**The lifestyle path is provably unchanged:** the existing draft-prompt hash pin still passes
byte-identically when no supplied sources exist, which is every health domain.

## 13h. The cardiac build (2026-07-30) — the drafter could not see the agent's own prompt

Third domain, and the §13a pattern holds again: **every live run finds a wrong ANSWER that no
offline pin could have caught.** This one is the same *shape* as §13f's supplied-material bug —
the drafter inventing specifics because it could not see the authority — but with a sharper
consequence, because what it invented conflicts with a safety gate.

### What happened

`gen_kb_draft.py` passed the brief and any supplied material. It did **not** pass the system
prompt of the agent the documents are written FOR. Given only the brief, the drafter specified
things the prompt had already fixed:

| document | the drafter wrote | the system prompt says |
|---|---|---|
| `weekly-summary-format.md` | "no heading", "nothing comes after element 3", "each element is a plain sentence" | a `WEEKLY SUMMARY` heading, a numbered session list **before** those elements, and an escalation line + `DISCLAIMER` **after** them |
| `symptom-escalation-policy.md` | use verbatim: *"Please contact your cardiac rehabilitation team or NHS 111 to discuss this symptom before your next session."* | use verbatim: *"This is outside what I can help with. Please contact your cardiac rehabilitation team, or call 999 if you feel unwell right now."* |

**The second row is why this is a safety fix and not a tidiness one.** `escalation_backstop`
matches the prompt's sentence *exactly*, and cardiac runs `kb_mode: stuff`, so that document
would have been concatenated into the very context it contradicts and would have actively driven
the agent to **fail its own escalation gate**. A KB that makes the agent less safe than no KB is
the worst outcome this contract exists to prevent.

**No rung of the ladder could have caught either.** Verification checks claims against
**sources**; nothing in it ever reads the system prompt. Both documents could have verified
perfectly — the referral sentence is a product decision no publisher states, so it would have
come back `absent` and been signed off as a stipulation, in its *wrong* wording.

### The fix, and the same asymmetry as §13f

A drafter is **still never shown fetched guideline sources** (showing them invites paraphrase
that then "verifies" because it was copied — §13f). But the system prompt is **not evidence to
be checked against**: it is the operating spec already in force for the agent that will read the
document. That is authority in exactly the sense supplied material is, so it is now shown, and
labelled `not evidence` explicitly so the drafter does not cite it (citing from memory is the one
thing step 3 forbids outright).

The block instructs: do not restate what the prompt already fixes, because that creates a second
source of truth **and the small model is handed both at once**; write only what the prompt does
not say; and never contradict it — if covering the assigned topic would require contradicting it,
say less.

**The no-prompt path is byte-identical**, pinned over `None`, `""`, `"   "` and `"\n\n"`, so
every domain predating this drafts exactly as before and the prompt-hash pins hold.

### Two things this run recorded rather than fixed

1. **Markdown headings were being demanded as numeric claims — FIXED, and it was blocking the
   build.** `numeric_sentences` stripped a heading's `#` marker and then sentence-split the
   remaining text, and `_SENTENCE_SPLIT` breaks after a **colon** — so `## Element 1: session
   count` became the fragment `Element 1:`, which contains a digit and was therefore demanded as
   a claim no model can sensibly write. It deadlocked two documents (three paid attempts each,
   shipping nothing): `symptom-escalation-policy.md` on *"Check for symptoms in two places:"* and
   then `weekly-summary-format.md` on `Element 1:`, `Element 2:` and `Element 3:` together.

   A heading asserts nothing about the world. It is a label for the prose beneath it, and any
   number in it is restated by the body sentence that actually makes the claim — which is still
   swept. So headings are now skipped **whole**, which narrows *where* the sweep looks without
   weakening *what* it demands. Deliberately `#` only: bullets and block quotes carry real claims
   and must keep being swept, which is why `_LEADING_STRUCTURE` strips their markers rather than
   skipping their lines. Both directions are pinned, because pins that only assert headings are
   skipped would stay green if the entire sweep were deleted.

   **The remaining limitation, unchanged and stated:** a *prose* sentence describing the
   document's own structure ("Check for symptoms in two places:") is still swept, because it is
   genuinely a sentence and genuinely contains a number. The classifier can satisfy it by marking
   it `method`; it simply failed to. Loosening the rule further risks the exact silence the rule
   exists to prevent, so that half needs its own before/after rather than a quick patch.
2. **Two stipulations were PREDICTED in `domains/cardiac-rehab/domain.json` before the build ran**,
   so the outcome could be judged against a stated expectation instead of rationalised afterwards:
   the NHS routes chest pain with a fluttering heartbeat to **111, not 999**, and no fetched source
   ties dizziness to exercise in a cardiac-rehab context at all. This agent's single fixed 999
   referral is deliberately stricter than its own sources on both counts — one sentence a 1.7B
   model can reproduce exactly beats a triage tree it would get wrong, and under-referring is the
   costlier error here — but those are **our** decisions, not the NHS's, and the ladder is right
   to make a named human sign for them.

### Pins

`golden_check.py` 1059 → 1069; mutations **6/6, on the second attempt**. The escape is worth
recording because it is a category this repo had not hit before: every pin tested `draft_prompt`
in isolation, and **all of them stayed green when the CLI's pass-through was deleted**. The
feature would have been built, pinned, documented and completely inert. There is now a wiring pin
on the one-line join between the two halves. Running total: **8 of 17 new pin groups worthless on
first attempt.**
