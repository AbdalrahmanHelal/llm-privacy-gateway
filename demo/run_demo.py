"""Send one bilingual message through the gateway to a fake provider and show
what the user sent, what the provider saw, and what came back.

    python demo/run_demo.py               # console
    python demo/run_demo.py --html out.html
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from html import escape
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from demo import fake_llm  # noqa: E402
from gateway import Settings, create_app  # noqa: E402

MESSAGE = ("Please reply to Omar Farouk (omar.farouk@example.com, 0101 234 5678) about the refund to "
           "IBAN EG380019000500000000263180002.\nCopy بأحمد سامي الشريف, national ID 29001010123456, "
           "card 4111 1111 1111 1111.\nInvoice INV-2025-118 for EGP 125,000, order 20250101123456.")
DEMO_KEY = b"demo-key-only-for-this-example-0123456789"


async def run() -> dict:
    names = (ROOT / "demo" / "names.txt").read_text(encoding="utf-8").splitlines()
    gateway = create_app(Settings(key=DEMO_KEY, upstreams={"anthropic": "http://provider", "openai": "http://provider"},
                                  modes={"analyst": "enforce"}, names=names),
                         transport=httpx.ASGITransport(app=fake_llm.app))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=gateway), base_url="http://gateway") as client:
        reply = await client.post("/analyst/anthropic/v1/messages", json={
            "model": "any", "max_tokens": 500, "stream": True,
            "messages": [{"role": "user", "content": MESSAGE}]})
    streamed = "".join(json.loads(ev.split("data: ", 1)[1])["delta"]["text"]
                       for ev in reply.text.split("\n\n") if '"text_delta"' in ev)
    return {"sent": MESSAGE, "provider_saw": fake_llm.received[-1]["body"]["messages"][0]["content"],
            "received": streamed}


def html(result: dict) -> str:
    def panel(title, note, text, cls):
        return (f"<section class='{cls}'><h2>{title}</h2><p class='note'>{note}</p>"
                f"<pre>{escape(text)}</pre></section>")
    import re
    saw = escape(result["provider_saw"])
    saw = re.sub(r"(PERSON|EMAIL|PHONE|NID|IBAN|CARD)_[0-9a-f]{10}", lambda m: f"<mark>{m.group()}</mark>", saw)
    return f"""<!DOCTYPE html><html><head><meta charset='utf-8'><title>llm-privacy-gateway demo</title><style>
body{{font:14px/1.5 'Segoe UI',system-ui,sans-serif;margin:0;padding:26px;color:#1d2433;background:#fff}}
h1{{font-size:19px;margin:0 0 4px}} .sub{{color:#667085;margin:0 0 18px}}
.row{{display:grid;grid-template-columns:1fr 1fr 1fr;gap:14px}}
section{{border:1px solid #e4e7ec;border-radius:12px;padding:14px 16px}}
section.mid{{background:#fbfaf6;border-color:#e9dfc4}}
h2{{font-size:13px;text-transform:uppercase;letter-spacing:.05em;margin:0;color:#475467}}
.note{{color:#667085;font-size:12.5px;margin:2px 0 10px}}
pre{{white-space:pre-wrap;font:13.5px/1.65 'Cascadia Mono',Consolas,monospace;margin:0}}
mark{{background:#e7defe;color:#4b2bb3;border-radius:4px;padding:0 2px}}
.arrow{{text-align:center;color:#98a2b3;font-size:12px;margin-top:10px}}
</style></head><body>
<h1>What leaves, and what comes back</h1>
<p class='sub'>One streamed request through the gateway in enforce mode. The provider here simply repeats the
message, the worst case for privacy.</p>
<div class='row'>
{panel('1 · The agent sends', 'Names, contact details, IDs and bank data in clear text.', result['sent'], 'left')}
<section class='mid'><h2>2 · The provider sees</h2><p class='note'>Every personal value is a stable code. Invoice,
order number and amount stay real.</p><pre>{saw}</pre></section>
{panel('3 · The agent receives', 'Codes restored as the stream arrives, even when a code is split across chunks.', result['received'], 'right')}
</div></body></html>"""


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--html", type=Path)
    args = ap.parse_args()
    result = asyncio.run(run())
    for title, key in (("SENT", "sent"), ("PROVIDER SAW", "provider_saw"), ("RECEIVED", "received")):
        print(f"--- {title} ---\n{result[key]}\n")
    print("round trip exact:", result["received"] == "Noted. " + result["sent"])
    if args.html:
        args.html.write_text(html(result), encoding="utf-8")
        print("wrote", args.html)


if __name__ == "__main__":
    main()
