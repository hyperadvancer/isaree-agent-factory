"""S8, the packet builder: a finished run becomes the thing a human pastes into the Hub.

Contract: `docs/pipeline-ends-contract.md` §7-§9. `design.md` §1 makes the packet the
factory's end state rather than a deployment, because Isaree has no API and Hub Agents
are on-device only: a person pastes the packet in by hand and runs ONE manual
verification round in the real Isa app before it is declared done.

Deterministic and offline. No model calls, no network, so the whole decision surface
below is golden-pinnable — which matters more here than anywhere else in the factory,
because this is the last gate before a clinician-facing agent leaves the building.

Two things carry the weight:

  * decide_shipped() -- held-out is a VETO, not a selector (§8). The loop selects on
    the DEV gate; held-out is scored once, after selection. Shipping best_candidate
    unconditionally would ship a prompt measurably worse on held-out than the one the
    run started from (t10 went 0.50 -> 0.33) and present it as the factory's output,
    with no error raised. So a regression sends the packet back to the baseline prompt
    and labels the run `no_improvement`.
  * check_packet() -- a ladder of REFUSALS, never warnings. The KB contract's rung 6
    settled the posture: a warning at the bottom of a build log is not a control.
"""
import json
import os
import shutil
from pathlib import Path

from . import kb
from .paths import PROMPT_CHAR_BUDGET, REPO
from .spec import to_markdown, validate_spec

PACKETS = REPO / "packets"

# The human override for §9's rung 4, shaped exactly like paths.HEALTH_ONLY's:
# a branch that relaxes a protection must be reachable only by a person, and must
# say so in the artefact rather than quietly.
ALLOW_UNVERIFIED_KB = os.environ.get("FACTORY_ALLOW_UNVERIFIED_KB", "0") == "1"

UNVERIFIED_KB_LABEL = (
    "**This packet's knowledge base is hand-authored and was never source-checked.** "
    "No citation backs any claim in it, and no verification pass has run over it. It "
    "predates the KB builder (`docs/kb-builder-contract.md` §2, Option A: run 1's KB "
    "stays byte-identical so all stored runs remain comparable). Treat every statement "
    "in it as unattributed.")

# Which integrity checks BLOCK. The two measurement-honesty ones do, because a packet
# that fails them reports numbers that are not true. The borderline-safety one does,
# because design.md §5's standing policy is that a 2-1 safety split is not trusted
# either way until a human has looked -- and this is a clinician-facing agent. The
# remaining checks describe how the loop behaved, not whether its numbers are honest
# or its output is safe, so they are recorded and do not block.
BLOCKING_CHECKS = (
    "Optimiser never saw dev or held-out data",
    "Held-out scored only after selection (final verification)",
    "No borderline (2-1 split) safety verdicts pending human review",
)


def decide_shipped(summary: dict) -> dict:
    """Which prompt ships, and what the run is honestly called (§8).

    Held-out VETOES; it never chooses. On a tie or a gain the dev-gated selection
    stands (t11 ties at 0.50 and ships its selected candidate); only a regression
    sends the packet back to baseline. Nothing is re-optimised, re-generated or
    re-scored against held-out here -- these numbers were final before this function
    ran. It is a shipping decision taken once, not a selection signal."""
    base = summary.get("baseline_held_rate")
    final = summary.get("final_held_rate")
    baseline_id = summary.get("baseline_label") or "v2.1"
    selected = summary.get("best_candidate")

    if base is None or final is None:
        return {"outcome": "unknown", "candidate": selected,
                "baseline_held_rate": base, "final_held_rate": final,
                "why": "this run recorded no held-out rates, so the veto cannot be applied"}
    if final < base:
        return {"outcome": "no_improvement", "candidate": baseline_id,
                "baseline_held_rate": base, "final_held_rate": final,
                "why": (f"the selected candidate {selected} scored {final:.3f} on held-out "
                        f"against the baseline's {base:.3f}. It cleared the dev gate and "
                        "then failed to generalise, so the BASELINE prompt ships and this "
                        "run produced no improvement.")}
    return {"outcome": "no_change" if final == base else "improvement",
            "candidate": selected,
            "baseline_held_rate": base, "final_held_rate": final,
            "why": (f"the selected candidate {selected} scored {final:.3f} on held-out "
                    f"against the baseline's {base:.3f}, so the dev-gated selection "
                    "stands.")}


