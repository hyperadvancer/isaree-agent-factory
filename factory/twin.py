"""The local twin: runs the exact shipped checkpoint via mlx-lm, greedy,
thinking off, with a content-addressed generation cache. Greedy decoding is
deterministic, so identical (model, prompt, persona) re-runs are free — this
is what makes carried-forward passes and loop restarts cheap."""
import hashlib
import re

from .paths import CACHE, CONTEXT_BUDGET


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
        if n + max_tokens > CONTEXT_BUDGET:
            raise RuntimeError(
                f"Context budget exceeded: {n} prompt + {max_tokens} generation "
                f"> {CONTEXT_BUDGET}; the real device would compact or crash here."
            )
        text = generate(
            self.model, self.tokenizer,
            prompt=prompt_tokens, max_tokens=max_tokens,
            sampler=self.sampler, verbose=False,
        )
        # Defensive: strip a thinking block if the template kwarg ever stops working.
        text = re.sub(r"<think>.*?</think>\s*", "", text, flags=re.S).strip()
        cached.write_text(text)
        if self.ledger:
            self.ledger.log("twin_generate", key=key[:12], prompt_tokens=n)
        return text
