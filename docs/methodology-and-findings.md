# How we built the factory, and what we learned

A plain-language account of building the Isaree Agent Factory: the method we
followed, what worked, what did not, and what genuinely surprised us. For the
technical decision record see `design.md`; for the live working state see
`CONTINUATION.md`; for how a measurement instrument fails SILENTLY -- twelve
worked examples from a single day, and the eight ways a golden pin can prove
nothing -- see `silent-failure-patterns.md`.

## What the factory does, in one paragraph

A practitioner describes the agent they want. The factory writes the agent's
instructions, invents realistic dummy clients to test it on, runs it on an
exact local copy of the small on-device model Isaree ships, scores the results,
and then repeatedly edits the instructions until they stop improving. A human
pastes the finished packet into Isaree and checks it once. Nothing is published
automatically.

## The method

**Start from a proven manual case, not from abstractions.** Before any
automation existed we had already built and hand-tested one real agent (a
weekly lifestyle review coach) with a hand-written scoring rubric. The factory
was built to automate exactly that known-good process, so every automated step
could be checked against a manual answer.

**Build the smallest end-to-end loop first, then fix the weakest link.** The
first version did one persona, one test, one edit. Every session since picked
the single weakest part (cost, resume, variance, data supply, measurement) and
improved only that. At no point was there a grand design waiting to be
assembled; there was always a working loop getting stronger.

**Test on the real thing.** The agent-under-test runs on the exact model
checkpoint Isaree ships to devices, with the same context limit and settings.
A bigger stand-in model would pass tests the real one fails.

**Make the answer key incapable of being wrong.** Test clients are generated
as structured data (steps, sleep hours, drinks per day), and the expected
answers are *computed* from that data by plain arithmetic. The generating
model can be weak or careless; it cannot corrupt the answer key, because the
key is derived, not asserted.

**Keep the expensive part free.** Scoring is the cost bomb: personas times
votes times candidates. Moving the judge onto a free local model (deliberately
a different model family from the agent, so it cannot favour its own style)
cut a run's API cost by roughly fifty-fold. Only the optimiser (a handful of
frontier-model calls per run) costs money.

**Write everything down, and pin what must not drift.** Every decision in a
run is appended to a ledger, so the final report can *prove* claims like "the
optimiser never saw the test set" rather than assert them. The scorer itself
is pinned by golden files: a silent change to the scoring is the one bug the
loop cannot detect from inside, so an external check re-runs it against known
answers before every session.

**Demand evidence before believing an improvement.** Every new mechanism goes
behind a flag, and gets a clean A/B: same code, only the flag differs, at
least three runs per arm. This discipline exists because it caught us out
(see below).

**Measure honestly.** Test clients are split three ways: a tune set the
optimiser sees, a dev set used to accept or reject each edit, and a held-out
set that is scored exactly once, after all decisions are made. Until that
split existed, the "held-out" score was quietly doing double duty as the
accept/reject gate, which biases the reported result upward: you end up
selecting the edit that happens to look best on your test set.

## What went well

- **The cost collapse.** Local judging turned scoring from ~90% of the budget
  into ~2%. That is what makes the whole approach viable: the loop can afford
  to test every candidate on every persona, every round.
- **Derived ground truth.** Not one scoring dispute traced back to a wrong
  answer key. All trust problems lived in the judge and the agent, where we
  could manage them with voting and backstops.
- **The loop genuinely learns.** Run t8 produced the factory's first accepted
  improvement that transferred to personas it had never seen: the whole point
  of the build, demonstrated.
- **Crash-proofing paid for itself immediately.** Runs resume from the ledger
  and all model outputs are cached by content, so a crash or a kill costs
  nothing. This was proven by real crashes, twice, in its first week.
- **Golden pinning caught real drift.** Cheap to write, ran in seconds, and
  turned "did we accidentally change the scorer?" from a worry into a
  non-question.

## What did not go well

- **Our most promising idea was wrong.** Collateral-damage attribution
  (telling the optimiser which passing personas its edits keep breaking, so it
  protects them) was the obvious next lever, well-motivated by data, and built
  cleanly. A proper flag-only A/B found it gave no benefit and a small
  consistent harm. It is switched off. The code stays as a lever to redesign.
- **Binary scores on small test sets invert decisions.** A pass/fail rate on
  six personas hid a real regression behind a rate tie and rejected a
  candidate that had actually reached zero failures. Graded scoring (count
  failures first, then passes) fixed a decision the binary rate got exactly
  backwards.