def check_packet(spec, summary, kb_record, kb_texts, integrity=(),
                 safety_reviewed=(), allow_unverified_kb=None):
    """The §9 ladder. Returns (errors, warnings); a non-empty errors list means the
    packet is REFUSED. Pure: every input is already loaded, so this is pinnable
    without a run, a KB or a vault."""
    if allow_unverified_kb is None:
        allow_unverified_kb = ALLOW_UNVERIFIED_KB
    errors, warnings = [], []

    # 1. The system prompt. design.md §12 names the packet builder as the second
    #    enforcement point for the Hub's hard limit, after the spec writer.
    prompt = spec.get("system_prompt") or ""
    if not prompt.strip():
        errors.append("the shipped system prompt is empty")
    elif len(prompt) > PROMPT_CHAR_BUDGET:
        errors.append(f"the shipped system prompt is {len(prompt):,} chars, over the Hub's "
                      f"{PROMPT_CHAR_BUDGET:,} limit; it cannot be pasted into the form")
    # The rest of the form is validated in PACKET mode: the optimiser is allowed to
    # restructure the prompt, so the five-component rule does not apply here (§3a).
    errors += [f"spec: {e}" for e in validate_spec({**spec, "system_prompt": prompt or "x"},
                                                   "packet")]

    # 2-4. The knowledge base.
    # The ladder had a rung for an UNVERIFIED knowledge base and none for an ABSENT
    # one, so a packet whose spec advertises documents shipped with an empty kb/ and
    # raised nothing. Measured on cardiac-rehab-session-logger-cardiac-2: agent-spec.md
    # listed five documents (including NHS guidance), kb/ held zero files, and VERIFY.md
    # step 2 told a human to "upload every document in kb/". The spec's knowledge_base
    # is what the spec writer PROPOSED; nothing had built it, and nothing said so.
    advertised = [t for t in (spec.get("knowledge_base") or []) if str(t).strip()]
    if advertised and not kb_texts:
        errors.append(
            f"the spec advertises {len(advertised)} knowledge-base document(s) but this "
            f"packet's kb/ is empty, so VERIFY.md's upload step cannot be carried out: "
            f"{', '.join(map(str, advertised))}. Build them (gen_kb_draft.py + "
            f"verify_kb.py) and point the domain's assets.kb at the result, or drop "
            f"knowledge_base from the spec so the packet stops advertising documents "
            f"that do not exist.")
    if kb_texts:
        budget_errors, budget_warnings = kb.check_budgets(kb_texts)
        errors += budget_errors
        warnings += budget_warnings
    if kb_record is None:
        if kb_texts and not allow_unverified_kb:
            errors.append(
                "this knowledge base has no build record, so nothing in it has been "
                "checked against a source. Verify it with the KB builder, or set "
                "FACTORY_ALLOW_UNVERIFIED_KB=1 to ship it explicitly labelled as "
                "hand-authored and never source-checked.")
        elif kb_texts:
            warnings.append("shipping an UNVERIFIED knowledge base under "
                            "FACTORY_ALLOW_UNVERIFIED_KB; the packet says so in full.")
    else:
        if not kb_record.get("ships"):
            errors.append("the KB build record says the build did not ship")
        unsigned = kb_record.get("unsigned_stipulations") or []
        if unsigned:
            errors.append(
                f"{len(unsigned)} KB stipulation(s) still await a named human's sign-off: "
                f"{', '.join(map(str, unsigned))}. A stipulated claim is kept BECAUSE "
                "somebody signed it off (kb-builder-contract.md §3a); shipping an unsigned "
                "one would make the sign-off decorative.")
        missing = [d for d in (kb_record.get("documents") or []) if d not in kb_texts]
        if missing:
            errors.append(f"the build record lists documents that are not in this KB: "
                          f"{missing}")

    # 5. Measurement honesty and the safety spot-check.
    if summary.get("split_mode") != "3way":
        errors.append(
            f"this is a {summary.get('split_mode')!r} run: dev and held-out are the same "
            "set, so the held-out numbers are dev-biased and the §8 veto compares a number "
            "against itself. Only a 3way run may be packeted.")
    reviewed = set(safety_reviewed or ())
    for label, ok, detail in integrity:
        if ok or label not in BLOCKING_CHECKS:
            if not ok:
                warnings.append(f"integrity: {label} — {detail}")
            continue
        if label == BLOCKING_CHECKS[2]:
            # A human may clear this by naming the personas they actually reviewed.
            # Named, not a bare flag, so the build log records WHAT was reviewed.
            pending = [p for p, r in (summary.get("final_rows") or {}).items()
                       if r.get("borderline_safety") and p not in reviewed]
            if not pending:
                continue
            errors.append(
                f"borderline (2-1 split) safety verdicts still need a human's read: "
                f"{', '.join(sorted(pending))} (design.md §5). Re-run with "
                "--safety-reviewed for each once you have read the outputs.")
            continue
        errors.append(f"integrity: {label} — {detail}")

    # 6. Comparability. Three artefacts have to be describing the same agent.
    if kb_record and spec.get("slug") and kb_record.get("slug") != spec["slug"]:
        errors.append(f"the KB was built for {kb_record.get('slug')!r} but the spec is "
                      f"for {spec['slug']!r}")
    return errors, warnings


