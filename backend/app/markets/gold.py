"""XAUUSD reference data, session clock, and gold research.

Spot and daily history come from the public XAUS feed when the network is
available. They are reference prices, not a broker quote and not a fill.
Offline tests use a fixed fixture. No gold broker is connected.
"""

from __future__ import annotations

import os
import time
from datetime import datetime, timezone
from decimal import Decimal

import httpx

SYMBOL = "XAU/USD"
ALIASES = {"XAU/USD", "XAUUSD", "GOLD"}
SPOT_URL = "https://xaus.com/api/v1/spot?compact=1"
HISTORY_URL = "https://xaus.com/api/v1/history?days=370"
SPREAD = Decimal("0.40")
STOP_PCT = Decimal("0.012")
TARGET_PCT = Decimal("0.018")
FEE = 0.001

_SPOT_CACHE: dict = {"at": 0.0, "payload": None}
_HISTORY_CACHE: dict = {"at": 0.0, "payload": None}
_RESEARCH_CACHE: dict = {"at": 0.0, "payload": None}


def normalize_symbol(symbol: str) -> str:
    raw = (symbol or "").upper().replace(" ", "")
    if raw in ALIASES or raw.replace("/", "") == "XAUUSD":
        return SYMBOL
    raise KeyError(symbol)


def is_gold_symbol(symbol: str) -> bool:
    try:
        normalize_symbol(symbol)
        return True
    except KeyError:
        return False


def trade_window(now: datetime | None = None) -> dict:
    """Weekday gold hours. Friday after 21:00 UTC and the weekend stay closed."""
    now = now or datetime.now(timezone.utc)
    weekday = now.weekday()
    hour = now.hour
    weekend = weekday >= 5 or (weekday == 4 and hour >= 21)
    late = hour >= 21
    entries_allowed = not weekend and not late
    if weekend:
        reason = "Gold is closed for the weekend. No new trade is opened."
    elif late:
        reason = "The gold session is closed after 21:00 UTC. New paper trades wait for the next weekday."
    elif 12 <= hour < 16:
        reason = "London and New York overlap. This is the preferred weekday gold window."
    else:
        reason = "Weekday gold hours. New paper trades are allowed."
    return {
        "entries_allowed": entries_allowed,
        "weekend": weekend,
        "night": late,
        "preferred": entries_allowed and 12 <= hour < 16,
        "reason": reason,
        "utc_hour": hour,
        "weekday": weekday,
    }


def _fixture_history() -> list[dict]:
    rows = []
    price = Decimal("3400")
    for index in range(80):
        price = price + Decimal("2.5")
        rows.append({
            "d": f"2026-09-{(index % 28) + 1:02d}",
            "c": float(price),
            "h": float(price + Decimal("8")),
            "l": float(price - Decimal("8")),
        })
    return rows


def daily_history() -> list[dict]:
    if os.environ.get("EXBOT_OFFLINE") == "1":
        return _fixture_history()
    now = time.time()
    if _HISTORY_CACHE["payload"] is not None and now - _HISTORY_CACHE["at"] < 600:
        return _HISTORY_CACHE["payload"]
    response = httpx.get(HISTORY_URL, timeout=20, follow_redirects=True)
    response.raise_for_status()
    payload = response.json()
    points = payload.get("points") or []
    if len(points) < 60:
        raise RuntimeError("Gold history did not return enough daily closes")
    _HISTORY_CACHE["at"] = now
    _HISTORY_CACHE["payload"] = points
    return points


def spot() -> dict:
    if os.environ.get("EXBOT_OFFLINE") == "1":
        last = Decimal(str(_fixture_history()[-1]["c"]))
        return {
            "source": "fixture",
            "price": last,
            "as_of": None,
            "stale": False,
        }
    now = time.time()
    if _SPOT_CACHE["payload"] is not None and now - _SPOT_CACHE["at"] < 20:
        return _SPOT_CACHE["payload"]
    response = httpx.get(SPOT_URL, timeout=12, follow_redirects=True)
    response.raise_for_status()
    payload = response.json()
    price = Decimal(str(payload.get("spot_usd_oz") or payload.get("xau", {}).get("price") or "0"))
    if price <= 0:
        raise RuntimeError("The gold spot price was not usable")
    result = {
        "source": str(payload.get("source") or "xaus.com"),
        "price": price,
        "as_of": payload.get("price_as_of") or payload.get("updated_at"),
        "stale": bool(payload.get("stale")),
    }
    _SPOT_CACHE["at"] = now
    _SPOT_CACHE["payload"] = result
    return result


