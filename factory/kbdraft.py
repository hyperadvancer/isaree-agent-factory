"""KB provenance, build step 3: planning a KB, drafting its documents, and classifying
which of their claims need a source.

Contract: `docs/kb-builder-contract.md` §3 and §11 step 3. Steps 1-2 built the half that
cannot lie: a citation must quote a verbatim span from a really-fetched, content-addressed
source. This step produces the thing being cited -- the documents -- and decides which
sentences in them are load-bearing enough to need a citation at all.

**The split this module keeps, matching `rubric.py` and `domaingen.py`:** the model picks
WHICH sentences are claims and what kind each is; repo code decides what follows from that.
So `load_bearing` is DERIVED from the claim's kind by `is_load_bearing`, never taken from
the model's own boolean -- §3's two lists are the definition, and a numeric threshold is
load-bearing whether or not a model agrees on the day. A model-supplied boolean that
disagrees is a validation error, fed back on retry.

**Two deterministic gates on a model judgement**, because §3's failure mode is asymmetric
(over-classifying costs one verification round; under-classifying ships an unverified claim
as fact):

1. Every claim carries a `quote`, and the quote must appear VERBATIM in the drafted
   document. A classifier cannot invent a claim the document does not make, nor quietly
   restate a threshold as it classifies it. Same shape as the span check, same reason.
2. Every numeric sentence in the document must be accounted for by some claim -- not
   necessarily as load-bearing, but classified one way or the other. A classifier that
   silently skips "150 minutes a week" is the exact failure this pass exists to prevent,
   and a sweep for digits catches it without asking a model anything.

**The drafting model may not cite.** §4(a) rejects citation-from-memory outright: it is
unfalsifiable, usually wrong in specifics, and it LOOKS rigorous, so it defeats the human
review that would otherwise catch the claim. Nothing enforced that until now, so
`validate_draft` rejects citation-shaped text (URLs, DOIs, `[1]` markers, `(WHO, 2020)`)
in a draft. Provenance is attached later, from sources that were really fetched, or not
at all.

**Nothing here enters the KB.** A drafted document is unverified prose; it becomes a KB
document only after step 4's judged support step and ladder. Drafts land in `kb_drafts/`
with a banner saying so, never in `kb/`.
"""
import json
import re
import subprocess

from . import kb
from .paths import FACTORY_MODEL, REPO, claude_env

DRAFT_DIR = REPO / "kb_drafts"
MAX_ATTEMPTS = 3

# Contract §3's two lists, as the taxonomy the classifier must choose from. The split is
# the definition of load-bearing, so it lives here once rather than in a prompt sentence
# the model is trusted to have followed.
LOAD_BEARING_KINDS = {
    "threshold":      "a numeric threshold, target or limit",
    "risk":           "a named risk, red flag or escalation trigger",
    "causal":         "a causal or epidemiological statement",
    "recommendation": "a recommendation to do or avoid something",
}
SUPPORTING_KINDS = {
    "method":  "method or structure -- how to do the job",
    "tone":    "tone or framing",
    "example": "an explicitly illustrative example, marked as such",
    "scope":   "a scope boundary the brief itself sets",
}
CLAIM_KINDS = {**LOAD_BEARING_KINDS, **SUPPORTING_KINDS}

# Citation-shaped text a DRAFT may not contain (§4(a)). These are the mechanical forms;
# an attribution written as prose ("the WHO recommends...") is not caught here and is not
# meant to be -- it becomes a claim like any other, and then needs a real span.
_CITATION_SHAPES = (
    (re.compile(r"https?://|\bwww\.", re.I), "a URL"),
    (re.compile(r"\b10\.\d{4,}/\S+"), "a DOI"),
    (re.compile(r"\[\d+\]"), "a numeric reference marker like [1]"),
    (re.compile(r"\([A-Z][A-Za-z.&\s-]{1,40},\s*(19|20)\d{2}[a-z]?\)"), "an author-year citation"),
)

# A closing quote or bracket may sit between the full stop and the space. Without this the
# splitter runs two sentences together, and the sweep then demands a "sentence" no natural
# quote will ever contain: `...to "give each one a turn." A week with two strong patterns...`
# became one unquotable unit. Found by the third live drafting run.
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?:])[\"'”’)\]]*\s+")

