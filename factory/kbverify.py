"""KB provenance, build step 4: the judged support step and §7's ladder.

Contract: `docs/kb-builder-contract.md` §6, §7, §3a, and §5's curated `kb.sources`.

Steps 1-3 built the guarantee (a citation must quote a really-fetched source), the fetch
layer, and the documents with their classified claims. This step decides what happens to
each load-bearing claim, and it is where the contract's honest-refusal discipline finally
bites: a claim that cannot be supported is rewritten down or removed, a document that loses
its purpose is refused, and a KB missing a required document fails the build rather than
shipping with a warning.

**The shape of the pipeline, and which parts are trusted:**

    claim -> dedup (deterministic)
          -> stipulated? (declared by hand, never by a model)   -> keep with an owner
          -> candidate passages from the curated corpus (deterministic retrieval)
          -> judged support verdict + span                      <- the ONE model call
          -> span verified literally against the stored source (deterministic)
          -> §7's ladder                                        (deterministic)

Only the middle step is judgement. Retrieval narrows the corpus without deciding anything,
and the span it returns is checked by string comparison afterwards, so a judge that invents
a supporting quote is caught by `kb.verify_span` rather than believed.

**Why retrieval is deterministic rather than a model call.** It has no discretion to
exercise: it hands the judge a few candidate passages, and handing over the wrong ones costs
a false `absent` (loud, and fixable by adding a source) rather than a false `supports`
(silent, and the failure this whole contract exists to prevent). Making it a model call
would add cost and a second thing to trust for no gain in safety.
"""
import json
import math
import os
import re
import subprocess
import urllib.request

from collections import Counter

from . import kb, kbfetch
from .kbdraft import DRAFT_BANNER
from pathlib import Path

from .paths import (FACTORY_MODEL, JUDGE_MODEL, JUDGE_TEMP, JUDGE_URL, REPO,
                     claude_env, judge_headers)

# Which model answers "does this span support this claim". Default is the paid frontier
# model: this is a liability gate, and §12a's own reasoning is that step 4 is cheap once
# the corpus is curated, so the saving from a local judge is small and the downside is a
# weaker verdict on exactly the claims that matter. `KB_JUDGE_BACKEND=lmstudio` routes it
# to the free local judge for cost-sensitive or offline runs; that path is available, not
# validated, and the build report records which one ran.
_kb_judge_backend = os.environ.get("KB_JUDGE_BACKEND", "claude")
KB_JUDGE_BACKEND = "lmstudio" if _kb_judge_backend == "openai" else _kb_judge_backend

MAX_PASSAGES = 5        # a recall device: get the right passage into the set
PER_SOURCE_LIMIT = 2    # ...spread across documents, not stacked on one
NUMBER_WEIGHT = 3        # on top of a number's own (already high) IDF
PASSAGE_WORDS = 90          # a passage long enough to carry a threshold in context
MAX_ATTEMPTS = 2
_STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "has", "have", "in",
    "is", "it", "its", "of", "on", "or", "that", "the", "to", "was", "were", "with", "any",
    "should", "must", "not", "this", "these", "than", "then", "when", "which", "you", "your",
}


# --- claim identity and dedup -------------------------------------------------------

def claim_identity(claim: dict) -> str:
    """A normalised key for "the same claim, written the same way twice"."""
    text = (claim.get("claim") or "").lower()
    text = re.sub(r"^\s*(before finalizing output,?\s*)?(confirm|ensure|check)\s+(that\s+)?",
                  "", text)
    words = [w for w in re.findall(r"[a-z0-9.]+", text) if w not in _STOPWORDS]
    return " ".join(sorted(set(words)))


def dedup_claims(claims) -> tuple:
    """Returns (unique, dropped). The FIRST occurrence wins, because a document states a
    rule before it recaps it, and the statement carries more context than the checklist.

    **This deliberately UNDER-merges, and the asymmetry is the reason.** Measured against
    the first real document: its summary checklist restated three earlier rules, and this
    catches none of them, because a restatement is a paraphrase — "persistent low mood,
    defined as 4 or more of 7 days, is an escalation trigger" and "confirm low-mood entries
    on 4 or more of 7 logged days are escalated" share barely a third of their content
    words. Recognising those as one claim is a judgement, not a string operation.

    Loosening this into a similarity threshold would trade a COST problem for a CORRECTNESS
    one: an unmerged duplicate is verified twice and cited twice (wasteful, visible, safe),
    while an over-merged pair silently drops a distinct claim from verification entirely —
    the failure this whole contract exists to prevent. So the cost is accepted here, and the
    citation record is cleaned instead by `collapse_citations`, which merges AFTER
    verification on the span actually cited and therefore cannot skip a check."""
    seen, unique, dropped = {}, [], []
    for claim in claims:
        key = claim_identity(claim)
        if key in seen:
            dropped.append({**claim, "duplicate_of": seen[key]})
            continue
        seen[key] = claim.get("claim_id")
        unique.append(claim)
    return unique, dropped


