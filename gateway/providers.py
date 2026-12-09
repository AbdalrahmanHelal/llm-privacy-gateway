"""Which fields of each provider's API carry text, coded on the way out and
restored on the way back, including streamed (SSE) answers.

Anthropic Messages: system, text blocks, tool_use.input, tool_result content,
text documents. OpenAI Chat Completions: message content (string or text
parts) and tool-call arguments. Images, thinking blocks and anything else pass
untouched, byte for byte.
"""
from __future__ import annotations

import json
from typing import Callable

from . import sse
from .codes import hold_back

Fn = Callable[[str], str]


def walk(value, fn: Fn):
    """Apply fn to every string inside a JSON value."""
    if isinstance(value, str):
        return fn(value)
    if isinstance(value, list):
        return [walk(v, fn) for v in value]
    if isinstance(value, dict):
        return {k: walk(v, fn) for k, v in value.items()}
    return value


def _json_string(raw: str, fn: Fn) -> str:
    try:
        return json.dumps(walk(json.loads(raw), fn), ensure_ascii=False)
    except (ValueError, TypeError):
        return fn(raw)


# ------------------------------------------------------------------ Anthropic --

def _anthropic_block(block: dict, fn: Fn) -> None:
    kind = block.get("type")
    if kind == "text":
        block["text"] = fn(block["text"])
    elif kind == "tool_use":
        block["input"] = walk(block.get("input", {}), fn)
    elif kind == "tool_result":
        content = block.get("content")
        if isinstance(content, str):
            block["content"] = fn(content)
        elif isinstance(content, list):
            for inner in content:
                _anthropic_block(inner, fn)
    elif kind == "document" and block.get("source", {}).get("type") == "text":
        block["source"]["data"] = fn(block["source"]["data"])


def anthropic_request(body: dict, fn: Fn) -> dict:
    system = body.get("system")
    if isinstance(system, str):
        body["system"] = fn(system)
    elif isinstance(system, list):
        for block in system:
            _anthropic_block(block, fn)
    for message in body.get("messages", []):
        content = message.get("content")
        if isinstance(content, str):
            message["content"] = fn(content)
        elif isinstance(content, list):
            for block in content:
                _anthropic_block(block, fn)
    return body


def anthropic_response(body: dict, fn: Fn) -> dict:
    for block in body.get("content", []):
        if block.get("type") == "text":
            block["text"] = fn(block["text"])
        elif block.get("type") == "tool_use":
            block["input"] = walk(block.get("input", {}), fn)
    return body


class AnthropicStream:
    """Restores text deltas as they arrive, holding back at most one partial code;
    buffers tool-input JSON until its block ends. Every other event passes as is."""

    def __init__(self, fn: Fn):
        self.fn, self.split = fn, sse.EventSplitter()
        self.held: dict[int, str] = {}
        self.tool_json: dict[int, str] = {}

    def feed(self, chunk: bytes) -> bytes:
        return b"".join(self._event(ev) for ev in self.split.feed(chunk))

    def _flush(self, index: int) -> bytes:
        out = b""
        if self.held.get(index):
            delta = {"type": "text_delta", "text": self.fn(self.held.pop(index))}
            out += sse.make({"type": "content_block_delta", "index": index, "delta": delta}, "content_block_delta")
        if index in self.tool_json:
            delta = {"type": "input_json_delta", "partial_json": _json_string(self.tool_json.pop(index), self.fn)}
            out += sse.make({"type": "content_block_delta", "index": index, "delta": delta}, "content_block_delta")
        return out

    def _event(self, event: bytes) -> bytes:
        name = sse.event_name(event)
        if name == "content_block_delta":
            data = json.loads(sse.data_of(event))
            index, delta = data["index"], data["delta"]
            if delta.get("type") == "text_delta":
                ready, self.held[index] = hold_back(self.held.get(index, "") + delta["text"])
                if not ready:
                    return b""
                delta["text"] = self.fn(ready)
                return sse.make(data, name)
            if delta.get("type") == "input_json_delta":
                self.tool_json[index] = self.tool_json.get(index, "") + delta["partial_json"]
                return b""
        if name == "content_block_stop":
            return self._flush(json.loads(sse.data_of(event))["index"]) + event
        return event

    def close(self) -> bytes:
        """End of stream, even a cut one: release what is held, invent nothing."""
        out = b"".join(self._flush(i) for i in sorted(set(self.held) | set(self.tool_json)))
        return out + self.split.rest()


# --------------------------------------------------------------------- OpenAI --

def openai_request(body: dict, fn: Fn) -> dict:
    for message in body.get("messages", []):
        content = message.get("content")
        if isinstance(content, str):
            message["content"] = fn(content)
        elif isinstance(content, list):
            for part in content:
                if part.get("type") == "text":
                    part["text"] = fn(part["text"])
        for call in message.get("tool_calls") or []:
            f = call.get("function", {})
            if isinstance(f.get("arguments"), str):
                f["arguments"] = _json_string(f["arguments"], fn)
    return body


def openai_response(body: dict, fn: Fn) -> dict:
    for choice in body.get("choices", []):
        message = choice.get("message", {})
        if isinstance(message.get("content"), str):
            message["content"] = fn(message["content"])
        for call in message.get("tool_calls") or []:
            f = call.get("function", {})
            if isinstance(f.get("arguments"), str):
                f["arguments"] = _json_string(f["arguments"], fn)
    return body


class OpenAIStream:
    def __init__(self, fn: Fn):
        self.fn, self.split = fn, sse.EventSplitter()
        self.held: dict[int, str] = {}
        self.args: dict[tuple[int, int], str] = {}
        self.last: dict = {}

    def feed(self, chunk: bytes) -> bytes:
        return b"".join(self._event(ev) for ev in self.split.feed(chunk))

    def _flush(self, choice: int) -> bytes:
        delta: dict = {}
        if self.held.get(choice):
            delta["content"] = self.fn(self.held.pop(choice))
        calls = [(k, v) for k, v in self.args.items() if k[0] == choice]
        if calls:
            delta["tool_calls"] = [{"index": k[1], "function": {"arguments": _json_string(v, self.fn)}}
                                   for k, v in sorted(calls)]
            for k, _ in calls:
                del self.args[k]
        if not delta:
            return b""
        frame = {k: self.last[k] for k in ("id", "object", "created", "model") if k in self.last}
        return sse.make({**frame, "choices": [{"index": choice, "delta": delta, "finish_reason": None}]})

    def _event(self, event: bytes) -> bytes:
        data = sse.data_of(event)
        if data is None:
            return event
        if data.strip() == "[DONE]":
            return self.close_held() + event
        chunk = json.loads(data)
        self.last = chunk
        before = b""
        for choice in chunk.get("choices", []):
            i, delta = choice.get("index", 0), choice.get("delta") or {}
            if isinstance(delta.get("content"), str):
                delta["content"], self.held[i] = hold_back(self.held.get(i, "") + delta["content"])
                delta["content"] = self.fn(delta["content"])
            for call in delta.get("tool_calls") or []:
                f = call.get("function") or {}
                if "arguments" in f:
                    key = (i, call.get("index", 0))
                    self.args[key] = self.args.get(key, "") + f["arguments"]
                    f["arguments"] = ""
            if choice.get("finish_reason"):
                before += self._flush(i)
        return before + sse.make(chunk)

    def close_held(self) -> bytes:
        return b"".join(self._flush(i) for i in sorted({*self.held, *(k[0] for k in self.args)}))

    def close(self) -> bytes:
        return self.close_held() + self.split.rest()