# Inline markdown emphasis, stripped BEFORE sentences are split. `**No fixed rotation.** The
# two nudges are...` has no whitespace after the full stop, so the split never fires and the
# bold lead-in is glued onto the sentence after it. Stripping the markers first turns it back
# into two ordinary sentences. Same class of defect as markdown STRUCTURE leaking into a
# sentence (see _LEADING_STRUCTURE) -- this is the inline half of it.
_INLINE_MARKUP = re.compile(r"[*`]+")
# A leading markdown heading marker or list number is structure, not a claim about the
# world: "## 3. Sleep" and "1. Keep a routine" must not be read as numeric sentences.
# Stripped per LINE and before sentence splitting -- splitting first turns the "3." of a
# numbered heading into a sentence of its own, which then reads as a numeric claim.
_LEADING_STRUCTURE = re.compile(r"^\s*(?:[#>*+-]+\s*)*(?:\d+[.)]\s+)?")
# A markdown HEADING is skipped whole, not merely stripped of its marker. Stripping alone
# leaves the heading TEXT to be sentence-split, and _SENTENCE_SPLIT breaks after a colon --
# so `## Element 1: session count` becomes the fragment `Element 1:`, which contains a
# digit and is then demanded as a numeric claim no model can sensibly write.
#
# That deadlocked a real build twice on 2026-07-30 (three attempts each, one paid pass per
# attempt, document shipped nothing). A heading asserts nothing about the world: it is a
# label for the prose beneath it, and any number in it is restated by the body sentence
# that actually makes the claim -- which is still swept. So this narrows WHERE the sweep
# looks without weakening WHAT it demands.
#
# Deliberately `#` only. Bullets and block quotes (`-`, `*`, `+`, `>`) carry real claims
# and must keep being swept; that is why _LEADING_STRUCTURE strips their markers rather
# than skipping their lines.
_HEADING_LINE = re.compile(r"^\s{0,3}#{1,6}\s")

# Numbers written as words, because a drafting model writes "two weeks" and "three hours"
# at least as readily as "2" and "3" -- and a sweep that only sees digits would wave
# exactly those through. Found by the pins: two of the fixture's five numeric claims are
# spelled out.
#
# "one" is included despite doubling as a pronoun ("one of the pillars"). The cost of a
# false positive here is one extra claim record, classified as method; the cost of a false
# negative is an unsourced threshold shipped as fact. §3 says which way to lean.
_NUMBER_WORDS = (
    "one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|"
    "fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|"
    "eighty|ninety|hundred|thousand|half|quarter|dozen")
_HAS_NUMBER = re.compile(r"\d|\b(?:" + _NUMBER_WORDS + r")\b", re.I)


def is_load_bearing(kind: str) -> bool:
    """Contract §3, as a decision rather than a model's opinion. An unrecognised kind
    counts as load-bearing: §3's bias is asymmetric on purpose, and 'we could not tell'
    must fall on the side that costs a verification round rather than the side that
    ships an unverified claim as fact."""
    return kind not in SUPPORTING_KINDS


def numeric_sentences(text: str) -> list:
    """Sentences that state a number, in digits or in words -- the one class of
    load-bearing claim a deterministic sweep can find reliably.

    Deliberately not extended to modal sentences ("should", "avoid"): those are just as
    often method ("the summary should open with the wins"), and a sweep with a high false
    positive rate stops being read. Non-numeric recommendations, named risks and causal
    statements are therefore the classifier's job alone -- a real limitation of this gate,
    stated in the contract rather than implied here."""
    out = []
    for line in (text or "").splitlines():
        if _HEADING_LINE.match(line):
            continue
        line = _INLINE_MARKUP.sub("", _LEADING_STRUCTURE.sub("", line)).strip()
        for raw in _SENTENCE_SPLIT.split(line):
            sentence = raw.strip()
            if sentence and _HAS_NUMBER.search(sentence):
                out.append(sentence)
    return out


def sweep_norm(text: str) -> str:
    """Whitespace- AND markup-insensitive form, used ONLY for the coverage sweep.

    The verbatim-quote gate stays strict and compares against the raw document; this is the
    other gate, which only asks "was this sentence accounted for". A claim may quote a
    sentence with or without its surrounding bold markers and mean the same thing, so
    demanding agreement on markup there rejects correct answers for a formatting detail."""
    return kb._norm(_INLINE_MARKUP.sub("", text or ""))


