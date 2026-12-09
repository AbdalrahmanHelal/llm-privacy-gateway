"""The HTTP gateway: POST /<agent>/<anthropic|openai>/<provider path>.

The agent's name is the first path segment and selects its mode:

  measure   forward the exact bytes; afterwards count what would have been coded
  enforce   code the request, forward it, restore the answer

In enforce mode a request that cannot be coded is never sent (fail closed).
Each call writes one JSON line of counts (kinds and numbers, never values).
"""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

import httpx
from starlette.applications import Starlette
from starlette.background import BackgroundTask
from starlette.requests import Request
from starlette.responses import JSONResponse, Response, StreamingResponse
from starlette.routing import Route

from . import providers
from .codes import Vault
from .coder import Coder, Session, Sessions
from .names import NameIndex

AGENT_RE = re.compile(r"^[a-z][a-z0-9-]{1,31}$")
HOP_BY_HOP = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te", "trailers",
              "transfer-encoding", "upgrade", "host", "content-length", "accept-encoding"}
CODED_ROUTES = {"anthropic": ("v1/messages", "v1/messages/count_tokens"), "openai": ("v1/chat/completions",)}


@dataclass
class Settings:
    key: bytes
    upstreams: dict[str, str] = field(default_factory=lambda: {
        "anthropic": "https://api.anthropic.com", "openai": "https://api.openai.com"})
    default_mode: str = "measure"
    modes: dict[str, str] = field(default_factory=dict)
    names: list[str] = field(default_factory=list)
    allow_emails: frozenset[str] = frozenset()
    vault_file: Path | None = None
    counts_file: Path | None = None


def _refusal(api: str, why: str) -> JSONResponse:
    message = f"privacy gateway refused to send this request: {why}"
    body = ({"type": "error", "error": {"type": "api_error", "message": message}} if api == "anthropic"
            else {"error": {"message": message, "type": "privacy_gateway_error"}})
    return JSONResponse(body, status_code=500)


def create_app(settings: Settings, transport: httpx.AsyncBaseTransport | None = None) -> Starlette:
    coder = Coder(settings.key, NameIndex(settings.names), Vault(settings.vault_file), settings.allow_emails)
    sessions = Sessions()
    client = httpx.AsyncClient(transport=transport, timeout=httpx.Timeout(600, connect=10))

    def log(entry: dict) -> None:
        if settings.counts_file:
            with settings.counts_file.open("a", encoding="utf-8") as f:
                f.write(json.dumps(entry) + "\n")

    def measure(api: str, raw: bytes, entry: dict) -> None:
        """Measure mode: what would have been coded, from a session that keeps nothing."""
        scratch = Session(record=False)
        try:
            body = json.loads(raw)
            (providers.anthropic_request if api == "anthropic" else providers.openai_request)(
                body, lambda t: coder.code(t, scratch))
        except ValueError:
            pass
        log({**entry, "would_code": dict(scratch.coded)})

    async def health(request: Request) -> JSONResponse:
        return JSONResponse({"ok": True, "default_mode": settings.default_mode, "modes": settings.modes,
                             "names_loaded": coder.names.count, "vault_size": len(coder.vault)})

    async def relay(request: Request) -> Response:
        agent, api, path = request.path_params["agent"], request.path_params["api"], request.path_params["path"]
        if not AGENT_RE.match(agent) or api not in settings.upstreams:
            return JSONResponse({"error": "unknown route"}, status_code=404)
        mode = settings.modes.get(agent, settings.default_mode)
        coded_route = request.method == "POST" and path in CODED_ROUTES[api]
        raw = await request.body()
        started = time.monotonic()
        entry = {"time": round(time.time()), "agent": agent, "api": api, "route": path, "mode": mode}
        session = sessions.get(request.headers.get("x-session-id") or f"agent:{agent}")
        before = (dict(session.coded), dict(session.restored), session.unknown)

        if coded_route and mode == "enforce":
            try:
                body = json.loads(raw)
                coding = providers.anthropic_request if api == "anthropic" else providers.openai_request
                raw = json.dumps(coding(body, lambda t: coder.code(t, session)), ensure_ascii=False).encode()
            except Exception:                                   # noqa: BLE001 — any failure: do not send
                log({**entry, "status": 500, "refused": True})
                return _refusal(api, "it could not be coded")

        headers = {k: v for k, v in request.headers.items() if k.lower() not in HOP_BY_HOP}
        headers["accept-encoding"] = "identity"
        url = f"{settings.upstreams[api].rstrip('/')}/{path}"
        try:
            upstream = await client.send(client.build_request(request.method, url, headers=headers, content=raw,
                                                              params=request.query_params), stream=True)
        except httpx.HTTPError:
            log({**entry, "status": 502})
            return JSONResponse({"error": "upstream unreachable"}, status_code=502)

        out_headers = {k: v for k, v in upstream.headers.items()
                       if k.lower() not in HOP_BY_HOP | {"content-encoding"}}
        restoring = coded_route and mode == "enforce" and upstream.status_code < 400

        def finish() -> dict:
            return {**entry, "status": upstream.status_code, "ms": round((time.monotonic() - started) * 1000),
                    "coded": _diff(session.coded, before[0]), "restored": _diff(session.restored, before[1]),
                    "unknown": session.unknown - before[2]}

        if "text/event-stream" in upstream.headers.get("content-type", ""):
            stream = (providers.AnthropicStream if api == "anthropic" else providers.OpenAIStream)(
                lambda t: coder.restore(t, session))

            async def body_iter():
                try:
                    async for chunk in upstream.aiter_raw():
                        yield stream.feed(chunk) if restoring else chunk
                    if restoring:
                        yield stream.close()
                finally:
                    await upstream.aclose()
                    if coded_route and mode == "measure":
                        measure(api, raw, finish())
                    else:
                        log(finish())
            return StreamingResponse(body_iter(), status_code=upstream.status_code, headers=out_headers)

        content = await upstream.aread()
        await upstream.aclose()
        if restoring:
            try:
                data = json.loads(content)
                restore = providers.anthropic_response if api == "anthropic" else providers.openai_response
                content = json.dumps(restore(data, lambda t: coder.restore(t, session)), ensure_ascii=False).encode()
            except ValueError:
                pass                                                # not JSON: returned as is
        task = (BackgroundTask(measure, api, raw, finish()) if coded_route and mode == "measure"
                else BackgroundTask(log, finish()))
        return Response(content, status_code=upstream.status_code, headers=out_headers, background=task)

    methods = ["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"]
    return Starlette(routes=[Route("/health", health),
                             Route("/{agent}/{api}/{path:path}", relay, methods=methods)])


def _diff(now, before: dict) -> dict:
    return {k: v - before.get(k, 0) for k, v in now.items() if v - before.get(k, 0)}
