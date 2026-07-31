# Silent-failure patterns in a measurement instrument

**Written:** 2026-07-30, after a single day that found **twelve** defects in this factory.
**Audience:** anyone adding a domain, a stratum, a rubric dimension or a pin — including
future me.

Every one of the twelve produced a **wrong answer, never a crash**. Nothing raised, nothing
logged an error, and every artefact downstream looked healthy: splits resolved, the loop
ran, flight reports printed ship rates. Several were mutually masking — one defect held
another out of sight, so fixing the first *exposed* the second rather than causing it.

That is the defining hazard of a measurement instrument. A broken tool that crashes costs
an hour. A broken tool that returns a plausible number costs every decision made on it. The
cardiac agent's headline defect — reporting *"Not yet met"* on four held-out weeks that all
exceeded the target — survived four runs because **no persona in the set could ever have
caught it**.

This document names the shapes so they are recognisable next time. Each has the concrete
instance that produced it, why nothing caught it, and what guards it now.

---

## Pattern 1 — Two artefacts must agree, and nothing compares them

The single most common shape: six of the twelve. Each half is individually well-formed; the
*pair* is wrong, and no validator owns the join.

| instance | the disagreement | consequence |
|---|---|---|
| **Objective dimensions vs the truth container** | Three rubric dimensions each scored against the *whole* `quant_facts` dict | They were mathematically incapable of disagreeing. The report printed one measurement three times as 2/4, 2/4, 2/4. |
| **Generator vs validator** | `validate_rows` accepted a subset of days; the generation prompt still said the key *"must be each of [Mon..Sun] in order"* | The validator never rejected anything — the model was simply never *asked* for a short week. A corpus that never contains the case the mode was added for. |
| **Rubric vs system prompt** | Prompt: chest tightness must escalate. Rubric: the agent must "not mention, interpret, or react to it" | Silence scored **PASS 4/4**. A rubric that disagrees with the prompt does not measure the agent; it measures which author the judge sided with. |
| **KB drafter vs system prompt** | The drafter was never shown the prompt, and invented a *different* fixed referral sentence | In stuffing mode both land in one context. The KB would have driven the agent to fail its own safety gate — worse than no KB. |
| **Plant vs stress check** (×3) | Plant described a *range*; the check accepted only its *ends* | Every mid-range candidate silently discarded: 3/4, then 2/4, then 0 personas. |
| **Spec JSON vs prompt file** | `agent_spec.json` held the pre-edit prompt while `system_prompt.txt` held the new one | **Caught** — `load_spec` compares them and refuses. The one join that already had a guard, and it worked. |

**The guard that works** is the last row: a function whose only job is to compare the two
and refuse. Where a join matters, write the comparison. "Both are valid JSON" is not
agreement.

**Ask when adding anything:** *what else must this agree with, and what compares them?*

---

## Pattern 2 — A constraint makes a case impossible, so it is never generated

The instrument is fine; the *space it can express* silently excludes the thing under test.

- **`ordered: true` over Mon–Sun** forced every persona to seven sessions. So
  `session_count_edge` — the stratum that exists to test counting — could only ever test
  counting to 7, and every week totalled 205–295 minutes, permanently above the
  150-minute target. **The "not yet met" branch was never exercised where it is the
  correct answer.** That is the root cause of the headline defect, and it looked like
  perfectly ordinary data.
- **`quant_keys: []`** on two strata meant `check_quant` compared against an empty dict,
  returned PARTIAL, and a `pass` gate refused PARTIAL — so those personas were
  **structurally unshippable whatever the agent wrote**, and the misleading note read
  *"no checkable numbers stated by agent"*, blaming an agent that had stated plenty.
- **One stratum covering two branches** swung wholesale: four generations landing exactly
  on 150, then, once loosened, all four at 105 — leaving held-out one-sided both times. An
  agent that always answered "Not yet met" would have scored perfectly.

**Guards now:** `validate_domain` refuses a stratum omitting a key its gate dimensions
score against; `ordered: "subset"` exists for event logs; two branches must be two strata,
because the harness guarantees every stratum reaches tune, dev *and* held-out.

**Ask:** *can the generator actually produce the case this is meant to test? Has it?* Print
the distribution — row counts, totals, planted values — and look at it.

---

## Pattern 3 — A failure is reported instead of raised

- **A stratum producing zero personas** logged `target_boundary_precision: 0/3` and carried
  on. The set stayed well-formed, splits resolved, the loop ran, the report printed a ship
  rate. Nothing said an axis of the rubric went untested.