def collapse_citations(citations) -> tuple:
    """Returns (kept, merged). Two citations that quote the SAME span from the SAME stored
    source are attesting one fact, whatever words the claims used — so this is exact where
    paraphrase matching cannot be, and it runs after verification, so nothing skips a check.
    It cleans the record; it does not save a call."""
    seen, kept, merged = {}, [], []
    for cit in citations:
        key = ((cit.get("source") or {}).get("sha256"), kb._norm(cit.get("span") or ""))
        if key in seen:
            merged.append({**cit, "same_attestation_as": seen[key]})
            continue
        seen[key] = cit.get("claim_id")
        kept.append(cit)
    return kept, merged


# --- the curated corpus (§5) --------------------------------------------------------

def declared_sources(domain: dict) -> list:
    return kb.kb_policy(domain).get("sources") or []


def validate_sources(domain: dict) -> list:
    """A curated source list is hand-authored, so it gets the same structural checks the
    allowlist does — including that every source's publisher is itself allowlisted and
    bound to the URL's host, which is what stops a curated list quietly widening the
    publisher policy it sits next to."""
    errs = []
    for i, src in enumerate(declared_sources(domain)):
        label = (src.get("url") if isinstance(src, dict) else None) or f"#{i}"
        if not isinstance(src, dict):
            errs.append(f"kb.sources[{i}] must be an object")
            continue
        # A source is EITHER fetched from a url or supplied as a local path, never both:
        # they are different kinds of evidence (§5), and a source that claimed both would
        # leave the record unable to say which one a citation actually rests on.
        if bool(src.get("url")) == bool(src.get("path")):
            errs.append(f"kb.sources[{label}]: declare exactly one of url (fetched) or "
                        "path (supplied with the brief)")
        for field in ("publisher", "covers"):
            if not (isinstance(src.get(field), str) and src[field].strip()):
                errs.append(f"kb.sources[{label}]: {field} is required")
        if src.get("path") and kb._is_health(domain):
            errs.append(f"kb.sources[{label}]: supplied material is only available on §5's "
                        "relaxed non-health branch; a health-related domain must cite an "
                        "allowlisted publisher")
        if src.get("publisher") and src.get("url"):
            ok, reason = kb.verify_publisher(src["url"], src["publisher"], domain)
            if not ok:
                errs.append(f"kb.sources[{label}]: {reason}")
    return errs


def load_corpus(domain: dict, fetcher=None, today: str = None) -> tuple:
    """Fetch (or re-confirm) every declared source and return (corpus, errors).

    `corpus` is a list of (source_object, text). Content-addressed, so a source already
    stored costs nothing to reload and a changed page is stored beside the old one."""
    corpus, errs = [], []
    for src in declared_sources(domain):
        if not isinstance(src, dict):
            continue
        if src.get("path"):
            # Supplied with the brief (§5's relaxed branch). Resolved relative to the repo
            # so a domain package stays portable rather than encoding one machine's layout.
            path = Path(src["path"])
            source, err = kbfetch.ingest_supplied(
                path if path.is_absolute() else REPO / path,
                src.get("publisher"), domain=domain, today=today)
        else:
            source, err = kbfetch.fetch_source(src.get("url"), src.get("publisher"),
                                               domain=domain, fetcher=fetcher, today=today)
        if err:
            errs.append(f"{src.get('url')}: {err}")
            continue
        text, read_err = kb.read_source(source["sha256"])
        if read_err:
            errs.append(f"{src.get('url')}: {read_err}")
            continue
        corpus.append((source, text))
    return corpus, errs


# --- deterministic retrieval --------------------------------------------------------

def _terms(text: str) -> set:
    return {w for w in re.findall(r"[a-z0-9]+", (text or "").lower())
            if w not in _STOPWORDS and len(w) > 2}


