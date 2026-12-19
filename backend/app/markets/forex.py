"""Forex reference data and session clock.

Rates come from the European Central Bank through Frankfurter when the
network is available. They are daily reference rates, not a broker quote
and not a trade signal. Offline tests use a fixed fixture.
"""

from __future__ import annotations

import os
from datetime import datetime, timezone
from decimal import Decimal

import httpx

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
    return {"source": "frankfurter_ecb", "date": payload.get("date"), "pairs": pairs}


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


def quote_pair(symbol: str, rates: dict | None = None) -> dict:
    symbol = symbol.upper()
    if symbol not in PAIRS:
        raise KeyError(symbol)
    rates = rates or reference_rates()
    mid = rates["pairs"][symbol]
    half = spread_pips(symbol) * pip_size(symbol) / Decimal("2")
    bid = mid - half
    ask = mid + half
    from app.strategies.pairs import pair_playbook

    open_sessions = [row["name"] for row in sessions() if row["open"]]
    play = pair_playbook("forex", symbol)
    reason = play["why"]
    if not open_sessions:
        reason = "Major sessions are closed. No order is proposed. " + play["why"]
    return {
        "symbol": symbol,
        "mid": float(mid),
        "bid": float(bid),
        "ask": float(ask),
        "pip_size": float(pip_size(symbol)),
        "spread_pips": float(spread_pips(symbol)),
        "source": rates["source"],
        "as_of": rates["date"],
        "sessions": open_sessions,
        "signal": None,
        "abstain": True,
        "strategy": play["strategy"],
        "why": play["why"],
        "reason": reason,
    }
