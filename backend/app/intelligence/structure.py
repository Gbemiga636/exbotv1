"""Market structure from confirmed swing points.

A swing is only marked after `right` bars have printed, so the latest swing
does not depend on future prices.
"""

from __future__ import annotations

import numpy as np
import pandas as pd


def confirmed_swings(df: pd.DataFrame, left: int = 3, right: int = 3) -> tuple[list[int], list[int]]:
    highs = df["high"].to_numpy()
    lows = df["low"].to_numpy()
    swing_highs: list[int] = []
    swing_lows: list[int] = []
    for i in range(left, len(df) - right):
        window_h = highs[i - left : i + right + 1]
        window_l = lows[i - left : i + right + 1]
        if highs[i] == window_h.max() and highs[i] > highs[i - left : i].max() and highs[i] > highs[i + 1 : i + right + 1].max():
            swing_highs.append(i)
        if lows[i] == window_l.min() and lows[i] < lows[i - left : i].min() and lows[i] < lows[i + 1 : i + right + 1].min():
            swing_lows.append(i)
    return swing_highs, swing_lows


def structure_snapshot(df: pd.DataFrame) -> dict:
    if len(df) < 20:
        return {
            "trend": "unknown",
            "swing_high": None,
            "swing_low": None,
            "bos": None,
            "choch": None,
            "notes": ["Not enough bars for confirmed swings"],
        }
    highs, lows = confirmed_swings(df)
    notes: list[str] = []
    last_high = float(df["high"].iloc[highs[-1]]) if highs else None
    prev_high = float(df["high"].iloc[highs[-2]]) if len(highs) >= 2 else None
    last_low = float(df["low"].iloc[lows[-1]]) if lows else None
    prev_low = float(df["low"].iloc[lows[-2]]) if len(lows) >= 2 else None
    close = float(df["close"].iloc[-1])
    trend = "sideways"
    if None not in (last_high, prev_high, last_low, prev_low):
        if last_high > prev_high and last_low > prev_low:
            trend = "up"
            notes.append("Confirmed higher high and higher low")
        elif last_high < prev_high and last_low < prev_low:
            trend = "down"
            notes.append("Confirmed lower high and lower low")
        else:
            notes.append("Swing sequence is mixed")
    bos = None
    choch = None
    if last_high is not None and close > last_high and trend == "up":
        bos = "bullish_break"
        notes.append("Close broke the last confirmed swing high")
    if last_low is not None and close < last_low and trend == "down":
        bos = "bearish_break"
        notes.append("Close broke the last confirmed swing low")
    if last_low is not None and close < last_low and trend == "up":
        choch = "bearish_choch"
        notes.append("Close broke structure against the prior uptrend")
    if last_high is not None and close > last_high and trend == "down":
        choch = "bullish_choch"
        notes.append("Close broke structure against the prior downtrend")
    fib = None
    if last_high is not None and last_low is not None and last_high != last_low:
        span = last_high - last_low
        fib = {
            "0.382": last_high - 0.382 * span,
            "0.5": last_high - 0.5 * span,
            "0.618": last_high - 0.618 * span,
        }
    return {
        "trend": trend,
        "swing_high": last_high,
        "swing_low": last_low,
        "bos": bos,
        "choch": choch,
        "fibonacci": fib,
        "notes": notes,
    }


def support_resistance(df: pd.DataFrame, lookback: int = 120) -> dict:
    window = df.tail(lookback)
    snap = structure_snapshot(window)
    atr_value = float(window["atr_14"].iloc[-1]) if "atr_14" in window.columns and pd.notna(window["atr_14"].iloc[-1]) else None
    highs, lows = confirmed_swings(window)
    resistance = [float(window["high"].iloc[i]) for i in highs[-4:]]
    support = [float(window["low"].iloc[i]) for i in lows[-4:]]
    return {
        "support": support,
        "resistance": resistance,
        "atr": atr_value,
        "nearest_support": snap["swing_low"],
        "nearest_resistance": snap["swing_high"],
        "structure": snap,
    }


def _body(row) -> float:
    return abs(float(row["close"] - row["open"]))


def _range(row) -> float:
    return float(row["high"] - row["low"])


def candle_patterns(df: pd.DataFrame) -> list[str]:
    """Name closed-candle shapes. A name is not a trade."""
    if len(df) < 3:
        return []
    row = df.iloc[-1]
    prev = df.iloc[-2]
    earlier = df.iloc[-3]
    body = _body(row)
    rng = _range(row)
    if rng <= 0:
        return []
    lower = float(min(row["open"], row["close"]) - row["low"])
    upper = float(row["high"] - max(row["open"], row["close"]))
    names: list[str] = []
    if body / rng <= 0.1:
        names.append("doji")
        if lower > body * 2 and upper <= body:
            names.append("dragonfly_doji")
        if upper > body * 2 and lower <= body:
            names.append("gravestone_doji")
    if lower > body * 2 and upper < body and row["close"] >= row["open"]:
        names.append("hammer")
    if upper > body * 2 and lower < body:
        names.append("shooting_star")
    prev_body = _body(prev)
    if row["close"] > row["open"] and prev["close"] < prev["open"] and row["close"] >= prev["open"] and row["open"] <= prev["close"] and body > prev_body:
        names.append("bullish_engulfing")
    if row["close"] < row["open"] and prev["close"] > prev["open"] and row["close"] <= prev["open"] and row["open"] >= prev["close"] and body > prev_body:
        names.append("bearish_engulfing")
    if row["high"] <= prev["high"] and row["low"] >= prev["low"] and _range(prev) > rng:
        names.append("inside_bar")
    if abs(float(row["high"] - prev["high"])) <= rng * 0.15 and row["close"] < row["open"] and prev["close"] > prev["open"]:
        names.append("tweezers_top")
    if abs(float(row["low"] - prev["low"])) <= rng * 0.15 and row["close"] > row["open"] and prev["close"] < prev["open"]:
        names.append("tweezers_bottom")
    mid_first = (float(earlier["open"]) + float(earlier["close"])) / 2
    if earlier["close"] < earlier["open"] and _body(prev) < _body(earlier) * 0.6 and row["close"] > row["open"] and row["close"] > mid_first:
        names.append("morning_star")
    if earlier["close"] > earlier["open"] and _body(prev) < _body(earlier) * 0.6 and row["close"] < row["open"] and row["close"] < mid_first:
        names.append("evening_star")
    return names


