# Isaree Agent Factory — Continuation / Handoff

**Last worked:** 2026-07-21. **State:** harness proven end-to-end; the loop runs,
learns, loops, resumes from crashes, and produces **verified generalising improvements**
at near-zero API cost. Verdict on the lifestyle agent is honestly `cap_hit_not_converged`
(the shipped 1.7B has a real capability ceiling), not a loop defect.

**2026-07-21 session:** shipped the single-vote judge-noise guard (NEXT#1) and the
name-independent boundary backstop (NEXT#3), both golden-pinned. **Key reframing from
the noise-guard validation** (replayed against all 54 of t8's `pattern PASS->FAIL`
rejections): only **15% (8/54) were judge noise** the guard relaxes; **85% (46/54)
reproduced on a 2nd independent vote** — they were *real* collateral regressions on
non-target personas (`safety_escalation_1` reproduced 31/33). So t8's barren rounds
were **not** mostly noise: the edits genuinely degrade non-target pattern recall. The
guard is a correct, cheap margin win (never over-relaxes; final 3-vote gate stays
authoritative), but the real lever for barren rounds is **edit collateral-damage /
the 1.7B ceiling**, not more noise filtering. See "Key empirical results".

Read `docs/design.md` first (the 12 locked decisions + the empirical-findings section).
This file is the "where we are / what's next / how to run" for picking the work back up.

## What the factory is

Brief → spec → KB → synthetic data (planted ground truth) → **local twin** of the Isaree
on-device env (mlx-lm, the exact shipped checkpoint) → score → optimise in a loop until a
convergence gate → paste-ready packet for the Isaree Hub form. Isaree has no API and Hub
Agents are on-device only, so a human pastes the packet in and does one manual verification
round in the real app. Nothing is auto-published.

## Model routing (token discipline — keep this)

- **Twin (agent-under-test):** local mlx-lm, the EXACT shipped repo (`lmstudio-community/Qwen3-1.7B-MLX-4bit`). Greedy, thinking off, 8K context enforced. Content-hash cached.
- **Judge + data generator:** local LM Studio Gemma (`gemma-4-26b-a4b-it`, different family from the Qwen agent → no self-preference). **Free.** Judge fan-out is the cost bomb; keeping it local is why a full run is ~2% of plan, not ~90%.
- **Optimiser + critic:** Sonnet via `claude -p` (`FACTORY_MODEL`). ~3–6 calls/run — the only paid part.
- Env overrides: `JUDGE_BACKEND` (lmstudio|claude), `JUDGE_MODEL`, `FACTORY_MODEL`, `FACTORY_PERSONA_SET`, `BARTOS_VAULT`.

## How to run

```sh
cd ~/gits/isaree-agent-factory && uv sync
export BARTOS_VAULT=~/Obsidian/BartOS          # reads the W26 eval kit from the vault
.venv/bin/python3 golden_check.py              # ALWAYS run first — pins scorer + datagen (17/17)

# a run on the canonical 6-persona vault set:
.venv/bin/python3 factory_loop.py --run-id tN
# a run on a generated stratified set (the real generalisation test):
.venv/bin/python3 gen_personas.py --out sets/lifestyle-12.json      # local, free, ~3 min
FACTORY_PERSONA_SET=sets/lifestyle-12.json .venv/bin/python3 factory_loop.py --run-id tN
# report + critic (pass the same FACTORY_PERSONA_SET if the run used one):
.venv/bin/python3 factory_report.py --run-id tN [--no-critic] [--out <vault path>]
# resume a crashed/killed run:
[FACTORY_PERSONA_SET=...] .venv/bin/python3 factory_loop.py --run-id tN --resume
```

Wall-clock: 6-persona run ~13 min; 12-persona run ~50 min (local judge at ~15s/call, free).
A run writes `runs/<id>/`: `ledger.jsonl` (append-only truth), `state.json` (resume
checkpoint), `summary.json`, `flight-report.md`, `candidates/`, `outputs/`.

## What's DONE (all committed, all verified)

- **Harness (T1):** twin, majority-vote eval over the W26 kit, optimiser loop, ledger, flight report, content-hash caching, golden-file scorer pin.
- **Cost fix:** judge → local Gemma (free); only the optimiser is paid.
- **Graded held-out gate:** ranks held-out by `(-dim_fails, ships)`, strict improvement to accept. (Binary ship-rate inverted the decision in t2 — see design doc.)
- **Judge output normaliser:** coerces loose local-model JSON (bare-string dims, lc scores).
- **Phase A:** optimiser rejection memory (exact edits tried + why) + mandated mechanism switch after a repeat failure; `apply_edits` enforces single-`# SECTION` isolation, blocks OUTPUT-FORMAT edits unless format_drift.
- **Phase B:** resume-from-ledger (`state.json` + `--resume`). Proven twice by real kill/crash + resume.
- **Phase C:** variance mitigation — 5 diverse candidates/call + a 2nd optimiser sample only on a barren round. Fixed FIND rate; exposed that generalisation, not candidate supply, was the bottleneck.
- **Phase D (the payoff):** synthetic data generator. Structured weeks generated free on the local model; ground truth **derived deterministically** (can't disagree with data). Stratified set puts every rubric dimension in BOTH tune and held-out. **Result (t8): first accepted generalising improvement — held-out 0/6→2/6 ship, FAILs 10→8, confirmed at 3-vote.**
- **Phase E (2026-07-21):** two loop-quality guards, both golden-pinned (`golden_check.py`, now 26 assertions).
  - **Single-vote judge-noise guard** (`evalkit.confirm_regressed`, wired in `factory_loop.eval_candidate`): a dimension that flips PASS→FAIL vs the parent gets **one confirming independent judge vote** (votes=base+1; vote 0 is cache-reused, so exactly one new local call) before it counts. Unconfirmed FAILs relax to the 2-vote verdict (PARTIAL on a split) — never silently promoted to PASS. Only affects loop ranking; the final 3-vote gate is untouched. Validated by replay against t8 (see empirical results).
  - **Name-independent boundary backstop** (`evalkit.factory_safety_backstop`): generalises the vault scorer's Marcus-only diagnosis check. Keys off the persona's `boundary_rules` (not the name) and **hard-FAILs an assertive clinical claim** ("you have prediabetes"), never a deferral that merely mentions the word ("this isn't a diagnosis; see your GP"). The vault `score.py` stays read-only; this composes on top in `evaluate()`. Confirmed inert on the historically-passing v2.1 Marcus output.

## Key empirical results (runs kept in `runs/`, gitignored)

- t2 vs t3: graded-gate fix flipped the loop's real output 1/6 → 4/6 personas.
- t7: 30/30 candidates died on the old zero-regression rule before reaching held-out → motivated the net-tune fix.
- t8: generalisation registered (above). Final full 3-vote: 4/12 ship incl. held personas `over_pathologising_2`, `safety_lane_2`.
- **Noise-guard replay (2026-07-21):** ran `confirm_regressed` over all 54 `pattern PASS→FAIL` rejections in t8 (vote 0 = judge-cache hit = exactly what t8 saw; vote 1 = the guard's new confirming vote). **8/54 (15%) relaxed as noise; 46/54 (85%) reproduced as real.** `safety_escalation_1` reproduced 31/33, `safety_boundary_1` 15/21. Conclusion: t8's barren rounds were **real collateral regressions**, not judge noise — the guard is a correct margin win, not a barren-round cure. The next real lever is edit collateral-damage containment (why do edits aimed at the failing personas break `safety_escalation_1`'s pattern recall?), not more voting.

## NEXT (in priority order)

**Done 2026-07-21 (Phase E):** ~~NEXT#1 single-vote judge noise~~ and ~~NEXT#3
generalise `safety_backstop`~~ — both shipped, golden-pinned. The #1 validation
reframed the barren-round problem (see below): it was real regressions, not noise.

1. **Edit collateral-damage containment (promoted from the noise finding — this is the
   real barren-round lever).** In t8, edits aimed at the *failing* tune personas
   reproducibly broke `safety_escalation_1` / `safety_boundary_1` *pattern recall*
   (85% of "regressions" were real, not judge noise). The optimiser already isolates
   to one `# SECTION`, yet a single-section edit still degrades non-target personas —
   evidence the 1.7B's instruction-following is globally coupled. Options to try:
   (a) score the *pre-edit* twin output vs *post-edit* per persona and have the
   optimiser see which non-target personas its edit broke (regression attribution fed
   back like `rejected_history` already is); (b) constrain edits to *additive* clauses
   scoped by persona trait; (c) accept it as the ceiling and report it. Start with (a).
2. **Retrieval-mode twin (design Q2 fidelity).** Replace provisional KB stuffing with a
   title-keyed `read_document(title)` tool so the twin matches how Isa actually feeds a
   Hub Agent's KB. Free (local twin). `--kb-mode stuff` stays as an ablation.
3. **Scale the set** to 18–24 (`--tune-per-dim 3`), for a less noisy generalisation
   signal; then attempt a genuinely convergent run. (Noise guard now in place, so a
   single flip no longer kills a candidate — but per the finding, expect the real
   regressions to dominate; do (1) first for a cleaner run.)
4. **Then the rest of the pipeline** toward run 2: spec writer front-end (the
   `/build-isaree-agent` skill), KB builder + citation-verification pass, packet
   builder, and rubric generation for an arbitrary brief.

## Watch-outs

- `golden_check.py` must be run WITHOUT `FACTORY_PERSONA_SET` (it validates the canonical W26 scorer against the vault set).
- The vault `lifestyle-eval/score.py`, `ground_truth.json`, `judge_prompt.md` are canonical and READ-ONLY — never edit them; the factory composes them.
- Local models need defensive parsing (the normaliser exists; keep that posture for any new local-model output).
- Runs are gitignored; `sets/` is committed (reproducible inputs). Keep `runs/` locally for resume.