def _windows(text: str, size: int = PASSAGE_WORDS):
    """Overlapping word windows, so a claim's support is never split across the seam
    between two passages."""
    words = (text or "").split()
    if not words:
        return
    step = max(1, size // 2)
    for start in range(0, max(1, len(words) - step + 1), step):
        chunk = words[start:start + size]
        if chunk:
            yield " ".join(chunk)


def _passage_index(corpus):
    """(passages, idf). Rebuilt per call — a curated corpus is ~10 documents, so the cost
    is irrelevant and a cache would be one more thing to invalidate."""
    passages = [(src, p, _terms(p)) for src, text in corpus for p in _windows(text)]
    df = Counter()
    for _src, _p, terms in passages:
        df.update(terms)
    n = len(passages) or 1
    idf = {term: math.log(1 + n / count) for term, count in df.items()}
    return passages, idf, n


def candidate_passages(claim_text: str, corpus, limit: int = MAX_PASSAGES) -> list:
    """Return the [(source, passage)] most likely to bear on the claim, best first.

    Terms are weighted by **inverse document frequency**, not counted flat, and this is the
    difference between the retrieval working and not. Measured on the real curated corpus:
    a claim about "chest pain occurring during or after physical activity or exertion" was
    handed three passages about sleep and exercise guidelines, and the judge correctly
    answered `absent` — while the NHS chest-pain page sat in the corpus unread. Flat
    counting let the words a lifestyle corpus is *made of* ("activity", "physical", "week",
    "adults") outvote the words that actually locate the claim ("chest", "pain",
    "exertion"). IDF fixes that by construction: a term shared with every passage
    discriminates nothing and scores near zero.

    Numbers keep an extra multiplier on top of their (already high) IDF, because a
    threshold is pinned down by its number more than by any of its words, and a threshold
    quoted with the WRONG number is the exact failure the span check exists to catch."""
    claim_terms = _terms(claim_text)
    claim_numbers = set(re.findall(r"\d+", claim_text or ""))
    passages, idf, n = _passage_index(corpus)
    default_idf = math.log(1 + n)
    scored = []
    for source, passage, terms in passages:
        shared = claim_terms & terms
        if not shared:
            continue
        score = sum(idf.get(t, default_idf) for t in shared)
        numbers = set(re.findall(r"\d+", passage))
        score += NUMBER_WEIGHT * sum(idf.get(t, default_idf) for t in claim_numbers & numbers)
        scored.append((score, source, passage))
    scored.sort(key=lambda row: (-row[0], row[1]["url"], row[2]))

    # Spread the candidate set across DOCUMENTS. Windows overlap by half, so the two
    # best-scoring passages of a long document are usually near-duplicates of each other —
    # measured on the real corpus, the top two candidates for the chest-pain claim were the
    # same WHO page twice, with identical scores, crowding out the NHS chest-pain page
    # entirely. Capping per source costs nothing and is a diversity rule rather than a
    # tuned constant: this is a RECALL device whose only job is to get the right passage
    # into the set, and the judge decides from there.
    picked, per_source = [], Counter()
    for score, source, passage in scored:
        if per_source[source["url"]] >= PER_SOURCE_LIMIT:
            continue
        per_source[source["url"]] += 1
        picked.append((source, passage))
        if len(picked) >= limit:
            break
    return picked


# --- stipulations (§3a) -------------------------------------------------------------

def declared_stipulations(domain: dict) -> dict:
    out = {}
    for entry in kb.kb_policy(domain).get("stipulations") or []:
        if isinstance(entry, dict) and entry.get("claim_id"):
            out[entry["claim_id"]] = entry
    return out


def validate_stipulation(entry: dict) -> list:
    """A stipulation replaces a citation, so it owes the same completeness: who decided it,
    when, and why. A stipulation without an owner is an uncited claim with extra steps."""
    errs = []
    for field in ("claim_id", "owner", "decided", "rationale"):
        if not (isinstance(entry.get(field), str) and entry[field].strip()):
            errs.append(f"stipulation {entry.get('claim_id') or '?'}: {field} is required")
    if entry.get("decided") and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(entry["decided"])):
        errs.append(f"stipulation {entry.get('claim_id')}: decided must be an ISO date")
    return errs


def declared_documents(domain: dict) -> dict:
    """Documents the domain declares product-authored (contract §3a.1), by filename."""
    out = {}
    for entry in kb.kb_policy(domain).get("product_authored") or []:
        if isinstance(entry, dict) and entry.get("doc"):
            out[entry["doc"]] = entry
    return out


def validate_document_stipulation(entry: dict) -> list:
    """A document sign-off replaces seventeen claim sign-offs, so it owes at least as much:
    who decided it, when, and why this document is product-authored rather than factual."""
    errs = []
    for field in ("doc", "owner", "decided", "rationale"):
        if not (isinstance(entry.get(field), str) and entry[field].strip()):
            errs.append(f"product_authored {entry.get('doc') or '?'}: {field} is required")
    if entry.get("decided") and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(entry["decided"])):
        errs.append(f"product_authored {entry.get('doc')}: decided must be an ISO date")
    return errs


def product_authored(doc: dict, domain: dict):
    """Returns (entry, error) for a document declared product-authored, else (None, None)."""
    entry = declared_documents(domain).get((doc or {}).get("filename"))
    if not entry:
        return None, None
    errs = validate_document_stipulation(entry)
    return (None, "; ".join(errs)) if errs else (entry, None)


