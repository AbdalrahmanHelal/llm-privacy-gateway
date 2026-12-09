import json

from gateway.coder import Session
from gateway.providers import AnthropicStream, OpenAIStream

TEXT = "Pay Omar Farouk at omar.farouk@example.com or 01012345678, IBAN EG380019000500000000263180002."


def anthropic_events(text, tool_json):
    def ev(name, data):
        return f"event: {name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"
    out = ev("message_start", {"type": "message_start"})
    out += ev("content_block_delta", {"type": "content_block_delta", "index": 0,
                                      "delta": {"type": "text_delta", "text": text}})
    out += ev("content_block_stop", {"type": "content_block_stop", "index": 0})
    for i in range(0, len(tool_json), 5):              # tool JSON arrives in small pieces
        out += ev("content_block_delta", {"type": "content_block_delta", "index": 1,
                                          "delta": {"type": "input_json_delta", "partial_json": tool_json[i:i + 5]}})
    out += ev("content_block_stop", {"type": "content_block_stop", "index": 1})
    return out.encode()


def collect(raw: bytes):
    text, js = "", ""
    for ev in raw.decode().split("\n\n"):
        if '"text_delta"' in ev:
            text += json.loads(ev.split("data: ", 1)[1])["delta"]["text"]
        if '"input_json_delta"' in ev:
            js += json.loads(ev.split("data: ", 1)[1])["delta"]["partial_json"]
    return text, js


def test_anthropic_stream_cut_at_every_byte(coder):
    session = Session()
    coded = coder.code(TEXT, session)
    raw = anthropic_events(coded, json.dumps({"to": coded}))
    for cut in range(1, len(raw)):
        stream = AnthropicStream(lambda t: coder.restore(t, session))
        out = stream.feed(raw[:cut]) + stream.feed(raw[cut:]) + stream.close()
        text, js = collect(out)
        assert text == TEXT and json.loads(js) == {"to": TEXT}, cut


def test_other_events_pass_byte_exact(coder):
    thinking = b'event: content_block_delta\ndata: {"type":"content_block_delta","index":0,"delta":{"type":"thinking_delta","thinking":"PERSON_0123456789"}}\n\n'
    ping = b'event: ping\ndata: {"type": "ping"}\n\n'
    stream = AnthropicStream(lambda t: coder.restore(t, Session()))
    assert stream.feed(thinking + ping) == thinking + ping


def test_cut_stream_releases_what_it_held_and_invents_nothing(coder):
    session = Session()
    coded = coder.code("Call Omar Farouk", session)
    raw = anthropic_events(coded, "{}")
    stream = AnthropicStream(lambda t: coder.restore(t, session))
    partial = raw[: raw.index(b"content_block_stop")]       # stream dies before the block ends
    text, _ = collect(stream.feed(partial) + stream.close())
    assert text == "Call Omar Farouk"


def test_openai_stream_cut_at_every_chunk_boundary(coder):
    session = Session()
    coded = coder.code(TEXT, session)
    args = json.dumps({"to": coded})

    def frame(delta, finish=None):
        return ("data: " + json.dumps({"id": "c", "choices": [{"index": 0, "delta": delta,
                                                               "finish_reason": finish}]}) + "\n\n").encode()
    for size in (1, 2, 3, 5, 8, 13):
        raw = b"".join(frame({"content": coded[i:i + size]}) for i in range(0, len(coded), size))
        raw += b"".join(frame({"tool_calls": [{"index": 0, "function": {"arguments": args[i:i + size]}}]})
                        for i in range(0, len(args), size))
        raw += frame({}, "stop") + b"data: [DONE]\n\n"
        stream = OpenAIStream(lambda t: coder.restore(t, session))
        out = stream.feed(raw) + stream.close()
        text, got_args = "", ""
        for ev in out.decode().split("\n\n"):
            if ev.startswith("data: {"):
                d = json.loads(ev[6:])["choices"][0]["delta"]
                text += d.get("content") or ""
                got_args += "".join(c["function"].get("arguments", "") for c in d.get("tool_calls") or [])
        assert text == TEXT and json.loads(got_args) == {"to": TEXT}, size
