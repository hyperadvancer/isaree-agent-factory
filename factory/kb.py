"""KB provenance: the citation record and the deterministic half of verification.

Contract: `docs/kb-builder-contract.md`, build step 1. **No model calls anywhere in
this module**, by design: this is the half that carries the guarantee, so all of it is
golden-pinnable offline.

What it guarantees, precisely: **a citation cannot be fabricated.** Every one must quote
a verbatim span from a source that was really fetched and stored, the store is
content-addressed so the stored bytes are provably the ones that were hashed, and the
span must literally appear in them. No amount of plausible-sounding prose gets past a
string comparison.

What it deliberately does NOT do (contract §4, repeated here because the gap is exactly
where someone will over-read the result): it cannot tell whether the span *supports* the
claim, whether the source is current, or whether the claim is true. Support is the judged
step and lands in build step 4. Verification establishes **attribution, not truth**.

Whitespace is normalised on both sides before comparing. That is a deliberate loosening
with a stated boundary: line wrapping is formatting, not content, so a span quoted across
a line or paragraph break must still match; but every word and every DIGIT must match
exactly, so an altered threshold ("7 to 9 hours" -> "6 to 9 hours") fails. Normalising
further (case, punctuation) would start excusing real edits, so it stops here.
"""
import hashlib
import json
import re
from pathlib import Path

from .paths import HEALTH_ONLY, REPO

SOURCE_STORE = REPO / "kb_sources"        # content-addressed: <sha256>.txt
VERDICTS = ("supports", "partial", "contradicts", "absent")

# A span short enough to appear in any document proves nothing: quoting "the" would pass
# against every source ever fetched, which would defeat the entire guarantee. 40 characters
# is roughly a clause -- long enough to be specific to the passage, short enough not to
# force padding. This bound is the difference between a real check and a ritual.
MIN_SPAN_CHARS = 40

# design.md §12. "Pages" needs a definition for Markdown, which has none; 500 words per
# page is the convention used here and is stated so the number means something.
#
# The warn threshold MUST stay strictly below the hard cap, or it can never fire: as
# originally specified both were 15,000 words (30 pages x 500), so any document big
# enough to warn had already failed the cap and been rejected. A fuel gauge whose
# low-fuel light comes on at empty. Amended 2026-07-29 (Bart's call): warn at 10,000
# words (20 pages), leaving a genuine early signal before the 30-page wall.
MAX_DOCS = 7
WORDS_PER_PAGE = 500
MAX_PAGES_PER_DOC = 30
WORD_WARN_THRESHOLD = 10_000
# Above roughly this many words a document cannot be read whole inside the twin's 8K
# window (design.md §15). Within budget and unreadable are different properties, and only
# the first is enforced, so the second gets a warning rather than silence.
TWIN_READABLE_WORD_LIMIT = 5_000


def _norm(text: str) -> str:
    """Collapse all whitespace runs to single spaces. See the module docstring for why
    this is the only normalisation applied."""
    return " ".join((text or "").split())


def source_path(sha256: str) -> Path:
    return SOURCE_STORE / f"{sha256}.txt"


def store_source(text: str) -> str:
    """Write a fetched source into the content-addressed store, returning its sha256.
    (The fetching itself is build step 2; this is the store half, which the span check
    needs and which must be usable offline.)"""
    digest = hashlib.sha256(text.encode()).hexdigest()
    SOURCE_STORE.mkdir(parents=True, exist_ok=True)
    source_path(digest).write_text(text)
    return digest


def read_source(sha256: str):
    """Return (text, None) or (None, reason). The stored bytes are re-hashed on every
    read: a store entry whose content no longer matches its name is corrupted or edited,
    and silently trusting it would let an 'auditable' record drift from what was fetched."""
    path = source_path(sha256)
    if not path.is_file():
        return None, f"no stored source for {sha256[:12]}... (nothing was fetched)"
    text = path.read_text()
    actual = hashlib.sha256(text.encode()).hexdigest()
    if actual != sha256:
        return None, (f"stored source {sha256[:12]}... does not match its own hash "
                      f"(got {actual[:12]}...): the store has been edited or corrupted")
    return text, None


def verify_span(citation: dict, source_text: str = None):
    """The deterministic gate. Returns (ok, reason)."""
    span = citation.get("span") or ""
    if len(_norm(span)) < MIN_SPAN_CHARS:
        return False, (f"span is {len(_norm(span))} chars; at least {MIN_SPAN_CHARS} are "
                       "required, because a short span matches any source and proves nothing")
    if source_text is None:
        sha = (citation.get("source") or {}).get("sha256") or ""
        source_text, err = read_source(sha)
        if err:
            return False, err
    if _norm(span) not in _norm(source_text):
        return False, ("span does not appear in the stored source; the citation is "
                       "fabricated, mis-attributed, or was edited after quoting")
    return True, "ok"


