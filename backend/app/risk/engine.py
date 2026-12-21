"""Deterministic risk checks.

The engine can only reject or size a proposed order. It never creates one
to "recover" a loss, and it never increases risk because a strategy has won.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal

from app.money import D, ZERO, q

MAJOR_BETA = {
    "BTC/USDT",
    "ETH/USDT",
    "SOL/USDT",
    "BNB/USDT",
    "XRP/USDT",
    "DOGE/USDT",
    "ADA/USDT",
    "AVAX/USDT",
    "LINK/USDT",
}


@dataclass
class RiskDecision:
    approved: bool
    reasons: list[str] = field(default_factory=list)
    quantity: Decimal = ZERO
    notional: Decimal = ZERO


def _positions_exposure(positions: list[dict]) -> tuple[Decimal, Decimal, Decimal]:
    gross = ZERO
    beta = ZERO
    for pos in positions:
        notional = D(pos.get("notional") if pos.get("notional") is not None else D(pos["quantity"]) * D(pos["mark"]))
        gross += abs(notional)
        if pos["symbol"] in MAJOR_BETA:
            beta += abs(notional)
    return gross, beta, gross


def evaluate_order(
    *,
    account,
    symbol: str,
    side: str,
    entry: Decimal,
    stop: Decimal,
    target: Decimal | None,
    requested_qty: Decimal | None,
    equity: Decimal,
    marks_age_seconds: float | None,
    open_positions: list[dict],
    quote_required: bool = True,
    allow_live_server: bool = False,
    consecutive_losses: int = 0,
    now: datetime | None = None,
) -> RiskDecision:
    reasons: list[str] = []
    now = now or datetime.now(timezone.utc)

    if account.kill_switch:
        return RiskDecision(False, ["Kill switch is active"])
    if account.trading_locked:
        return RiskDecision(False, [account.lock_reason or "Trading is locked"])
    if consecutive_losses >= 3:
        return RiskDecision(False, ["Three consecutive losses. New entries are paused until a later review."])
    if account.environment == "live":
        if not allow_live_server:
            return RiskDecision(False, ["Live trading is disabled on this server (EXBOT_ALLOW_LIVE is not true)"])
        if not account.live_authorized:
            return RiskDecision(False, ["Live trading has not been explicitly authorized"])
        if not account.risk_configured:
            return RiskDecision(False, ["Save an explicit risk configuration before live trading"])
    if account.environment == "demo" and not account.exchange:
        return RiskDecision(False, ["Demo account has no exchange selected"])
    if side == "short" and not account.allow_short:
        return RiskDecision(False, ["Short sales are disabled. Spot mode is long-only."])
    if account.allow_short and account.environment != "simulated":
        return RiskDecision(False, ["Short sales are only available inside the simulator"])
    if D(account.max_leverage) > Decimal("1") and account.environment != "simulated":
        return RiskDecision(False, ["Leverage above 1 is rejected outside the simulator, and the simulator default is 1"])

    if quote_required and (marks_age_seconds is None or marks_age_seconds > 20):
        return RiskDecision(False, ["Price is missing or older than 20 seconds"])
    if entry <= 0 or stop <= 0:
        return RiskDecision(False, ["Entry and stop must be positive"])
    if side == "long" and stop >= entry:
        return RiskDecision(False, ["A long order needs a stop below the entry"])
    if side == "short" and stop <= entry:
        return RiskDecision(False, ["A short order needs a stop above the entry"])

    if any(p["symbol"] == symbol and p["status"] == "open" for p in open_positions):
        return RiskDecision(False, ["A position is already open in this symbol. Averaging down is disabled."])
    if sum(1 for p in open_positions if p["status"] == "open") >= int(account.max_open_positions):
        return RiskDecision(False, ["Maximum number of open positions has been reached"])

    if target is not None and target > 0:
        risk = abs(entry - stop)
        reward = abs(target - entry)
        if risk <= 0 or reward / risk < D(account.min_reward_risk):
            return RiskDecision(False, [f"Reward/risk is below the minimum of {account.min_reward_risk}"])

    peak = D(account.equity_peak)
    if peak > 0:
        drawdown = (peak - equity) / peak
        if drawdown >= D(account.max_drawdown_pct):
            return RiskDecision(False, [f"Drawdown {drawdown:.2%} has reached the {_pct(account.max_drawdown_pct)} limit"])

    day_start = D(account.day_start_equity)
    if day_start > 0:
        daily_loss = (day_start - equity) / day_start
        if daily_loss >= D(account.max_daily_loss_pct):
            return RiskDecision(False, [f"Daily loss {daily_loss:.2%} has reached the {_pct(account.max_daily_loss_pct)} limit"])

    risk_budget = equity * D(account.risk_per_trade)
    per_unit = _unit_risk(symbol, entry, stop)
    qty = risk_budget / per_unit if per_unit > 0 else ZERO
    max_notional = equity * D(account.max_position_pct)
    unit_notional = _unit_notional(symbol, entry)
    if unit_notional > 0:
        qty = min(qty, max_notional / unit_notional)
    if requested_qty is not None:
        if requested_qty <= 0:
            return RiskDecision(False, ["Quantity must be positive"])
        if requested_qty > qty * Decimal("1.001"):
            return RiskDecision(False, [f"Quantity exceeds risk sizing. Maximum quantity is {q(qty)}"])
        qty = requested_qty

    notional = qty * unit_notional
    if notional <= 0:
        return RiskDecision(False, ["Sized quantity is zero"])
    if equity > 0 and notional / equity > D(account.max_position_pct) * Decimal("1.001"):
        return RiskDecision(False, ["Order exceeds the maximum position size"])

    gross, beta, _ = _positions_exposure(open_positions)
    next_gross = gross + notional
    if equity > 0 and next_gross / equity > D(account.max_portfolio_exposure):
        return RiskDecision(False, ["Order exceeds maximum portfolio exposure"])
    if equity > 0 and D(account.max_leverage) > 0 and next_gross / equity > D(account.max_leverage):
        return RiskDecision(False, ["Order exceeds the leverage cap"])
    if symbol in MAJOR_BETA and equity > 0:
        next_beta = beta + notional
        if next_beta / equity > D(account.max_correlated_exposure):
            return RiskDecision(False, ["Order exceeds correlated major-asset exposure"])

    available = D(account.cash)
    # Short liability is already reflected by the caller in open position marks;
    # cash itself must cover a long purchase including fees.
    fee = notional * D(account.fee_rate)
    if side == "long" and available < notional + fee:
        return RiskDecision(False, ["Available cash cannot cover notional and fees"])
    if side == "short":
        # 1x short locks notional of buying power. Cash after proceeds must still cover the liability.
        buying_power = available  # caller passes cash; liability is checked via leverage cap
        if buying_power <= 0:
            return RiskDecision(False, ["No buying power for a short"])

    if "abnormal" in reasons:
        return RiskDecision(False, reasons)

    return RiskDecision(True, ["Risk checks passed"], q(qty), q(notional))


def _unit_notional(symbol: str, price: Decimal) -> Decimal:
    from app.markets.forex import PAIRS, usd_notional

    if symbol in PAIRS:
        try:
            return usd_notional(symbol, Decimal("1"), price)
        except Exception:
            return price
    return price


def _unit_risk(symbol: str, entry: Decimal, stop: Decimal) -> Decimal:
    from app.markets.forex import PAIRS, usd_pnl

    if symbol in PAIRS:
        try:
            return abs(usd_pnl(symbol, "long", D(entry), D(stop), Decimal("1")))
        except Exception:
            return abs(D(entry) - D(stop))
    return abs(D(entry) - D(stop))


def _pct(value) -> str:
    return f"{D(value):.2%}"
