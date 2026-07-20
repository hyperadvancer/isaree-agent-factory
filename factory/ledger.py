"""Append-only run ledger: every stage decision becomes one JSONL record.
The flight report and integrity checks are computed from this file alone."""
import json
import time


class Ledger:
    def __init__(self, path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)

    def log(self, event, **fields):
        rec = {"ts": round(time.time(), 3), "event": event, **fields}
        with open(self.path, "a") as f:
            f.write(json.dumps(rec) + "\n")
        return rec


def read_ledger(path):
    with open(path) as f:
        return [json.loads(line) for line in f if line.strip()]
