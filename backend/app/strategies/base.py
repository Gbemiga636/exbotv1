"""Shared strategy types.

A strategy may abstain. Abstaining is a valid result.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field

import pandas as pd

from app.intelligence.regime import RegimeSnapshot


@dataclass
class Signal:
    strategy: str
    symbol: str
    side: str
    entry: float
    stop: float
    target: float
    confidence: float
    reasons: list[str] = field(default_factory=list)

    @property
    def reward_risk(self) -> float:
        risk = abs(self.entry - self.stop)
        if risk <= 0:
            return 0.0
        return abs(self.target - self.entry) / risk

    def as_dict(self) -> dict:
        return {
            "strategy": self.strategy,
            "symbol": self.symbol,
            "side": self.side,
            "entry": self.entry,
            "stop": self.stop,
            "target": self.target,
            "confidence": self.confidence,
            "confidence_type": "heuristic",
            "reward_risk": self.reward_risk,
            "reasons": self.reasons,
        }


@dataclass
class Evaluation:
    strategy: str
    signal: Signal | None
    rejection: str | None = None


@dataclass
class MarketContext:
    symbol: str
    timeframe: str
    df: pd.DataFrame
    regime: RegimeSnapshot
    order_book: dict | None = None
    funding_rate: float | None = None
    benchmark_df: pd.DataFrame | None = None
    daily_df: pd.DataFrame | None = None
    allow_short: bool = False


class Strategy(ABC):
    key: str
    name: str
    description: str
    regimes: set[str]
    requires: set[str] = set()

    @abstractmethod
    def evaluate(self, ctx: MarketContext) -> Evaluation:
        raise NotImplementedError

    def exit_reason(self, ctx: MarketContext, side: str, entry: float) -> str | None:
        return None

    def _reject(self, reason: str) -> Evaluation:
        return Evaluation(self.key, None, reason)

    def _signal(self, ctx: MarketContext, side: str, entry: float, stop: float, target: float, confidence: float, reasons: list[str]) -> Evaluation:
        if side == "short" and not ctx.allow_short:
            return self._reject("Short sales are disabled in spot mode")
        if side == "long" and stop >= entry:
            return self._reject("Long stop is not below entry")
        if side == "short" and stop <= entry:
            return self._reject("Short stop is not above entry")
        risk = abs(entry - stop) / entry if entry else 1
        if risk <= 0 or risk > 0.12:
            return self._reject("Stop distance is outside the 0–12% band")
        signal = Signal(
            strategy=self.key,
            symbol=ctx.symbol,
            side=side,
            entry=float(entry),
            stop=float(stop),
            target=float(target),
            confidence=float(max(0.0, min(confidence, 0.9))),
            reasons=reasons,
        )
        if signal.reward_risk < 1.3:
            return self._reject(f"Reward/risk {signal.reward_risk:.2f} is below 1.30")
        return Evaluation(self.key, signal, None)


def last_two(df: pd.DataFrame):
    if len(df) < 2:
        return None
    return df.iloc[-1], df.iloc[-2]