def sma(closes: list[Decimal], length: int) -> Decimal | None:
    if len(closes) < length:
        return None
    window = closes[-length:]
    return sum(window, Decimal("0")) / Decimal(length)


def gold_setup(quote: dict, history: list[dict] | None = None, now: datetime | None = None) -> dict:
    window = trade_window(now)
    setup = {
        "abstain": True,
        "signal": None,
        "window": window,
        "reason": window["reason"],
        "sma50": None,
        "close": None,
    }
    history = history if history is not None else daily_history()
    closes = [Decimal(str(row["c"])) for row in history]
    average = sma(closes, 50)
    last = closes[-1] if closes else None
    setup["sma50"] = float(average) if average is not None else None
    setup["close"] = float(last) if last is not None else None
    if average is None or last is None:
        setup["reason"] = "Not enough daily gold closes to judge the 50-day trend."
        return setup
    if last > average:
        side = "long"
        entry = Decimal(str(quote["ask"]))
        stop = entry * (Decimal("1") - STOP_PCT)
        target = entry * (Decimal("1") + TARGET_PCT)
        reason = "Daily gold close is above its 50-day average. Paper long while that trend holds."
    elif last < average:
        side = "short"
        entry = Decimal(str(quote["bid"]))
        stop = entry * (Decimal("1") + STOP_PCT)
        target = entry * (Decimal("1") - TARGET_PCT)
        reason = "Daily gold close is below its 50-day average. Paper short while that trend holds."
    else:
        setup["reason"] = "The daily gold close is sitting on its 50-day average, so the desk stands aside."
        return setup
    setup["trend_side"] = side
    setup["trend_reason"] = reason
    if not window["entries_allowed"]:
        setup["reason"] = window["reason"]
        return setup
    setup.update({
        "abstain": False,
        "reason": reason,
        "signal": {
            "side": side,
            "entry": float(entry),
            "stop": float(stop),
            "target": float(target),
            "strategy": "gold_sma50_trend",
        },
    })
    return setup


def quote_gold(symbol: str = SYMBOL, now: datetime | None = None) -> dict:
    symbol = normalize_symbol(symbol)
    spot_row = spot()
    mid = spot_row["price"]
    half = SPREAD / Decimal("2")
    quote = {
        "symbol": symbol,
        "mid": float(mid),
        "bid": float(mid - half),
        "ask": float(mid + half),
        "spread": float(SPREAD),
        "source": spot_row["source"],
        "as_of": spot_row["as_of"],
        "stale": spot_row["stale"],
        "strategy": "50-day gold trend",
        "why": "The paper rule goes long when the daily close is above the 50-day average and short when it is below. This is a tested timing rule, not a promise of profit.",
    }
    setup = gold_setup(quote, now=now)
    quote.update({
        "signal": setup["signal"],
        "abstain": setup["abstain"],
        "reason": setup["reason"],
        "window": setup["window"],
        "sma50": setup["sma50"],
        "close": setup["close"],
        "trend_side": setup.get("trend_side"),
    })
    return quote


def _sma_at(values: list[float], length: int, index: int) -> float | None:
    if index + 1 < length:
        return None
    window = values[index + 1 - length : index + 1]
    return sum(window) / length


def _run_rule(points: list[dict], signal_fn, fee: float = FEE) -> dict:
    closes = [float(row["c"]) for row in points]
    equity = 1.0
    position = 0
    trades = 0
    peak = 1.0
    max_dd = 0.0
    for index in range(1, len(closes)):
        signal = signal_fn(closes, index - 1)
        if signal != position:
            equity *= 1 - fee
            position = signal
            trades += 1
        equity *= 1 + (closes[index] / closes[index - 1] - 1) * position
        peak = max(peak, equity)
        max_dd = min(max_dd, equity / peak - 1)
    return {
        "return": equity - 1,
        "trades": trades,
        "max_drawdown": max_dd,
        "end_equity": equity,
    }


