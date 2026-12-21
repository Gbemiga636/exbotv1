"""Forex reference data and session clock.

Rates come from the European Central Bank through Frankfurter when the
network is available. They are daily reference rates, not a broker quote
and not a trade signal. Offline tests use a fixed fixture.
"""

from __future__ import annotations

import os
import time
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import httpx

_RATE_CACHE: dict = {"at": 0.0, "payload": None}
_HISTORY_CACHE: dict = {"at": 0.0, "payload": None}

PAIRS = (
    "EUR/USD",
    "GBP/USD",
    "USD/JPY",
    "AUD/USD",
    "USD/CHF",
    "USD/CAD",
    "NZD/USD",
    "EUR/GBP",
    "EUR/JPY",
    "GBP/JPY",
)

MAJORS = {"EUR/USD", "GBP/USD", "USD/JPY", "AUD/USD", "USD/CHF", "USD/CAD", "NZD/USD"}


def pip_size(symbol: str) -> Decimal:
    return Decimal("0.01") if symbol.endswith("JPY") else Decimal("0.0001")


def usd_notional(symbol: str, quantity: Decimal, price: Decimal, rates: dict | None = None) -> Decimal:
    """Dollar value of a Forex quantity. USD-base pairs lock the USD amount, not quantity times the quote."""
    symbol = symbol.upper()
    quantity = Decimal(str(quantity))
    price = Decimal(str(price))
    if "/" not in symbol or price <= 0:
        return quantity * price
    base, quote = symbol.split("/", 1)
    if quote == "USD":
        return quantity * price
    if base == "USD":
        return quantity
    rates = rates or reference_rates()
    usd_per_base = rates["pairs"].get(f"{base}/USD")
    if usd_per_base:
        return quantity * usd_per_base
    return quantity * price


def usd_pnl(symbol: str, side: str, entry: Decimal, exit_price: Decimal, quantity: Decimal, rates: dict | None = None) -> Decimal:
    """Convert a Forex price move into dollars."""
    symbol = symbol.upper()
    quantity = Decimal(str(quantity))
    entry = Decimal(str(entry))
    exit_price = Decimal(str(exit_price))
    move = (exit_price - entry) if side == "long" else (entry - exit_price)
    if "/" not in symbol:
        return move * quantity
    base, quote = symbol.split("/", 1)
    quote_pnl = move * quantity
    if quote == "USD":
        return quote_pnl
    if base == "USD":
        return quote_pnl / exit_price if exit_price else quote_pnl
    rates = rates or reference_rates()
    usd_per_quote = rates["pairs"].get(f"{quote}/USD")
    if usd_per_quote:
        return quote_pnl * usd_per_quote
    if quote == "JPY":
        usdjpy = rates["pairs"].get("USD/JPY")
        if usdjpy:
            return quote_pnl / usdjpy
    return quote_pnl


def spread_pips(symbol: str) -> Decimal:
    return Decimal("1.2") if symbol in MAJORS else Decimal("2.5")


def sessions(now: datetime | None = None) -> list[dict]:
    now = now or datetime.now(timezone.utc)
    hour = now.hour
    windows = (
        ("Tokyo", 0, 9),
        ("London", 7, 16),
        ("New York", 12, 21),
    )
    rows = []
    for name, start, end in windows:
        open_now = start <= hour < end
        rows.append({"name": name, "open": open_now, "utc": f"{start:02d}:00-{end:02d}:00"})
    return rows


def trade_window(now: datetime | None = None) -> dict:
    """Weekday London-through-New York hours. Weekends and the 21:00-07:00 UTC night stay closed."""
    now = now or datetime.now(timezone.utc)
    weekday = now.weekday()
    hour = now.hour
    weekend = weekday >= 5 or (weekday == 4 and hour >= 21)
    night = hour >= 21 or hour < 7
    entries_allowed = not weekend and not night
    if weekend:
        reason = "Forex is closed for the weekend. No new trade is opened."
    elif night:
        reason = "Night hours are closed. New Forex trades wait for London open at 07:00 UTC."
    elif 12 <= hour < 16:
        reason = "London and New York overlap. This is the preferred weekday window."
    else:
        reason = "Weekday London or New York hours. New paper trades are allowed."
    return {
        "entries_allowed": entries_allowed,
        "weekend": weekend,
        "night": night,
        "preferred": entries_allowed and 12 <= hour < 16,
        "reason": reason,
        "utc_hour": hour,
        "weekday": weekday,
    }


