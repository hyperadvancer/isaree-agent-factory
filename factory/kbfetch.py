"""KB provenance, build step 2: fetching a source and storing it so a citation can be
audited later without re-fetching.

Contract: `docs/kb-builder-contract.md` §5 and §11 step 2. Step 1 (`factory/kb.py`) made
a fabricated citation structurally impossible *given* a stored source. This module is
where stored sources come from, and it carries three properties the span check assumes
but cannot itself provide:

1. **The stored text is what a citation quotes.** A span is quoted from readable prose,
   not from HTML, so the store holds EXTRACTED text and the sha256 is over that. The
   extractor is therefore part of the provenance and is versioned (`EXTRACTOR_VERSION`).
2. **A source that changes under us is detectable**, not silently re-interpreted
   (contract §5). Re-fetching never overwrites: the store is content-addressed, so a
   changed page lands beside the old one and every existing citation keeps verifying
   against the bytes it was actually written from. `check_refetch` reports what changed.
3. **The publisher is bound to the host that was really fetched.** See §5 note below.

**The publisher-binding hole this closes.** `kb.validate_citation` checks the citation's
`publisher` against the domain allowlist -- but `publisher` is a string the drafting model
writes. A model that writes `"publisher": "NHS"` over a URL on any host it likes passes an
allowlist made of publisher NAMES. The span check does not catch this: the span is real,
the source really was fetched, it is simply not from who it says. So the domain declares
`kb.publisher_domains` (publisher -> the hosts that publisher actually publishes on), and
a fetch whose host does not belong to the declared publisher is refused before anything is
stored. Since a citation can only pass with a sha that came from a stored source, and a
stored source can only be obtained through this gate, the label is now bound to the bytes.

**What this module still does NOT do**, stated because both are easy to over-read:
it does not judge whether the source is authoritative (that is the hand-authored allowlist,
contract §5) or current (contract §12 -- the `fetched` date makes staleness visible to a
human and nothing more). And it cannot read PDFs; see `extract_text`.
"""
import hashlib
import json
import re
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from . import kb

# Bumped whenever `extract_text` changes what it produces. It is recorded in every
# provenance record because the stored sha256 is over EXTRACTED text: without this,
# "the page changed" and "our extractor changed" are indistinguishable after the fact,
# and only one of those is a finding about the source.
# v2 (2026-07-29): three defects a stubbed page could not produce, all found by the first
# live fetch. (1) `<title>` is not unique to the document head -- SVG icons carry their
# own, and NHS's page title came out "Sleep and tiredness - NHSNHS". (2) A leading BOM
# survived into the stored text. (3) `<nav>` and `<footer>` chrome was stored as though
# the publisher had written it as prose.
EXTRACTOR_VERSION = "2"

USER_AGENT = "isaree-agent-factory KB provenance fetcher (+contract docs/kb-builder-contract.md)"
FETCH_TIMEOUT = 30
MAX_SOURCE_BYTES = 5_000_000

# A page that yields almost no readable text is nearly always a JavaScript shell, a cookie
# wall or a block page rather than a short document. Storing it succeeds, and then every
# span check against it fails for a reason that looks like the model's fault. Refusing at
# fetch time puts the error where the cause is.
MIN_SOURCE_CHARS = 200

HTML_TYPES = ("text/html", "application/xhtml+xml", "application/xml", "text/xml")
TEXT_TYPES = ("text/plain", "text/markdown", "text/x-markdown")

# `head` is deliberately NOT skipped: the document title lives there, and skipping it
# forced the title to be captured before the skip check, which is how an SVG icon's own
# `<title>` ended up appended to the page title. Nothing else in `head` emits text.
#
# `nav` and `footer` are skipped because HTML5 defines them as not being the document's
# content. That is a specification, not a guess about page layout -- the distinction
# matters, because a heuristic here would silently drop real prose. `header` is NOT
# skipped for exactly that reason: it routinely contains the article's own heading.
_SKIP_TAGS = {"script", "style", "noscript", "svg", "template", "iframe", "canvas",
              "nav", "footer"}
_BLOCK_TAGS = {
    "p", "div", "br", "hr", "li", "ul", "ol", "dl", "dt", "dd", "tr", "td", "th",
    "table", "thead", "tbody", "section", "article", "header", "footer", "main",
    "nav", "aside", "blockquote", "pre", "figure", "figcaption", "form", "label",
    "h1", "h2", "h3", "h4", "h5", "h6",
}


