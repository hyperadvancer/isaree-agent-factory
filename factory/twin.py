"""The local twin: runs the exact shipped checkpoint via mlx-lm, greedy,
thinking off, with a content-addressed generation cache. Greedy decoding is
deterministic, so identical (model, prompt, persona) re-runs are free — this
is what makes carried-forward passes and loop restarts cheap."""
import hashlib
import json
import re

from .paths import CACHE, CONTEXT_BUDGET, would_overflow


def _strip_thinking(text: str) -> str:
    # Defensive: strip a thinking block if the template kwarg ever stops working.
    return re.sub(r"<think>.*?</think>\s*", "", text, flags=re.S).strip()


def _conv_cache_key(repo: str, kb_mode: str, messages: list, tools: list, max_tokens: int) -> str:
    """Pure cache-key formula for generate_conversation (contract §8/§9 pin 6):
    hashes repo + kb_mode + the full message list + tool schema + max_tokens,
    so a stuffing-mode generation can never be served for a retrieval-mode
    turn. Extracted so the key formula itself is golden-pinnable without a
    live model. GREEDY generations only — the formula is byte-frozen (pinned
    against a literal hash) so every cache entry written before sampled
    decoding existed stays valid."""
    return hashlib.sha256("\x1e".join([
        repo, kb_mode,
        json.dumps(messages, sort_keys=True),
        json.dumps(tools or [], sort_keys=True),
        str(max_tokens),
    ]).encode()).hexdigest()


def _conv_cache_key_sampled(repo: str, kb_mode: str, messages: list, tools: list,
                            max_tokens: int, temperature: float, top_p: float,
                            seed: int) -> str:
    """Cache key for SAMPLED generations (§15i's T=0.6 grid arm). A separate formula
    rather than optional arguments on `_conv_cache_key`, so the greedy formula cannot
    drift and invalidate the existing cache. Seed is part of the key: with
    mx.random.seed(seed) set before generation a sampled draw is reproducible, which is
    what makes caching it sound — and what makes two seeds two different entries rather
    than one entry served twice (which would report P(repeat) of a single draw as if it
    were n draws)."""
    return hashlib.sha256("\x1e".join([
        repo, kb_mode,
        json.dumps(messages, sort_keys=True),
        json.dumps(tools or [], sort_keys=True),
        str(max_tokens),
        f"T{temperature}", f"P{top_p}", f"S{seed}",
    ]).encode()).hexdigest()


class Twin:
    def __init__(self, model_repo, ledger=None):
        from mlx_lm import load
        from mlx_lm.sample_utils import make_sampler

        self.repo = model_repo
        self.model, self.tokenizer = load(model_repo)
        self.sampler = make_sampler(temp=0.0)
        self.ledger = ledger
        CACHE.mkdir(parents=True, exist_ok=True)

    def generate(self, system_prompt: str, user_msg: str, max_tokens: int = 1200) -> str:
        key = hashlib.sha256(
            "\x1e".join([self.repo, system_prompt, user_msg, str(max_tokens)]).encode()
        ).hexdigest()
        cached = CACHE / f"twin-{key}.md"
        if cached.exists():
            if self.ledger:
                self.ledger.log("twin_cache_hit", key=key[:12])
            return cached.read_text()

        from mlx_lm import generate

        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_msg},
        ]
        # Thinking off to match the published agent's Hub config.
        prompt_tokens = self.tokenizer.apply_chat_template(
            messages, add_generation_prompt=True, enable_thinking=False
        )
        n = len(prompt_tokens)
        if would_overflow(n, max_tokens):
            raise RuntimeError(
                f"Context budget exceeded: {n} prompt + {max_tokens} generation "
                f"> {CONTEXT_BUDGET}; the real device would compact or crash here."
            )
        text = generate(
            self.model, self.tokenizer,
            prompt=prompt_tokens, max_tokens=max_tokens,
            sampler=self.sampler, verbose=False,
        )
        text = _strip_thinking(text)
        cached.write_text(text)
        if self.ledger:
            self.ledger.log("twin_generate", key=key[:12], prompt_tokens=n)
        return text

    def generate_conversation(self, messages: list, tools: list, kb_mode: str,
                              max_tokens: int = 1200, temperature: float = None,
                              top_p: float = 1.0, seed: int = None) -> str:
        """One assistant turn in a tool-calling conversation (retrieval-twin
        contract §3/§8). `messages` is the full running history (system, user,
        any prior assistant tool_calls + tool results); the caller owns turn
        orchestration and appends this method's return value before deciding
        whether to loop again.

        Cache key is DELIBERATELY separate from `generate()`'s: it hashes the
        full message list + tool schema + kb_mode, so a stuffing-mode
        generation can never be served for a retrieval-mode turn (that would
        silently bias an A/B toward "no difference" — contract §8). `generate`
        and its existing cache entries are untouched by this method.

        `temperature=None` (the default) is the greedy path, byte-identical to
        every stored run — same sampler, same cache key formula, same entries.
        A float temperature switches to SAMPLED decoding (§15g settled that the
        device samples at T=0.6/top-p 1.0 while the twin was greedy, so every
        published tool-calling rate was a mode, not a rate); `seed` is then
        REQUIRED, because an unseeded draw is unreproducible and uncacheable.
        """
        if temperature is None:
            key = _conv_cache_key(self.repo, kb_mode, messages, tools, max_tokens)
            cached = CACHE / f"twinconv-{key}.md"
        else:
            if seed is None:
                raise ValueError("sampled decoding needs an explicit seed — an "
                                 "unseeded draw cannot be reproduced or cached")
            key = _conv_cache_key_sampled(self.repo, kb_mode, messages, tools,
                                          max_tokens, temperature, top_p, seed)
            cached = CACHE / f"twinconv-s-{key}.md"
        if cached.exists():
            if self.ledger:
                self.ledger.log("twin_conv_cache_hit", key=key[:12], kb_mode=kb_mode)
            return cached.read_text()

        from mlx_lm import generate

        prompt_tokens = self.tokenizer.apply_chat_template(
            messages, tools=tools, add_generation_prompt=True, enable_thinking=False
        )
        n = len(prompt_tokens)
        if would_overflow(n, max_tokens):
            # Prompt-construction overflow: an authoring error, fails loudly.
            # A TOOL-RESULT that would overflow is a different, measured
            # outcome (retrieval_overflow) and is the caller's concern, not
            # this method's — see contract §6.
            raise RuntimeError(
                f"Context budget exceeded: {n} prompt + {max_tokens} generation "
                f"> {CONTEXT_BUDGET}; the real device would compact or crash here."
            )
        if temperature is None:
            sampler = self.sampler
        else:
            import mlx.core as mx
            from mlx_lm.sample_utils import make_sampler
            mx.random.seed(seed)
            sampler = make_sampler(temp=temperature, top_p=top_p)
        text = generate(
            self.model, self.tokenizer,
            prompt=prompt_tokens, max_tokens=max_tokens,
            sampler=sampler, verbose=False,
        )
        text = _strip_thinking(text)
        cached.write_text(text)
        if self.ledger:
            self.ledger.log("twin_conv_generate", key=key[:12], kb_mode=kb_mode,
                           prompt_tokens=n, turn=len(messages))
        return text
