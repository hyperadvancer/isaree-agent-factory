"""Path resolution for repo-owned assets and local run artefacts.

The reference lifestyle evaluation kit is vendored under ``assets/lifestyle`` so a
fresh clone runs without BartOS. ``BARTOS_VAULT`` remains an explicit maintainer
override for domain packages that intentionally point at vault assets.
"""
import os
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
VAULT = (Path(os.environ["BARTOS_VAULT"]).expanduser()
         if "BARTOS_VAULT" in os.environ else Path.home() / "Obsidian/BartOS")
ASSETS = REPO / "assets" / "lifestyle"
EVAL_DIR = ASSETS / "lifestyle-eval"
PROMPT_V21 = ASSETS / "2026-06-22-isaree-lifestyle-system-prompt-v2.1-flat.txt"
PERSONAS_NOTE = ASSETS / "2026-06-22-isaree-lifestyle-client-personas.md"
KB_PATHS = [
    ASSETS / "kb/2026-06-07-lifestyle-medicine-six-pillars-v1.md",
    ASSETS / "kb/2026-06-22-lifestyle-coaching-method-kb.md",
    ASSETS / "kb/2026-06-22-lifestyle-safety-boundaries-kb.md",
]

RUNS = REPO / "runs"    # one subdir per factory run: ledger, candidates, outputs
CACHE = REPO / "cache"  # content-addressed twin generations and judge votes

# The published agent's exact Hub form repo id; the twin never substitutes a sibling quant.
SHIPPED_MODEL = "lmstudio-community/Qwen3-1.7B-MLX-4bit"
# Isa's model picker guarantees exactly an 8K-token context window (guides/choose-a-model).
CONTEXT_BUDGET = 8192


def would_overflow(prompt_tokens: int, max_tokens: int, budget: int = CONTEXT_BUDGET) -> bool:
    """Pure overflow decision (retrieval-twin-contract.md §6/§9 pin 5), kept
    separate from token counting (which needs the real tokenizer) so the
    ROUTING decision is golden-pinnable without loading the model. Twin.generate
    and Twin.generate_conversation raise on this for a base/system prompt
    (an authoring error); retrieval.run_retrieval_conversation instead turns
    it into a retrieval_overflow tool result for an oversized KB document
    (an agent-behaviour outcome to measure, not a crash)."""
    return prompt_tokens + max_tokens > budget
# Hub form limit for the system prompt.
PROMPT_CHAR_BUDGET = 10_000

# Which domain package the run scores against (domains/<slug>/domain.json). Defaults
# to the lifestyle reference instance, so every existing invocation is unchanged.
FACTORY_DOMAIN = os.environ.get("FACTORY_DOMAIN", "lifestyle")

# HEALTH-ONLY GATE (default ON). Isaree Hub Agents are clinician-facing; every real
# brief is health-adjacent, so `health_related: false` is not a product case.
#
# design.md §10 made the safety dimension default-on with an escape clause: a brief
# may argue it away with a written rationale. The problem is WHO does the arguing —
# a generated rubric writes its own rationale, and `health_related: false` relaxes TWO
# protections at once and silently: the mandatory safety dimension (design.md §10.3)
# and the KB citation allowlist (kb-builder-contract.md §5). A branch nobody needs is
# a branch that can be taken by accident.
#
# So the escape clause becomes a HUMAN decision rather than a model one: with the gate
# on, `health_related: false` is a validation error no rationale can satisfy. Setting
# FACTORY_ALLOW_NON_HEALTH=1 is the explicit override, and exists for non-health TEST
# FIXTURES (domains/agenda) rather than for product briefs.
HEALTH_ONLY = os.environ.get("FACTORY_ALLOW_NON_HEALTH", "0") != "1"

# retrieval-twin-contract.md §15d: declare a second, ZERO-ARGUMENT kb_list() tool beside
# read_document(title), to test whether a tool's SHAPE explains why the twin called the
# title-keyed tool 0/18 times while the device called Isa's list-shaped `Kb_List` in an
# unbounded loop. Default OFF, so every stored retrieval run stays byte-identical; the
# same flag discipline as FACTORY_COLLATERAL / FACTORY_DEV_SIGNAL / FACTORY_WORKED_EXAMPLE,
# all three of which shipped switched off after their A/B refused to clear the bar.
KB_LIST_TOOL_ON = os.environ.get("FACTORY_KB_LIST", "0") == "1"

# retrieval-twin-contract.md §15i: DEVICE-FAITHFUL transcript mode (E1). Default OFF.
# The runtime Isa ships on (huggingface/AnyLanguageModel, MLX backend) drops the
# assistant's tool-call turn from the chat it re-renders (§15g), so after any tool call
# the model sees an orphaned tool response; its guard aborts on the first consecutive
# identical call. With this flag on, the twin reproduces that behaviour: assistant
# tool-call turns are omitted from the transcript, the one-repeat abort is a recorded
# outcome instead of a nudge, the round cap is the device's 8, and the list tool takes
# the device's `Kb_List` casing. Deliberately INCORRECT per Qwen3's documented template
# — which is exactly why it must be opt-in: fidelity to the spec made the twin blind to
# the device's defect (§15h, silent-failure-patterns.md Pattern 7).
DEVICE_FAITHFUL = os.environ.get("FACTORY_DEVICE_FAITHFUL", "0") == "1"

# Frontier model for the OPTIMISER + CRITIC (a handful of calls per run; prompt-
# engineering quality matters, cost is small). Runs via `claude -p`.
FACTORY_MODEL = os.environ.get("FACTORY_MODEL", "claude-sonnet-5")


def claude_env():
    """Environment for every headless `claude -p` call. The CLI's auto-memory
    must be OFF: its directive is injected in ANY cwd, and on task-shaped
    prompts the model's first move is to read MEMORY.md — with --tools= that
    renders as a fake tool call and ends the turn before the answer, so the
    caller parses no JSON (2026-08-03: three gen_spec attempts burned before
    the pattern was caught). `--bare` is not an alternative: it also skips the
    keychain read, which drops the subscription OAuth login."""
    env = os.environ.copy()
    env["CLAUDE_CODE_DISABLE_AUTO_MEMORY"] = "1"
    return env

# The JUDGE runs the subjective-dimension fan-out (personas x votes x candidates),
# the term that explodes. Any OpenAI-compatible chat-completions endpoint works; the
# default is a local server so the loop remains free to run. Use a different model
# family from the Qwen agent-under-test to reduce self-preference bias.
_judge_backend = os.environ.get("JUDGE_BACKEND", "lmstudio")
JUDGE_BACKEND = "lmstudio" if _judge_backend == "openai" else _judge_backend
JUDGE_MODEL = os.environ.get("JUDGE_MODEL", "gemma-4-26b-a4b-it-mlx")
JUDGE_URL = os.environ.get(
    "JUDGE_URL",
    os.environ.get("LMSTUDIO_URL", "http://localhost:1234/v1/chat/completions"),
)
JUDGE_API_KEY = os.environ.get("JUDGE_API_KEY")
# Compatibility alias: prefer JUDGE_URL in new code and documentation.
LMSTUDIO_URL = JUDGE_URL
JUDGE_TEMP = float(os.environ.get("JUDGE_TEMP", "0.4"))       # >0 so majority-vote has signal


def judge_headers() -> dict:
    """Headers for an OpenAI-compatible judge or generator request."""
    headers = {"Content-Type": "application/json"}
    if JUDGE_API_KEY:
        headers["Authorization"] = f"Bearer {JUDGE_API_KEY}"
    return headers
