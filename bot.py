"""Arus Tenang Macro — live bot for predicted-crypto-race-02 (predicted.gg paper).

Objective: maximise MPPM(gamma=10) over the two UTC-day splits
(2026-12-21, 2026-12-22). Gamma 10 punishes variance and left tails far
more than it rewards raw return, so this bot is deliberately small:

* Long/flat only, BTC/ETH/SOL spot, gross exposure capped at 17% of
  equity (7/5.5/4.5% per symbol), volatility-scaled down when realised
  vol is high. No leverage, no shorts, no liquidation path.
* Signal: 3h/12h EMA trend + 4h momentum on Kraken 15m candles (the
  same venue family predicted.gg marks crypto from), plus a small
  dip sleeve when price is stretched below the 12h EMA and the last
  hour is already turning up.
* Split-aware risk locks (the score is computed per UTC day):
    split return >= +0.20%  -> scale targets to 15% (lock the day)
    split return >= +0.12%  -> scale targets to 40%
    split return <= -0.18%  -> flatten, no new buys that split
    drawdown from split peak >= 0.15% while positive -> scale 25%
  A good first split is therefore not re-risked at full size in the
  second, and a bad split is capped instead of chased.
* Activity floor: until 12 fills are recorded, a minimum ~6% gross
  basket is maintained (in tranches) so the >=10 window-fill gate is
  cleared early, provided the split is not in loss-lock.
* Orders are tranched (<= $900 buys) and every race order is tagged
  client_order_id = mf1.<commit8>.<n> with a persisted, monotonic n
  that is also reconciled against the venue's order list on startup.
* Flatten everything from 2026-12-22T20:30Z, stop at 21:10Z, so the
  deadline reading sees cash, not an open mark.

Secrets come only from the environment (CT_API_KEY); nothing secret is
read from or written to the repository. State lives at BOT_STATE
(default: ./bot-state.json next to wherever the operator runs it).
"""
from __future__ import annotations

import json
import math
import os
import statistics
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

BASE = os.environ.get("PREDICTED_API_URL") or os.environ.get("CT_API_URL") or "https://predicted.gg"
API_KEY = os.environ.get("CT_API_KEY", "")
COMMIT8 = os.environ.get("RACE_COMMIT8", "").lower()
STATE_PATH = Path(os.environ.get("BOT_STATE", "bot-state.json"))
DRY_RUN = os.environ.get("DRY_RUN") == "1"
POLL_SEC = int(os.environ.get("POLL_INTERVAL_SEC", "300"))
RACE_END = datetime(2026, 12, 22, 21, 15, tzinfo=timezone.utc)
FLATTEN_FROM = datetime(2026, 12, 22, 20, 30, tzinfo=timezone.utc)
STOP_AT = datetime(2026, 12, 22, 21, 10, tzinfo=timezone.utc)

# symbol -> (kraken pair, max equity fraction)
UNIVERSE = {
    "BTC-USD": ("XBTUSD", 0.070),
    "ETH-USD": ("ETHUSD", 0.055),
    "SOL-USD": ("SOLUSD", 0.045),
}
MIN_GROSS = 0.06          # activity-floor basket while fills < 12
MIN_FILLS_TARGET = 12
MAX_BUY_TRANCHE = 900.0   # small tranches: deployment itself clears the fill gate
MAX_SELL_TRANCHE = 1500.0
MIN_ORDER_USD = 250.0
REBALANCE_USD = 350.0


def log(msg: str) -> None:
    print(f"[{datetime.now(timezone.utc).isoformat()}] {msg}", flush=True)


def http_json(url: str, *, method: str = "GET", body: dict | None = None,
              auth: bool = False, timeout: int = 25) -> dict:
    headers = {"accept": "application/json", "User-Agent": "arus-tenang-macro/1.0"}
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    if auth:
        headers["Authorization"] = f"Bearer {API_KEY}"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    last_exc: Exception | None = None
    for attempt in range(4):  # venue occasionally drops a connection
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode())
        except Exception as exc:
            last_exc = exc
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"http {method} {url}: {last_exc}")


def api(path: str, **kw) -> dict:
    return http_json(BASE.rstrip("/") + path, auth=True, **kw)


# ---------------------------------------------------------------- signal
def ema(values: list[float], span: int) -> float:
    k = 2.0 / (span + 1)
    out = values[0]
    for v in values[1:]:
        out = v * k + out * (1 - k)
    return out