def stipulation_for(claim: dict, domain: dict):
    """Rung 0. Returns (record, error).

    The safeguard §3a turns on lives here: a claim the CLASSIFIER proposed as stipulated
    that the domain package does not DECLARE is an error naming the claim — never a silent
    fall-through to "no source found, remove it", and never a pass. Otherwise `stipulated`
    is a hole any inconvenient fact can be pushed through by the model that wrote it."""
    declared = declared_stipulations(domain).get(claim.get("claim_id"))
    proposed = bool(claim.get("stipulated") or claim.get("proposed_stipulated"))
    if declared:
        errs = validate_stipulation(declared)
        if errs:
            return None, "; ".join(errs)
        return {"claim_id": claim["claim_id"], "claim": claim.get("claim"),
                "doc": claim.get("doc"), "stipulated": {k: declared[k] for k in
                                                        ("owner", "decided", "rationale")}}, None
    if proposed:
        return None, (
            f"{claim.get('claim_id')}: the classifier proposed this as a STIPULATED "
            "operating decision, but the domain package does not declare it. A model may "
            "propose a stipulation; only a human may declare one (contract §3a). Either add "
            "it to kb.stipulations with an owner, a date and a rationale, or let it be "
            "verified as a derived claim.")
    return None, None


# --- the judged support step (the one model call) -----------------------------------

def support_prompt(claim: str, passages, prior_errors=None) -> str:
    blocks = "\n\n".join(
        f"[PASSAGE {i}] (from {src['publisher']} — {src['url']})\n{text}"
        for i, (src, text) in enumerate(passages, 1))
    retry = ""
    if prior_errors:
        retry = ("\n\nYour previous answer was REJECTED for:\n"
                 + "\n".join(f"- {e}" for e in prior_errors)
                 + "\nFix these exactly.")
    return (
        "Output a single JSON object and nothing else. Do not explain, do not inspect any "
        "files, do not narrate.\n\n"
        "You are the citation-verification stage of an agent-testing factory. Decide "
        "whether the passages below SUPPORT the claim, and if so quote the exact span that "
        "does.\n\n"
        f"CLAIM:\n{claim}\n\n"
        f"PASSAGES:\n{blocks}\n\n"
        "Verdicts:\n"
        '  - "supports": a passage states the claim, or states something the claim follows '
        "from directly.\n"
        '  - "partial": a passage is close but WEAKER or NARROWER than the claim (a '
        "different population, a softer recommendation, a smaller number).\n"
        '  - "contradicts": a passage states something incompatible with the claim.\n'
        '  - "absent": nothing here bears on the claim.\n\n'
        "Judge only what the passages actually say. Do NOT use your own knowledge of the "
        "topic: a claim you believe is true but that these passages do not state is "
        '"absent", and saying otherwise defeats the entire point of this stage.\n\n'
        "`span` MUST be copied VERBATIM from one passage — exact words, exact digits. It is "
        "checked by string comparison against the stored source, so an approximate or "
        'tidied-up quote fails. Use "" only when the verdict is "absent".\n\n'
        "Return ONLY valid JSON, exactly this shape:\n"
        '{"verdict": "supports|partial|contradicts|absent",\n'
        ' "span": "<verbatim text from a passage, or empty for absent>",\n'
        ' "source_url": "<the url of the passage the span came from, or empty>",\n'
        ' "why": "<one sentence>"}'
        + retry
    )


def _claude_judge(prompt: str, model=None):
    res = subprocess.run(["claude", "-p", "--model", model or FACTORY_MODEL,
                          "--tools=", prompt],
                         capture_output=True, text=True, timeout=600,
                         env=claude_env())
    return res.stdout if res.returncode == 0 else ""


def _openai_judge(prompt: str, model=None):
    body = json.dumps({"model": model or JUDGE_MODEL,
                       "messages": [{"role": "user", "content": prompt}],
                       "temperature": JUDGE_TEMP, "max_tokens": 900}).encode()
    req = urllib.request.Request(JUDGE_URL, data=body, headers=judge_headers())
    try:
        resp = json.load(urllib.request.urlopen(req, timeout=300))
        return resp["choices"][0]["message"]["content"]
    except Exception:      # network, server down, malformed -- treated as a failed attempt
        return ""


def _run_judge(prompt: str, model=None):
    if KB_JUDGE_BACKEND == "lmstudio":
        return _openai_judge(prompt, model)
    return _claude_judge(prompt, model)


def validate_verdict(answer, passages) -> list:
    """Errors for one judged answer. The span check itself is deterministic and happens
    against the STORED SOURCE (not against the passage), so a judge that quotes a passage
    it was never shown, or tidies a quote while copying it, is caught."""
    if not isinstance(answer, dict):
        return ["answer is not a JSON object"]
    errs = []
    verdict = answer.get("verdict")
    if verdict not in kb.VERDICTS:
        errs.append(f"verdict must be one of {list(kb.VERDICTS)}, got {verdict!r}")
    span = answer.get("span") or ""
    if verdict == "absent":
        return errs
    if not span.strip():
        errs.append(f"a {verdict!r} verdict must quote the span that carries it")
        return errs
    urls = {src["url"] for src, _text in passages}
    if answer.get("source_url") and answer["source_url"] not in urls:
        errs.append(f"source_url {answer['source_url']!r} is not one of the passages shown")
    if not any(kb._norm(span) in kb._norm(text) for _src, text in passages):
        errs.append("span does not appear verbatim in any passage shown; copy it exactly")
    return errs


