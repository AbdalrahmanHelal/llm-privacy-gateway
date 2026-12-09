# llm-privacy-gateway

**Personal data leaves as stable codes and comes back as real values. The provider never sees it.**

AI agents send whatever they are working on to an LLM provider: the email they are answering,
tool output, a customer record, a bank detail. This gateway sits between the agents and the
provider. On the way out it replaces names, emails, phone numbers, national IDs, IBANs and
card numbers with codes; on the way back it puts the real values into the answer, including
in streamed answers and tool calls. Agents keep working exactly as before: they only change
their base URL.

![The agent sends real data, the provider sees codes, the agent gets real data back](docs/demo.png)

```mermaid
flowchart LR
    A[Agent] -- "POST /analyst/anthropic/v1/messages<br/>real values" --> G{{Gateway}}
    G -- "detect → code<br/>PERSON_1c44…  PHONE_a108…" --> P[(LLM provider)]
    P -- "answer with codes<br/>(JSON or SSE stream)" --> G
    G -- "restore codes<br/>real values" --> A
    G -. "counts only: kinds and numbers,<br/>never values" .-> L[counts.jsonl]
```

## What it does

**Detects with validation, not just regex.** A false positive scrambles the prompt, so every
detector checks that the value is real:

| Kind | Detection |
|---|---|
| Egyptian national ID | 14 digits **and** a real birth date **and** a valid governorate code; an order number of the same length passes untouched |
| IBAN | mod-97 checksum **and** the country's exact length |
| Payment card | Luhn checksum, 13–19 digits, not all one digit |
| Mobile number | `010…`, `+20 10…`, `0020…`, with spaces or dashes, in Arabic-Indic digits too, all coded as the same number |
| Email | addresses, except `no-reply` style and the agents' own mailboxes |
| People | a name list matched in Arabic and English (below) |

Amounts, invoice and order numbers are deliberately **left real**, so the model can still do
its job.

**Finds names the way they are actually written.** Each listed person is matched by their full
name and by the short forms people use (first two names, first and last, first three), in
either script:

- Arabic is normalised: diacritics and tatweel removed, `أ إ آ` → `ا`, `ة` → `ه`, `ى` → `ي`,
  a leading `ال` dropped, so `إِحْمَدْ سامي الشريف` finds `أحمد سامي الشريف`
- a one-letter prefix (`و ب ل`) is allowed and stays outside the code: `بأحمد سامي` → `بPERSON_…`
- a name glued to digits, common in text extracted from PDFs (`Omar Farouk2025`), is still found
- a name never crosses a comma, newline or table cell, and **a given name on its own is never
  coded**: in Arabic most given names are also everyday words

**Codes are deterministic.** `PERSON_` + the first 10 hex characters of HMAC-SHA256(key, value).
The same person gets the same code in every request, so the model can still tell two mentions
apart, and the provider's prompt cache keeps hitting. Without the key a code cannot be reversed.

**Restores everything that comes back:**

- text, `tool_use.input` and OpenAI tool-call arguments, inside JSON (values are re-escaped)
- **streams**: a code split across two SSE chunks is held back until it is complete, so the
  client never sees half a code; tool-input JSON is buffered until its block ends; every other
  event (thinking, pings, signatures) passes through byte for byte
- a stream cut short releases what it held and invents nothing
- a code the model invented or mangled is left exactly as written and counted as `unknown`

**Two modes per agent**, chosen by the first path segment (`/analyst/…`, `/support-bot/…`):

- `measure` forwards the exact bytes and afterwards counts what it *would* have coded, so
  you can see the impact before switching anything on
- `enforce` codes and restores. A request that cannot be coded is **never sent**: the agent
  gets an error shaped like the provider's own

**Logs counts, never content.** One JSON line per call: agent, route, mode, status, duration,
and how many of each kind were coded, restored or unknown. No values, prompts or answers.

## Try it

No API key needed: the demo runs against a fake provider that repeats your message back, the
worst case for a privacy layer.

```bash
pip install -r requirements.txt
python demo/run_demo.py
```

```
--- PROVIDER SAW ---
Please reply to PERSON_1c4432ffe3 (EMAIL_48cf6a6826, PHONE_a1083197dc) about the refund to IBAN IBAN_36314a3fcf.
Copy بPERSON_1d8a01291a, national ID NID_08b04b3e25, card CARD_88f931e44a.
Invoice INV-2025-118 for EGP 125,000, order 20250101123456.

round trip exact: True
```

Against real providers:

```bash
export GATEWAY_KEY="$(python -c 'import secrets; print(secrets.token_urlsafe(48))')"
export GATEWAY_MODES="default=measure,analyst=enforce" GATEWAY_NAMES=demo/names.txt
export GATEWAY_COUNTS=counts.jsonl GATEWAY_VAULT=vault.jsonl
python -m gateway --port 8787            # listens on 127.0.0.1 only

# point an agent at it, e.g. Claude Code or the Anthropic SDK:
export ANTHROPIC_BASE_URL=http://127.0.0.1:8787/analyst/anthropic
# or the OpenAI SDK:
export OPENAI_BASE_URL=http://127.0.0.1:8787/analyst/openai/v1
```

## Tests, and planted mistakes

```bash
pip install -r requirements-dev.txt
pytest -q                       # 63 tests
python mutation/mutate.py       # 30 planted mistakes
```

The tests cut a streamed answer **at every byte** and require the exact original back, for both
APIs, with tool calls. Measure mode must forward the exact bytes; enforce mode must refuse what
it cannot code without sending it; the counts log must contain no value.

Passing tests only prove something if they would fail on a bug. `mutation/mutate.py` plants
30 realistic bugs one at a time (a checksum made lenient, a guard switched off, the stream
hold-back disabled, measure mode keeping values, fail-open on errors…) and requires the
suite to fail on every one. Its first run caught 22 of 30; the 8 survivors showed exactly
which tests were missing, and they were added. CI runs both.

## Where this comes from

I built and run the production version of this gateway as part of a larger internal agent
platform built by a team of four; the gateway is my component. It sits in front of the agents'
model calls, in measure or enforce mode per agent, with Anthropic and OpenAI behind it. From
that version:

- **496 tests**, and a planted-mistakes harness that catches **182 of 182** planted bugs
- coding adds a **median of 9 ms** per prompt (68 real prompts measured)
- the provider's prompt cache still hits **95–96%**, the same as going direct
- replays of **663** and **622** real calls through the gateway: all succeeded, no code left in
  any answer
- the hard part was names without an NER model: the first single-name rule coded common
  given names 74,580 times on real traffic; the rules that replaced it coded 1,565

**This repository is a clean-room rewrite of the core idea, on invented data.** Not included:
how the name lists are built from an organisation's own records and kept fresh, the rules that
recognise people who are *not* on any list, PDF handling, and deployment hardening. The names in
`demo/names.txt` are invented.

## Layout

```
gateway/
  app.py         HTTP routing, modes, fail-closed refusals, counts log
  coder.py       find → code → restore, per-conversation spellings
  codes.py       HMAC codes, vault, stream hold-back
  detectors.py   email, mobile, national ID, IBAN, card, with validation
  names.py       Arabic/English name trie with normalisation
  providers.py   Anthropic Messages and OpenAI Chat Completions, plain and streamed
  sse.py         server-sent-events framing
demo/            fake provider, invented names, the demo
mutation/        the planted-mistakes harness
tests/           pytest suite
```

## License

MIT
