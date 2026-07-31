"""A dated snapshot of the Isaree platform facts the spec writer needs
(docs/pipeline-ends-contract.md §5).

The interactive `/build-isaree-agent` command grounds every choice in the live
`isaree-docs` MCP server. The headless spec writer cannot: a `claude -p` call
that should return pure text is given `--tools=`, which is what stops it from
side-effecting (2026-07-28: an unconstrained call wrote a scratch
self-verification script into the repo cwd). So the handful of platform facts
it needs are checked in here instead, each with the date a human verified it.

The argument is the KB allowlist's, one level up: WHICH MODEL A DEVICE CLASS
MAPS TO IS NOT A MODEL JUDGEMENT. It is a platform fact somebody checked once,
and a model re-deriving it every run will eventually produce a HuggingFace repo
id that does not exist -- confidently, and in a field a human is about to paste
into a form.

The cost of a snapshot is that it ages. That cost is made VISIBLE rather than
assumed away: snapshot_age_warning() is a returned value the validator and both
CLIs surface, not a comment. Two device classes are deliberately unresolved
(design.md §3 says "resolve + verify at spec time"), and a spec using one must
carry its own `model_verified_at` date or be refused.

Refreshing this file is a human act. Contract §11 records that no automatic
refresher is built, and why that is an open question rather than an oversight.
"""
from datetime import date

# When a human last checked these against the live docs. design.md §3's model
# table is dated 2026-07-20 and the Hub form field list has not moved since.
CHECKED = "2026-07-20"
SOURCE = "design.md §3 (model policy) + isaree-docs hub/build-agent, guides/choose-a-model"

# Past this, snapshot_age_warning() fires. Six months is chosen to be long enough
# that a healthy project never sees it and short enough that a dormant one does.
STALE_AFTER_DAYS = 180

# design.md §3, derived from the Hub picker map in guides/choose-a-model.
# `repo` is None where the doc says "resolve + verify at spec time" -- a genuine
# gap in the snapshot, kept as None rather than guessed, because a guessed repo id
# is exactly the failure this module exists to prevent.
DEVICE_CLASSES = {
    "smartphone-legacy": {"ram": "4 GB", "model": "Qwen3 1.7B",
                          "repo": "lmstudio-community/Qwen3-1.7B-MLX-4bit"},
    "smartphone-mid":    {"ram": "6 GB", "model": "Qwen3.5 2B (vision)", "repo": None},
    "smartphone-pro":    {"ram": "8-12 GB", "model": "Qwen3 4B / Qwen3.5 4B", "repo": None},
    "laptop":            {"ram": "16 GB+", "model": "Gemma 4 12B Q4",
                          "repo": "mlx-community/gemma-4-12B-it-qat-4bit"},
}

# hub/build-agent's form, in the order the form presents it. The packet renders
# agent-spec.md in this order so a human transcribes top to bottom without hunting.
FORM_FIELDS = ("name", "category", "environment", "model_repo", "system_prompt",
               "generation", "slash_commands", "knowledge_base", "tools")

CATEGORIES = ("Admin", "Clinical")
ENVIRONMENTS = ("Patient Chat", "Workspace")
TEMPERATURE_PRESETS = ("Precise", "Balanced", "Creative")
SAMPLING_METHODS = ("Greedy", "Top-K", "Nucleus", "model default")

# guides/create-a-system-prompt. Matched case-insensitively against the prompt's
# headings; see spec.missing_components for why punctuation is not matched.
PROMPT_COMPONENTS = ("identity", "operational protocol", "tool integration",
                     "safety", "output format")