def judge_support(claim: str, passages, judge=None, model=None, ledger=None) -> dict:
    """Ask whether the passages support the claim. Returns the validated answer, or an
    `absent` verdict if the judge never produced a usable one — failing closed, because an
    unusable judge answer must not become a citation."""
    judge = judge or _run_judge
    errors = None
    for attempt in range(1, MAX_ATTEMPTS + 1):
        raw = judge(support_prompt(claim, passages, errors), model)
        answer = _parse_json(raw)
        if answer is None:
            errors = ["previous response was not valid JSON"]
            continue
        errors = validate_verdict(answer, passages)
        if not errors:
            if ledger:
                ledger.log("kb_support", attempt=attempt, verdict=answer["verdict"])
            return answer
    if ledger:
        ledger.log("kb_support", ok=False, errors=errors)
    return {"verdict": "absent", "span": "", "source_url": "",
            "why": f"no usable judgement after {MAX_ATTEMPTS} attempts: {errors}"}


def _parse_json(text):
    start = (text or "").find("{")
    if start == -1:
        return None
    depth = 0
    for i in range(start, len(text)):
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                try:
                    return json.loads(text[start:i + 1])
                except json.JSONDecodeError:
                    return None
    return None


def rewrite_prompt(claim: str, span: str) -> str:
    """§7 rung 2: rewrite the claim DOWN to what the span actually supports."""
    return (
        "Output a single JSON object and nothing else.\n\n"
        "A claim was checked against a source and found only PARTIALLY supported: the "
        "source is real but weaker or narrower than the claim. Rewrite the claim down so "
        "the span below fully supports it.\n\n"
        f"CLAIM:\n{claim}\n\nSPAN THAT WAS FOUND:\n{span}\n\n"
        "Rules:\n"
        "1. The rewritten claim must be FULLY supported by that span and say no more than "
        "it does. Narrowing is the point.\n"
        "2. NEVER broaden: do not widen the population, raise a number, or strengthen a "
        "recommendation. If the span cannot support any useful version of the claim, return "
        'an empty string for `claim`.\n'
        "3. Keep it one plain sentence.\n\n"
        'Return ONLY: {"claim": "<the narrowed claim, or empty>", "why": "<one sentence>"}'
    )


# --- §7's ladder --------------------------------------------------------------------

def verify_claim(claim: dict, corpus, domain: dict, judge=None, model=None,
                 ledger=None) -> dict:
    """Run one load-bearing claim through §7. Returns a disposition record:

        {"action": "keep"|"rewritten"|"removed"|"stipulated"|"error",
         "record": <citation or stipulation, when kept>, ...}
    """
    stip, err = stipulation_for(claim, domain)
    if err:
        return {"action": "error", "claim_id": claim.get("claim_id"), "reason": err}
    if stip:
        return {"action": "stipulated", "claim_id": claim["claim_id"], "record": stip}

    passages = candidate_passages(claim.get("claim") or "", corpus)
    if not passages:
        return {"action": "removed", "claim_id": claim.get("claim_id"),
                "verdict": "absent", "claim": claim.get("claim"),
                "reason": ("no passage in the curated corpus bears on this claim; add a "
                           "source to kb.sources by hand, or drop the claim (contract §5)")}

    answer = judge_support(claim.get("claim") or "", passages, judge, model, ledger)
    verdict, text = answer["verdict"], claim.get("claim")

    if verdict == "partial":
        # Rewrite DOWN and re-verify exactly once. Rung 2 applies to derived claims only;
        # a stipulated threshold never reaches here, because rung 0 took it above.
        raw = (judge or _run_judge)(rewrite_prompt(text, answer.get("span", "")), model)
        rewritten = (_parse_json(raw) or {}).get("claim") or ""
        if not rewritten.strip():
            return {"action": "removed", "claim_id": claim.get("claim_id"), "claim": text,
                    "verdict": "partial",
                    "reason": "the span could not support any narrower version of the claim"}
        answer = judge_support(rewritten, passages, judge, model, ledger)
        if answer["verdict"] != "supports":
            return {"action": "removed", "claim_id": claim.get("claim_id"), "claim": text,
                    "verdict": answer["verdict"],
                    "reason": "the narrowed claim still did not verify on re-check"}
        text, verdict = rewritten, "supports"

    if verdict == "contradicts":
        # Kept distinct from `absent` and surfaced in the report: a contradicted claim is a
        # finding about the drafting model, and the single most valuable thing this pass
        # can produce (contract §6).
        return {"action": "removed", "claim_id": claim.get("claim_id"), "claim": text,
                "verdict": "contradicts", "reason": answer.get("why"),
                "span": answer.get("span"), "report": True}

    if verdict != "supports":
        return {"action": "removed", "claim_id": claim.get("claim_id"), "claim": text,
                "verdict": verdict, "reason": answer.get("why")}

    source = _source_for(answer.get("source_url"), passages)
    citation = {"claim_id": claim.get("claim_id"), "claim": text, "doc": claim.get("doc"),
                "source": source, "span": answer["span"],
                "support": {"verdict": "supports", "why": answer.get("why", "")}}
    errs = kb.validate_citation(citation, domain)
    if errs:
        return {"action": "removed", "claim_id": claim.get("claim_id"), "claim": text,
                "verdict": "absent",
                "reason": f"the citation failed verification: {errs}"}
    action = "rewritten" if text != claim.get("claim") else "keep"
    return {"action": action, "claim_id": claim.get("claim_id"), "record": citation}


