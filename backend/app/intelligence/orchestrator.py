"""Rank scanned opportunities and reject weak or conflicting ones.

The orchestrator cannot override the risk engine. A high score is not a
probability of profit, and a missing setup stays a no-trade.
"""

from __future__ import annotations

MAJOR = {"BTC/USDT", "ETH/USDT", "SOL/USDT", "BNB/USDT", "XRP/USDT"}


def _cost_fraction(account) -> float:
    fee = float(account.fee_rate or 0)
    slip = float(account.slippage_bps or 0) / 10_000
    spread = float(account.spread_bps or 0) / 10_000
    return (fee * 2) + slip + spread


def score_opportunity(row: dict, account) -> dict:
    signal = row.get("signal") or {}
    decision = row.get("decision") or {}
    reasons = []
    conflicts = list(decision.get("conflicting") or [])
    if not signal:
        return {"accepted": False, "score": 0.0, "reasons": ["No strategy cleared its own rules"], "conflicts": conflicts}
    if row.get("news_block"):
        reasons.append("A fresh risk headline kept the desk from opening")
    if decision.get("decision") in {"NO TRADE"}:
        reasons.append("Layered decision is NO TRADE")
    reward = float(signal.get("reward_risk") or 0)
    entry = float(signal.get("entry") or 0)
    stop = float(signal.get("stop") or 0)
    risk = abs(entry - stop) / entry if entry else 1
    cost = _cost_fraction(account)
    if risk <= cost:
        reasons.append("Stop distance does not cover estimated fees, spread, and slippage")
    if reward < float(account.min_reward_risk or 1.3):
        reasons.append("Reward/risk is below the account minimum")
    regime = (row.get("regime") or {}).get("primary", "unknown")
    if regime == "unknown":
        reasons.append("Regime is unknown")
    structure = row.get("structure") or {}
    if structure.get("choch") and signal.get("side") == "long" and structure.get("choch") == "bearish_choch":
        conflicts.append("Bearish change of character conflicts with a long")
        reasons.append("Bearish change of character conflicts with a long")
    if structure.get("choch") and signal.get("side") == "short" and structure.get("choch") == "bullish_choch":
        conflicts.append("Bullish change of character conflicts with a short")
        reasons.append("Bullish change of character conflicts with a short")
    tags = (row.get("regime") or {}).get("tags") or []
    if "abnormal" in tags:
        reasons.append("Last return is abnormal, so the setup is skipped")
    base = float(signal.get("score") or signal.get("confidence") or 0)
    if decision.get("decision") in {"BUY", "SELL", "STRONG BUY", "STRONG SELL"}:
        base += 0.05
    expected = None
    downside = None
    if entry and stop:
        expected = round((reward * risk) - cost, 6)
        downside = round(risk + cost, 6)
        if expected <= 0:
            reasons.append("Expected move after costs is not positive")
    accepted = not reasons and decision.get("decision") not in {"NO TRADE"}
    return {
        "accepted": accepted,
        "score": round(base, 4),
        "reasons": reasons or ["Passed cost, reward, and conflict checks"],
        "conflicts": conflicts,
        "cost_fraction": cost,
        "expected_return_after_cost": expected,
        "downside_after_cost": downside,
        "note": "Expected return is the planned reward minus estimated costs. It is not a probability.",
    }


def rank_book(opportunities: list[dict], account, open_symbols: set[str] | None = None) -> list[dict]:
    open_symbols = open_symbols or set()
    ranked = []
    majors_taken = {symbol for symbol in open_symbols if symbol in MAJOR}
    for row in opportunities:
        verdict = score_opportunity(row, account)
        row["orchestrator"] = verdict
        if not verdict["accepted"] or not row.get("signal"):
            continue
        symbol = row.get("symbol")
        if symbol in open_symbols:
            verdict["accepted"] = False
            verdict["reasons"] = ["A position is already open in this symbol"]
            continue
        if symbol in MAJOR and majors_taken and row["signal"].get("side") == "long":
            verdict["accepted"] = False
            verdict["reasons"] = ["A correlated major is already open"]
            continue
        ranked.append(row)
        if symbol in MAJOR:
            majors_taken.add(symbol)
    ranked.sort(key=lambda item: item["orchestrator"]["score"], reverse=True)
    for index, row in enumerate(ranked, start=1):
        row["rank"] = index
    return ranked