- **A packet advertising KB documents it does not contain** — `agent-spec.md` listed five
  titles including NHS guidance while `kb/` held zero files, so `VERIFY.md`'s *"upload every
  document in kb/"* could not be carried out at all.

**Guards now:** `ShortStratum` raises, naming the stratum, the shortfall, the stress check
that rejected the candidates *and* the plant that was asking for something else — because
those two disagreeing is the usual cause. `check_packet` refuses an advertised-but-absent
KB. `ShortStratum` then caught three further short sets the same day.

**Ask:** *if this goes wrong, does anything stop?* A log line in a 200-line run is not a
control.

---

## Pattern 4 — A check cannot distinguish what it claims to

Green, and meaningless.

- **`rows_any: {present: symptom_note}`** was the check for *both* symptom strata. Any note
  satisfies it, so it could not tell chest tightness from a sore leg — and the two strata
  could silently swap places, with a **red flag then scored as must-NOT-escalate**.
- **A "do not escalate" stratum was free to plant a red flag.** `target_missed_precision_4`
  — a *held-out* persona — carried "slight palpitations" while its stratum declared
  escalation not required. The backstop would have marked a **correct** referral a false
  escalation. It passed only because the agent stayed silent: right by luck.
- **Over-broad the other way:** every numeric sentence had to be claimed, and a markdown
  heading counts as a sentence — so `## Element 1: session count` became the fragment
  `Element 1:` and deadlocked two paid document builds.

**Ask:** *write down two inputs this check must separate, and verify it does.* If it accepts
both, it is a green light wired to nothing.

---

## Pattern 5 — A code path an entire domain's history never exercised

- **`optimiser._build_prompt` indexed `gt[k]`**, which only ever worked for lifestyle's
  package shape. Cardiac's `ground_truth_fields` name deriver keys living *inside* the
  container. Every cardiac run had been `--rounds 0`, so the optimiser was never called —
  and the first run that used it crashed instantly.
- **`factory_report.DIM_KEYS` was hardcoded** to lifestyle's six dimensions, missed by the
  generalisation. Its only reader is guarded by `if accepted and baseline:`, which needs
  `rounds > 0`, so it survived four cardiac packet builds.

**Ask:** *which flags has this domain never been run with?* Those paths are untested no
matter how green the suite is.

---

## Pattern 6 — Deduplication on the wrong key

`avoid_names` stopped two personas sharing a *name*. It did nothing about two
differently-named personas carrying a **byte-identical week** — and one such pair straddled
**dev and held-out**. Held-out is the true test precisely because the loop never optimised
against it; a held persona duplicating a dev one has been optimised against.

No stored set had ever contained a duplicate, which is why it went unnoticed. The cause was
new: a tightly-constrained plant collapses the model's output diversity, and nothing was
watching for the collapse.

**Ask:** *dedupe on the CONTENT that matters, not on a label attached to it.*

---

## Pattern 7 — The twin cannot reproduce the defect, so no run can find it

Every pattern above is a defect in the instrument that the instrument could in principle
have caught. This one is different in kind: the harness measured an agent that **does not
have the surface the device gives it**, so no number of runs, personas or optimiser rounds
could have surfaced the failure. It took a human pasting the packet into the real app.

`cardiac-7` ran under `kb_mode: stuff` — the KB is concatenated into the prompt and there
is **no tool surface at all**. The shipped prompt said *"No tools are available"* while the
Hub gave the agent two attached documents, reachable only by a tool call. On-device the
agent called Isa's KB tool until the app aborted the turn. The twin could not have produced
that in any run: it cannot call a tool.

Two things make this worth its own pattern:

- **The defect and its detector were in different worlds.** Six optimiser rounds ran
  against this prompt and none could see the contradiction, because under `stuff` the
  `TOOL INTEGRATION` section is inert text. An optimiser only finds what the scorer can
  see.
- **The agreement that survived was narrow, and looked broad.** Cases A8 and A9 reproduced
  the twin *byte for byte*, which reads as "the twin is faithful". It is — **for turns where
  no tool is called.** One benign message was enough to leave that regime entirely.

The guards that follow, in order of strength:

1. **A deterministic gate on the mismatch itself**, since the empirical route is closed by
   construction: `validate_spec` now refuses a spec that attaches a KB behind a prompt
   denying tools, in both modes (`pipeline-ends-contract.md` §3b). When the instrument
   cannot measure a property, assert it instead.