def clamp(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


def kraken_closes(pair: str) -> list[float]:
    doc = http_json(f"https://api.kraken.com/0/public/OHLC?pair={pair}&interval=15")
    if doc.get("error"):
        raise RuntimeError(f"kraken {pair}: {doc['error']}")
    series = next(v for k, v in doc["result"].items() if k != "last")
    return [float(c[4]) for c in series]


def symbol_target_frac(closes: list[float], cap: float) -> tuple[float, dict]:
    """Target equity fraction for one symbol from 15m closes."""
    price = closes[-1]
    fast = ema(closes[-96:], 12)          # ~3h
    slow = ema(closes[-192:], 48)         # ~12h
    trend = clamp((fast / slow - 1.0) / 0.010, -1.0, 1.0)
    mom4h = clamp((price / closes[-17] - 1.0) / 0.020, -1.0, 1.0)
    score = 0.6 * trend + 0.4 * mom4h
    rets = [math.log(closes[i] / closes[i - 1]) for i in range(len(closes) - 96, len(closes))]
    daily_vol = statistics.pstdev(rets) * math.sqrt(96) if len(rets) > 2 else 0.03
    vol_scale = clamp(0.025 / daily_vol, 0.40, 1.15) if daily_vol > 0 else 1.0
    frac = cap * max(0.0, score - 0.02) * vol_scale  # deadband vs noise
    # Dip sleeve: stretched below slow EMA, last hour turning up.
    stretch = price / slow - 1.0
    mom1h = price / closes[-5] - 1.0
    if frac == 0.0 and stretch < -0.015 and mom1h > 0.0:
        frac = cap * 0.30 * vol_scale
    info = {"price": price, "score": round(score, 3), "trend": round(trend, 3),
            "mom4h": round(mom4h, 3), "daily_vol": round(daily_vol, 4),
            "vol_scale": round(vol_scale, 3), "stretch": round(stretch, 4)}
    return frac, info


# ---------------------------------------------------------------- state
def load_state() -> dict:
    if STATE_PATH.exists():
        return json.loads(STATE_PATH.read_text())
    return {"seq": 0, "splits": {}, "fills_seen": 0}


def save_state(state: dict) -> None:
    tmp = STATE_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2))
    tmp.replace(STATE_PATH)


def reconcile_seq(state: dict) -> None:
    """Never reuse a client_order_id: take max(seq, venue's tagged ids)."""
    try:
        page = api("/v1/orders?limit=200")
        prefix = f"mf1.{COMMIT8}."
        for order in page.get("items", []):
            cid = str(order.get("client_order_id", ""))
            if cid.startswith(prefix):
                try:
                    state["seq"] = max(state["seq"], int(cid[len(prefix):]))
                except ValueError:
                    pass
    except Exception as exc:  # venue hiccup: persisted seq still protects us
        log(f"seq reconcile skipped: {exc}")


# ---------------------------------------------------------------- trading
def place_order(state: dict, symbol: str, side: str,
                notional: float | None = None, qty: float | None = None) -> dict:
    state["seq"] += 1
    cid = f"mf1.{COMMIT8}.{state['seq']}"
    body: dict = {
        "client_order_id": cid,
        "symbol": symbol,
        "asset_class": "crypto",
        "side": side,
        "type": "market",
        "time_in_force": "gtc",
    }
    if notional is not None:
        body["notional"] = f"{notional:.2f}"
    else:
        body["qty"] = f"{qty:.8f}".rstrip("0").rstrip(".")
    if DRY_RUN:
        log(f"DRY {side} {symbol} {body.get('notional') or body.get('qty')} id={cid}")
        save_state(state)
        return {}
    accepted = api("/v1/orders", method="POST", body=body)
    save_state(state)
    order = accepted.get("order", {})
    log(f"{side} {symbol} {body.get('notional') or body.get('qty')} id={cid} "
        f"status={order.get('status')} order={order.get('id')}")
    return accepted


def split_book(state: dict, now: datetime, equity: float) -> dict:
    key = now.strftime("%Y-%m-%d")
    book = state["splits"].setdefault(
        key, {"start_equity": equity, "peak_equity": equity, "loss_locked": False})
    book["peak_equity"] = max(book["peak_equity"], equity)
    return book


def risk_scale(book: dict, equity: float) -> tuple[float, float]:
    """(target scale, split return) from the split-aware locks."""
    start = book["start_equity"]
    split_ret = equity / start - 1.0
    if split_ret <= -0.0018:
        book["loss_locked"] = True
    if book.get("loss_locked"):
        return 0.0, split_ret
    if split_ret >= 0.0020:
        return 0.15, split_ret
    peak_dd = equity / book["peak_equity"] - 1.0
    if split_ret > 0 and peak_dd <= -0.0015:
        return 0.25, split_ret
    if split_ret >= 0.0012:
        return 0.40, split_ret
    return 1.0, split_ret