def daily_history(symbol: str) -> list[Decimal]:
    """Daily reference closes for a simple trend check. These are not broker candles."""
    symbol = symbol.upper()
    if symbol not in PAIRS:
        raise KeyError(symbol)
    if os.environ.get("EXBOT_OFFLINE") == "1":
        base = reference_rates()["pairs"][symbol]
        # A gentle rise so offline tests can form a long hypothesis on a weekday.
        return [base * (Decimal("0.985") + Decimal(index) * Decimal("0.0015")) for index in range(12)]
    table = _history_table()
    return [row[symbol] for row in table]


def _history_table() -> list[dict]:
    now = time.time()
    if _HISTORY_CACHE["payload"] is not None and now - _HISTORY_CACHE["at"] < 600:
        return _HISTORY_CACHE["payload"]
    end = datetime.now(timezone.utc).date()
    start = end - timedelta(days=28)
    response = httpx.get(
        f"https://api.frankfurter.dev/v1/{start.isoformat()}..{end.isoformat()}",
        params={"from": "USD", "to": "EUR,GBP,JPY,AUD,CHF,CAD,NZD"},
        timeout=12,
        follow_redirects=True,
    )
    response.raise_for_status()
    payload = response.json()
    rows = []
    for day in sorted(payload.get("rates", {})):
        rates = payload["rates"][day]
        per_usd = {key: Decimal(str(value)) for key, value in rates.items()}
        usd_per = {key: Decimal("1") / value for key, value in per_usd.items()}
        rows.append({
            "EUR/USD": usd_per["EUR"],
            "GBP/USD": usd_per["GBP"],
            "USD/JPY": per_usd["JPY"],
            "AUD/USD": usd_per["AUD"],
            "USD/CHF": per_usd["CHF"],
            "USD/CAD": per_usd["CAD"],
            "NZD/USD": usd_per["NZD"],
            "EUR/GBP": per_usd["GBP"] / per_usd["EUR"],
            "EUR/JPY": per_usd["JPY"] / per_usd["EUR"],
            "GBP/JPY": per_usd["JPY"] / per_usd["GBP"],
        })
    _HISTORY_CACHE["at"] = now
    _HISTORY_CACHE["payload"] = rows
    return rows


def pair_setup(symbol: str, quote: dict, history: list[Decimal] | None = None, now: datetime | None = None) -> dict:
    window = trade_window(now)
    pip = pip_size(symbol)
    setup = {
        "abstain": True,
        "signal": None,
        "window": window,
        "reason": window["reason"],
    }
    if not window["entries_allowed"]:
        return setup
    history = history if history is not None else daily_history(symbol)
    if len(history) < 10:
        setup["reason"] = "Not enough daily reference closes to judge a trend."
        return setup
    last = history[-1]
    prev = history[-2]
    average = sum(history[-10:], Decimal("0")) / Decimal("10")
    if last > average and last > prev:
        entry = Decimal(str(quote["ask"]))
        stop = entry - (Decimal("20") * pip)
        target = entry + (Decimal("30") * pip)
        setup.update({
            "abstain": False,
            "reason": "Daily reference close is above its 10-day average and rose from the prior day. Paper long only.",
            "signal": {"side": "long", "entry": float(entry), "stop": float(stop), "target": float(target), "strategy": "forex_session_trend"},
        })
        return setup
    if last < average and last < prev:
        entry = Decimal(str(quote["bid"]))
        stop = entry + (Decimal("20") * pip)
        target = entry - (Decimal("30") * pip)
        setup.update({
            "abstain": False,
            "reason": "Daily reference close is below its 10-day average and fell from the prior day. Paper short only.",
            "signal": {"side": "short", "entry": float(entry), "stop": float(stop), "target": float(target), "strategy": "forex_session_trend"},
        })
        return setup
    setup["reason"] = "The daily reference trend is mixed, so this pair stands aside."
    return setup