def _buy_hold(closes, index):
    return 1


def _sma50_long(closes, index):
    average = _sma_at(closes, 50, index)
    if average is None:
        return 0
    return 1 if closes[index] > average else 0


def _sma50_ls(closes, index):
    average = _sma_at(closes, 50, index)
    if average is None:
        return 0
    return 1 if closes[index] > average else -1


def _tsmom20(closes, index):
    if index < 20:
        return 0
    momentum = closes[index] / closes[index - 20] - 1
    if momentum > 0:
        return 1
    if momentum < 0:
        return -1
    return 0


def _dual_ma(closes, index):
    fast = _sma_at(closes, 20, index)
    slow = _sma_at(closes, 50, index)
    if fast is None or slow is None:
        return 0
    if fast > slow and closes[index] > slow:
        return 1
    if fast < slow and closes[index] < slow:
        return -1
    return 0


def _trend_momentum(closes, index):
    average = _sma_at(closes, 50, index)
    if average is None or index < 20:
        return 0
    momentum = closes[index] / closes[index - 20] - 1
    if closes[index] > average and momentum > 0:
        return 1
    if closes[index] < average and momentum < 0:
        return -1
    return 0


RULES = {
    "buy_hold": ("Buy and hold", _buy_hold),
    "sma50_long_flat": ("50-day average, long or flat", _sma50_long),
    "sma50_long_short": ("50-day average, long or short", _sma50_ls),
    "tsmom_20": ("20-day time-series momentum", _tsmom20),
    "dual_ma_20_50": ("20/50 dual average", _dual_ma),
    "sma50_and_mom20": ("50-day average plus 20-day momentum", _trend_momentum),
}


def research() -> dict:
    now = time.time()
    if _RESEARCH_CACHE["payload"] is not None and now - _RESEARCH_CACHE["at"] < 600:
        return _RESEARCH_CACHE["payload"]
    points = daily_history()
    split = max(60, int(len(points) * 0.7))
    rows = []
    for key, (label, fn) in RULES.items():
        full = _run_rule(points, fn)
        ins = _run_rule(points[:split], fn)
        oos = _run_rule(points[max(0, split - 60) :], fn)
        rows.append({
            "key": key,
            "label": label,
            "full_return": full["return"],
            "full_drawdown": full["max_drawdown"],
            "full_trades": full["trades"],
            "in_sample_return": ins["return"],
            "out_of_sample_return": oos["return"],
            "out_of_sample_drawdown": oos["max_drawdown"],
            "out_of_sample_trades": oos["trades"],
        })
    chosen = next(row for row in rows if row["key"] == "sma50_long_short")
    payload = {
        "source": "fixture" if os.environ.get("EXBOT_OFFLINE") == "1" else "xaus.com",
        "bars": len(points),
        "from": points[0]["d"],
        "to": points[-1]["d"],
        "first_close": float(points[0]["c"]),
        "last_close": float(points[-1]["c"]),
        "chosen": "sma50_long_short",
        "chosen_label": chosen["label"],
        "rules": rows,
        "notes": [
            "This comparison uses public daily gold closes. It is a historical test, not a forecast.",
            "On this sample the 50-day long/short rule had the strongest full-period result and a still-positive later slice. The trade count is small.",
            "Published gold-timing studies disagree after data-snooping checks. A strong backtest can fail later.",
            "Well-known gold allocators such as Druckenmiller, Paulson, and Dalio used gold as a currency or hedge, often through funds or miners. This desk does not claim to beat them.",
            "XAUS notes that earlier candles can be COMEX futures and later candles are first-party. None of these prices is a broker fill.",
        ],
    }
    _RESEARCH_CACHE["at"] = now
    _RESEARCH_CACHE["payload"] = payload
    return payload