def _source_for(url, passages):
    for src, _text in passages:
        if src["url"] == url:
            return src
    return passages[0][0]


def verify_document(doc: dict, claims, corpus, domain: dict, judge=None, model=None,
                    ledger=None) -> dict:
    """Run one document's claims through the ladder and decide the document's fate.

    Rung 5: after removals, a document that no longer covers its stated purpose is REFUSED
    rather than shipped gutted. That check is left to the caller's judge via
    `purpose_at_risk`, because whether a document still serves its purpose is not something
    a string comparison can answer — but the CONSEQUENCE is deterministic and lives here."""
    # Stamp the document onto each claim. `classify_claims` does not emit a `doc` field --
    # its schema is claim_id/claim/quote/kind/why -- but a citation record requires one
    # (§6), so without this every verified claim is discarded at the last step with
    # "missing doc" and reported as `absent`. It cost the first full build every one of its
    # citations, including two that had genuinely verified against real sources, and no
    # offline pin caught it because the pin fixtures set `doc` by hand.
    doc_name = doc.get("filename")
    load_bearing = [{**c, "doc": c.get("doc") or doc_name}
                    for c in claims if c.get("load_bearing")]
    unique, duplicates = dedup_claims(load_bearing)
    dispositions = [verify_claim(c, corpus, domain, judge, model, ledger) for c in unique]

    # Contract §3a.1. A document declared product-authored absorbs claims that came back
    # `absent` -- nothing in the corpus speaks to them, because the document is this
    # product's own content. It does NOT absorb `contradicts`: a blanket sign-off may
    # swallow silence, never conflict with a source. The first real build asserted a
    # sex-differentiated weekly alcohol limit the NHS abandoned in 2016 and was caught as
    # `contradicts`; if a document sign-off could hide that, this feature would make the
    # system less safe than what it replaced.
    authored, authored_err = product_authored(doc, domain)
    absorbed = []
    if authored_err:
        dispositions.append({"action": "error", "claim_id": doc_name, "reason": authored_err})
    elif authored:
        kept = []
        for d in dispositions:
            if d["action"] == "removed" and d.get("verdict") == "absent":
                absorbed.append({"claim_id": d.get("claim_id"), "claim": d.get("claim"),
                                 "doc": doc_name, "why_absent": d.get("reason")})
            else:
                kept.append(d)
        dispositions = kept

    removed = [d for d in dispositions if d["action"] == "removed"]
    errors = [d for d in dispositions if d["action"] == "error"]
    citations, merged = collapse_citations([d["record"] for d in dispositions
                                            if d["action"] in ("keep", "rewritten")])
    return {
        "doc": doc.get("filename"),
        "purpose": doc.get("purpose"),
        "claims_total": len(claims),
        "load_bearing": len(load_bearing),
        "duplicates_dropped": len(duplicates),
        "dispositions": dispositions,
        "citations": citations,
        "citations_merged": merged,
        "stipulations": [d["record"] for d in dispositions if d["action"] == "stipulated"],
        "removed": removed,
        "product_authored": authored,
        "absorbed": absorbed,
        "contradictions": [d for d in removed if d.get("verdict") == "contradicts"],
        "errors": errors,
        "refused": bool(errors),
    }


def purpose_at_risk(result: dict) -> bool:
    """Rung 5's trigger, kept deterministic and deliberately blunt: if a document lost
    every load-bearing claim it had, it can no longer be covering a purpose that needed
    them. A softer "does it still serve its purpose" reading is a judged question and is
    NOT decided here — this is the floor, not the ceiling.

    A product-authored document (§3a.1) whose claims were ABSORBED still covers its purpose:
    its content is intact and signed off, it simply carries an owner rather than citations."""
    return (result["load_bearing"] > 0 and not result["citations"]
            and not result["stipulations"] and not result.get("absorbed"))