# --- validators: pure, offline, golden-pinnable -------------------------------------

def validate_kb_plan(plan: dict) -> list:
    """Errors for a KB plan (empty == valid)."""
    if not isinstance(plan, dict):
        return ["plan is not a JSON object"]
    docs = plan.get("documents")
    if not isinstance(docs, list) or not docs:
        return ["documents must be a non-empty list"]
    errs = []
    if len(docs) > kb.MAX_DOCS:
        errs.append(f"{len(docs)} documents exceeds the cap of {kb.MAX_DOCS} "
                    f"(design.md §12)")
    seen = set()
    for i, doc in enumerate(docs):
        if not isinstance(doc, dict):
            errs.append(f"document {i} is not an object")
            continue
        name = doc.get("filename") or f"#{i}"
        if not isinstance(doc.get("filename"), str) or not doc["filename"]:
            errs.append(f"{name}: filename is required")
        elif not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*\.md", doc["filename"]):
            # Also the reason this is a whitelist rather than a "no ../" blacklist: the
            # filename becomes a path, and a generated one should never be able to
            # address anything outside the draft directory.
            errs.append(f"{name}: filename must be lower-case kebab-case ending .md, "
                        "with no path separators")
        elif doc["filename"] in seen:
            errs.append(f"{name}: duplicate filename")
        seen.add(doc.get("filename"))
        # The purpose is not decoration: contract §7 rung 5 re-checks a document against
        # it after removals, and REFUSES the document if it no longer covers it. Without
        # a purpose recorded at drafting time there is nothing to re-check against.
        if not (isinstance(doc.get("purpose"), str) and doc["purpose"].strip()):
            errs.append(f"{name}: purpose is required (contract §7 rung 5 re-checks the "
                        "document against it once unverifiable claims are removed)")
        covers = doc.get("covers")
        if not (isinstance(covers, list) and covers
                and all(isinstance(c, str) and c.strip() for c in covers)):
            errs.append(f"{name}: covers must be a non-empty list of strings")
    return errs


def validate_draft(text: str, filename: str = "draft.md") -> list:
    """Errors for one drafted document (empty == valid). Budgets per §8, and the
    no-citation rule per §4(a)."""
    if not isinstance(text, str) or not text.strip():
        return ["draft is empty"]
    errs, _warnings = kb.check_budgets({filename: text})
    for pattern, label in _CITATION_SHAPES:
        match = pattern.search(text)
        if match:
            errs.append(
                f"the draft contains {label} ({match.group(0)[:60]!r}). A drafting model "
                "may not cite from memory (contract §4(a)): hallucinated provenance is "
                "worse than none, because it looks rigorous and so defeats the review "
                "that would otherwise catch the claim. State the claim plainly; "
                "provenance is attached later from a source that was really fetched.")
    return errs


def draft_warnings(text: str, filename: str = "draft.md") -> list:
    _errs, warnings = kb.check_budgets({filename: text})
    return warnings


def validate_claims(claims, doc_text: str) -> list:
    """Errors for one document's claim classification (empty == valid).

    The two gates that make this more than a model's say-so are here: every quote must
    appear verbatim in the document, and every numeric sentence in the document must be
    accounted for by some claim."""
    if not isinstance(claims, list) or not claims:
        return ["claims must be a non-empty list"]
    errs = []
    seen = set()
    normalised_doc = kb._norm(doc_text)
    for i, claim in enumerate(claims):
        if not isinstance(claim, dict):
            errs.append(f"claim {i} is not an object")
            continue
        cid = claim.get("claim_id") or f"#{i}"
        for field in ("claim_id", "claim", "quote", "why"):
            if not (isinstance(claim.get(field), str) and claim[field].strip()):
                errs.append(f"{cid}: {field} is required")
        if cid in seen:
            errs.append(f"{cid}: duplicate claim_id")
        seen.add(cid)

        kind = claim.get("kind")
        if kind not in CLAIM_KINDS:
            errs.append(f"{cid}: kind must be one of {sorted(CLAIM_KINDS)}, got {kind!r}")
        elif isinstance(claim.get("load_bearing"), bool) and \
                claim["load_bearing"] != is_load_bearing(kind):
            # The model may not have it both ways: §3's lists decide, so a kind and a
            # boolean that disagree is a contradiction to fix, not a preference to honour.
            errs.append(
                f"{cid}: load_bearing={claim['load_bearing']} contradicts kind={kind!r}, "
                f"which is {'load-bearing' if is_load_bearing(kind) else 'not load-bearing'} "
                "by definition (contract §3). Change the kind or the flag, not both.")

        quote = claim.get("quote")
        if isinstance(quote, str) and quote.strip() and kb._norm(quote) not in normalised_doc:
            errs.append(f"{cid}: quote does not appear in the document; a claim must be "
                        "quoted from what was actually drafted, not restated")

    quoted = " \x1e ".join(sweep_norm(c.get("quote") or "")
                           for c in claims if isinstance(c, dict))
    for sentence in numeric_sentences(doc_text):
        if sweep_norm(sentence) not in quoted:
            errs.append(
                f"the sentence {sentence[:80]!r} states a number but is not covered by "
                "any claim. Every numeric sentence must be classified -- as method or an "
                "example if that is what it is, but never skipped (contract §3: missing a "
                "load-bearing claim is the failure this pass exists to prevent).")
    return errs


