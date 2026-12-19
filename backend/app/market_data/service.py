"""Binance public market data with a short-lived cache.

Prices come from the exchange. If the request fails, callers receive an
error instead of a substitute price.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import datetime, timezone

import httpx
import pandas as pd

BINANCE_REST = "https://api.binance.com"
BINANCE_FAPI = "https://fapi.binance.com"

DEFAULT_SYMBOLS = ["BTC/USDT", "ETH/USDT", "SOL/USDT", "BNB/USDT", "XRP/USDT"]
TIMEFRAMES = {"1m": "1m", "5m": "5m", "15m": "15m", "30m": "30m", "1h": "1h", "4h": "4h", "1d": "1d", "1w": "1w", "1M": "1M"}


class MarketDataError(RuntimeError):
    pass


@dataclass
class Quote:
    symbol: str
    price: float
    bid: float | None
    ask: float | None
    change_pct: float | None
    volume: float | None
    source: str
    ts: float

    @property
    def age_seconds(self) -> float:
        return max(0.0, time.time() - self.ts)

    def as_dict(self) -> dict:
        return {
            "symbol": self.symbol,
            "price": self.price,
            "bid": self.bid,
            "ask": self.ask,
            "change_pct": self.change_pct,
            "volume": self.volume,
            "source": self.source,
            "age_seconds": round(self.age_seconds, 3),
            "as_of": datetime.fromtimestamp(self.ts, timezone.utc).isoformat(),
        }


QUOTES: dict[str, Quote] = {}
STREAM = {"state": "stopped", "error": "", "updated_at": None}
_KLINES: dict[tuple, tuple[float, pd.DataFrame]] = {}
_BOOKS: dict[str, tuple[float, dict]] = {}
_FUNDING: dict[str, tuple[float, float]] = {}


def to_binance(symbol: str) -> str:
    if "/" not in symbol:
        raise MarketDataError("Symbols use the BASE/QUOTE form, for example BTC/USDT")
    base, quote = symbol.split("/", 1)
    if not base.isalnum() or not quote.isalnum():
        raise MarketDataError("Symbol contains unsupported characters")
    return f"{base}{quote}".upper()


def from_binance(symbol: str) -> str:
    if symbol.endswith("USDT"):
        return f"{symbol[:-4]}/USDT"
    return symbol


def _client() -> httpx.Client:
    return httpx.Client(timeout=12.0)


def fetch_tickers(symbols: list[str]) -> list[dict]:
    requested = [s.upper() for s in symbols]
    payload = []
    try:
        with _client() as client:
            for symbol in requested:
                response = client.get(f"{BINANCE_REST}/api/v3/ticker/24hr", params={"symbol": to_binance(symbol)})
                response.raise_for_status()
                payload.append(response.json())
    except Exception as exc:
        raise MarketDataError(f"Binance ticker request failed: {exc}") from exc
    now = time.time()
    rows = []
    for item in payload:
        symbol = from_binance(item["symbol"])
        bid = float(item["bidPrice"]) if item.get("bidPrice") else None
        ask = float(item["askPrice"]) if item.get("askPrice") else None
        quote = Quote(
            symbol=symbol,
            price=float(item["lastPrice"]),
            bid=bid,
            ask=ask,
            change_pct=float(item["priceChangePercent"]),
            volume=float(item["quoteVolume"]),
            source="binance_public_rest",
            ts=now,
        )
        QUOTES[symbol] = quote
        rows.append(quote.as_dict())
    return rows


def update_quote_from_stream(symbol: str, price: float) -> None:
    previous = QUOTES.get(symbol)
    QUOTES[symbol] = Quote(
        symbol=symbol,
        price=price,
        bid=previous.bid if previous else None,
        ask=previous.ask if previous else None,
        change_pct=previous.change_pct if previous else None,
        volume=previous.volume if previous else None,
        source="binance_public_ws",
        ts=time.time(),
    )


def get_quote(symbol: str, max_age: float = 15) -> Quote:
    cached = QUOTES.get(symbol.upper())
    if cached and cached.age_seconds <= max_age:
        return cached
    fetch_tickers([symbol])
    cached = QUOTES.get(symbol.upper())
    if not cached:
        raise MarketDataError(f"No price returned for {symbol}")
    return cached


def fetch_order_book(symbol: str, limit: int = 20) -> dict:
    cached = _BOOKS.get(symbol)
    if cached and time.time() - cached[0] < 3:
        return cached[1]
    try:
        with _client() as client:
            response = client.get(
                f"{BINANCE_REST}/api/v3/depth",
                params={"symbol": to_binance(symbol), "limit": limit},
            )
            response.raise_for_status()
            payload = response.json()
    except Exception as exc:
        raise MarketDataError(f"Order book request failed: {exc}") from exc
    book = {
        "symbol": symbol,
        "bids": [[float(p), float(q)] for p, q in payload.get("bids", [])],
        "asks": [[float(p), float(q)] for p, q in payload.get("asks", [])],
        "source": "binance_public_rest",
        "as_of": datetime.now(timezone.utc).isoformat(),
    }
    _BOOKS[symbol] = (time.time(), book)
    return book


def fetch_funding(symbol: str) -> dict:
    cached = _FUNDING.get(symbol)
    if cached and time.time() - cached[0] < 60:
        return {"symbol": symbol, "funding_rate": cached[1], "source": "binance_usdm_public", "cached": True}
    try:
        with _client() as client:
            response = client.get(f"{BINANCE_FAPI}/fapi/v1/premiumIndex", params={"symbol": to_binance(symbol)})
            response.raise_for_status()
            payload = response.json()
    except Exception as exc:
        raise MarketDataError(f"Funding rate request failed: {exc}") from exc
    rate = float(payload["lastFundingRate"])
    _FUNDING[symbol] = (time.time(), rate)
    return {
        "symbol": symbol,
        "funding_rate": rate,
        "mark_price": float(payload.get("markPrice") or 0),
        "next_funding_time": payload.get("nextFundingTime"),
        "source": "binance_usdm_public",
        "note": "Public perpetual funding for research. Spot execution does not use this rate.",
    }


def fetch_klines(symbol: str, timeframe: str, start: datetime | None = None, end: datetime | None = None, limit: int = 500) -> pd.DataFrame:
    if timeframe not in TIMEFRAMES:
        raise MarketDataError(f"Unsupported timeframe {timeframe}")
    limit = max(50, min(int(limit), 1000))
    cache_key = (symbol, timeframe, None if start else limit, start.isoformat() if start else "", end.isoformat() if end else "")
    cached = _KLINES.get(cache_key)
    if cached and time.time() - cached[0] < 20 and start is None:
        return cached[1].copy()

    rows: list[list] = []
    cursor = int(start.timestamp() * 1000) if start else None
    end_ms = int(end.timestamp() * 1000) if end else None
    try:
        with _client() as client:
            while True:
                params: dict = {"symbol": to_binance(symbol), "interval": TIMEFRAMES[timeframe], "limit": 1000 if start else limit}
                if cursor is not None:
                    params["startTime"] = cursor
                if end_ms is not None:
                    params["endTime"] = end_ms
                response = client.get(f"{BINANCE_REST}/api/v3/klines", params=params)
                response.raise_for_status()
                batch = response.json()
                if not batch:
                    break
                rows.extend(batch)
                if start is None or len(batch) < 1000:
                    break
                cursor = int(batch[-1][0]) + 1
                if end_ms is not None and cursor >= end_ms:
                    break
                if len(rows) >= 2500:
                    break
    except Exception as exc:
        raise MarketDataError(f"Kline request failed: {exc}") from exc

    if not rows:
        raise MarketDataError(f"No candles returned for {symbol} {timeframe}")
    frame = pd.DataFrame(rows, columns=[
        "open_time", "open", "high", "low", "close", "volume",
        "close_time", "quote_volume", "trades", "taker_base", "taker_quote", "ignore",
    ])
    frame["time"] = pd.to_datetime(frame["open_time"], unit="ms", utc=True)
    for column in ("open", "high", "low", "close", "volume"):
        frame[column] = frame[column].astype(float)
    frame = frame.drop_duplicates("time").set_index("time").sort_index()
    frame = frame[["open", "high", "low", "close", "volume"]]
    if len(frame) > 2500:
        frame = frame.iloc[-2500:]
    _KLINES[cache_key] = (time.time(), frame)
    return frame.copy()


def klines_payload(frame: pd.DataFrame) -> list[dict]:
    rows = []
    for ts, row in frame.iterrows():
        rows.append(
            {
                "time": int(pd.Timestamp(ts).timestamp()),
                "open": float(row["open"]),
                "high": float(row["high"]),
                "low": float(row["low"]),
                "close": float(row["close"]),
                "volume": float(row["volume"]),
            }
        )
    return rows
