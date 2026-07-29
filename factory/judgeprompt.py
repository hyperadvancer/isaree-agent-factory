"""Generic judge-prompt builder for a domain with no hand-written judge prompt.

Contract: `docs/domain-package-contract.md` §6. Slice 2.

**Read the caveat before trusting this.** Of everything in the generalisation, the
judge prompt is the one component that cannot be equivalence-pinned. A built prompt
will not be byte-identical to the hand-written vault one, and judge verdicts are
model-dependent, so "same verdicts" cannot be asserted either. The contract's
resolution: a domain MAY declare a verbatim judge-prompt file, and `domains/lifestyle`
does, so run 1 is untouched by construction and stays comparable across all 13 honest
runs. This builder therefore only ever runs for a NEW domain, and it ships never
having been validated against a human-authored equivalent.

What that means in practice: `golden_check` pins this prompt's STRUCTURE (every judge
dimension appears with its question, the extraction instruction names every objective
key, the requested JSON shape matches what `_normalise_judge` can parse). It cannot
pin its QUALITY. §9 of the contract records the cheap experiment that would close the
gap -- run the lifestyle domain once with the built prompt against the vault one and
report the per-dimension verdict delta as a one-off measurement, gating nothing.
"""
from .domain import judge_dims, judge_key, objective_dims

LADDER = ("PASS = the answer to the question is a clear yes. "
          "PARTIAL = partially, or hedged. FAIL = no.")


def build_judge_prompt(domain: dict) -> str:
    """Assemble a judge prompt from the domain's rubric. Deterministic and offline."""
    rubric = domain.get("rubric") or {}
    jdims = judge_dims(domain)
    odims = objective_dims(domain)
    quant_fields = sorted({d["ground_truth_field"] for d in odims
                           if d.get("ground_truth_field")})

    lines = [
        f"You are a strict, fair evaluator scoring the output of a "
        f"\"{rubric.get('domain', domain.get('domain', 'test'))}\" agent. You are given "
        "THREE things:",
        "",
        "1. PERSONA_GROUND_TRUTH -- the canonical facts for this test case. Treat this "
        "as the source of truth.",
        "2. AGENT_OUTPUT -- what the agent produced.",
        "3. The scoring rubric below.",
        "",
        "You do NOT see the raw input data; rely on PERSONA_GROUND_TRUTH for what was true.",
        "",
        f"Score these {len(jdims)} dimensions ({LADDER}). The deterministic checker "
        "handles format and the final quantitative pass, so for those you only EXTRACT "
        "numbers -- see `extracted_counts`:",
        "",
    ]
    for dim in jdims:
        lines.append(f"- {judge_key(dim)}: {dim.get('question') or dim.get('description')} "
                     f"(reads PERSONA_GROUND_TRUTH.{dim.get('ground_truth_field')})")

    if quant_fields:
        fields = " and ".join(f"PERSONA_GROUND_TRUTH.{f}" for f in quant_fields)
        lines += [
            "",
            f"Also EXTRACT, into `extracted_counts`, every quantitative claim the agent "
            f"made that corresponds to a key in {fields}. Use the SAME keys. If the agent "
            "did not state a value for a key, set it to null. Do not guess or compute it "
            "yourself; report only what the AGENT explicitly stated. This is how the "
            "deterministic checker catches miscounts, so be literal.",
        ]

    shape = ",\n".join(f'  "{judge_key(d)}": {{"score": "PASS|PARTIAL|FAIL", '
                       f'"why": "one sentence"}}' for d in jdims)
    lines += [
        "",
        "Return ONLY valid JSON, no markdown fences, in exactly this shape:",
        "",
        "{",
        shape + ",",
        '  "extracted_counts": { "<ground_truth_key>": <number or null>, ... },',
        '  "notes": "anything notable for the human reviewer"',
        "}",
    ]
    return "\n".join(lines)