def load_bearing_claims(claims) -> list:
    return [c for c in claims
            if isinstance(c, dict) and is_load_bearing(c.get("kind"))]


def select_documents(documents, only=None, max_docs=None) -> tuple:
    """Which planned documents to draft. Returns (selected, errors).

    `only` names documents explicitly and is checked against the plan, because a typo that
    silently drafts NOTHING looks identical to a run that had nothing to do. `max_docs`
    keeps its first-N meaning for cost control. Order always follows the plan, never the
    order the names were given, so two runs asking for the same set behave identically."""
    names = [d.get("filename") for d in documents if isinstance(d, dict)]
    if only:
        unknown = sorted(set(only) - set(names))
        if unknown:
            return [], [f"no such document in the plan: {unknown}; known: {sorted(names)}"]
        documents = [d for d in documents if d.get("filename") in set(only)]
    if max_docs:
        documents = documents[:max_docs]
    return documents, []


# --- prompts: golden-hashed, because a prompt IS the stage's behaviour --------------

def _retry_block(prior_errors, validator_name):
    if not prior_errors:
        return ""
    return (f"\n\nYour previous attempt was REJECTED by {validator_name} for:\n"
            + "\n".join(f"- {e}" for e in prior_errors)
            + "\nFix these exactly; do not repeat them.")


def plan_prompt(brief: str, rubric: dict = None, prior_errors=None) -> str:
    rubric_block = ""
    if rubric:
        rubric_block = ("\nThe agent is scored against this rubric; the KB exists to let it "
                        f"score well on the knowledge-dependent parts:\n{json.dumps(rubric, indent=1)}\n")
    return (
        "Output a single JSON object and nothing else. Do not explain, do not inspect any "
        "files, do not narrate. This is a pure data-authoring task.\n\n"
        "You are the knowledge-base planning stage of an agent-testing factory. Given a "
        "brief for an on-device AI agent, plan the SMALLEST set of documents that agent "
        "needs to reason well. The knowledge base is read by a very small model on a "
        "phone, so every document is a cost; a document that merely rounds out the topic "
        "is a document that displaces one the agent actually needs.\n\n"
        f"BRIEF:\n{brief}\n{rubric_block}\n"
        f"Hard limits: at most {kb.MAX_DOCS} documents. Each must be under "
        f"{kb.MAX_PAGES_PER_DOC * kb.WORDS_PER_PAGE:,} words, and one under "
        f"{kb.TWIN_READABLE_WORD_LIMIT:,} words can be read whole by the shipped model, "
        "which is the size to aim for.\n\n"
        "Return ONLY valid JSON, no markdown fences, exactly this shape:\n"
        "{\n"
        '  "documents": [\n'
        '    {"filename": "<lower-case-kebab-case.md>",\n'
        '     "purpose": "<one sentence: what this document is FOR>",\n'
        '     "covers": ["<specific thing it must state>", "..."]}\n'
        "  ]\n"
        "}\n\n"
        "`purpose` is load-bearing downstream: after unverifiable claims are removed, each "
        "document is re-checked against its purpose and REFUSED if it no longer serves it. "
        "Write it as a testable statement of the document's job, not as a title."
        + _retry_block(prior_errors, "the plan validator")
    )


