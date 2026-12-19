"""Layered trade decision.

A pattern name, a regime, or a news headline is not enough. The desk
returns NO TRADE unless trend, location, signal, higher timeframe, and
risk all agree. Probability stays unset until a comparable sample exists.
"""

from __future__ import annotations

import pandas as pd

from app.intelligence.structure import candle_patterns, structure_snapshot


KNOWLEDGE = [
    {
        "id": "trend_level_signal",
        "source": "The Candlestick Trading Bible, trading strategies section",
        "status": "hypothesis",
        "rule": "A setup needs a readable trend, a key level, and a candle signal. A candle by itself is not an order.",
    },
    {
        "id": "pin_with_trend",
        "source": "The Candlestick Trading Bible, pin bar chapter",
        "status": "hypothesis",
        "rule": "A long-wick rejection is considered only with the higher-timeframe direction and near support, resistance, or a 21-period average.",
    },
    {
        "id": "engulfing_with_trend",
        "source": "The Candlestick Trading Bible, engulfing chapter",
        "status": "hypothesis",
        "rule": "An engulfing candle is considered only in a clear trend and at a level. The book also says not to use a moving average in a range.",
    },
    {
        "id": "inside_bar",
        "source": "The Candlestick Trading Bible, inside bar chapter",
        "status": "hypothesis",
        "rule": "An inside bar is indecision. A break of the mother candle is the confirmation, and the book treats a one-bar break that returns inside as a false break.",
    },
    {
        "id": "choppy_stand_aside",
        "source": "The Candlestick Trading Bible, ranging-market chapter",
        "status": "hypothesis",
        "rule": "If support and resistance cannot be identified, the market is treated as choppy and is not traded.",
    },
    {
        "id": "minimum_reward",
        "source": "The Candlestick Trading Bible, money-management chapter",
        "status": "hypothesis",
        "rule": "The book refuses a trade unless the planned profit is at least twice the planned loss, and it says beginners should risk no more than 1 percent.",
    },
    {
        "id": "time_series_momentum",
        "source": "Moskowitz, Ooi, and Pedersen time-series momentum",
        "status": "tested_sample",
        "rule": "Hold only while the trailing 30-day return is positive. The 2022-2026 crypto sample is recorded separately and is not a live proof.",
    },
]


def _near(price: float, level: float | None, tolerance: float) -> bool:
    return level is not None and abs(price - level) <= tolerance


def decide(
    *,
    symbol: str,
    timeframe: str,
    df,
    daily_df=None,
    signal: dict | None,
    news_block: str | None,
    regime: dict,
) -> dict:
    close = float(df["close"].iloc[-1])
    atr = float(df["atr_14"].iloc[-1]) if "atr_14" in df.columns and pd.notna(df["atr_14"].iloc[-1]) else close * 0.02
    structure = structure_snapshot(df)
    patterns = candle_patterns(df)
    daily_trend = structure_snapshot(daily_df)["trend"] if daily_df is not None and len(daily_df) >= 20 else "unknown"
    near_level = _near(close, structure.get("swing_low"), atr) or _near(close, structure.get("swing_high"), atr)
    ema = float(df["ema_21"].iloc[-1]) if "ema_21" in df.columns and pd.notna(df["ema_21"].iloc[-1]) else None
    near_average = _near(close, ema, atr)
    choppy = structure["trend"] == "unknown" or (structure["swing_high"] is None and structure["swing_low"] is None)
    layers = [
        {"name": "environment", "note": f"{regime.get('primary', 'unknown')} market, {regime.get('volatility', 'unknown')} volatility"},
        {"name": "structure", "note": ", ".join(structure["notes"]) or structure["trend"]},
        {"name": "price_action", "note": ", ".join(patterns) if patterns else "No named candle pattern on the last closed bar"},
        {"name": "higher_timeframe", "note": f"Daily structure is {daily_trend}"},
        {"name": "location", "note": "Near a swing or the 21-period average" if near_level or near_average else "Not near a measured level"},
        {"name": "news", "note": news_block or "No blocking headline"},
    ]
    conflicts = []
    support = []
    if choppy:
        conflicts.append("Structure is not clear enough to trade")
    if news_block:
        conflicts.append(news_block)
    if patterns:
        support.append("A named candle shape closed")
    if near_level or near_average:
        support.append("Price is near a measured level")
    decision = "NO TRADE"
    if signal and not news_block and not choppy:
        side = signal["side"]
        aligned = (side == "long" and daily_trend == "up") or (side == "short" and daily_trend == "down")
        reward = float(signal.get("reward_risk") or 0)
        if daily_trend == "unknown":
            conflicts.append("Daily structure is not available, so the higher timeframe cannot confirm")
            decision = "WAIT"
        elif reward < 2:
            conflicts.append(f"Reward/risk {reward:.2f} is below 2")
            decision = "WAIT"
        elif not aligned:
            conflicts.append(f"Daily structure is {daily_trend}, which does not agree with a {side}")
            decision = "WAIT"
        elif not (near_level or near_average or patterns):
            conflicts.append("The signal has no candle pattern or nearby level")
            decision = "WAIT"
        else:
            support.append(f"{signal['strategy']} produced a {side} with reward/risk {reward:.2f}")
            strong = bool(patterns) and (near_level or near_average)
            if side == "long":
                decision = "STRONG BUY" if strong else "BUY"
            else:
                decision = "STRONG SELL" if strong else "SELL"
    elif patterns and not signal:
        decision = "WAIT"
        conflicts.append("A candle shape is present, but no strategy cleared the risk rules")
    return {
        "symbol": symbol,
        "timeframe": timeframe,
        "decision": decision,
        "entry": signal["entry"] if signal and decision in {"BUY", "SELL", "STRONG BUY", "STRONG SELL"} else None,
        "stop_loss": signal["stop"] if signal and decision in {"BUY", "SELL", "STRONG BUY", "STRONG SELL"} else None,
        "take_profit": signal["target"] if signal and decision in {"BUY", "SELL", "STRONG BUY", "STRONG SELL"} else None,
        "reward_risk": signal.get("reward_risk") if signal else None,
        "probability": None,
        "probability_note": "No calibrated probability. A heuristic score is not a chance of profit.",
        "strategy": signal["strategy"] if signal else None,
        "supporting": support,
        "conflicting": conflicts,
        "patterns": patterns,
        "daily_trend": daily_trend,
        "layers": layers,
        "invalidation": "The setup expires when the next candle closes beyond the stop, or when the higher-timeframe structure changes.",
    }


PAPER_ONLY_STRATEGIES = {"confluence_price_action"}


def validation_status(metrics: dict, extra: dict) -> dict:
    """A historical test can make a rule eligible for paper study. It cannot prove live profit."""
    sample = extra.get("out_of_sample") or {}
    trades = int(sample.get("total_trades") or sample.get("trades") or 0)
    total_return = sample.get("total_return")
    overfit = bool((extra.get("overfitting") or {}).get("possible_overfit"))
    if trades < 8 or total_return is None:
        status = "insufficient_sample"
        note = "Out-of-sample trade count is too small to judge the rule."
    elif float(total_return) <= 0 or overfit:
        status = "rejected"
        note = "Out-of-sample result did not stay positive after the in-sample half, or the split looked overfit."
    else:
        status = "paper_only"
        note = "Out-of-sample result stayed positive on this sample. That is not live proof, and live orders stay blocked."
    return {
        "status": status,
        "live_eligible": False,
        "out_of_sample_trades": trades,
        "out_of_sample_return": total_return,
        "full_sample_trades": metrics.get("total_trades"),
        "full_sample_return": metrics.get("total_return"),
        "note": note,
    }
