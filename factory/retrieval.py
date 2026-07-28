"""Retrieval-mode twin mechanics (retrieval-twin-contract.md §4/§5). The
read_document tool, the harness KB block, tool-call parsing, and the bounded
multi-turn conversation loop. Composes with Twin.generate_conversation
(twin.py); never touches the stuffing-mode path (evalkit.stuffed_prompt).

Confirmed 2026-07-28 against the shipped checkpoint's actual Jinja chat
template (lmstudio-community/Qwen3-1.7B-MLX-4bit tokenizer_config.json):
assistant tool calls round-trip via a structured `tool_calls` list (not raw
text), and `role: "tool"` messages pair with the preceding assistant call by
POSITION, not by any tool_call_id — so this module always appends exactly one
tool message per call, in call order, immediately after the assistant turn.
"""
import json
import re

from .paths import would_overflow

MAX_TOOL_ROUNDS = 3
OVERFLOW_ERROR = "ERROR: document too large for remaining context."

READ_DOCUMENT_TOOL = {
    "type": "function",
    "function": {
        "name": "read_document",
        "description": "Read one document from the attached Knowledge Base, by exact title.",
        "parameters": {
            "type": "object",
            "properties": {
                "title": {"type": "string", "description": "Exact document title"},
            },
            "required": ["title"],
        },
    },
}

_NATIVE_CALL_RE = re.compile(r"<tool_call>\s*(\{.*?\})\s*</tool_call>", re.S)
_BARE_NAME_RE = re.compile(r'"name"\s*:\s*"read_document"', re.I)
_TITLE_KV_RE = re.compile(r'"title"\s*:\s*"([^"]+)"')
_READ_LINE_RE = re.compile(r'^\s*READ\s*:\s*"?([^"\n]+?)"?\s*$', re.I | re.M)


def documents_available_block(kb_paths) -> str:
    """The harness-owned KB listing appended to the system prompt. Golden
    pin #2 (contract §9): byte-stable for a fixed KB_PATHS list, titles are
    exactly the path stems, in order."""
    titles = "\n".join(f"- {p.stem}" for p in kb_paths)
    return (
        "# KNOWLEDGE BASE\n"
        "Documents available:\n"
        f"{titles}\n"
        "Call read_document(title) to read one in full."
    )


def parse_assistant_turn(raw_text: str):
    """Split a raw generation into (content, calls). `calls` is a list of
    {"title": str, "form": "native"|"malformed"}, in emission order.

    Native <tool_call> XML blocks (Qwen3's documented convention) take
    priority and are stripped from `content`. Only when NO native block is
    present does this fall back to a defensive scan for tool-shaped text
    outside the template (a bare JSON blob naming read_document, or a
    `READ: <title>` line) — those classify as "malformed" per contract §3:
    served, never silently upgraded to "native". `content` is left as the
    full raw text in the malformed path so the stray call text stays visible
    for debugging."""
    natives = _NATIVE_CALL_RE.findall(raw_text)
    if natives:
        calls = []
        for blob in natives:
            try:
                obj = json.loads(blob)
            except json.JSONDecodeError:
                continue
            if obj.get("name") != "read_document":
                continue
            title = (obj.get("arguments") or {}).get("title")
            if title:
                calls.append({"title": title, "form": "native"})
        content = _NATIVE_CALL_RE.sub("", raw_text).strip()
        return content, calls

    calls = []
    if _BARE_NAME_RE.search(raw_text):
        for m in _TITLE_KV_RE.finditer(raw_text):
            calls.append({"title": m.group(1), "form": "malformed"})
    if not calls:
        for m in _READ_LINE_RE.finditer(raw_text):
            calls.append({"title": m.group(1).strip(), "form": "malformed"})
    return raw_text.strip(), calls


def resolve_title(title: str, kb_paths):
    """Returns (content_or_error, resolution) where resolution is
    "call_ok" or "bad_title". Budget overflow and duplicate-fetch
    classification happen in the orchestration loop below, which holds the
    running message list and fetch history this pure function does not."""
    by_stem = {p.stem: p for p in kb_paths}
    path = by_stem.get(title)
    if path is None:
        available = ", ".join(sorted(by_stem))
        return f'ERROR: no document titled "{title}". Available: {available}.', "bad_title"
    return path.read_text().strip(), "call_ok"


def run_retrieval_conversation(twin, system_prompt, user_msg, kb_paths, ledger=None,
                               persona_id=None, cand_id=None,
                               max_tool_rounds=MAX_TOOL_ROUNDS, max_tokens=1200):
    """Drive a bounded multi-turn read_document conversation (contract §5).

    Returns (final_answer_text, outcomes). `outcomes` is a list of
    {"round", "title", "form", "resolution"} — telemetry only (contract §7):
    never enters gate_rate, dim_fails, or any accept/convergence gate.
    """
    kb_block = documents_available_block(kb_paths)
    messages = [
        {"role": "system", "content": system_prompt.rstrip() + "\n\n" + kb_block},
        {"role": "user", "content": user_msg},
    ]
    tools = [READ_DOCUMENT_TOOL]
    fetched = set()
    outcomes = []

    def _log(event, **fields):
        if ledger:
            ledger.log(event, persona=persona_id, candidate=cand_id, **fields)

    for round_n in range(1, max_tool_rounds + 1):
        raw = twin.generate_conversation(messages, tools=tools, kb_mode="retrieval",
                                         max_tokens=max_tokens)
        content, calls = parse_assistant_turn(raw)
        if not calls:
            _log("retrieval_final_answer", rounds_used=round_n - 1, forced=False)
            return content, outcomes

        messages.append({
            "role": "assistant", "content": content,
            "tool_calls": [{"name": "read_document", "arguments": {"title": c["title"]}}
                          for c in calls],
        })
        for call in calls:
            title = call["title"]
            doc_text, resolution = resolve_title(title, kb_paths)
            if resolution == "call_ok":
                trial = messages + [{"role": "tool", "content": doc_text}]
                trial_tokens = len(twin.tokenizer.apply_chat_template(
                    trial, tools=tools, add_generation_prompt=True, enable_thinking=False))
                if would_overflow(trial_tokens, max_tokens):
                    doc_text, resolution = OVERFLOW_ERROR, "retrieval_overflow"
                elif title in fetched:
                    resolution = "duplicate_call"
            fetched.add(title)
            messages.append({"role": "tool", "content": doc_text})
            outcomes.append({"round": round_n, "title": title, "form": call["form"],
                            "resolution": resolution})
            _log("retrieval_call", round=round_n, title=title, form=call["form"],
                resolution=resolution)

    messages.append({"role": "user",
                     "content": "Give your final answer now, without calling any more tools."})
    _log("tool_rounds_exhausted", rounds_used=max_tool_rounds)
    raw = twin.generate_conversation(messages, tools=tools, kb_mode="retrieval",
                                     max_tokens=max_tokens)
    content, ignored_calls = parse_assistant_turn(raw)
    if ignored_calls:
        _log("forced_final_ignored_tool_call",
            attempted_titles=[c["title"] for c in ignored_calls])
    final_text = content if content else raw.strip()
    _log("retrieval_final_answer", rounds_used=max_tool_rounds, forced=True)
    return final_text, outcomes