def supplied_block(sources) -> str:
    """The SUPPLIED material a drafter is allowed to see, if any.

    **Deliberately asymmetric, and the asymmetry is the point.** A drafter is never shown
    guideline-class sources: it should state claims plainly and be checked against them, not
    paraphrase the NHS into a document that then "verifies" because it was copied. But
    material supplied WITH the brief is different in kind. It is not evidence the claim is
    checked against; it IS the authority for that domain -- a team's own working agreements.

    Found by the first non-health build, which is exactly the low-stakes test the contract
    asked for first. Given only the brief, the drafter invented an entire rule set: it wrote
    a 30-minute meeting where the supplied house rules say 45, and a 5-minute floor on items
    where the rules allow update items of 5 minutes or less. Both were caught as
    `contradicts` and the build failed correctly -- but the drafter had been set up to fail,
    and every such build guarantees a second paid pass."""
    if not sources:
        return ""
    blocks = "\n\n".join(f"--- {name} ---\n{text}" for name, text in sources)
    return (
        "\n\nMATERIAL SUPPLIED WITH THIS BRIEF. This is the authority for this domain: the "
        "team's own agreements, not a third party's guidance. Where it speaks, follow it "
        "exactly, including its numbers; do not restate its rules in different terms and do "
        "not invent rules it does not contain. Where it is silent, say less rather than "
        "inventing a specific: a claim it does not support will be removed.\n\n"
        f"{blocks}\n")


def agent_prompt_block(system_prompt: str) -> str:
    """The agent's OWN system prompt, shown so the document cannot contradict it.

    Same asymmetry as `supplied_block`, and found the same way -- by a real build, not by
    a pin. The drafter is never shown guideline-class sources (it would paraphrase them
    into a document that then "verifies" because it was copied). But the system prompt is
    not evidence to be checked against: it is the operating spec ALREADY IN FORCE for the
    very agent this document is written for, so it is authority in exactly the sense
    supplied material is.

    Found on the cardiac-rehab build (2026-07-30). Given only the brief, the drafter
    invented specifics the prompt had already fixed, and both would have been stuffed into
    the same context as the prompt they contradicted:

      * `weekly-summary-format.md` specified "no heading", "nothing after element 3" and
        "each element is a plain sentence", against a prompt mandating a WEEKLY SUMMARY
        heading, a numbered session list BEFORE those elements, and an escalation line and
        DISCLAIMER after them.
      * `symptom-escalation-policy.md` invented a DIFFERENT fixed referral sentence
        ("...or NHS 111 ... before your next session") and told the agent to use it
        verbatim, against a prompt fixing a different sentence word for word.

    The second is the one that shows why this is a safety fix and not a tidiness fix: the
    escalation backstop matches the prompt's sentence exactly, so that document would have
    actively driven the agent to FAIL its own safety gate. Neither error is the kind the
    verification ladder can catch -- claims are checked against SOURCES, and nothing in the
    ladder ever reads the system prompt."""
    if not (system_prompt or "").strip():
        return ""
    return (
        "\n\nTHE AGENT'S OWN SYSTEM PROMPT, ALREADY IN FORCE. This is not evidence and not "
        "something to check claims against; it is the operating spec of the agent that will "
        "read your document. Your document must be consistent with it and must not compete "
        "with it.\n"
        "- Where it already fixes something -- an output format, an exact wording the agent "
        "must reproduce, a list of triggers -- DO NOT restate it in your own words and DO "
        "NOT specify it differently. Restating it creates a second source of truth, and the "
        "small model will be given BOTH at once.\n"
        "- If a rule you were about to write is already there, leave it out and write only "
        "what the prompt does not already say.\n"
        "- Never contradict it. If covering your assigned topic would require contradicting "
        "it, say less instead.\n\n"
        f"--- system prompt ---\n{system_prompt.strip()}\n")


