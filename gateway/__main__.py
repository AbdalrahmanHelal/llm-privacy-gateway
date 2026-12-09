"""Run the gateway from environment settings.

    GATEWAY_KEY=<32+ random characters>        required
    GATEWAY_MODES="default=measure,analyst=enforce"
    GATEWAY_NAMES=names.txt                    one full name per line
    GATEWAY_ALLOW_EMAILS=agent@example.com,...
    GATEWAY_VAULT=vault.jsonl  GATEWAY_COUNTS=counts.jsonl
    UPSTREAM_ANTHROPIC / UPSTREAM_OPENAI       override provider base URLs
    python -m gateway --port 8787              binds to 127.0.0.1 only
"""
import argparse
import os
from pathlib import Path

import uvicorn

from .app import Settings, create_app


def settings_from_env() -> Settings:
    modes = dict(pair.split("=", 1) for pair in os.environ.get("GATEWAY_MODES", "").split(",") if "=" in pair)
    names_file = os.environ.get("GATEWAY_NAMES")
    s = Settings(
        key=os.environ["GATEWAY_KEY"].encode(),
        default_mode=modes.pop("default", "measure"),
        modes=modes,
        names=Path(names_file).read_text(encoding="utf-8").splitlines() if names_file else [],
        allow_emails=frozenset(e.strip().lower() for e in os.environ.get("GATEWAY_ALLOW_EMAILS", "").split(",") if e),
        vault_file=Path(os.environ["GATEWAY_VAULT"]) if os.environ.get("GATEWAY_VAULT") else None,
        counts_file=Path(os.environ["GATEWAY_COUNTS"]) if os.environ.get("GATEWAY_COUNTS") else None,
    )
    for api in ("anthropic", "openai"):
        if os.environ.get(f"UPSTREAM_{api.upper()}"):
            s.upstreams[api] = os.environ[f"UPSTREAM_{api.upper()}"]
    return s


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8787)
    args = ap.parse_args()
    uvicorn.run(create_app(settings_from_env()), host="127.0.0.1", port=args.port)