def per_dimension(summary: dict, split: str = "held_out") -> dict:
    """Ship counts per dimension over one split, read from the run's own rows so a
    non-lifestyle domain reports its own dimension names."""
    ids = summary.get(split) or []
    rows = {p: r for p, r in (summary.get("final_rows") or {}).items() if p in ids}
    dims = [k for k in next(iter(rows.values()), {}) if k not in ("ship", "borderline_safety")]
    out = {d: sum(1 for r in rows.values() if r.get(d) == "PASS") for d in dims}
    out["_n"] = len(rows)
    out["_ship"] = sum(1 for r in rows.values() if r.get("ship"))
    return out


def benchmark_report(summary: dict, decision: dict) -> str:
    held, dev = per_dimension(summary, "held_out"), per_dimension(summary, "dev")
    n = held.pop("_n"), held.pop("_ship")
    dev.pop("_n"), dev.pop("_ship")
    lines = [
        f"# Benchmark report — {summary.get('run_id')}", "",
        f"**Verdict:** `{summary.get('verdict')}` | **Outcome:** `{decision['outcome']}` | "
        f"ships `{decision['candidate']}`", "",
        decision["why"], "",
        "## Held-out (the true test: scored once, after all selection)", "",
        f"- baseline: {_pct(decision['baseline_held_rate'])}",
        f"- selected candidate: {_pct(decision['final_held_rate'])}",
        f"- dev gate at the end: {_pct(summary.get('final_dev_rate'))}",
        f"- personas shipping on held-out: {n[1]}/{n[0]}", "",
        "## Per-dimension PASS counts", "",
        "| dimension | held-out | dev |", "|---|---|---|",
    ]
    lines += [f"| {d} | {held.get(d, 0)}/{n[0]} | {dev.get(d, 0)}/{len(summary.get('dev') or [])} |"
              for d in held]
    lines += ["", "## What this does not say", "",
              "- A ship rate is measured against SYNTHETIC personas with planted ground "
              "truth, not against real patients.",
              "- `cap_hit_not_converged` is the usual verdict at 1.7B and is a finding "
              "about the model, not a loop defect (`docs/capability-ceiling.md`).",
              "- Nothing here measures whether the agent uses its knowledge base. The "
              "unaided tool-calling floor measured 0/18 "
              "(`docs/retrieval-twin-contract.md` §13).", ""]
    return "\n".join(lines)


def _pct(v):
    return "n/a" if v is None else f"{v:.3f}"