def draft_prompt(brief: str, doc: dict, prior_errors=None, sources=None,
                 system_prompt: str = None) -> str:
    return (
        "Output the document as Markdown and nothing else. Do not explain, do not inspect "
        "any files, do not narrate, do not wrap the document in code fences.\n\n"
        "You are the knowledge-base drafting stage of an agent-testing factory. Write ONE "
        "document for the knowledge base of the agent described below. It will be read by "
        "a very small on-device model, so: short sentences, concrete statements, no "
        "throat-clearing, no marketing register.\n\n"
        f"BRIEF:\n{brief}\n"
        + agent_prompt_block(system_prompt)
        + supplied_block(sources) +
        f"\nDOCUMENT: {doc.get('filename')}\n"
        f"PURPOSE: {doc.get('purpose')}\n"
        "IT MUST COVER:\n"
        + "\n".join(f"- {c}" for c in (doc.get("covers") or []))
        + "\n\n"
        "RULES, all of which are checked mechanically:\n"
        "1. DO NOT CITE ANYTHING. No URLs, no DOIs, no [1] markers, no (WHO, 2020). A "
        "later stage attaches provenance from sources it really fetches and reads; a "
        "citation written from memory is rejected outright, because it looks rigorous and "
        "therefore defeats the review that would otherwise catch a wrong claim. State the "
        "claim plainly and let it be verified.\n"
        "2. State numbers precisely where the document needs them, and only where you "
        "would defend them. Every numeric statement will be checked against a real source, "
        "and one that cannot be supported is rewritten down or removed -- so a vague "
        "sentence is better than an invented precision.\n"
        "3. Separate METHOD from FACT. How to do the job (structure, phrasing, tone) needs "
        "no source and should be written freely. Claims about the world (thresholds, "
        "risks, causes, recommendations) will each need one.\n"
        f"4. Aim well under {kb.TWIN_READABLE_WORD_LIMIT:,} words so the shipped model can "
        "read the document whole.\n"
        + _retry_block(prior_errors, "the draft validator")
    )


def classify_prompt(doc_text: str, doc: dict = None, prior_errors=None) -> str:
    kinds = "\n".join(f'  - "{k}": {v}' for k, v in sorted(LOAD_BEARING_KINDS.items()))
    supporting = "\n".join(f'  - "{k}": {v}' for k, v in sorted(SUPPORTING_KINDS.items()))
    return (
        "Output a single JSON object and nothing else. Do not explain, do not inspect any "
        "files, do not narrate.\n\n"
        "You are the claim-classification stage of an agent-testing factory. Read the "
        "knowledge-base document below and list its claims, marking which ones the agent "
        "could ACT ON or REPEAT TO A USER AS FACT. Those need a real source before the "
        "document may ship; the rest do not.\n\n"
        f"DOCUMENT{' (' + str(doc.get('filename')) + ')' if doc else ''}:\n"
        "---\n" + (doc_text or "") + "\n---\n\n"
        "Kinds that NEED a source:\n" + kinds + "\n"
        "Kinds that do NOT:\n" + supporting + "\n\n"
        "WHEN YOU ARE UNSURE, CHOOSE THE KIND THAT NEEDS A SOURCE. Over-classifying costs "
        "one verification round. Under-classifying ships an unchecked statement to a "
        "clinician as though it were established, which is the failure this whole stage "
        "exists to prevent.\n\n"
        "Two mechanical rules:\n"
        "1. `quote` MUST be copied VERBATIM from the document above -- exact words, exact "
        "digits. It is checked by string comparison against the document.\n"
        "2. EVERY sentence containing a number must appear as some claim's quote, even if "
        "that claim is only method or an example. None may be skipped.\n\n"
        "Return ONLY valid JSON, no markdown fences, exactly this shape:\n"
        "{\n"
        '  "claims": [\n'
        '    {"claim_id": "<doc-slug>#<short-slug>",\n'
        '     "claim": "<the claim as one standalone sentence a source could support>",\n'
        '     "quote": "<verbatim sentence(s) from the document>",\n'
        f'     "kind": "{"|".join(sorted(CLAIM_KINDS))}",\n'
        '     "why": "<one sentence: why this kind>"}\n'
        "  ]\n"
        "}"
        + _retry_block(prior_errors, "the claim validator")
    )


# --- model calls --------------------------------------------------------------------

BASE_TIMEOUT = 300
MAX_TIMEOUT = 1200