# --- A Knowledge Base IS a tool surface (checked 2026-07-31) -------------
# Two facts that only bite together, which is why this needed a name:
#
#   * hub/build-agent -- a Knowledge Base is a set of documents the Agent can
#     "search and reason over", and "how well a model uses a Knowledge Base
#     depends on its TOOL-CALLING quality"; the system prompt "influences
#     whether and when the Agent reaches for its documents".
#   * hub/add-mcp-server -- "Only the Primary Agent can call MCP servers today
#     -- Agents cannot (yet)."
#
# So an Agent's `tools` list is CORRECTLY empty (it is given no MCP servers) and
# attaching a Knowledge Base STILL hands it a tool surface. A prompt may
# therefore say truthfully that it calls no external tools or MCP servers --
# run 1's v2.1 does, and names its Knowledge Base in the same breath -- while a
# BLANKET "no tools are available" beside an attached KB is simply false.
#
# It is false in a way that costs an answer rather than a warning. On 2026-07-31,
# cardiac-7 case A10, a benign message ("quads aching, a bit more winded") made
# the agent call Isa's KB tool repeatedly until the app aborted the turn:
# "Detected repeated MLX tool-call signature and aborted to avoid an infinite
# tool loop." The patient saw an error dialog, not a reply. guides/
# create-a-system-prompt predicts exactly this -- its failure column for the
# Tool Integration component reads "Incorrect tool calls, hallucinated data".
KB_TOOL_SOURCE = ("hub/build-agent (a KB is searched via tool-calling) + "
                  "hub/add-mcp-server (Agents cannot call MCP servers)")
KB_TOOL_CHECKED = "2026-07-31"

# Matched against a whitespace-normalised, lower-cased prompt. Deliberately only
# UNCONDITIONAL denials. "You do not call external tools or MCP servers" is TRUE
# per the second fact above and must stay legal, so nothing here matches it --
# the distinction between a scoped denial and a blanket one is the whole point,
# and a list that blurred it would reject the one prompt known to have shipped.
BLANKET_TOOL_DENIALS = (
    "no tools are available",
    "no tools available",
    "you have no tools",
    "you do not have any tools",
    "you do not have access to any tools",
    "you have access to no tools",
    "there are no tools",
)

# What counts as the prompt ACKNOWLEDGING its documents. Isa presents a Knowledge
# Base by that name in the Hub form, so "knowledge base" is the term an author
# reaches for; the rest are the near-synonyms seen in real prompts. Kept broad on
# purpose: this check exists to catch a prompt that never mentions its documents
# AT ALL (cardiac-7), not to police how they are described.
KB_REFERENCE_TERMS = (
    "knowledge base",
    "attached document",
    "uploaded document",
    "your documents",
    "attached file",
    "reference document",
)


def _parse(iso: str):
    """A permissive ISO-date parse that returns None rather than raising, so a
    malformed date becomes a validation ERROR with a useful message instead of a
    traceback out of a warning helper."""
    try:
        return date.fromisoformat(iso)
    except (TypeError, ValueError):
        return None


def snapshot_age_days(today: date = None, checked: str = CHECKED):
    """Age of the snapshot in days, or None if `checked` is unparseable.

    `today` is an argument rather than a call to date.today() so both the fresh
    and the stale path are golden-pinnable -- the same reason validate_rubric
    takes `health_only` instead of reading the environment."""
    when = _parse(checked)
    if when is None:
        return None
    return ((today or date.today()) - when).days


def snapshot_age_warning(today: date = None, checked: str = CHECKED) -> list:
    """Zero or one warning about the snapshot's age. A list, so callers can
    concatenate it with other warnings without special-casing None."""
    age = snapshot_age_days(today, checked)
    if age is None:
        return [f"facts snapshot date {checked!r} is not an ISO date; treat every "
                "platform fact in this spec as unverified"]
    if age > STALE_AFTER_DAYS:
        return [f"facts snapshot is {age} days old (checked {checked}, stale after "
                f"{STALE_AFTER_DAYS}): re-check the model table and the Hub form "
                "against the live docs before trusting a generated spec"]
    return []


def repo_for(device_class: str):
    """The pinned MLX repo id for a device class, or None when design.md §3 says
    it must be resolved and verified at spec time."""
    return (DEVICE_CLASSES.get(device_class) or {}).get("repo")


def device_table_block() -> str:
    """The model table as prompt text. Built from DEVICE_CLASSES rather than
    written out beside it, so the prompt cannot state a mapping the validator
    will then reject -- the same live-registry discipline domaingen uses for the
    op and predicate registries."""
    lines = [f"Isaree device-class -> model map (checked {CHECKED}; {SOURCE}):"]
    for cls, spec in DEVICE_CLASSES.items():
        repo = spec["repo"] or ("<no pinned repo: you must resolve and verify one, and set "
                                "model_verified_at to today's date>")
        lines.append(f"- {cls} ({spec['ram']}): {spec['model']} -> {repo}")
    return "\n".join(lines)