class _TextExtractor(HTMLParser):
    """Markup -> readable text. Deterministic and dependency-free on purpose: the
    stored text is hashed, so an extractor that changes with a library upgrade would
    silently invalidate every stored source's hash."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.title_parts = []
        self._skip = 0
        self._in_title = False
        self._title_done = False

    def handle_starttag(self, tag, attrs):
        # Skip FIRST, so a `<title>` nested inside a skipped element (an SVG icon's) is
        # neither stored as prose nor mistaken for the document title.
        if tag in _SKIP_TAGS:
            self._skip += 1
            return
        if tag == "title" and not self._title_done and not self._skip:
            self._in_title = True
            return
        if tag in _BLOCK_TAGS:
            self.parts.append("\n")

    def handle_startendtag(self, tag, attrs):
        if tag in _BLOCK_TAGS:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in _SKIP_TAGS:
            self._skip = max(0, self._skip - 1)
            return
        if tag == "title":
            # Only the first title counts; a later one is a different element's.
            self._title_done = self._title_done or self._in_title
            self._in_title = False
            return
        if tag in _BLOCK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data):
        if self._skip:
            return
        if self._in_title:
            self.title_parts.append(data)
            return
        self.parts.append(data)


def _tidy(text: str) -> str:
    """Trim each line and collapse runs of blank lines. Cosmetic for a human auditor;
    irrelevant to the span check, which normalises all whitespace anyway."""
    # A byte-order mark is an encoding artefact, not content. Left in, it sits invisibly
    # at the front of the stored text (and can recur mid-document in concatenated files),
    # where it silently breaks any span quoted from the opening line.
    text = (text or "").replace("﻿", "")
    lines = [ln.strip() for ln in text.splitlines()]
    out, blank = [], False
    for ln in lines:
        if ln:
            out.append(ln)
            blank = False
        elif not blank and out:
            out.append("")
            blank = True
    return "\n".join(out).strip() + "\n"


def _charset_of(content_type: str) -> str:
    m = re.search(r"charset=([\w\-]+)", content_type or "", re.I)
    return (m.group(1) if m else "utf-8").lower()


def _base_type(content_type: str) -> str:
    return (content_type or "").split(";")[0].strip().lower()


def extract_text(raw, content_type: str = "text/html"):
    """Returns (text, title, error). `raw` is bytes (or str, already decoded).

    PDFs are refused rather than mangled. A large share of guideline-class material is
    published as PDF, so this is a real limitation and not a corner case: extracting it
    needs a dependency and a second extractor version to keep track of, and a silently
    garbled PDF would poison the span check in the least visible way possible. Cite the
    HTML rendering, or add a PDF extractor deliberately (contract §12)."""
    base = _base_type(content_type)
    if base == "application/pdf":
        return None, None, ("content-type is application/pdf; PDF extraction is not built "
                            "(see factory/kbfetch.extract_text). Cite the HTML version of "
                            "this document, or add a PDF extractor as its own change")
    if isinstance(raw, bytes):
        try:
            text = raw.decode(_charset_of(content_type))
        except (LookupError, UnicodeDecodeError):
            text = raw.decode("utf-8", errors="replace")
    else:
        text = raw

    if base in TEXT_TYPES:
        return _tidy(text), None, None
    if base and base not in HTML_TYPES:
        return None, None, f"unsupported content-type {base!r} (expected HTML or plain text)"

    parser = _TextExtractor()
    parser.feed(text)
    parser.close()
    title = " ".join("".join(parser.title_parts).split()) or None
    return _tidy("".join(parser.parts)), title, None


def _provenance_path(sha256: str) -> Path:
    return kb.SOURCE_STORE / f"{sha256}.json"


def read_provenance(sha256: str):
    path = _provenance_path(sha256)
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def store_provenance(prov: dict) -> dict:
    """Write (or confirm) the sidecar for a stored source.

    A second fetch that returns identical text is the SAME source, so it must not
    overwrite the first `fetched` date -- that date is what the citation attests, and
    silently advancing it would turn a stale attestation into a fresh-looking one. The
    re-observation is appended to `seen` instead, which strengthens the record rather
    than replacing it."""
    kb.SOURCE_STORE.mkdir(parents=True, exist_ok=True)
    path = _provenance_path(prov["sha256"])
    observation = {k: prov[k] for k in ("sha256", "fetched_at", "url", "final_url",
                                        "http_status", "raw_sha256", "extractor")
                   if k in prov}
    existing = read_provenance(prov["sha256"])
    if existing:
        existing.setdefault("seen", []).append(observation)
        path.write_text(json.dumps(existing, indent=2) + "\n", encoding="utf-8")
        return existing
    prov = {**prov, "seen": [observation]}
    path.write_text(json.dumps(prov, indent=2) + "\n", encoding="utf-8")
    return prov


def history(url: str) -> list:
    """Every stored fetch of `url`, newest first. Derived by scanning the store rather
    than kept in an index file: the content-addressed store is the truth, and a second
    record of what it contains is a second thing that can disagree with it."""
    out = []
    if not kb.SOURCE_STORE.is_dir():
        return out
    for path in sorted(kb.SOURCE_STORE.glob("*.json")):
        try:
            prov = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            continue
        urls = {prov.get("url"), prov.get("final_url")}
        urls |= {o.get("url") for o in prov.get("seen") or []}
        if url in urls:
            out.append(prov)
    return sorted(out, key=lambda p: p.get("fetched_at") or "", reverse=True)


def observations(url: str) -> list:
    """Every individual FETCH EVENT for `url`, newest first.

    Distinct from `history` on purpose, and the distinction is load-bearing for change
    detection. A provenance record is per unique TEXT and keeps the metadata of the first
    fetch that produced it, so a re-fetch returning identical prose appends to its `seen`
    list rather than restating the record. Classifying a re-fetch against the record's
    top-level fields would therefore compare today's bytes against the FIRST fetch's
    bytes, and a page whose markup churns between two identical-text fetches would report
    `unchanged` forever. Comparing against the latest observation is what makes
    `cosmetic_change` reachable at all."""
    events = []
    for prov in history(url):
        for obs in prov.get("seen") or []:
            if obs.get("url") == url or obs.get("final_url") == url:
                events.append({**obs, "sha256": obs.get("sha256") or prov.get("sha256")})
    return sorted(events, key=lambda o: o.get("fetched_at") or "", reverse=True)


def _urllib_fetch(url: str, timeout: int = FETCH_TIMEOUT):
    """The default fetcher. Kept behind an injection point so every golden pin runs
    offline: a test suite that needs the network is a test suite that gets skipped."""
    req = Request(url, headers={"User-Agent": USER_AGENT,
                                "Accept": "text/html,application/xhtml+xml,text/plain;q=0.9"})
    with urlopen(req, timeout=timeout) as resp:      # noqa: S310 - scheme checked by caller
        raw = resp.read(MAX_SOURCE_BYTES + 1)
        return {"status": getattr(resp, "status", 200),
                "content_type": resp.headers.get("Content-Type", ""),
                "raw": raw,
                "final_url": resp.url}


def fetch_source(url: str, publisher: str, domain: dict = None, title: str = None,
                 fetcher=None, today: str = None, now: str = None):
    """Fetch, extract, store, and return `(source, error)`. See `fetch_observation`."""
    source, _observation, error = fetch_observation(
        url, publisher, domain=domain, title=title, fetcher=fetcher, today=today, now=now)
    return source, error


def fetch_observation(url: str, publisher: str, domain: dict = None, title: str = None,
                      fetcher=None, today: str = None, now: str = None):
    """Fetch, extract, store, and return `(source, observation, error)`.

    `observation` is THIS fetch event (its own raw hash and timestamp), as opposed to the
    stored provenance record, which is per unique text and keeps the first fetch's
    metadata. Change detection needs the event; a caller writing a citation needs only
    the source, and gets it from `fetch_source`.

    `source` is exactly a citation record's `source` object (contract §6), so the caller
    drops it straight into a citation. The extracted text is in the store under
    `source["sha256"]`, readable via `kb.read_source`; the rest of the provenance is in
    the sidecar, readable via `read_provenance`.

    Every refusal happens BEFORE anything is stored, so the store never accumulates
    sources that no citation may legally use."""
    if not isinstance(url, str) or not url.strip():
        return None, None, "no url given"
    scheme = urlsplit(url).scheme.lower()
    if scheme != "https":
        # Not pedantry: the point of the exercise is attribution, and a plain-http fetch
        # attributes a claim to whatever was on the wire.
        return None, None, f"{url!r} is not https (got scheme {scheme!r}); a source fetched " \
                     "over plain http cannot be attributed to its publisher"

    ok, reason = kb.verify_publisher(url, publisher, domain)
    if not ok:
        return None, None, reason

    fetcher = fetcher or _urllib_fetch
    try:
        resp = fetcher(url)
    except HTTPError as exc:
        return None, None, f"fetch of {url} failed with HTTP {exc.code}"
    except (URLError, OSError, TimeoutError) as exc:
        return None, None, f"fetch of {url} failed: {type(exc).__name__}: {exc}"

    status = resp.get("status", 200)
    if status != 200:
        return None, None, f"fetch of {url} returned HTTP {status}, not 200"

    raw = resp.get("raw") or b""
    if isinstance(raw, str):
        raw = raw.encode("utf-8")
    if len(raw) > MAX_SOURCE_BYTES:
        return None, None, (f"source is larger than the {MAX_SOURCE_BYTES}-byte fetch cap; "
                      "cite a specific page rather than a whole publication")

    final_url = resp.get("final_url") or url
    if final_url != url:
        # A redirect that lands off the publisher's own hosts is a provenance event, not
        # a detail: the bytes stored would be someone else's.
        ok, reason = kb.verify_publisher(final_url, publisher, domain)
        if not ok:
            return None, None, f"{url} redirected to {final_url}, which fails the publisher " \
                         f"check: {reason}"

    text, page_title, err = extract_text(raw, resp.get("content_type", "text/html"))
    if err:
        return None, None, f"{url}: {err}"
    if len(kb._norm(text)) < MIN_SOURCE_CHARS:
        return None, None, (f"{url} yielded only {len(kb._norm(text))} characters of readable "
                      f"text (minimum {MIN_SOURCE_CHARS}); this is usually a "
                      "JavaScript-rendered page, a cookie wall or a block page rather "
                      "than a document")

    sha = kb.store_source(text)
    stamp = now or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    observation = {
        "sha256": sha,
        "raw_sha256": hashlib.sha256(raw).hexdigest(),
        # Marked explicitly rather than left implicit: "supplied" and "fetched" must be
        # distinguishable by what the record SAYS, not by which field happens to be missing.
        "source_kind": "fetched",
        "url": url,
        "final_url": final_url,
        "publisher": publisher,
        "title": title or page_title or url,
        "fetched": today or stamp[:10],
        "fetched_at": stamp,
        "http_status": status,
        "content_type": resp.get("content_type", ""),
        "bytes": len(raw),
        "extractor": EXTRACTOR_VERSION,
        "extracted_chars": len(text),
    }
    store_provenance(observation)
    prov = read_provenance(sha)
    # `fetched`/`title` come from the STORED record, not from this observation: if this
    # text was already stored, the citation must attest the date it was first fetched
    # rather than today's confirmation of it (see store_provenance).
    source = {"publisher": publisher, "title": prov["title"], "url": url,
              "fetched": prov["fetched"], "sha256": sha}
    return source, observation, None


SUPPLIED_TYPES = {".md": "text/markdown", ".txt": "text/plain",
                  ".html": "text/html", ".htm": "text/html"}


def ingest_supplied(path, publisher: str, domain: dict = None, title: str = None,
                    today: str = None, now: str = None):
    """Ingest a LOCAL file as a source, for §5's relaxed non-health branch.

    §5 lets a non-health domain cite "the brief itself or material supplied with it", but
    until now nothing could: `fetch_source` only speaks HTTPS, so the relaxed branch existed
    on paper and not in code. This is that path.

    **Two gates, because this is the one place the publisher allowlist does not apply.** A
    health-related domain is refused outright: §5 requires guideline-class publishers there,
    and a local file has no publisher to check. And reaching the non-health branch at all
    already needs `FACTORY_ALLOW_NON_HEALTH=1` (paths.HEALTH_ONLY). So this cannot become a
    way around the allowlist; it is only reachable where the allowlist was already relaxed
    by an explicit human decision.

    **Supplied material is recorded as a different KIND of thing, never blurred with a
    fetched one.** `source_kind` is `"supplied"` here and `"fetched"` in `fetch_source`, so
    an auditor reading a citation can always tell "this came from a file Bart handed us"
    apart from "this came from the NHS". They are not equal evidence and the record must not
    pretend otherwise."""
    if kb._is_health(domain):
        return None, ("supplied material is only available on §5's relaxed non-health "
                      "branch; a health-related domain must cite an allowlisted publisher. "
                      "This path exists so a non-health domain can cite the brief or "
                      "material handed to it, never as a way around the allowlist")
    path = Path(path)
    if not path.is_file():
        return None, f"no such file: {path}"
    suffix = path.suffix.lower()
    if suffix not in SUPPLIED_TYPES:
        return None, (f"cannot ingest {suffix or 'a file with no extension'}; supported: "
                      f"{sorted(SUPPLIED_TYPES)}")
    raw = path.read_bytes()
    if len(raw) > MAX_SOURCE_BYTES:
        return None, f"supplied file exceeds the {MAX_SOURCE_BYTES}-byte cap"

    text, doc_title, err = extract_text(raw, SUPPLIED_TYPES[suffix])
    if err:
        return None, f"{path}: {err}"
    if len(kb._norm(text)) < MIN_SOURCE_CHARS:
        return None, (f"{path} yielded only {len(kb._norm(text))} characters of readable "
                      f"text (minimum {MIN_SOURCE_CHARS})")

    sha = kb.store_source(text)
    stamp = now or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    resolved = path.resolve()
    observation = {
        "sha256": sha,
        "raw_sha256": hashlib.sha256(raw).hexdigest(),
        "source_kind": "supplied",
        "url": resolved.as_uri(),          # file:// — honest about what it is
        "final_url": resolved.as_uri(),
        "publisher": publisher,
        "title": title or doc_title or path.name,
        "fetched": today or stamp[:10],
        "fetched_at": stamp,
        "http_status": None,
        "content_type": SUPPLIED_TYPES[suffix],
        "bytes": len(raw),
        "extractor": EXTRACTOR_VERSION,
        "extracted_chars": len(text),
    }
    store_provenance(observation)
    prov = read_provenance(sha)
    return {"publisher": publisher, "title": prov["title"], "url": observation["url"],
            "fetched": prov["fetched"], "sha256": sha, "source_kind": "supplied"}, None


def is_supplied(prov: dict) -> bool:
    return (prov or {}).get("source_kind") == "supplied"


def classify_refetch(prior: dict, sha256: str, raw_sha256: str) -> str:
    """Pure classification, so the decision is pinnable without a fetch.

    Four outcomes rather than changed/unchanged, because the interesting cases are the
    two in the middle. A page whose markup churns on every request (a nonce, a build id,
    a rotating banner) but whose prose is identical is `cosmetic_change`: every existing
    span still verifies, and flagging it as "the source changed" would train a reader to
    ignore the alarm. `extractor_changed` is us, not them, and must never be reported as
    a finding about the publisher."""
    if prior is None:
        return "new"
    if prior.get("raw_sha256") == raw_sha256:
        return "unchanged" if prior.get("sha256") == sha256 else "extractor_changed"
    return "cosmetic_change" if prior.get("sha256") == sha256 else "source_changed"


def check_refetch(url: str, publisher: str, domain: dict = None, fetcher=None,
                  today: str = None, now: str = None) -> dict:
    """Re-fetch `url` and report what moved since the last stored fetch.

    Never overwrites: a changed page is stored as a NEW content-addressed entry, so
    citations written against the previous text keep verifying (they attest what the
    source said on the day it was fetched -- contract §4, attribution not truth). The
    build report is where a `source_changed` becomes a human's problem."""
    # The latest fetch EVENT, not the latest stored record: see `observations`.
    prior = (observations(url) or [None])[0]
    source, current, err = fetch_observation(url, publisher, domain=domain,
                                             fetcher=fetcher, today=today, now=now)
    if err:
        return {"status": "error", "url": url, "previous": prior, "current": None,
                "source": None, "detail": err}
    status = classify_refetch(prior, current["sha256"], current["raw_sha256"])
    detail = {
        "new": "no previous fetch of this url is stored",
        "unchanged": "byte-identical to the last fetch",
        "cosmetic_change": ("the markup changed but the readable text is identical; every "
                            "existing citation to it still verifies"),
        "extractor_changed": (f"the page is byte-identical but our extractor "
                              f"(v{EXTRACTOR_VERSION}) now produces different text; this "
                              "is a change in us, not in the source"),
        "source_changed": ("the readable text has changed since it was cited; the previous "
                           "text is kept and still verifies, but claims resting on it "
                           "should be re-checked against the new version"),
    }[status]
    return {"status": status, "url": url, "previous": prior, "current": current,
            "source": source, "detail": detail}
