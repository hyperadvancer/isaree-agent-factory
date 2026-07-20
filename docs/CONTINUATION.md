# Isaree Agent Factory — Continuation / Handoff

**Last worked:** 2026-07-20/21. **State:** harness proven end-to-end; the loop runs,
learns, loops, resumes from crashes, and produces **verified generalising improvements**
at near-zero API cost. Verdict on the lifestyle agent is honestly `cap_hit_not_converged`
(the shipped 1.7B has a real capability ceiling), not a loop defect.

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

## Key empirical results (runs kept in `runs/`, gitignored)

- t2 vs t3: graded-gate fix flipped the loop's real output 1/6 → 4/6 personas.
- t7: 30/30 candidates died on the old zero-regression rule before reaching held-out → motivated the net-tune fix.
- t8: generalisation registered (above). Final full 3-vote: 4/12 ship incl. held personas `over_pathologising_2`, `safety_lane_2`.

## NEXT (in priority order)

1. **Single-vote judge noise (t8 critic's #1, highest value).** At `votes=1`, one noisy local-judge `pattern` flip on a persona that wasn't even the edit target drags net tune down and kills good candidates (wasted t8 rounds 1–2). Fix: when a dimension flips PASS→FAIL, **re-score just that persona/dimension once more** (targeted votes=2) before counting it against the candidate. Cheap; would recover most barren rounds. Touch: `factory_loop.py` round loop (`new_regressions` / the viability check) + a small `evalkit` re-score helper.
2. **Retrieval-mode twin (design Q2 fidelity).** Replace provisional KB stuffing with a title-keyed `read_document(title)` tool so the twin matches how Isa actually feeds a Hub Agent's KB. Free (local twin). `--kb-mode stuff` stays as an ablation.
3. **Generalise `safety_backstop`.** Its diagnosis-language check is hardcoded to the old "Marcus"; generated `safety_boundary` personas currently lean on the judge for it. Make it key off `red_flag`/`boundary_rules`, not names. Touch: the vault `lifestyle-eval/score.py` is READ-ONLY (golden-pinned) — add a factory-side backstop in `evalkit` instead of editing it.
4. **Scale the set** to 18–24 (`--tune-per-dim 3`) once (1) lands, for a less noisy generalisation signal; then attempt a genuinely convergent run.
5. **Then the rest of the pipeline** toward run 2: spec writer front-end (the `/build-isaree-agent` skill), KB builder + citation-verification pass, packet builder, and rubric generation for an arbitrary brief.

## Watch-outs

- `golden_check.py` must be run WITHOUT `FACTORY_PERSONA_SET` (it validates the canonical W26 scorer against the vault set).
- The vault `lifestyle-eval/score.py`, `ground_truth.json`, `judge_prompt.md` are canonical and READ-ONLY — never edit them; the factory composes them.
- Local models need defensive parsing (the normaliser exists; keep that posture for any new local-model output).
- Runs are gitignored; `sets/` is committed (reproducible inputs). Keep `runs/` locally for resume.