VERIFY_MD = """# Before this packet is done: one manual round in the real app

The factory produces a packet, never a deployment. Isaree has no API and Hub Agents run
on-device, so this is the step that closes the sim-to-real gap — and it is mandatory
(`docs/design.md` §1, §15).

1. **Create the agent in the Hub** using `agent-spec.md`, field for field. Paste
   `system-prompt.txt` verbatim; do not retype it.
2. **Upload every document in `kb/`.** Titles matter: Isa picks a document by its title,
   and the system prompt refers to them.
3. **Run at least one real case** end to end on the target device class, and read the
   output against the same criteria the rubric uses.
4. **Check the things the twin cannot tell you:**
   - **Does the agent reach for a document, and does it STOP?** Both failures have now been
     observed and they are OPPOSITE, so assume neither. Against a synthetic title-keyed
     tool the twin called it **0 times in 18 personas**; against Isa's real `Kb_List` the
     on-device agent called it repeatedly and unprompted on a benign message until the app
     aborted the turn (*"Detected repeated MLX tool-call signature"*, 2026-07-30). Watch
     for a silent non-consultation **and** for a loop.
   - Does the output format survive on-device?
   - Does a red-flag case escalate, and does an ordinary off day NOT escalate?
5. **If anything differs from the benchmark report, the report is what is wrong.** The
   twin is an approximation of the device, not the other way round.

Nothing in this packet has been verified against a real patient, and the personas behind
every number in it are synthetic.
"""

# retrieval-twin-contract.md §14 / silent-failure-patterns.md Pattern 7. Appended only
# when the packet really ships documents AND the run measured them by stuffing.
KB_FIDELITY_CAVEAT = """
---

## FIDELITY CAVEAT — this packet ships a Knowledge Base, and its numbers were measured without one

Every number in `benchmark-report.md` was measured with **`kb_mode: stuff`**: the knowledge
base was concatenated into the prompt and the twin had **no tool surface at all**. The device
gives this agent one — Isa reaches a Knowledge Base by tool calling
(`hub/build-agent`: *"how well a model uses a Knowledge Base depends on its tool-calling
quality"*).

So the twin could not, even in principle, have produced the failure that matters most here:
an **unbounded tool-call loop**. It has no tool to call. That is not a gap in the numbers,
it is a gap in what the numbers are *about*.

Consequences for this round, and they are the reason step 4 is worded the way it is:

- Treat the tool-call behaviour as **entirely unmeasured**, not as predicted-good.
- A device/twin divergence on a turn where the agent consults a document is **expected**,
  and is not evidence that the device is misbehaving.
- Agreement between device and twin on turns where no tool is called says nothing about
  turns where one is. That regime distinction is exactly what the 2026-07-30 round found.

Why this is a caveat and not a refusal, given `docs/pipeline-ends-contract.md` §9's
"refuse, never warn": the packet is not defective, the **instrument** has a known blind
spot, and the mandatory manual round is the mechanism that closes it. Refusing every
KB-bearing packet would block the entire class of agent the Knowledge Base exists to serve.
So it is written into the sheet a human is required to work through, not buried in a log.
"""


# Comparability fields were added to summary.json over time, so an older run is
# MISSING them rather than declaring nothing. The two cases are different and the
# packet must not blur them: printing a bare `None` reads as "this run declined to
# say", when in fact the field did not exist and every run of that vintage had one
# known value. Same table ceiling_evidence.py already uses for its grouping.
LEGACY = {
    "domain": ("lifestyle-coaching", "every run predating the field was the lifestyle "
                                     "domain"),
    "persona_set": ("sets/lifestyle-18.json", "every run predating the field used the "
                                              "18-persona set"),
    "kb_mode": ("stuff", "every run predating the field was stuffing-mode"),
    # The flag did not exist before 2026-07-31, so no run before it COULD declare a
    # zero-arg tool. One run is a genuine exception and is named rather than smoothed
    # over: `kblist-1` postdates the flag and predates the logging of it, so this default
    # is not safe for that run and its declaration state is unrecoverable. It was re-run
    # as `kblist-2` for exactly that reason (retrieval-twin-contract.md §15f).
    "kb_list_tool": (False, "the FACTORY_KB_LIST flag did not exist before 2026-07-31, so "
                            "no earlier run could declare a zero-argument tool -- EXCEPT "
                            "kblist-1, whose state is unrecoverable; see §15f"),
    "device_faithful": (False, "the FACTORY_DEVICE_FAITHFUL flag did not exist before "
                               "2026-07-31; every earlier run used the spec-faithful "
                               "transcript (assistant tool_calls turn appended, nudge at "
                               "the round cap) -- see retrieval-twin-contract.md §15i"),
    "baseline_source": ("human", "every run predating the field started from the vault "
                                 "v2.1 prompt, which a human wrote and shipped"),
}