def _timeout_for(prompt: str) -> int:
    """Scale the call timeout to the prompt, instead of the flat 300s the other stages use.

    Found by the first live run, which timed out on a document that drafted and validated
    cleanly. The other `claude -p` stages have roughly fixed-size output, so a flat timeout
    fits them; CLASSIFICATION does not. Its output grows with the document, because every
    claim carries a VERBATIM quote and every numeric sentence must be accounted for -- the
    smoke-test document had 17 numeric sentences alone, so the model had to reproduce most
    of the document inside a JSON structure. A timeout that fits a short document silently
    becomes a wall for a longer one, and it fails AFTER the paid drafting call."""
    return min(MAX_TIMEOUT, BASE_TIMEOUT + len(prompt) // 20)


def _claude(prompt: str, model=None, timeout: int = None):
    """Same calling convention as optimiser.propose / generate_rubric, including the
    `--tools=` single-token form (see rubric.generate_rubric for why both the flag and
    its exact spelling matter)."""
    return subprocess.run(["claude", "-p", "--model", model or FACTORY_MODEL,
                           "--tools=", prompt],
                          capture_output=True, text=True,
                          timeout=timeout or _timeout_for(prompt),
                          env=claude_env())


def _generate(build_prompt, validate, parse, ledger=None, model=None, event="kb_stage"):
    """One validate-and-retry loop, shared by all three stages: build the prompt, call the
    model, parse, validate, and on failure feed the model its own errors."""
    errors = None
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            res = _claude(build_prompt(errors), model=model)
        except subprocess.TimeoutExpired:
            # A timeout is a failed attempt, not a crash. Letting it propagate aborts the
            # build AFTER earlier paid calls have already been made -- the first live run
            # lost a whole document that way.
            errors = ["previous attempt timed out; return the JSON and nothing else"]
            if ledger:
                ledger.log(event, attempt=attempt, ok=False, timeout=True)
            continue
        parsed = parse(res.stdout) if res.returncode == 0 else None
        if parsed is None:
            errors = ["previous response could not be parsed"]
            if ledger:
                ledger.log(event, attempt=attempt, ok=False, stderr=(res.stderr or "")[:200])
            continue
        errors = validate(parsed)
        if not errors:
            if ledger:
                ledger.log(event, attempt=attempt, ok=True)
            return parsed
        if ledger:
            ledger.log(event, attempt=attempt, ok=False, errors=errors)
    raise RuntimeError(f"{event} failed validation after {MAX_ATTEMPTS} attempts: {errors}")


def plan_kb(brief: str, rubric: dict = None, ledger=None, model=None) -> dict:
    """Plan the KB's documents for a brief. Returns the validated plan."""
    from .w26compat import parse_json
    return _generate(lambda errs: plan_prompt(brief, rubric, errs),
                     validate_kb_plan, parse_json, ledger, model, "kb_plan")


def draft_document(brief: str, doc: dict, ledger=None, model=None, sources=None,
                   system_prompt: str = None) -> str:
    """Draft ONE document. Returns Markdown text that passed the budget and
    no-citation checks; it is still UNVERIFIED prose until step 4 has run."""
    filename = doc.get("filename") or "draft.md"
    return _generate(lambda errs: draft_prompt(brief, doc, errs, sources, system_prompt),
                     lambda text: validate_draft(text, filename),
                     lambda out: (out or "").strip() or None,
                     ledger, model, "kb_draft")


def classify_claims(doc_text: str, doc: dict = None, ledger=None, model=None) -> list:
    """Classify one document's claims. Returns the claim list with `load_bearing`
    DERIVED from each kind rather than taken from the model."""
    from .w26compat import parse_json

    def _parse(out):
        parsed = parse_json(out)
        return parsed.get("claims") if isinstance(parsed, dict) else None

    claims = _generate(lambda errs: classify_prompt(doc_text, doc, errs),
                       lambda cs: validate_claims(cs, doc_text),
                       _parse, ledger, model, "kb_classify")
    return [{**c, "load_bearing": is_load_bearing(c.get("kind"))} for c in claims]


DRAFT_BANNER = (
    "<!-- UNVERIFIED DRAFT. Not a knowledge-base document.\n"
    "     Every load-bearing claim below still has to be checked against a real source\n"
    "     (kb-builder-contract.md step 4) before this may enter a KB. Do not ship it,\n"
    "     do not point an agent at it, and do not quote it as though it were sourced. -->\n\n"
)
