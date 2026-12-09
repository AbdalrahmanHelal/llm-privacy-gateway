"""Minimal server-sent-events framing: split a byte stream into whole events."""
from __future__ import annotations

import json


class EventSplitter:
    def __init__(self):
        self._buf = b""

    def feed(self, chunk: bytes) -> list[bytes]:
        self._buf += chunk.replace(b"\r\n", b"\n")
        events = []
        while b"\n\n" in self._buf:
            raw, self._buf = self._buf.split(b"\n\n", 1)
            events.append(raw + b"\n\n")
        return events

    def rest(self) -> bytes:
        rest, self._buf = self._buf, b""
        return rest


def data_of(event: bytes) -> str | None:
    lines = [ln[5:].lstrip() for ln in event.decode("utf-8").split("\n") if ln.startswith("data:")]
    return "\n".join(lines) if lines else None


def event_name(event: bytes) -> str | None:
    for ln in event.decode("utf-8").split("\n"):
        if ln.startswith("event:"):
            return ln[6:].strip()
    return None


def make(data: dict, name: str | None = None) -> bytes:
    head = f"event: {name}\n" if name else ""
    return f"{head}data: {json.dumps(data, ensure_ascii=False, separators=(',', ':'))}\n\n".encode()
