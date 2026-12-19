"""Rule-based market regime classification.

Regimes describe the recent sample. They are not forecasts.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd


@dataclass
class RegimeSnapshot:
    primary: str
    volatility: str
    tags: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "primary": self.primary,
            "volatility": self.volatility,
            "tags": self.tags,
            "notes": self.notes,
        }


def detect_regime(df: pd.DataFrame) -> RegimeSnapshot:
    if len(df) < 210 or "ema_200" not in df.columns:
        return RegimeSnapshot("unknown", "unknown", notes=["Need at least 210 bars with indicators"])
    row = df.iloc[-1]
    notes: list[str] = []
    tags: list[str] = []
    if pd.isna(row["ema_200"]) or pd.isna(row["ema_50"]) or pd.isna(row["adx_14"]):
        return RegimeSnapshot("unknown", "unknown", notes=["Indicators are still warming up"])

    slope = float(df["ema_50"].iloc[-1] - df["ema_50"].iloc[-6])
    if row["adx_14"] < 18:
        primary = "sideways"
        notes.append("ADX is below 18, so directional trend is weak")
    elif row["ema_50"] > row["ema_200"] and slope > 0:
        primary = "bull"
        notes.append("EMA50 is above EMA200 and the medium average is rising")
    elif row["ema_50"] < row["ema_200"] and slope < 0:
        primary = "bear"
        notes.append("EMA50 is below EMA200 and the medium average is falling")
    else:
        primary = "sideways"
        notes.append("Moving averages disagree with slope, treated as sideways")

    atr_pct = df["atr_14"].tail(200)
    latest_atr = float(row["atr_14"]) if pd.notna(row["atr_14"]) else np.nan
    if pd.isna(latest_atr) or atr_pct.dropna().empty:
        volatility = "unknown"
    else:
        rank = float((atr_pct.dropna() <= latest_atr).mean())
        if rank >= 0.8:
            volatility = "high"
            tags.append("high_volatility")
            notes.append("ATR is in the top quintile of the last 200 bars")
        elif rank <= 0.2:
            volatility = "low"
            tags.append("low_volatility")
            notes.append("ATR is in the bottom quintile of the last 200 bars")
        else:
            volatility = "normal"

    width = df["bb_width"].tail(120).dropna() if "bb_width" in df.columns else pd.Series(dtype=float)
    if len(width) > 20:
        compressed = float(width.iloc[-20:].mean()) < float(width.quantile(0.25))
        expanded = float(width.iloc[-1]) > float(width.iloc[-20:].mean()) * 1.4
        if compressed and expanded:
            tags.append("breakout")
            notes.append("Band width expanded after a compressed period")

    vol = df["volume"].tail(120)
    if len(vol.dropna()) > 20 and pd.notna(row["volume"]):
        rank = float((vol.dropna() <= float(row["volume"])).mean())
        if rank <= 0.15:
            tags.append("illiquid")
            notes.append("Recent volume is in the bottom of the lookback")

    returns = df["return_1"].tail(200).dropna() if "return_1" in df.columns else pd.Series(dtype=float)
    if len(returns) > 30 and pd.notna(row.get("return_1", np.nan)):
        z = (float(row["return_1"]) - float(returns.mean())) / (float(returns.std(ddof=1)) or np.nan)
        if np.isfinite(z) and abs(z) >= 4:
            tags.append("abnormal")
            notes.append("Last return is more than four standard deviations from the recent mean")

    if primary == "bull" and float(row.get("adx_14") or 0) >= 25:
        tags.append("strong_bull")
    if primary == "bear" and float(row.get("adx_14") or 0) >= 25:
        tags.append("strong_bear")
    if "ema_50" in df.columns and len(df) > 6:
        slope = float(df["ema_50"].iloc[-1] - df["ema_50"].iloc[-6])
        if primary == "bull" and slope < 0:
            tags.append("reversal")
            notes.append("Uptrend slope has turned down")
        if primary == "bear" and slope > 0:
            tags.append("reversal")
            notes.append("Downtrend slope has turned up")

    return RegimeSnapshot(primary, volatility, tags, notes)


def strategy_matches_regime(regimes: set[str], snapshot: RegimeSnapshot) -> bool:
    if "any" in regimes:
        return snapshot.primary != "unknown"
    return snapshot.primary in regimes or any(tag in regimes for tag in snapshot.tags)