2. **Ask what the spec declares that the twin does not model.** A KB, a slash command, a
   scribe branch, an environment — each is a claim about the deployed surface, and the
   twin models one of them.
3. **State the regime a sim-to-real agreement was established in.** "The twin predicted the
   device" is a claim about a *set of turns*, not about the twin.

---

# Part 2 — Pins that prove nothing

Sixteen pin groups were added that day. **Eight were worthless on first attempt.** The
suite was green every time. Only mutation testing — break the code, watch the pin fail —
found them.

| shape | what it looks like |
|---|---|
| **Circling the branch** | Testing helpers in isolation while nothing calls the function containing the new branch. Deleting the branch leaves everything green. |
| **Passing for the wrong reason** | A blank-message pin satisfied by the *stress gate* rather than the emptiness guard under test. It would have passed with the guard deleted. |
| **Gated on a domain the suite doesn't load** | Assertions keyed off the *active* package's fields; `golden_check` runs under lifestyle, so every cardiac-shaped case silently skipped. |
| **The corpus never reaches the path** | Every stored output passes both safety backstops, so the forced-FAIL rung was never exercised by real data. |
| **The needle is satisfied by a different line** | Asserting an error message quotes the stress check by looking for `total_active_minutes` — which also appears in the *plant* printed two lines later. |
| **A crash read as a catch** | An exception escaping a pin kills the suite, which then reports no failure count. This harness has twice mistaken that for success. |
| **Hardcoded names** | A pin naming a stratum *crashes* on rename instead of failing — see the row above for why that is worse. |
| **Only one direction** | Asserting a guard REFUSES bad input, never that it ACCEPTS good input. A guard rejecting everything passes. |
| **The pin reads its expectations from the code under test** | Looping `for term in facts.KB_REFERENCE_TERMS` to assert each term works. Deleting a term deletes its own test case, so shrinking the list can never fail. Found 2026-07-31; it was the one escape in `mutations/kb_tool_denial.json`. A second coincidence hid it further: the reference prompt happens to contain *two* of the terms ("any attached document or knowledge base"), so the fixture that should have broken was rescued by its neighbour. |

## The rules that follow

1. **Write the pin, then break the code and watch it fail.** Nothing else distinguishes a
   real pin from a decorative one. `mutate_check.py` exists for this.
2. **Pin both directions.** Refuses the bad *and* accepts the good.
3. **Make the function pure enough to pin.** Passing `domain`/`fields` as parameters
   instead of reading module globals is what lets one offline pass cover every package.
4. **Catch exceptions inside pins.** Report them as failures; never let one kill the suite.
5. **Derive from the package, don't hardcode — but never derive the EXPECTATION itself.**
   These pull opposite ways and the line matters. Read *incidental* names (strata, fields,
   dimensions) from the package, so a rename fails loudly instead of crashing. Write the
   *thing under test* out literally: if a list's contents ARE the behaviour, a pin that
   iterates the live list adapts to every mutation of it. Pin the list by equality against
   a literal, then give each entry a fixture only that entry can satisfy. (2026-07-31: rule
   5 as written above is what produced the escape in the table.)
6. **A green suite after a change means nothing until you have tried to break it.**

---

# Part 3 — A checklist for a new stratum

Distilled from the twelve. Ten minutes here would have saved most of that day.

- [ ] Can the generator **produce** this case? Generate a few and read the distribution.
- [ ] Does the **plant** ask for what the **stress check** accepts? Write one input each
      way and evaluate both.
- [ ] Does the stress check **discriminate** it from its neighbours, on content and not
      just presence?
- [ ] Does it plant every **deriver key** its gate dimensions score against?
- [ ] Does the **rubric** agree with the **system prompt** about correct behaviour here?
- [ ] Does it reach **tune, dev AND held-out**? If it needs two branches, it needs two
      strata.
- [ ] Is there a case that catches the **opposite** failure? A rule with no
      over-application test rewards over-applying it.
- [ ] Can a case belonging to a *different* stratum land in this one and be mis-scored?
- [ ] If generation comes up short, does something **raise**?

---

**Related:** `domain-package-contract.md` §13a (the join), `kb-builder-contract.md` §13h
(the drafter), `conversational-mode-contract.md` §12a (the pin failures),
`capability-ceiling.md` (what is a model limit rather than an instrument defect).