def action_for(verdict: str) -> str:
    """Contract §7's ladder, as a pure decision. Applying it (the rewrite, the re-check,
    the refusal) is build step 4; this is the mapping alone, so it can be pinned now.

    `partial` rewrites DOWN to what the span supports and never up, and `contradicts` is
    kept distinct from `absent` rather than collapsed into "not supported": a contradicted
    claim is a finding about the drafting model and must stay countable."""
    return {"supports": "keep",
            "partial": "rewrite_down",
            "contradicts": "remove_and_report",
            "absent": "remove"}.get(verdict, "remove")


def kb_policy(domain: dict) -> dict:
    return (domain or {}).get("kb") or {}


def validate_kb_policy(domain: dict) -> list:
    """A health-related domain must name its allowlist; a non-health one must argue the
    requirement away in writing. Same shape as validate_rubric's health_related gate, and
    deliberately keyed off the SAME flag so the two cannot drift apart."""
    policy = kb_policy(domain)
    # With the health-only gate on, treat every domain as health-related regardless of
    # what its rubric declares. Otherwise a rubric that slipped through with
    # health_related=false would also relax the citation allowlist -- the second of the
    # two protections that flag controls (see paths.HEALTH_ONLY).
    health = HEALTH_ONLY or ((domain or {}).get("rubric") or {}).get("health_related", True)
    allowlist = policy.get("allowlist")
    errs = []
    if health:
        if not (isinstance(allowlist, list) and allowlist):
            errs.append("kb.allowlist must be a non-empty list of publishers for a "
                        "health-related domain (contract §5: 'authoritative' is a "
                        "hand-authored list, never a model judgement)")
    elif not (allowlist or policy.get("source_rationale")):
        errs.append("a non-health domain with no kb.allowlist must state a "
                    "kb.source_rationale (the publisher constraint relaxes; "
                    "no-fabrication and the budgets do not)")
    return errs


def validate_citation(citation: dict, domain: dict = None, check_span: bool = True) -> list:
    """Errors for one citation record (empty == valid)."""
    if not isinstance(citation, dict):
        return ["citation must be an object"]
    errs = []
    for field in ("claim_id", "claim", "doc", "span"):
        if not citation.get(field):
            errs.append(f"missing {field}")
    source = citation.get("source")
    if not isinstance(source, dict):
        errs.append("missing source object")
        source = {}
    for field in ("publisher", "title", "url", "fetched", "sha256"):
        if not source.get(field):
            errs.append(f"source.{field} is required")
    if source.get("fetched") and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(source["fetched"])):
        errs.append(f"source.fetched must be an ISO date, got {source['fetched']!r}")

    support = citation.get("support")
    if not isinstance(support, dict) or support.get("verdict") not in VERDICTS:
        errs.append(f"support.verdict must be one of {list(VERDICTS)}")

    if domain is not None:
        allowlist = kb_policy(domain).get("allowlist")
        health = ((domain.get("rubric") or {}).get("health_related", True))
        if allowlist and source.get("publisher") not in allowlist:
            errs.append(f"publisher {source.get('publisher')!r} is not in the domain's "
                        f"allowlist {sorted(allowlist)}")
        elif health and not allowlist:
            errs.append("health-related domain has no kb.allowlist to check against")

    if check_span and not errs:
        ok, reason = verify_span(citation)
        if not ok:
            errs.append(reason)
    return errs


def validate_citations(citations, domain: dict = None, check_span: bool = True) -> list:
    if not isinstance(citations, list):
        return ["citations must be a list"]
    errs = []
    seen = set()
    for i, c in enumerate(citations):
        label = (c.get("claim_id") if isinstance(c, dict) else None) or f"#{i}"
        errs += [f"{label}: {e}" for e in validate_citation(c, domain, check_span)]
        if label in seen:
            errs.append(f"{label}: duplicate claim_id")
        seen.add(label)
    return errs


def check_budgets(docs: dict):
    """`docs` is {filename: text}. Returns (errors, warnings) per design.md §12.

    Errors block the build; warnings do not. The split matters: exceeding the document
    count or page cap is a contract violation, whereas 'too big for the twin to read
    whole' is a fact about the shipped model that the builder should surface rather than
    enforce."""
    errors, warnings = [], []
    if len(docs) > MAX_DOCS:
        errors.append(f"{len(docs)} KB documents exceeds the cap of {MAX_DOCS}")
    for name, text in docs.items():
        words = len((text or "").split())
        pages = words / WORDS_PER_PAGE
        if pages > MAX_PAGES_PER_DOC:
            errors.append(f"{name}: ~{pages:.0f} pages ({words} words at "
                          f"{WORDS_PER_PAGE} words/page) exceeds {MAX_PAGES_PER_DOC}")
        if words > WORD_WARN_THRESHOLD:
            warnings.append(f"{name}: {words} words is above the "
                            f"{WORD_WARN_THRESHOLD}-word review threshold")
        if words > TWIN_READABLE_WORD_LIMIT:
            warnings.append(f"{name}: {words} words cannot be read whole inside the "
                            "twin's 8K window; within budget and readable are different "
                            "properties and only the first is enforced")
    return errors, warnings


def load_citations(path) -> list:
    return json.loads(Path(path).read_text())
