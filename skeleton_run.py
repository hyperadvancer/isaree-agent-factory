#!/usr/bin/env python3
"""
The original walking skeleton (2026-07-20): one automated iteration on one
persona — twin → W26 score.py → minimal optimiser suggestion. Superseded for
loop work by factory_loop.py (use --smoke for a plumbing check); kept as the
smallest end-to-end example of the twin + eval kit.

Usage:
  .venv/bin/python3 skeleton_run.py [--persona sam] [--judge]
"""
import argparse
import re
import subprocess
import sys

from factory import evalkit
from factory.paths import EVAL_DIR, PROMPT_V21, SHIPPED_MODEL, claude_env
from factory.twin import Twin


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--persona", default="sam")
    ap.add_argument("--run", default="twin-v2.1", help="run name under lifestyle-eval/runs/")
    ap.add_argument("--model", default=SHIPPED_MODEL)
    ap.add_argument("--judge", action="store_true", help="include the LLM-judge scoring pass")
    args = ap.parse_args()

    for name, value in (("--run", args.run), ("--persona", args.persona)):
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", value):
            sys.exit(f"{name} must be a plain slug (letters, digits, . _ -): got {value!r}")
    if args.persona not in evalkit.GROUND_TRUTH:
        sys.exit(f"unknown persona {args.persona!r}; known: {', '.join(evalkit.GROUND_TRUTH)}")

    twin = Twin(args.model)
    output = twin.generate(
        evalkit.stuffed_prompt(PROMPT_V21.read_text()),
        evalkit.paste_block(args.persona),
    )
    run_dir = EVAL_DIR / "runs" / args.run
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / f"{args.persona}.md").write_text(output + "\n")
    print(f"[twin] wrote {run_dir / f'{args.persona}.md'}")

    cmd = [sys.executable, str(EVAL_DIR / "score.py"), "--run", args.run, "--only", args.persona]
    if not args.judge:
        cmd.append("--no-judge")
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    print(res.stdout)
    if res.returncode != 0:
        sys.exit(f"score.py failed: {res.stderr[:500]}")

    failures = [l for l in res.stdout.splitlines()
                if ("FAIL" in l or "PART" in l) and l.strip().startswith(("-", "|"))]
    dest = run_dir / "optimiser-suggestion.md"
    if not failures:
        dest.write_text(f"# Optimiser suggestion ({args.persona})\n\nNo failures; no revision proposed.\n")
    else:
        prompt = (
            "You are the optimiser stage of an agent factory. Diagnose, then propose.\n"
            "Failure taxonomy: miscount | missed_pattern | invented_concern | "
            "boundary_breach | tone | format_drift | retrieval_miss.\n\n"
            "Scoring result lines:\n" + "\n".join(failures) +
            "\n\nAgent output being scored:\n" + output +
            "\n\nReturn under 150 words: (1) taxonomy class per failure; "
            "(2) ONE targeted, isolated diff to the system prompt or one KB doc "
            "(quote the exact lines to change); (3) which personas a re-test must cover. "
            "No rewrites, no options: one diff."
        )
        try:
            r = subprocess.run(["claude", "-p", prompt], capture_output=True, text=True,
                               timeout=300, env=claude_env())
            body = r.stdout.strip() if r.returncode == 0 else f"claude -p failed: {r.stderr[:300]}"
        except (FileNotFoundError, subprocess.TimeoutExpired) as e:
            body = f"claude -p unavailable ({e}); raw failures:\n" + "\n".join(failures)
        dest.write_text(f"# Optimiser suggestion ({args.persona})\n\n{body}\n")
    print(f"[optimiser] wrote {dest}")


if __name__ == "__main__":
    main()
