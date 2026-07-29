# KB-Builder Contract (drafting a knowledge base you can stand behind)

**Date:** 2026-07-29 | **Status:** LOCKED; §2 DECIDED (Option A); **build steps 1, 2 and 3 of
5 BUILT** (§13, §13b, §13c); §12's cost question ANSWERED (§12a) | **Implements:**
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

**What is NOT costed, because the contract does not yet say who does it: FINDING the source.**
§4 locks fetch-then-quote-then-verify but never says how a URL is chosen for a given claim. If
that becomes a web search per claim it is the largest line item in the whole pipeline and it
scales with claim count; if it is a hand-curated per-domain source list (the same shape as the
allowlist, and the same argument for it), it is free. **That decision should be made before step
4 is built, not during it** — it is worth more than every other number on this page.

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

**Still to build:** step 4 (the judged support step and the ladder applied, with a build report
surfacing every `contradicts` and every removal) and step 5 (a real build, non-health domain
first). §12a now answers §12's cost question, and names the one design decision that should be
made before step 4 starts: **who chooses the source URL for a claim.**
