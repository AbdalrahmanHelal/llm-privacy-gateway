import asyncio
import json

import httpx
import pytest

from demo import fake_llm
from gateway import Settings, create_app

from conftest import KEY, NAMES

TEXT = "Ask Omar Farouk (omar.farouk@example.com, 01012345678) about card 4111 1111 1111 1111."


def run(coro):
    return asyncio.run(coro)


async def call(settings, path, body=None, raw=None, headers=None):
    app = create_app(settings, transport=httpx.ASGITransport(app=fake_llm.app))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://gw") as c:
        if raw is not None:
            return await c.post(path, content=raw, headers=headers or {"content-type": "application/json"})
        return await c.post(path, json=body, headers=headers or {})


def settings(tmp_path, mode="enforce"):
    return Settings(key=KEY, upstreams={"anthropic": "http://up", "openai": "http://up"},
                    modes={"analyst": mode}, names=NAMES, counts_file=tmp_path / "counts.jsonl")


def provider_saw():
    return json.dumps(fake_llm.received[-1]["body"], ensure_ascii=False)


@pytest.mark.parametrize("api,path,body,read", [
    ("anthropic", "/analyst/anthropic/v1/messages",
     {"model": "m", "max_tokens": 9, "messages": [{"role": "user", "content": TEXT}]},
     lambda r: r.json()["content"][0]["text"]),
    ("openai", "/analyst/openai/v1/chat/completions",
     {"model": "m", "messages": [{"role": "user", "content": [{"type": "text", "text": TEXT}]}]},
     lambda r: r.json()["choices"][0]["message"]["content"]),
])
def test_enforce_codes_out_and_restores_back(tmp_path, api, path, body, read):
    reply = run(call(settings(tmp_path), path, body))
    saw = provider_saw()
    for secret in ("Omar", "omar.farouk", "01012345678", "4111"):
        assert secret not in saw
    assert read(reply) == "Noted. " + TEXT


def test_tool_use_input_is_coded_and_restored(tmp_path):
    body = {"model": "m", "max_tokens": 9, "tools": [{"name": "send_mail"}], "messages": [
        {"role": "user", "content": "go"},
        {"role": "assistant", "content": [{"type": "tool_use", "id": "t1", "name": "send_mail",
                                           "input": {"to": "omar.farouk@example.com"}}]},
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1",
                                      "content": "sent to Omar Farouk"}, {"type": "text", "text": TEXT}]}]}
    reply = run(call(settings(tmp_path), "/analyst/anthropic/v1/messages", body))
    assert "omar.farouk" not in provider_saw() and "Omar Farouk" not in provider_saw()
    assert reply.json()["content"][1]["input"] == {"note": "Noted. " + TEXT}


def test_measure_mode_sends_the_exact_bytes_and_counts(tmp_path):
    raw = json.dumps({"model": "m", "max_tokens": 9, "messages": [{"role": "user", "content": TEXT}]},
                     separators=(",", ":")).encode()
    run(call(settings(tmp_path, mode="measure"), "/analyst/anthropic/v1/messages", raw=raw))
    assert json.dumps(fake_llm.received[-1]["body"], separators=(",", ":")).encode() == raw
    entry = json.loads((tmp_path / "counts.jsonl").read_text().splitlines()[-1])
    assert entry["mode"] == "measure" and entry["would_code"] == {"EMAIL": 1, "PHONE": 1, "CARD": 1, "PERSON": 1}


def test_enforce_refuses_what_it_cannot_code(tmp_path):
    before = len(fake_llm.received)
    reply = run(call(settings(tmp_path), "/analyst/anthropic/v1/messages", raw=b"not json"))
    assert reply.status_code == 500 and reply.json()["type"] == "error"
    assert len(fake_llm.received) == before                   # nothing was sent


def test_counts_log_has_no_values(tmp_path):
    body = {"model": "m", "max_tokens": 9, "messages": [{"role": "user", "content": TEXT}]}
    run(call(settings(tmp_path), "/analyst/anthropic/v1/messages", body))
    log = (tmp_path / "counts.jsonl").read_text()
    entry = json.loads(log.splitlines()[-1])
    assert entry["coded"] == {"PERSON": 1, "EMAIL": 1, "PHONE": 1, "CARD": 1} and entry["unknown"] == 0
    for secret in ("Omar", "omar.farouk", "0101", "4111", "PERSON_"):
        assert secret not in log


def test_unknown_agent_or_api_is_404(tmp_path):
    assert run(call(settings(tmp_path), "/Bad_Agent/anthropic/v1/messages", {})).status_code == 404
    assert run(call(settings(tmp_path), "/analyst/gemini/v1/x", {})).status_code == 404


def test_same_session_header_keeps_spellings(tmp_path):
    s = settings(tmp_path)
    body = {"model": "m", "max_tokens": 9, "messages": [{"role": "user", "content": "OMAR FAROUK"}]}
    reply = run(call(s, "/analyst/anthropic/v1/messages", body, headers={"x-session-id": "abc"}))
    assert reply.json()["content"][0]["text"] == "Noted. OMAR FAROUK"


def test_health(tmp_path):
    async def go():
        app = create_app(settings(tmp_path))
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://gw") as c:
            return (await c.get("/health")).json()
    health = run(go())
    assert health["ok"] and health["names_loaded"] == len(NAMES) and health["modes"] == {"analyst": "enforce"}