def candle_formation(df: pd.DataFrame) -> str | None:
    if len(df) < 2:
        return None
    row = df.iloc[-1]
    prev = df.iloc[-2]
    body = abs(float(row["close"] - row["open"]))
    rng = float(row["high"] - row["low"])
    if rng <= 0:
        return None
    lower_wick = float(min(row["open"], row["close"]) - row["low"])
    upper_wick = float(row["high"] - max(row["open"], row["close"]))
    if lower_wick > body * 2 and upper_wick < body and row["close"] > row["open"]:
        return "hammer"
    if row["close"] > row["open"] and prev["close"] < prev["open"] and row["close"] >= prev["open"] and row["open"] <= prev["close"]:
        return "bullish_engulfing"
    if row["close"] < row["open"] and prev["close"] > prev["open"] and row["close"] <= prev["open"] and row["open"] >= prev["close"]:
        return "bearish_engulfing"
    if upper_wick > body * 2 and lower_wick < body:
        return "shooting_star"
    return None


def fair_value_gap(df: pd.DataFrame) -> dict | None:
    """Three-candle imbalance. The gap uses only closed bars."""
    if len(df) < 3:
        return None
    first = df.iloc[-3]
    third = df.iloc[-1]
    if float(third["low"]) > float(first["high"]):
        return {"side": "bullish", "low": float(first["high"]), "high": float(third["low"])}
    if float(third["high"]) < float(first["low"]):
        return {"side": "bearish", "low": float(third["high"]), "high": float(first["low"])}
    return None


def order_block(df: pd.DataFrame) -> dict | None:
    """Last opposite candle before a displacement close beyond the prior swing."""
    if len(df) < 8:
        return None
    snap = structure_snapshot(df.iloc[:-1])
    row = df.iloc[-1]
    prev = df.iloc[-2]
    atr = float(df["atr_14"].iloc[-1]) if "atr_14" in df.columns and pd.notna(df["atr_14"].iloc[-1]) else abs(float(row["close"] - row["open"]))
    body = abs(float(row["close"] - row["open"]))
    if snap["swing_high"] and float(row["close"]) > float(snap["swing_high"]) and body >= atr and prev["close"] < prev["open"]:
        return {"side": "bullish", "low": float(prev["low"]), "high": float(prev["high"])}
    if snap["swing_low"] and float(row["close"]) < float(snap["swing_low"]) and body >= atr and prev["close"] > prev["open"]:
        return {"side": "bearish", "low": float(prev["low"]), "high": float(prev["high"])}
    return None


def supply_demand(df: pd.DataFrame) -> dict:
    snap = structure_snapshot(df)
    return {
        "demand": snap["swing_low"],
        "supply": snap["swing_high"],
        "trend": snap["trend"],
    }


def range_state(df: pd.DataFrame) -> dict:
    """Consolidation is a tight 20-bar range. Expansion is a wide latest bar."""
    if len(df) < 20:
        return {"state": "unknown", "range": None, "bar_range": None}
    window = df.tail(20)
    span = float(window["high"].max() - window["low"].min())
    bar = float(df["high"].iloc[-1] - df["low"].iloc[-1])
    atr = float(df["atr_14"].iloc[-1]) if "atr_14" in df.columns and pd.notna(df["atr_14"].iloc[-1]) else None
    state = "normal"
    if atr and atr > 0:
        if span <= atr * 3:
            state = "consolidation"
        elif bar >= atr * 1.5:
            state = "expansion"
    return {"state": state, "range": span, "bar_range": bar, "atr": atr}


def structure_features(df: pd.DataFrame) -> dict:
    snap = structure_snapshot(df)
    return {
        **snap,
        "fair_value_gap": fair_value_gap(df),
        "order_block": order_block(df),
        "zones": supply_demand(df),
        "sweep": liquidity_sweep(df),
        "patterns": candle_patterns(df),
        "range": range_state(df),
    }


def liquidity_sweep(df: pd.DataFrame) -> str | None:
    snap = structure_snapshot(df)
    if len(df) < 5:
        return None
    row = df.iloc[-1]
    avg_vol = df["volume"].tail(20).mean()
    if snap["swing_low"] and row["low"] < snap["swing_low"] and row["close"] > snap["swing_low"]:
        if pd.isna(avg_vol) or row["volume"] >= avg_vol:
            return "bullish_sweep"
    if snap["swing_high"] and row["high"] > snap["swing_high"] and row["close"] < snap["swing_high"]:
        if pd.isna(avg_vol) or row["volume"] >= avg_vol:
            return "bearish_sweep"
    return None
