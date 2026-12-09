"""Stable codes for sensitive values, the vault that maps them back, and the
hold-back that keeps a code whole when a stream splits it.

A code is CATEGORY_ followed by the first 10 hex characters of
HMAC-SHA256(key, normalised value). The same value always gets the same code,
in every request and every conversation, so a provider's prompt cache keeps
hitting and the model can still tell that two mentions are the same person.
Without the key a code cannot be reversed or guessed.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import re
import threading
from pathlib import Path

CATEGORIES = ("PERSON", "EMAIL", "PHONE", "NID", "IBAN", "CARD")
HEX = 10
CODE_RE = re.compile(rf"(?<![A-Za-z0-9])(?:{'|'.join(CATEGORIES)})_[0-9a-f]{{{HEX}}}(?![A-Za-z0-9])")


def make_code(key: bytes, category: str, normalised: str) -> str:
    digest = hmac.new(key, f"{category}:{normalised}".encode(), hashlib.sha256).hexdigest()
    return f"{category}_{digest[:HEX]}"


class Vault:
    """code -> first spelling seen. Optionally persisted as append-only JSON lines."""

    def __init__(self, path: Path | None = None):
        self.path = path
        self._values: dict[str, str] = {}
        self._lock = threading.Lock()
        if path and path.exists():
            for line in path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    row = json.loads(line)
                    self._values.setdefault(row["code"], row["value"])

    def put(self, code: str, value: str) -> None:
        with self._lock:
            if code in self._values:
                return
            self._values[code] = value
            if self.path:
                with self.path.open("a", encoding="utf-8") as f:
                    f.write(json.dumps({"code": code, "value": value}, ensure_ascii=False) + "\n")

    def get(self, code: str) -> str | None:
        return self._values.get(code)

    def __len__(self) -> int:
        return len(self._values)


def _could_be_code_start(tail: str) -> bool:
    """True if `tail` could be the beginning of a code that the next chunk completes."""
    for cat in CATEGORIES:
        head = cat + "_"
        if len(tail) <= len(head):
            if head.startswith(tail):
                return True
        elif tail.startswith(head) and re.fullmatch(rf"[0-9a-f]{{0,{HEX}}}", tail[len(head):]):
            return True                      # a full code is held too: the next char may glue onto it
    return False


def hold_back(text: str) -> tuple[str, str]:
    """Split streamed text into (safe to restore and send now, keep for the next chunk)."""
    longest = len(max(CATEGORIES, key=len)) + 1 + HEX
    for k in range(min(len(text), longest), 0, -1):
        tail = text[-k:]
        starts_cleanly = k == len(text) or not (text[-k - 1].isascii() and text[-k - 1].isalnum())
        if starts_cleanly and _could_be_code_start(tail):
            return text[:-k], tail
    return text, ""