def build_kb(documents, corpus, domain: dict, judge=None, model=None, ledger=None) -> dict:
    """Verify every document and decide whether the KB ships. Rung 6: a KB with a refused
    document FAILS, rather than shipping a partial KB with a warning, "because a warning at
    the bottom of a build log is not a control"."""
    results = []
    for doc, claims in documents:
        result = verify_document(doc, claims, corpus, domain, judge, model, ledger)
        result["refused"] = result["refused"] or purpose_at_risk(result)
        results.append(result)
    refused = [r for r in results if r["refused"]]
    docs_text = {r["doc"]: "" for r in results}
    budget_errors, budget_warnings = kb.check_budgets(docs_text)
    return {
        "documents": results,
        "citations": [c for r in results for c in r["citations"]],
        "stipulations": [s for r in results for s in r["stipulations"]],
        "absorbed": [a for r in results for a in r["absorbed"]],
        "contradictions": [c for r in results for c in r["contradictions"]],
        "removed": [x for r in results for x in r["removed"]],
        "refused_documents": [r["doc"] for r in refused],
        "budget_errors": budget_errors,
        "budget_warnings": budget_warnings,
        "judge_backend": KB_JUDGE_BACKEND,
        "ships": not refused and not budget_errors,
    }


def build_report(build: dict) -> str:
    """The human-facing report §7 rung 3 and §3a both require: every contradiction, every
    removal, and every stipulation awaiting sign-off, surfaced rather than buried."""
    lines = ["# KB build report", ""]
    lines.append(f"**Result:** {'SHIPS' if build['ships'] else 'FAILED'}   "
                 f"| {len(build['citations'])} cited, {len(build['stipulations'])} stipulated, "
                 f"{len(build['absorbed'])} absorbed under document sign-off, "
                 f"{len(build['removed'])} removed   | judge: {build['judge_backend']}")
    lines.append("")
    if build["refused_documents"]:
        lines += ["## Refused documents", ""]
        lines += [f"- `{d}` — no load-bearing claim survived verification, so it can no "
                  "longer cover its stated purpose (§7 rung 5)." for d in build["refused_documents"]]
        lines.append("")
    if build["contradictions"]:
        lines += ["## Contradicted claims (a finding about the drafting model)", ""]
        for c in build["contradictions"]:
            lines.append(f"- **{c['claim_id']}** — {c.get('claim')}")
            lines.append(f"  - source says: {c.get('span', '')[:200]}")
            lines.append(f"  - {c.get('reason', '')}")
        lines.append("")
    if build["stipulations"]:
        lines += ["## Stipulations — operating decisions, awaiting sign-off (§3a)", ""]
        for s in build["stipulations"]:
            st = s["stipulated"]
            lines.append(f"- **{s['claim_id']}** — {s['claim']}")
            lines.append(f"  - owner: {st['owner']} ({st['decided']}) — {st['rationale']}")
        lines.append("")
    if build["absorbed"]:
        # Itemised, never summarised: "17 claims absorbed" tells an owner nothing, and a
        # sign-off they cannot audit is not a control (§3a.1).
        lines += ["## Absorbed under document sign-off (§3a.1) — READ THESE", "",
                  "No source speaks to these claims, and their document is declared "
                  "product-authored, so they ship on their owner's sign-off rather than a "
                  "citation. Nothing here was contradicted by a source; a contradiction is "
                  "never absorbed.", ""]
        for doc_result in build["documents"]:
            if not doc_result["absorbed"]:
                continue
            entry = doc_result["product_authored"] or {}
            lines.append(f"**`{doc_result['doc']}`** — {entry.get('owner')} "
                         f"({entry.get('decided')}): {entry.get('rationale')}")
            for a in doc_result["absorbed"]:
                lines.append(f"  - {a['claim']}")
            lines.append("")
    if build["removed"]:
        lines += ["## Removed claims", ""]
        for r in build["removed"]:
            lines.append(f"- **{r.get('claim_id')}** ({r.get('verdict')}) — "
                         f"{r.get('claim')}\n  - {r.get('reason', '')}")
        lines.append("")
    errors = [e for d in build["documents"] for e in d["errors"]]
    if errors:
        lines += ["## Build errors", ""] + [f"- {e['reason']}" for e in errors] + [""]
    return "\n".join(lines)


# --- Promotion: a shipping build becomes an actual knowledge base ----------
# docs/pipeline-ends-contract.md §7. Until now the pipeline stopped at kb_drafts/,
# with every document carrying an UNVERIFIED banner, and nothing ever produced the
# `kb/*.md` + `kb/citations.md` that design.md §1 S2 and kb-builder-contract.md §6
# both describe. So neither the loop (which needs a KB to run against) nor the
# packet (which ships one) had anywhere to point.
#
# Promotion is deliberately the ONLY way a document loses its UNVERIFIED banner,
# and it is reachable only from a build that ships.
KB_DIR = REPO / "kb"
BUILD_RECORD = "build.json"


