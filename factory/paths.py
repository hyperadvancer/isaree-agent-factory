"""Path resolution. The factory reads its canonical run-1 assets (eval kit,
personas, prompts, KB) from the BartOS vault; run artefacts stay repo-local."""
import os
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
VAULT = Path(os.environ.get("BARTOS_VAULT", "~/Obsidian/BartOS")).expanduser()

W26 = VAULT / "outputs/2026-06/2026-W26"
EVAL_DIR = W26 / "lifestyle-eval"
PROMPT_V21 = W26 / "2026-06-22-isaree-lifestyle-system-prompt-v2.1-flat.txt"
PERSONAS_NOTE = W26 / "2026-06-22-isaree-lifestyle-client-personas.md"
KB_PATHS = [
    VAULT / "outputs/2026-06/2026-W23/2026-06-07-lifestyle-medicine-six-pillars-v1.md",
    W26 / "2026-06-22-lifestyle-coaching-method-kb.md",
    W26 / "2026-06-22-lifestyle-safety-boundaries-kb.md",
]

RUNS = REPO / "runs"    # one subdir per factory run: ledger, candidates, outputs
CACHE = REPO / "cache"  # content-addressed twin generations and judge votes

# The published agent's exact Hub form repo id; the twin never substitutes a sibling quant.
SHIPPED_MODEL = "lmstudio-community/Qwen3-1.7B-MLX-4bit"
# Isa's model picker guarantees exactly an 8K-token context window (guides/choose-a-model).
CONTEXT_BUDGET = 8192
# Hub form limit for the system prompt.
PROMPT_CHAR_BUDGET = 10_000

# Frontier model for the factory stages (judge, optimiser, critic). Deliberately a
# different family from any agent-under-test (self-preference bias) and routed off
# the interactive session's model so judge fan-out doesn't exhaust its rate limit.
FACTORY_MODEL = os.environ.get("FACTORY_MODEL", "claude-sonnet-5")