- **Perfectionist acceptance rules starve the loop.** Requiring zero
  regressions anywhere killed 30 out of 30 candidates in one run. On a small,
  brittle model, every real improvement breaks something small somewhere;
  the workable rule is net improvement plus a generalisation gate.
- **The model ceiling is real.** Some abilities (reliably counting to seven,
  certain safety escalations) did not yield to any amount of instruction
  editing on the shipped 1.7B model. The factory now says so honestly in its
  verdict rather than pretending to converge. That is product signal for
  Isaree (which tasks need a bigger model or more scaffolding), not a failure
  of the loop.

## What surprised us

- **The "noise" was real damage.** We assumed a noisy local judge was killing
  good candidates with random failing verdicts. A replay with confirmation
  votes showed 85% of those suspected-noise failures reproduced: they were
  genuine collateral damage from edits aimed at other personas. Small models
  are brittle *sideways*: fixing one behaviour quietly breaks another.
- **How convincingly a confounded comparison lies.** An early before/after
  comparison "showed" collateral attribution curing the loop's barren rounds.
  It compared runs that differed by three changes, not one, and credited the
  wrong change. The clean A/B refuted it. Lesson, now a standing rule: never
  conclude from a multi-variable comparison.
- **We were fooling ourselves with the test set.** The reported "held-out"
  score was being used to accept or reject every edit, which makes it a dev
  score, not a test score. The fix (a three-way split, with held-out touched
  exactly once) is cheap; noticing it was the hard part.
- **Barren rounds were mostly weather.** Rounds where nothing improved looked
  like a mechanism problem and prompted a whole feature build. Run-to-run
  variance explained most of it; three runs per arm is the minimum before
  believing anything.

## Honest measurement, first result (run t10)

The first run under the three-way split (18 generated personas: 6 tune, 6 dev,
6 held-out) delivered the lesson immediately, and it stings in exactly the
right way:

- The original, unoptimised agent shipped **3 of 6** held-out personas (0.50).
- The loop's selected "best" candidate shipped **2 of 6** (0.33).

In other words: once the test set could no longer influence selection, this
run's accepted edits made generalisation *worse*, not better. The optimiser
climbed the tune-and-dev hill and slid down the held-out one. The ledger
proves the held personas were touched exactly twice, both after all decisions
were made: once under the winning candidate and once under the original
prompt, for the comparison above.

Two more honest flags from the same run: the report's integrity check caught a
tune persona whose "pass" had been carried forward through all three rounds
without re-scoring and did not survive the final three-vote verification; and
the run verdict remains capability-ceiling-hit, not converged. None of this is
bad news about the factory: it is the measurement finally telling the truth,
and it sharpens the next piece of work (giving the optimiser a generalisation
signal, not just a tune signal).

## The first repair attempt, and its honest null (Lever A)

The obvious response to t10 was: if the optimiser overfits because it only ever
sees the tuning personas, tell it how its edits fare beyond them. So we built
exactly that — after each round the optimiser is shown an aggregate note like
"your last winner improved tune but made the validation set worse: pattern
FAILs 1→3". Deliberately aggregate: dimension names and counts only, never the
hidden personas themselves, so it cannot simply start overfitting to *them*
instead.

Then we did what the Phase F lesson demands: a flag-only A/B, three runs per
arm, with the decision rule written down *before* any run started (the honest
held delta decides; the burden of proof is on the feature). The result was a
textbook null: every quality metric — held delta, held rate, dev rate — came
back identical between the arms, and the ledger proves the signal really was
rendered in the ON runs. The feature stays off.

The null is informative twice over. First, methodologically: without the
pre-stated decision metric, the ON arm's slightly tidier mechanics (marginally
more round winners, fewer barren rounds) could have been narrated into a win.
Second, substantively: in *both* arms the accepted edits still hurt held-out
on average. Telling the optimiser its edits don't transfer does not make them
transfer — so the wall is not a feedback gap. Either the fix has to change the
*mechanism* of the edits themselves (forcing worked-example scaffolding on
dimensions that never transfer), or the 1.7B model simply cannot hold these
behaviours at once, and the honest deliverable is documenting that ceiling for
the product.

## The second repair attempt (Lever B): actively worse