def reference_rates() -> dict:
    if os.environ.get("EXBOT_OFFLINE") == "1":
        return {
            "source": "fixture",
            "date": None,
            "pairs": {
                "EUR/USD": Decimal("1.0800"),
                "GBP/USD": Decimal("1.2700"),
                "USD/JPY": Decimal("155.00"),
                "AUD/USD": Decimal("0.6500"),
                "USD/CHF": Decimal("0.8800"),
                "USD/CAD": Decimal("1.3600"),
                "NZD/USD": Decimal("0.5800"),
                "EUR/GBP": Decimal("0.8504"),
                "EUR/JPY": Decimal("167.40"),
                "GBP/JPY": Decimal("196.85"),
            },
        }
    now = time.time()
    if _RATE_CACHE["payload"] is not None and now - _RATE_CACHE["at"] < 60:
        return _RATE_CACHE["payload"]
    response = httpx.get(
        "https://api.frankfurter.dev/v1/latest",
        params={"from": "USD", "to": "EUR,GBP,JPY,AUD,CHF,CAD,NZD"},
        timeout=12,
        follow_redirects=True,
    )
    response.raise_for_status()
    payload = response.json()
    per_usd = {key: Decimal(str(value)) for key, value in payload["rates"].items()}
    usd_per = {key: Decimal("1") / value for key, value in per_usd.items()}
    pairs = {
        "EUR/USD": usd_per["EUR"],
        "GBP/USD": usd_per["GBP"],
        "USD/JPY": per_usd["JPY"],
        "AUD/USD": usd_per["AUD"],
        "USD/CHF": per_usd["CHF"],
        "USD/CAD": per_usd["CAD"],
        "NZD/USD": usd_per["NZD"],
        "EUR/GBP": per_usd["GBP"] / per_usd["EUR"],
        "EUR/JPY": per_usd["JPY"] / per_usd["EUR"],
        "GBP/JPY": per_usd["JPY"] / per_usd["GBP"],
    }
    result = {"source": "frankfurter_ecb", "date": payload.get("date"), "pairs": pairs}
    _RATE_CACHE["at"] = now
    _RATE_CACHE["payload"] = result
    return result


def usd_ngn() -> dict:
    """USD to naira reference rate. This is not a broker quote."""
    if os.environ.get("EXBOT_OFFLINE") == "1":
        return {"source": "fixture", "date": None, "base": "USD", "quote": "NGN", "rate": Decimal("1400")}
    response = httpx.get("https://api.frankfurter.dev/v2/rate/usd/ngn", timeout=12, follow_redirects=True)
    response.raise_for_status()
    payload = response.json()
    rate = Decimal(str(payload["rate"]))
    if rate <= 0:
        raise RuntimeError("The USD to naira rate was not usable")
    return {"source": "frankfurter", "date": payload.get("date"), "base": "USD", "quote": "NGN", "rate": rate}


def quote_pair(symbol: str, rates: dict | None = None, now: datetime | None = None) -> dict:
    symbol = symbol.upper()
    if symbol not in PAIRS:
        raise KeyError(symbol)
    rates = rates or reference_rates()
    mid = rates["pairs"][symbol]
    half = spread_pips(symbol) * pip_size(symbol) / Decimal("2")
    bid = mid - half
    ask = mid + half
    from app.strategies.pairs import pair_playbook

    open_sessions = [row["name"] for row in sessions(now) if row["open"]]
    play = pair_playbook("forex", symbol)
    quote = {
        "symbol": symbol,
        "mid": float(mid),
        "bid": float(bid),
        "ask": float(ask),
        "pip_size": float(pip_size(symbol)),
        "spread_pips": float(spread_pips(symbol)),
        "source": rates["source"],
        "as_of": rates["date"],
        "sessions": open_sessions,
        "strategy": play["strategy"],
        "why": play["why"],
    }
    setup = pair_setup(symbol, quote, now=now)
    quote.update({
        "signal": setup["signal"],
        "abstain": setup["abstain"],
        "reason": setup["reason"] if setup["abstain"] else setup["reason"],
        "window": setup["window"],
    })
    return quote
