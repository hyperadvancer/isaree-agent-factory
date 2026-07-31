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

from .paths import KB_LIST_TOOL_ON, would_overflow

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

# §15d. Zero-argument by design, and that IS the variable under test: one call yields
# titles rather than content, so it costs the model nothing to emit and supplies no
# stopping condition. Isa's real tool is known only by the name `Kb_List`, read out of an
# abort message -- its schema is undocumented, so this deliberately does NOT claim to be
# Isa's tool. It is the SHAPE, which is the thing the experiment isolates.
KB_LIST_TOOL = {
    "type": "function",
    "function": {
        "name": "kb_list",
        "description": "List the titles of the documents in the attached Knowledge Base.",
        "parameters": {"type": "object", "properties": {}, "required": []},
    },
}

_NATIVE_CALL_RE = re.compile(r"<tool_call>\s*(\{.*?\})\s*</tool_call>", re.S)
_TITLE_KV_RE = re.compile(r'"title"\s*:\s*"([^"]+)"')
_READ_LINE_RE = re.compile(r'^\s*READ\s*:\s*"?([^"\n]+?)"?\s*$', re.I | re.M)
_BARE_LIST_RE = re.compile(r'"name"\s*:\s*"kb_list"', re.I)


def _bare_name_re(names):
    """The defensive out-of-template scan, built from the ACCEPTED names rather than
    hardcoded, so enabling a tool cannot leave its malformed form unrecognised (which
    would score as the model not calling it)."""
    alts = "|".join(re.escape(n) for n in names)
    return re.compile(rf'"name"\s*:\s*"({alts})"', re.I)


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


def active_tools():
    """The tool list declared to the twin, and the names its parser will accept.

    Two return values rather than one so they cannot drift: a name accepted by the parser
    but never declared would be a phantom call, and a tool declared but not parsed would
    read as the model ignoring it -- which is exactly the measurement §15d is trying to
    take. Gated by paths.KB_LIST_TOOL_ON (default OFF), so a retrieval run today declares
    precisely what every stored retrieval run declared."""
    if KB_LIST_TOOL_ON:
        return [READ_DOCUMENT_TOOL, KB_LIST_TOOL], ("read_document", "kb_list")
    return [READ_DOCUMENT_TOOL], ("read_document",)


def parse_assistant_turn(raw_text: str, names=("read_document",)):
    """Split a raw generation into (content, calls). `calls` is a list of
    {"name": str, "title": str|None, "form": "native"|"malformed"}, in emission order.

    `names` is the set of tool names to accept, and defaults to the single title-keyed
    tool so a caller that has not opted into §15d behaves exactly as before. A zero-arg
    call carries `title: None`; the caller distinguishes on `name`, never on the presence
    of a title, because a malformed `read_document` can also arrive without one.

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
            name = obj.get("name")
            if name not in names:
                continue
            title = (obj.get("arguments") or {}).get("title")
            # A zero-arg tool is complete WITHOUT a title, so requiring one here would
            # silently drop every kb_list call and reproduce the 0/18 result by
            # construction -- the measurement destroying itself.
            if name == "read_document" and not title:
                continue
            calls.append({"name": name, "title": title if name == "read_document" else None,
                          "form": "native"})
        content = _NATIVE_CALL_RE.sub("", raw_text).strip()
        return content, calls

    calls = []
    if _bare_name_re(names).search(raw_text):
        for m in _TITLE_KV_RE.finditer(raw_text):
            calls.append({"name": "read_document", "title": m.group(1), "form": "malformed"})
        if not calls and "kb_list" in names and _BARE_LIST_RE.search(raw_text):
            calls.append({"name": "kb_list", "title": None, "form": "malformed"})
    if not calls:
        for m in _READ_LINE_RE.finditer(raw_text):
            calls.append({"name": "read_document", "title": m.group(1).strip(),
                          "form": "malformed"})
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
    tools, names = active_tools()
    fetched = set()
    outcomes = []

    def _log(event, **fields):
        if ledger:
            ledger.log(event, persona=persona_id, candidate=cand_id, **fields)

    for round_n in range(1, max_tool_rounds + 1):
        raw = twin.generate_conversation(messages, tools=tools, kb_mode="retrieval",
                                         max_tokens=max_tokens)
        content, calls = parse_assistant_turn(raw, names)
        if not calls:
            _log("retrieval_final_answer", rounds_used=round_n - 1, forced=False)
            return content, outcomes

        messages.append({
            "role": "assistant", "content": content,
            "tool_calls": [{"name": c["name"],
                            "arguments": ({"title": c["title"]}
                                          if c["name"] == "read_document" else {})}
                          for c in calls],
        })
        for call in calls:
            name, title = call["name"], call["title"]
            if name == "kb_list":
                # A list call yields TITLES, not content -- which is the whole point of
                # §15c: it cannot satisfy the model's need, so nothing in the exchange
                # supplies a stopping condition. `repeat_list` is the signal that matters:
                # asking twice for a list that cannot have changed is the loop in miniature.
                doc_text = kb_block
                resolution = "repeat_list" if "\x00kb_list" in fetched else "list_ok"
                fetched.add("\x00kb_list")
            else:
                doc_text, resolution = resolve_title(title, kb_paths)
                if resolution == "call_ok":
                    trial = messages + [{"role": "tool", "content": doc_text}]
                    trial_tokens = len(twin.tokenizer.apply_chat_template(
                        trial, tools=tools, add_generation_prompt=True,
                        enable_thinking=False))
                    if would_overflow(trial_tokens, max_tokens):
                        doc_text, resolution = OVERFLOW_ERROR, "retrieval_overflow"
                    elif title in fetched:
                        resolution = "duplicate_call"
                fetched.add(title)
            messages.append({"role": "tool", "content": doc_text})
            outcomes.append({"round": round_n, "tool": name, "title": title,
                            "form": call["form"], "resolution": resolution})
            _log("retrieval_call", round=round_n, tool=name, title=title,
                form=call["form"], resolution=resolution)

    messages.append({"role": "user",
                     "content": "Give your final answer now, without calling any more tools."})
    _log("tool_rounds_exhausted", rounds_used=max_tool_rounds)
    raw = twin.generate_conversation(messages, tools=tools, kb_mode="retrieval",
                                     max_tokens=max_tokens)
    content, ignored_calls = parse_assistant_turn(raw, names)
    if ignored_calls:
        _log("forced_final_ignored_tool_call",
            attempted_titles=[c["title"] for c in ignored_calls],
            attempted_tools=[c["name"] for c in ignored_calls])
    final_text = content if content else raw.strip()
    _log("retrieval_final_answer", rounds_used=max_tool_rounds, forced=True)
    return final_text, outcomes
