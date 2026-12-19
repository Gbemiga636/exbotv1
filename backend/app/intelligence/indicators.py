"""Technical indicators implemented in-house.

They are features for research and strategy rules. A reading is not evidence
that a trade has a positive expected value.
"""

from __future__ import annotations

import numpy as np
import pandas as pd


def ema(series: pd.Series, period: int) -> pd.Series:
    return series.ewm(span=period, adjust=False).mean()


def rsi(series: pd.Series, period: int = 14) -> pd.Series:
    delta = series.diff()
    gain = delta.clip(lower=0.0)
    loss = (-delta).clip(lower=0.0)
    avg_gain = gain.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
    rs = avg_gain / avg_loss.replace(0, np.nan)
    values = 100 - (100 / (1 + rs))
    values = values.mask((avg_loss == 0) & (avg_gain > 0), 100.0)
    values = values.mask((avg_gain == 0) & (avg_loss > 0), 0.0)
    return values


def atr(df: pd.DataFrame, period: int = 14) -> pd.Series:
    prev_close = df["close"].shift(1)
    tr = pd.concat(
        [
            df["high"] - df["low"],
            (df["high"] - prev_close).abs(),
            (df["low"] - prev_close).abs(),
        ],
        axis=1,
    ).max(axis=1)
    return tr.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()


def adx(df: pd.DataFrame, period: int = 14) -> pd.DataFrame:
    up = df["high"].diff()
    down = -df["low"].diff()
    plus_dm = pd.Series(np.where((up > down) & (up > 0), up, 0.0), index=df.index)
    minus_dm = pd.Series(np.where((down > up) & (down > 0), down, 0.0), index=df.index)
    atr_s = atr(df, period).replace(0, np.nan)
    plus_di = 100 * plus_dm.ewm(alpha=1 / period, min_periods=period, adjust=False).mean() / atr_s
    minus_di = 100 * minus_dm.ewm(alpha=1 / period, min_periods=period, adjust=False).mean() / atr_s
    dx = 100 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, np.nan)
    adx_line = dx.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
    return pd.DataFrame({"adx": adx_line, "plus_di": plus_di, "minus_di": minus_di})


def macd(series: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9) -> pd.DataFrame:
    line = ema(series, fast) - ema(series, slow)
    signal_line = ema(line, signal)
    return pd.DataFrame({"macd": line, "macd_signal": signal_line, "macd_hist": line - signal_line})


def bollinger(series: pd.Series, period: int = 20, stds: float = 2.0) -> pd.DataFrame:
    mid = series.rolling(period).mean()
    deviation = series.rolling(period).std(ddof=0)
    upper = mid + stds * deviation
    lower = mid - stds * deviation
    width = (upper - lower) / mid.replace(0, np.nan)
    return pd.DataFrame({"bb_mid": mid, "bb_upper": upper, "bb_lower": lower, "bb_width": width})


def stochastic_rsi(series: pd.Series, period: int = 14) -> pd.Series:
    values = rsi(series, period)
    lowest = values.rolling(period).min()
    highest = values.rolling(period).max()
    span = (highest - lowest).replace(0, np.nan)
    return 100 * (values - lowest) / span


def rolling_vwap(df: pd.DataFrame, window: int = 48) -> pd.Series:
    typical = (df["high"] + df["low"] + df["close"]) / 3
    volume = df["volume"].clip(lower=0)
    pv = (typical * volume).rolling(window).sum()
    vol = volume.rolling(window).sum().replace(0, np.nan)
    return pv / vol


def volume_profile(df: pd.DataFrame, bins: int = 24, lookback: int = 120) -> dict:
    """Simple price-volume histogram over the recent window."""
    window = df.tail(lookback)
    if window.empty or window["volume"].sum() <= 0:
        return {"poc": None, "bins": []}
    prices = window["close"]
    low = float(window["low"].min())
    high = float(window["high"].max())
    if high <= low:
        return {"poc": float(prices.iloc[-1]), "bins": []}
    edges = np.linspace(low, high, bins + 1)
    indexes = np.clip(np.digitize(prices, edges) - 1, 0, bins - 1)
    volumes = np.zeros(bins)
    for idx, vol in zip(indexes, window["volume"].to_numpy()):
        volumes[int(idx)] += float(vol)
    poc_idx = int(np.argmax(volumes))
    poc = float((edges[poc_idx] + edges[poc_idx + 1]) / 2)
    return {"poc": poc, "bins": volumes.tolist()}


def add_indicators(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    required = {"open", "high", "low", "close", "volume"}
    missing = required - set(out.columns)
    if missing:
        raise ValueError(f"OHLCV frame missing columns: {sorted(missing)}")
    close = out["close"]
    out["ema_9"] = ema(close, 9)
    out["ema_20"] = ema(close, 20)
    out["ema_21"] = ema(close, 21)
    out["ema_50"] = ema(close, 50)
    out["ema_100"] = ema(close, 100)
    out["ema_200"] = ema(close, 200)
    out["sma_20"] = close.rolling(20).mean()
    out["sma_50"] = close.rolling(50).mean()
    out["rsi_14"] = rsi(close, 14)
    macd_df = macd(close)
    out = pd.concat([out, macd_df], axis=1)
    out["atr_14"] = atr(out, 14)
    adx_df = adx(out, 14)
    out["adx_14"] = adx_df["adx"]
    out["plus_di"] = adx_df["plus_di"]
    out["minus_di"] = adx_df["minus_di"]
    bb = bollinger(close)
    out = pd.concat([out, bb], axis=1)
    out["stoch_rsi"] = stochastic_rsi(close, 14)
    out["vwap"] = rolling_vwap(out, 48)
    out["vol_sma_20"] = out["volume"].rolling(20).mean()
    out["roc_10"] = close.pct_change(10)
    out["return_1"] = close.pct_change()
    return out


def drop_forming_candle(df: pd.DataFrame, timeframe: str, now: pd.Timestamp | None = None) -> pd.DataFrame:
    """Remove the candle that has not closed yet so signals use confirmed bars."""
    if df.empty:
        return df
    minutes = {
        "1m": 1,
        "5m": 5,
        "15m": 15,
        "30m": 30,
        "1h": 60,
        "4h": 240,
        "1d": 1440,
        "1w": 10080,
    }.get(timeframe)
    if not isinstance(df.index, pd.DatetimeIndex):
        return df
    now = now or pd.Timestamp.now(tz="UTC")
    if df.index.tz is None:
        index = df.index.tz_localize("UTC")
    else:
        index = df.index.tz_convert("UTC")
    last_open = index[-1]
    if timeframe == "1M":
        if last_open.year == now.year and last_open.month == now.month:
            return df.iloc[:-1]
        return df
    if minutes is None:
        return df
    if last_open + pd.Timedelta(minutes=minutes) > now:
        return df.iloc[:-1]
    return df