If feedback was not the gap, perhaps the mechanism was. The optimiser's own
doctrine ranks worked examples above prose for small models, yet left to
itself it still spends candidates on softer edits. Lever B forced the issue:
any dimension the current best prompt *keeps* failing on the hidden validation
set — two or more gate evaluations in a row — could only be targeted with a
worked example (built from placeholder values, so it cannot smuggle in the
visible personas' specifics). The driver enforced it, rejecting non-compliant
candidates before they cost anything.

Same discipline, same pre-stated decision metric, and this time not a null but
a refutation: the forced arm was worse on *every* signal — held-out, the
validation gate, ships, even loop mechanics. The diagnosis, with hindsight, is
that the two design pressures collide: the loop's variance mitigation works by
spreading bets across genuinely different mechanisms, and forcing one
mechanism collapses that spread; meanwhile worked examples are the most
token-expensive edit under a hard prompt budget, so each forced candidate
crowds out other scaffolding. The feature is off, kept behind its flag like
the others.

That closes the generalisation arc with an honest ranking: feedback (Lever A)
changed nothing, coercion (Lever B) made it worse. What remains is the
conclusion the evidence has pointed at since t10 — the shipped 1.7B model
cannot hold all of this agent's behaviours at once, and the useful deliverable
is the ceiling documented precisely (which dimensions, with what evidence), so
the product can route such briefs to a bigger model or lighter expectations.

## Time and token budget (loose estimates for fellow builders)

Rough numbers, reconstructed from the git history and the run ledgers. The
build was done pair-programming with a coding assistant (Claude Code); "build
time" below is wall-clock time at the desk, with factory runs executing in the
background of later phases.

| Stage | Wall-clock (approx.) | What ran / what it cost |
|---|---|---|
| Design + walking skeleton (12 locked decisions, one-persona loop) | ~1 day | Thinking and writing; negligible API spend |
| T1 harness (twin, judge, optimiser loop, ledger, report) | ~half a day | First runs; a handful of frontier calls |
| Cost fix: judge moved to a free local model | ~1 hour | The decision that made everything after it affordable |
| Loop quality: graded gate, rejection memory, resume, variance (Phases A-C) | ~2 hours | Interleaved short runs (~13 min each on 6 personas) |
| Synthetic data generator with derived answer keys (Phase D) | ~2.5 hours | First generalising win (t8) landed at the end of this |
| Guards + the refuted lever (Phases E-F, incl. the 6-run A/B) | ~half a day | The A/B is the expensive bit: 6 runs at ~50 min of local compute each |
| Honest 3-way measurement split (this document's t10) | ~2 hours build + ~1 hour validation run | Mostly local compute |

Totals across the whole build (16 runs, including all A/B arms):

- **Elapsed:** roughly 3 working days from design doc to honest measurement.
- **Paid (metered) tokens:** ~55 optimiser calls to a frontier model in total,
  each a moderate prompt (the agent's instructions, the failing test rows, and
  the rejection history); call it ~1M tokens across the whole build, i.e. a
  few euros. A single factory run uses only 3-7 such calls.
- **Free (local) compute:** ~1,400 judge calls and ~1,000 agent-under-test
  generations, all on one Mac; on the order of 10-12 hours of background
  machine time across the build. Content-addressed caching means re-runs and
  crash-resumes add nothing.
- **The ratio is the point:** moving the judge local shifted roughly 90% of
  the would-be API bill to 2%. If each judge vote had been a frontier call,
  the ~1,400 votes would have dominated the cost and the A/B discipline
  (six full runs to kill one bad idea) would have been unaffordable; being
  free is what made being rigorous cheap.
- **Assistant time:** the coding-assistant session tokens (reading code,
  writing, debugging) dwarf the factory's own API spend but sit on a flat
  subscription; the marginal cost of a run is the 3-7 optimiser calls,
  i.e. tens of cents.

## What we would tell someone building their own

1. Automate a process you have already done well manually, so every step has a
   known-good answer to check against.
2. Get the evaluation right before optimising anything: an optimiser pointed
   at a biased measure will happily optimise the bias.
3. Make the expensive part cheap (local models are good enough to judge, if
   you vote and verify), and the cheap part rigorous (pin, ledger, A/B).
4. Expect your best idea to be wrong, and build the tooling that can tell you
   so before you ship it.
5. A capability ceiling, found honestly, is a deliverable: it tells the
   product which requests need a bigger model rather than a better prompt.
