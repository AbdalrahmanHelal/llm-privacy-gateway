"""A stand-in LLM provider so the demo and tests run with no API key.

It speaks just enough of the Anthropic Messages and OpenAI Chat Completions
APIs (plain and streamed) and answers by repeating the user's message back,
which is the worst case for a privacy layer: every value that reaches the
provider would come straight back out. It also keeps every request body it
received, so the demo can show exactly what the provider saw.
"""
from __future__ import annotations

import json

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, StreamingResponse
from starlette.routing import Route

received: list[dict] = []
CHUNK = 3          # tiny stream chunks, so codes get split across them


def _last_user_text(body: dict, api: str) -> str:
    content = body["messages"][-1]["content"]
    if isinstance(content, str):
        return content
    return " ".join(part.get("text", "") for part in content if part.get("type") == "text")


def _sse(name: str | None, data) -> bytes:
    head = f"event: {name}\n" if name else ""
    payload = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False)
    return f"{head}data: {payload}\n\n".encode()


def _pieces(text: str):
    return [text[i:i + CHUNK] for i in range(0, len(text), CHUNK)]


async def messages(request: Request):
    body = await request.json()
    received.append({"api": "anthropic", "body": body})
    reply = "Noted. " + _last_user_text(body, "anthropic")
    tool = body.get("tools", [{}])[0].get("name") if body.get("tools") else None
    tool_input = {"note": reply}
    if not body.get("stream"):
        content = [{"type": "text", "text": reply}]
        if tool:
            content.append({"type": "tool_use", "id": "toolu_1", "name": tool, "input": tool_input})
        return JSONResponse({"id": "msg_1", "type": "message", "role": "assistant", "content": content,
                             "stop_reason": "end_turn"})

    async def events():
        yield _sse("message_start", {"type": "message_start", "message": {"id": "msg_1", "content": []}})
        yield _sse("content_block_start", {"type": "content_block_start", "index": 0,
                                           "content_block": {"type": "text", "text": ""}})
        yield _sse("ping", {"type": "ping"})
        for piece in _pieces(reply):
            yield _sse("content_block_delta", {"type": "content_block_delta", "index": 0,
                                               "delta": {"type": "text_delta", "text": piece}})
        yield _sse("content_block_stop", {"type": "content_block_stop", "index": 0})
        if tool:
            yield _sse("content_block_start", {"type": "content_block_start", "index": 1, "content_block": {
                "type": "tool_use", "id": "toolu_1", "name": tool, "input": {}}})
            for piece in _pieces(json.dumps(tool_input, ensure_ascii=False)):
                yield _sse("content_block_delta", {"type": "content_block_delta", "index": 1,
                                                   "delta": {"type": "input_json_delta", "partial_json": piece}})
            yield _sse("content_block_stop", {"type": "content_block_stop", "index": 1})
        yield _sse("message_stop", {"type": "message_stop"})
    return StreamingResponse(events(), media_type="text/event-stream")


async def chat(request: Request):
    body = await request.json()
    received.append({"api": "openai", "body": body})
    reply = "Noted. " + _last_user_text(body, "openai")
    tool = body["tools"][0]["function"]["name"] if body.get("tools") else None
    args = json.dumps({"note": reply}, ensure_ascii=False)
    if not body.get("stream"):
        message = {"role": "assistant", "content": reply}
        if tool:
            message["tool_calls"] = [{"id": "call_1", "type": "function",
                                      "function": {"name": tool, "arguments": args}}]
        return JSONResponse({"id": "chatcmpl-1", "object": "chat.completion",
                             "choices": [{"index": 0, "message": message, "finish_reason": "stop"}]})

    def frame(delta, finish=None):
        return _sse(None, {"id": "chatcmpl-1", "object": "chat.completion.chunk",
                           "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]})

    async def events():
        yield frame({"role": "assistant", "content": ""})
        for piece in _pieces(reply):
            yield frame({"content": piece})
        if tool:
            yield frame({"tool_calls": [{"index": 0, "id": "call_1", "type": "function",
                                         "function": {"name": tool, "arguments": ""}}]})
            for piece in _pieces(args):
                yield frame({"tool_calls": [{"index": 0, "function": {"arguments": piece}}]})
        yield frame({}, "stop")
        yield _sse(None, "[DONE]")
    return StreamingResponse(events(), media_type="text/event-stream")


app = Starlette(routes=[Route("/v1/messages", messages, methods=["POST"]),
                        Route("/v1/chat/completions", chat, methods=["POST"])])