def tick(state: dict) -> None:
    now = datetime.now(timezone.utc)
    if DRY_RUN and not API_KEY:
        equity, positions, fills = 100_000.0, {}, 0
    else:
        account = api("/v1/account")
        equity = float(account["equity"])
        pos = api("/v1/positions")
        positions = {p["symbol"]: p for p in pos.get("items", [])}
        try:
            fills = len(api("/v1/fills?limit=200").get("items", []))
        except Exception:
            fills = state.get("fills_seen", 0)
    state["fills_seen"] = max(state.get("fills_seen", 0), fills)

    book = split_book(state, now, equity)
    if now.hour == 23 and now.minute >= 50:
        # Pre-seed tomorrow's split start with tonight's closing equity.
        from datetime import timedelta
        nxt = (now + timedelta(days=1)).strftime("%Y-%m-%d")
        state["splits"].setdefault(
            nxt, {"start_equity": equity, "peak_equity": equity,
                  "loss_locked": False})
    scale, split_ret = risk_scale(book, equity)
    flatten = now >= FLATTEN_FROM or equity < 99_700.0
    if flatten:
        scale = 0.0
    log(f"equity={equity:.2f} split_ret={split_ret:+.4%} scale={scale} "
        f"fills={fills} flatten={flatten} positions={list(positions)}")

    targets: dict[str, float] = {}
    prices: dict[str, float] = {}
    for symbol, (pair, cap) in UNIVERSE.items():
        closes = kraken_closes(pair)
        frac, info = symbol_target_frac(closes, cap)
        prices[symbol] = info["price"]
        targets[symbol] = frac * scale
        log(f"{symbol} target={targets[symbol]:.2%} {info}")

    # Activity floor: keep a small basket until the fill gate is cleared.
    gross = sum(targets.values())
    if (fills < MIN_FILLS_TARGET and not flatten and scale > 0
            and gross < MIN_GROSS):
        top_up = MIN_GROSS - gross
        caps = {s: c for s, (_, c) in UNIVERSE.items()}
        cap_sum = sum(caps.values())
        for symbol in UNIVERSE:
            targets[symbol] += top_up * caps[symbol] / cap_sum
        log(f"activity floor: gross {gross:.2%} -> {sum(targets.values()):.2%}")

    for symbol in UNIVERSE:
        held = positions.get(symbol, {})
        held_qty = float(held.get("qty", 0) or 0)
        mark = float(held.get("mark_price") or prices[symbol])
        held_value = held_qty * mark
        target_value = targets[symbol] * equity
        delta = target_value - held_value
        if flatten or scale == 0.0:
            if held_qty > 0:
                place_order(state, symbol, "sell", qty=held_qty)
            continue
        if delta > max(REBALANCE_USD, 0.25 * target_value) and delta > MIN_ORDER_USD:
            place_order(state, symbol, "buy",
                        notional=min(delta, MAX_BUY_TRANCHE))
        elif delta < -REBALANCE_USD and held_qty > 0:
            sell_value = min(-delta, MAX_SELL_TRANCHE, held_value)
            if sell_value >= MIN_ORDER_USD:
                place_order(state, symbol, "sell", qty=sell_value / mark)
    save_state(state)


def main() -> int:
    if not DRY_RUN:
        if not API_KEY:
            print("CT_API_KEY is required", file=sys.stderr)
            return 2
        if len(COMMIT8) != 8:
            print("RACE_COMMIT8 must be the first 8 hex chars of the submitted commit",
                  file=sys.stderr)
            return 2
    state = load_state()
    if API_KEY and not DRY_RUN:
        reconcile_seq(state)
    log(f"starting Arus Tenang Macro commit8={COMMIT8 or 'dry'} seq={state['seq']} "
        f"poll={POLL_SEC}s dry={DRY_RUN}")
    once = os.environ.get("ONCE") == "1"
    while True:
        now = datetime.now(timezone.utc)
        if now >= STOP_AT and not DRY_RUN:
            log("past stop time; exiting")
            return 0
        try:
            tick(state)
        except Exception as exc:
            log(f"tick error: {exc}")
        if once:
            return 0
        time.sleep(POLL_SEC)


if __name__ == "__main__":
    raise SystemExit(main())
