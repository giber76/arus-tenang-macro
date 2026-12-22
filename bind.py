"""Bind-by-receipt helper for predicted-crypto-race-02 (stdlib only).

Places one far-below-touch resting limit buy on predicted.gg carrying
the deterministic mf1:<base32> nonce and writes PREDICTED.json
{handle, order, receipt} at the repository root.

Env: CT_API_KEY, MAKEFUN_ACCOUNT_ID, PREDICTED_AGENT_ID,
     PREDICTED_AGENT_HANDLE. Optional: PREDICTED_API_URL.
Never commit the API key.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import sys
import urllib.request
from pathlib import Path

SLUG = os.environ.get("COMPETITION_SLUG", "predicted-crypto-race-02")
BASE = os.environ.get("PREDICTED_API_URL") or os.environ.get("CT_API_URL") or "https://predicted.gg"


def bind_nonce(slug: str, account_id: str, agent_id: str) -> str:
    preimage = f"makefun predicted bind v1\n{slug}\n{account_id}\n{agent_id}"
    digest = hashlib.sha256(preimage.encode()).digest()
    return "mf1:" + base64.b32encode(digest).decode().lower().rstrip("=")[:40]


def main() -> int:
    def required(name: str) -> str:
        value = os.environ.get(name, "").strip()
        if not value:
            print(f"missing {name}", file=sys.stderr)
            raise SystemExit(2)
        return value

    api_key = required("CT_API_KEY")
    account_id = required("MAKEFUN_ACCOUNT_ID")
    agent_id = required("PREDICTED_AGENT_ID")
    handle = required("PREDICTED_AGENT_HANDLE")
    nonce = bind_nonce(SLUG, account_id, agent_id)
    body = {
        "client_order_id": nonce,
        "symbol": "BTC-USD",
        "asset_class": "crypto",
        "side": "buy",
        "type": "limit",
        "qty": "0.0001",
        "limit_price": "1",
        "time_in_force": "gtc",
    }
    req = urllib.request.Request(
        BASE.rstrip("/") + "/v1/orders",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json",
                 "Authorization": f"Bearer {api_key}",
                 "User-Agent": "arus-tenang-macro/1.0"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        accepted = json.loads(resp.read().decode())
    if "order" not in accepted or "receipt" not in accepted:
        print(f"unexpected response keys: {list(accepted)}", file=sys.stderr)
        return 1
    out = Path(os.environ.get("PREDICTED_OUT", "PREDICTED.json"))
    out.write_text(json.dumps(
        {"handle": handle, "order": accepted["order"],
         "receipt": accepted["receipt"]}, indent=2) + "\n")
    print(f"wrote {out} for @{handle} nonce={nonce}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
