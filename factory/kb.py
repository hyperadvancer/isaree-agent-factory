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
from urllib.parse import urlsplit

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
    (The fetching itself is build step 2, `factory/kbfetch.py`; this is the store half,
    which the span check needs and which must be usable offline.)

    The encoding is pinned to utf-8 explicitly on both write and read. The hash is taken
    over `text.encode()` (utf-8), so leaving the file I/O on the platform default would
    make every read fail to re-hash on a machine whose locale is not utf-8 -- a store
    that works here and rejects every source there."""
    digest = hashlib.sha256(text.encode()).hexdigest()
    SOURCE_STORE.mkdir(parents=True, exist_ok=True)
    source_path(digest).write_text(text, encoding="utf-8")
    return digest


def read_source(sha256: str):
    """Return (text, None) or (None, reason). The stored bytes are re-hashed on every
    read: a store entry whose content no longer matches its name is corrupted or edited,
    and silently trusting it would let an 'auditable' record drift from what was fetched."""
    path = source_path(sha256)
    if not path.is_file():
        return None, f"no stored source for {sha256[:12]}... (nothing was fetched)"
    text = path.read_text(encoding="utf-8")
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


def _is_health(domain: dict) -> bool:
    """One reading of the flag, used by every policy check here. With the health-only
    gate on, a rubric declaring health_related=false does not relax anything (see
    paths.HEALTH_ONLY)."""
    return HEALTH_ONLY or ((domain or {}).get("rubric") or {}).get("health_related", True)


def host_of(url: str) -> str:
    """The host a URL actually addresses.

    `urlsplit().hostname` rather than any string handling of the URL, because
    `https://www.nhs.uk@evil.example/x` addresses evil.example while reading, to a
    substring check, exactly like an NHS page."""
    try:
        return (urlsplit(url or "").hostname or "").lower().rstrip(".")
    except ValueError:
        return ""


def host_matches(host: str, patterns) -> bool:
    """A host belongs to a declared domain only as that domain or a subdomain of it.
    `endswith` alone would accept `evil-nhs.uk` for `nhs.uk`, and `in` would accept
    `nhs.uk.evil.example`; the leading dot is what makes the check a boundary."""
    host = (host or "").lower().rstrip(".")
    for pattern in patterns or []:
        pattern = str(pattern).lower().strip().strip(".")
        if pattern and (host == pattern or host.endswith("." + pattern)):
            return True
    return False


def verify_publisher(url: str, publisher: str, domain: dict = None):
    """Bind the citation's publisher LABEL to the host that was really fetched.
    Returns (ok, reason).

    Without this, the allowlist checks a string the drafting model wrote: `"publisher":
    "NHS"` over a URL on any host passes an allowlist made of publisher names, and the
    span check cannot object because the span is genuine -- it is simply not from who the
    record says. So a domain declares `kb.publisher_domains` (publisher -> the hosts that
    publisher actually publishes on) and it is hand-authored, exactly like the allowlist
    it completes, for the same reason: which hosts belong to NICE is not a model
    judgement (contract §5).

    A domain with no policy at all is accepted here, because `validate_kb_policy` is
    where a missing policy is reported; failing twice for one cause produces error lists
    nobody reads."""
    policy = kb_policy(domain)
    if not policy:
        return True, "ok (no kb policy declared)"
    allowlist = policy.get("allowlist")
    if allowlist and publisher not in allowlist:
        return False, (f"publisher {publisher!r} is not in the domain's allowlist "
                       f"{sorted(allowlist)}")
    mapping = policy.get("publisher_domains") or {}
    if not mapping:
        return True, "ok (domain declares no publisher_domains)"
    declared = mapping.get(publisher)
    if not declared:
        return False, (f"publisher {publisher!r} has no hosts declared in "
                       "kb.publisher_domains, so the label cannot be bound to the source")
    host = host_of(url)
    if not host:
        return False, f"{url!r} has no host to check against publisher {publisher!r}"
    if not host_matches(host, declared):
        return False, (f"{url} is served from {host!r}, which is not one of "
                       f"{publisher}'s declared hosts {sorted(declared)}; the publisher "
                       "label does not match the source that was fetched")
    return True, "ok"


def validate_kb_policy(domain: dict) -> list:
    """A health-related domain must name its allowlist; a non-health one must argue the
    requirement away in writing. Same shape as validate_rubric's health_related gate, and
    deliberately keyed off the SAME flag so the two cannot drift apart."""
    policy = kb_policy(domain)
    # With the health-only gate on, treat every domain as health-related regardless of
    # what its rubric declares. Otherwise a rubric that slipped through with
    # health_related=false would also relax the citation allowlist -- the second of the
    # two protections that flag controls (see paths.HEALTH_ONLY).
    health = _is_health(domain)
    allowlist = policy.get("allowlist")
    mapping = policy.get("publisher_domains")
    errs = []
    if health:
        if not (isinstance(allowlist, list) and allowlist):
            errs.append("kb.allowlist must be a non-empty list of publishers for a "
                        "health-related domain (contract §5: 'authoritative' is a "
                        "hand-authored list, never a model judgement)")
        # An allowlist of NAMES is checked against a string the drafting model wrote, so
        # on its own it constrains nothing (see verify_publisher). The map from publisher
        # to hosts is what turns the list into a check, so a health domain owes both.
        if not (isinstance(mapping, dict) and mapping):
            errs.append("kb.publisher_domains must map each allowlisted publisher to the "
                        "hosts it publishes on; without it the allowlist checks a label "
                        "the drafting model wrote rather than the source that was fetched")
    elif not (allowlist or policy.get("source_rationale")):
        errs.append("a non-health domain with no kb.allowlist must state a "
                    "kb.source_rationale (the publisher constraint relaxes; "
                    "no-fabrication and the budgets do not)")

    if mapping is not None and not isinstance(mapping, dict):
        errs.append("kb.publisher_domains must be an object mapping publisher -> hosts")
    elif isinstance(mapping, dict):
        for publisher, hosts in sorted(mapping.items()):
            if not (isinstance(hosts, list) and hosts and all(isinstance(h, str) and h.strip()
                                                              for h in hosts)):
                errs.append(f"kb.publisher_domains[{publisher!r}] must be a non-empty "
                            "list of host names")
        # An allowlisted publisher with no declared hosts can never be cited: every
        # citation to it is refused at fetch time for a reason that reads like a bug.
        # Catch it here, where the policy is authored, rather than mid-build.
        for publisher in sorted(set(allowlist or []) - set(mapping)):
            errs.append(f"publisher {publisher!r} is allowlisted but has no hosts in "
                        "kb.publisher_domains, so nothing from it could ever be cited")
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
        policy = kb_policy(domain)
        allowlist = policy.get("allowlist")
        health = ((domain.get("rubric") or {}).get("health_related", True))
        if allowlist and source.get("publisher") not in allowlist:
            errs.append(f"publisher {source.get('publisher')!r} is not in the domain's "
                        f"allowlist {sorted(allowlist)}")
        elif health and not allowlist:
            errs.append("health-related domain has no kb.allowlist to check against")
        # The binding half. Only fires where the domain has declared the map, so a
        # domain package written before this existed validates exactly as it did;
        # validate_kb_policy is what requires a health domain to declare it.
        if policy.get("publisher_domains"):
            bound, reason = verify_publisher(source.get("url"), source.get("publisher"),
                                             domain)
            if not bound:
                errs.append(reason)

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