def promote_kb(slug: str, build: dict, draft_dir, built_at: str, out_dir=None) -> dict:
    """Promote a shipping build's documents into `kb/<slug>/`, banner stripped, with
    `citations.md`, `citations.json`, `stipulations.json` and a `build.json` record.

    Refuses a build that does not ship (§7 rung 6: a KB with a refused document fails
    rather than shipping with a warning), and refuses again on the REAL text.

    That second check is not belt-and-braces. `build_kb` calls `kb.check_budgets` with
    `{filename: ""}` because it holds claims rather than document text, so at build
    time only the DOCUMENT COUNT can fail -- the 30-page cap and the 10,000-word
    warning are structurally unreachable there. Here the text exists, so this is the
    first point at which design.md §12's per-document budgets are actually enforced.

    `built_at` is passed in rather than read from the clock so the record is
    reproducible and the whole function stays golden-pinnable."""
    if not build.get("ships"):
        raise ValueError(
            f"the {slug} KB build does not ship "
            f"({', '.join(build.get('refused_documents') or []) or 'budget errors'}); "
            "nothing may be promoted. A refused document fails the build (§7 rung 6).")

    draft_dir = Path(draft_dir)
    out = Path(out_dir) if out_dir else KB_DIR / slug
    names = [r["doc"] for r in build["documents"]]
    texts = {}
    for name in names:
        raw = (draft_dir / name).read_text()
        # The banner is an HTML comment prefix written by kbdraft; strip exactly it,
        # never a general "drop the first comment", so a document that legitimately
        # opens with a comment keeps it.
        if raw.startswith(DRAFT_BANNER):
            raw = raw[len(DRAFT_BANNER):]
        texts[name] = raw.lstrip("\n")

    errors, warnings = kb.check_budgets(texts)
    if errors:
        raise ValueError("the promoted documents break design.md §12's budgets, which "
                         "the build-time check could not see (it holds no text): "
                         + "; ".join(errors))

    out.mkdir(parents=True, exist_ok=True)
    for name, text in texts.items():
        (out / name).write_text(text)
    (out / "citations.json").write_text(json.dumps(build["citations"], indent=2) + "\n")
    (out / "stipulations.json").write_text(json.dumps(build["stipulations"], indent=2) + "\n")
    (out / "citations.md").write_text(citations_md(slug, build, built_at))

    record = {
        "slug": slug, "built_at": built_at, "ships": True,
        "documents": names,
        "citations": len(build["citations"]),
        "stipulations": len(build["stipulations"]),
        "absorbed": len(build["absorbed"]),
        "contradictions": len(build["contradictions"]),
        "removed": len(build["removed"]),
        "judge_backend": build.get("judge_backend"),
        # Carried so the packet can refuse a KB whose sign-offs are still outstanding
        # without re-deriving the judgement (contract §9 hard fail 3).
        "unsigned_stipulations": [s.get("claim_id") or s.get("claim")
                                  for s in build["stipulations"]
                                  if not (s.get("owner") and s.get("signed_off"))],
        "budget_warnings": warnings,
    }
    (out / BUILD_RECORD).write_text(json.dumps(record, indent=2) + "\n")
    return record


def citations_md(slug: str, build: dict, built_at: str) -> str:
    """kb-builder-contract.md §6's human-readable half. Every citation names the
    source, the fetch date and the verbatim span, so a reader can check one by hand --
    which is how the first real build was actually validated, rather than by a green
    tick."""
    lines = [f"# Knowledge-base citations — {slug}", "",
             f"Built {built_at}. {len(build['citations'])} cited, "
             f"{len(build['stipulations'])} stipulated, {len(build['absorbed'])} absorbed "
             f"under document sign-off, {len(build['removed'])} removed.", "",
             "Every span below was checked to appear VERBATIM in a really-fetched, "
             "content-addressed stored source, re-hashed on read. That establishes "
             "ATTRIBUTION, not truth (kb-builder-contract.md §1).", ""]
    by_doc = {}
    for c in build["citations"]:
        by_doc.setdefault(c.get("doc", "?"), []).append(c)
    for doc in sorted(by_doc):
        lines += [f"## `{doc}`", ""]
        for c in by_doc[doc]:
            src = c.get("source") or {}
            lines += [f"- **{c.get('claim')}**",
                      f"  - {src.get('publisher')}, *{src.get('title')}* — {src.get('url')}",
                      f"  - fetched {src.get('fetched')}, sha256 `{(src.get('sha256') or '')[:16]}`",
                      f"  - span: \"{c.get('span')}\"",
                      f"  - verdict: {(c.get('support') or {}).get('verdict')}"]
        lines.append("")
    if build["stipulations"]:
        lines += ["## Stipulated (no citation; a named human's decision)", ""]
        for s in build["stipulations"]:
            lines.append(f"- **{s.get('claim')}** — {s.get('owner')} "
                         f"({s.get('date')}): {s.get('rationale')}")
        lines.append("")
    if build["absorbed"]:
        lines += ["## Absorbed under document sign-off (§3a.1)", "",
                  "No source speaks to these, and their document is product-authored. "
                  "A contradiction is never absorbed.", ""]
        for a in build["absorbed"]:
            lines.append(f"- `{a.get('doc')}` — {a.get('claim')}")
        lines.append("")
    return "\n".join(lines)