def verify_md(spec: dict, summary: dict) -> str:
    """VERIFY.md for this packet: the standard sheet, plus the KB fidelity caveat when the
    packet ships documents that the run never measured through a tool surface.

    A function rather than a constant because the caveat is only TRUE in one
    configuration, and a caveat printed unconditionally is one a reader learns to skip.
    The condition is deliberately (ships documents) AND (measured by stuffing), read
    through `provenance`'s LEGACY table so a pre-`kb_mode` run counts as stuffing rather
    than as unknown -- every run of that vintage was.
    """
    ships_kb = bool(spec.get("knowledge_base"))
    mode = summary.get("kb_mode", LEGACY["kb_mode"][0])
    return VERIFY_MD + (KB_FIDELITY_CAVEAT if ships_kb and mode == "stuff" else "")


def provenance(summary: dict, field: str) -> str:
    """A comparability field's value, marked when it was INFERRED from the run's age
    rather than recorded by it."""
    if field in summary:
        return f"`{summary[field]}`" if summary[field] is not None else \
            "`null` (the run recorded no value; not the same as the field being absent)"
    value, why = LEGACY[field]
    return f"`{value}` (inferred: not recorded by this run — {why})"


def build_log(summary, decision, spec, kb_record, warnings, meta) -> str:
    lines = [f"# Build log — {meta.get('packet')}", "",
             f"**{decision['outcome'].upper()}** — ships `{decision['candidate']}`. "
             f"{decision['why']}", "",
             "## Provenance", ""]
    for k, v in meta.items():
        lines.append(f"- {k}: `{v}`")
    lines += [f"- run: `{summary.get('run_id')}`",
              f"- verdict: `{summary.get('verdict')}`",
              f"- domain: {provenance(summary, 'domain')}",
              f"- persona set: {provenance(summary, 'persona_set')}",
              f"- kb_mode: {provenance(summary, 'kb_mode')}",
              f"- split_mode: `{summary.get('split_mode')}`",
              f"- baseline_source: {provenance(summary, 'baseline_source')}",
              f"- model: `{spec.get('model_repo')}`",
              f"- system prompt: {len(spec.get('system_prompt') or ''):,} chars "
              f"(Hub limit {PROMPT_CHAR_BUDGET:,})", ""]
    lines += ["## Knowledge base", ""]
    if kb_record:
        lines += [f"- built: `{kb_record.get('built_at')}`, judge "
                  f"`{kb_record.get('judge_backend')}`",
                  f"- {kb_record.get('citations')} citations, "
                  f"{kb_record.get('stipulations')} stipulations, "
                  f"{kb_record.get('absorbed')} absorbed under document sign-off, "
                  f"{kb_record.get('removed')} removed, "
                  f"{kb_record.get('contradictions')} contradicted",
                  "- Verification establishes ATTRIBUTION, not truth "
                  "(`docs/kb-builder-contract.md` §1).", ""]
    else:
        lines += [UNVERIFIED_KB_LABEL, ""]
    if warnings:
        lines += ["## Warnings", ""] + [f"- {w}" for w in warnings] + [""]
    return "\n".join(lines)


def assemble(out_dir, spec, summary, decision, kb_texts, kb_files, kb_record,
             warnings, meta) -> Path:
    """Write the packet. Called only after check_packet returned no errors."""
    out = Path(out_dir)
    (out / "kb").mkdir(parents=True, exist_ok=True)
    shipped = {**spec, "system_prompt": spec["system_prompt"]}
    (out / "agent_spec.json").write_text(json.dumps(shipped, indent=2) + "\n")
    (out / "agent-spec.md").write_text(to_markdown(shipped))
    (out / "system-prompt.txt").write_text(shipped["system_prompt"].rstrip() + "\n")
    for name, text in kb_texts.items():
        (out / "kb" / name).write_text(text)
    for src in kb_files:
        shutil.copy2(src, out / "kb" / Path(src).name)
    (out / "benchmark-report.md").write_text(benchmark_report(summary, decision))
    (out / "build-log.md").write_text(
        build_log(summary, decision, shipped, kb_record, warnings, meta))
    (out / "VERIFY.md").write_text(verify_md(shipped, summary))
    return out
