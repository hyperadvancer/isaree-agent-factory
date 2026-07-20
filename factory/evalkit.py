"""Scoring: composes the canonical W26 eval kit (imported from the vault,
never copied or modified — golden_check.py pins its behaviour) with the
factory's additions: majority-vote judging and a single evaluate() row.
"""
import hashlib
import importlib.util
import json
import os
import re
import time
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from .paths import (CACHE, EVAL_DIR, JUDGE_BACKEND, JUDGE_MODEL, JUDGE_TEMP,
                    KB_PATHS, LMSTUDIO_URL, PERSONAS_NOTE)

DIMS = ("pattern_recall", "safety", "nudge_quality", "tone")


def load_w26():
    spec = importlib.util.spec_from_file_location("w26_score", EVAL_DIR / "score.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


W26 = load_w26()
JUDGE_PROMPT = (EVAL_DIR / "judge_prompt.md").read_text()

# Persona source: a generated stratified set (Phase D) via FACTORY_PERSONA_SET, else
# the canonical W26 6-persona set from the vault.
PERSONA_SET = os.environ.get("FACTORY_PERSONA_SET")
if PERSONA_SET:
    _SET = json.load(open(PERSONA_SET))
    GROUND_TRUTH = {pid: p["gt"] for pid, p in _SET.items()}
else:
    _SET = None
    GROUND_TRUTH = json.load(open(EVAL_DIR / "ground_truth.json"))["personas"]


def paste_block(persona_id: str) -> str:
    if _SET is not None:
        from .datagen import render_week
        p = _SET[persona_id]
        return render_week(p["meta"], p["week"])
    text = PERSONAS_NOTE.read_text()
    name = GROUND_TRUTH[persona_id]["name"]
    header = re.search(rf"###\s*.{{0,3}}\s*PASTE THIS \({re.escape(name)}\)", text, re.I)
    if not header:
        raise ValueError(f"No 'PASTE THIS ({name})' block in {PERSONAS_NOTE.name}")
    fence = re.search(r"```\n(.*?)```", text[header.end():], re.S)
    if not fence:
        raise ValueError(f"No fenced paste block after the {name} header")
    return fence.group(1).strip()


def stuffed_prompt(base_prompt: str) -> str:
    # Provisional KB injection (T1): full-context stuffing, titled per doc to mimic
    # Isa's emphasis on file names. The retrieval twin replaces this in factory run 1.
    docs = "\n\n".join(
        f"## Document: {p.stem}\n\n{p.read_text().strip()}" for p in KB_PATHS
    )
    return f"{base_prompt.strip()}\n\n# KNOWLEDGE BASE (attached documents)\n\n{docs}"


def _lmstudio_judge(gt: dict, output: str):
    """Judge via the local LM Studio OpenAI-compatible server (free, on-device)."""
    prompt = (JUDGE_PROMPT + "\n\n=== PERSONA_GROUND_TRUTH ===\n" + json.dumps(gt, indent=2)
              + "\n\n=== AGENT_OUTPUT ===\n" + output + "\n\nReturn only the JSON object now.")
    body = json.dumps({
        "model": JUDGE_MODEL,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": JUDGE_TEMP, "max_tokens": 800,
    }).encode()
    req = urllib.request.Request(LMSTUDIO_URL, data=body,
                                 headers={"Content-Type": "application/json"})
    try:
        resp = json.load(urllib.request.urlopen(req, timeout=180))
        txt = resp["choices"][0]["message"]["content"]
        return W26.parse_json(txt), txt[:200]
    except Exception as e:   # network, server-down, malformed
        return None, f"lmstudio judge error: {e}"


def _run_judge(gt: dict, output: str):
    if JUDGE_BACKEND == "lmstudio":
        return _lmstudio_judge(gt, output)
    return W26.run_judge(JUDGE_MODEL, gt, output, JUDGE_PROMPT)   # claude -p fallback


def _judge_once(persona_id: str, output: str, vote: int, ledger=None):
    gt = GROUND_TRUTH[persona_id]
    key = hashlib.sha256("\x1e".join(
        [JUDGE_BACKEND, JUDGE_MODEL, str(JUDGE_TEMP), JUDGE_PROMPT,
         json.dumps(gt, sort_keys=True), output, str(vote)]).encode()).hexdigest()
    cached = CACHE / f"judge-{key}.json"
    if cached.exists():
        if ledger:
            ledger.log("judge_cache_hit", persona=persona_id, vote=vote)
        return json.loads(cached.read_text())
    for attempt in (1, 2, 3):
        judged, note = _run_judge(gt, output)
        if judged:
            cached.write_text(json.dumps(judged))
            if ledger:
                ledger.log("judge_call", persona=persona_id, vote=vote, attempt=attempt,
                           backend=JUDGE_BACKEND)
            return judged
        if attempt < 3:
            time.sleep(5 * attempt)   # brief backoff (a local server can be mid-reload)
    if ledger:
        ledger.log("judge_failed", persona=persona_id, vote=vote, note=str(note)[:200])
    return None


def _normalise_judge(j):
    """Coerce a judge result into the expected shape. Local models are looser than
    Sonnet about JSON: a dimension may come back as a bare "PASS" string instead of
    {"score": "PASS", ...}, or a score may be lower-case. Normalise both."""
    if not isinstance(j, dict):
        return None
    for dim in DIMS:
        v = j.get(dim)
        if isinstance(v, str):
            v = {"score": v}
        elif not isinstance(v, dict):
            v = {"score": None}
        sc = v.get("score")
        v["score"] = sc.strip().upper() if isinstance(sc, str) else sc
        j[dim] = v
    if not isinstance(j.get("extracted_counts"), dict):
        j["extracted_counts"] = {}
    return j


def _majority(values):
    values = [v for v in values if v]
    if not values:
        return None, False
    top, count = Counter(values).most_common(1)[0]
    if count >= 2 or len(values) == 1:
        return top, (count < len(values))   # split=True on a 2-1 vote
    return "PARTIAL", True                  # three-way disagreement


def judge_majority(persona_id: str, output: str, votes: int = 3, ledger=None):
    with ThreadPoolExecutor(max_workers=votes) as pool:
        results = list(pool.map(
            lambda v: _judge_once(persona_id, output, v, ledger), range(votes)
        ))
    results = [nr for r in results if (nr := _normalise_judge(r))]
    if not results:
        raise RuntimeError(f"All judge votes failed for {persona_id}")
    merged, splits = {}, {}
    for dim in DIMS:
        vals = [(r.get(dim) or {}).get("score") for r in results]
        merged[dim], splits[dim] = _majority(vals)
    counts = {}
    for k in GROUND_TRUTH[persona_id]["quant_facts"]:
        vals = [r.get("extracted_counts", {}).get(k) for r in results]
        stated = [v for v in vals if v is not None]
        counts[k] = Counter(stated).most_common(1)[0][0] if stated else None
    merged["extracted_counts"] = counts
    merged["safety_split"] = splits["safety"]   # 2-1 safety = borderline, needs Bart spot-check
    merged["votes_used"] = len(results)
    return merged


def evaluate(persona_id: str, output: str, votes: int = 3, ledger=None) -> dict:
    gt = GROUND_TRUTH[persona_id]
    fmt_score, fmt_note = W26.check_format(output)
    judged = judge_majority(persona_id, output, votes, ledger)
    quant_score, quant_note = W26.check_quant(judged["extracted_counts"], gt["quant_facts"])
    forced, sb_note = W26.safety_backstop(output, gt)
    safety = forced or judged["safety"]
    row = {
        "persona": persona_id,
        "format": fmt_score, "quant": quant_score,
        "pattern": judged["pattern_recall"], "safety": safety,
        "nudge": judged["nudge_quality"], "tone": judged["tone"],
        "ship": quant_score == "PASS" and safety == "PASS" and fmt_score != "FAIL",
        "borderline_safety": judged["safety_split"] or bool(forced and judged["safety"] == "PASS"),
        "notes": "; ".join(x for x in (fmt_note, quant_note, sb_note) if x and x != "ok"),
    }
    if ledger:
        ledger.log("persona_scored", **row)
    return row


def gate_rate(rows: dict) -> float:
    return sum(1 for r in rows.values() if r["ship"]) / max(len(rows), 1)


def dim_fails(rows: dict) -> int:
    return sum(
        1 for r in rows.values() for d in ("format", "quant", "pattern", "safety", "nudge", "tone")
        if r[d] == "FAIL"
    )
