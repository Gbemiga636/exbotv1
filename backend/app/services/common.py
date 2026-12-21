"""Shared account, audit, and notification helpers."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AuditLog, EquityPoint, Notification, Position, utcnow
from app.money import D, ZERO, f, q
from app.portfolio.ledger import record_equity_point


def _mark_notional(symbol: str, quantity: Decimal, mark: Decimal) -> Decimal:
    from app.markets.forex import PAIRS as FOREX_PAIRS
    from app.markets.forex import usd_notional

    if symbol in FOREX_PAIRS:
        return usd_notional(symbol, quantity, mark)
    return quantity * mark


def _mark_pnl(symbol: str, side: str, entry: Decimal, mark: Decimal, quantity: Decimal) -> Decimal:
    from app.markets.forex import PAIRS as FOREX_PAIRS
    from app.markets.forex import usd_pnl

    if symbol in FOREX_PAIRS:
        return usd_pnl(symbol, side, entry, mark, quantity)
    move = (mark - entry) if side == "long" else (entry - mark)
    return move * quantity


def audit(db: Session, user_id: str, action: str, detail: str, ip: str = "") -> None:
    db.add(AuditLog(user_id=user_id or "", action=action, detail=detail[:2000], ip=ip or ""))


def notify(db: Session, user_id: str, title: str, body: str, level: str = "info") -> None:
    db.add(Notification(user_id=user_id, level=level, title=title[:200], body=body[:2000]))


def open_positions(db: Session, account_id: str) -> list[Position]:
    return list(db.scalars(select(Position).where(Position.account_id == account_id, Position.status == "open")))


def closed_positions(db: Session, account_id: str) -> list[Position]:
    return list(
        db.scalars(
            select(Position)
            .where(Position.account_id == account_id, Position.status == "closed")
            .order_by(Position.closed_at.desc())
        )
    )


def mark_map(quotes: dict) -> dict[str, Decimal]:
    marks = {}
    for symbol, quote in quotes.items():
        price = quote.price if hasattr(quote, "price") else quote.get("price")
        if price is not None:
            marks[symbol] = D(price)
    return marks


def portfolio_snapshot(account, positions: list[Position], marks: dict[str, Decimal]) -> dict:
    missing = []
    unrealized = ZERO
    long_value = ZERO
    short_liability = ZERO
    rows = []
    for pos in positions:
        mark = marks.get(pos.symbol)
        if mark is None:
            missing.append(pos.symbol)
            upnl = None
        elif pos.side == "long":
            long_value += _mark_notional(pos.symbol, D(pos.quantity), mark)
            upnl = _mark_pnl(pos.symbol, "long", D(pos.entry_price), mark, D(pos.quantity))
            unrealized += upnl
        else:
            short_liability += _mark_notional(pos.symbol, D(pos.quantity), mark)
            upnl = _mark_pnl(pos.symbol, "short", D(pos.entry_price), mark, D(pos.quantity))
            unrealized += upnl
        rows.append(
            {
                "id": pos.id,
                "symbol": pos.symbol,
                "side": pos.side,
                "quantity": f(pos.quantity),
                "entry_price": f(pos.entry_price),
                "mark": f(mark) if mark is not None else None,
                "stop_loss": f(pos.stop_loss),
                "take_profit": f(pos.take_profit),
                "unrealized_pnl": f(upnl) if upnl is not None else None,
                "strategy": pos.strategy,
                "entry_reason": pos.entry_reason,
                "opened_at": pos.opened_at.isoformat() if pos.opened_at else None,
                "initial_risk": f(pos.initial_risk),
                "fees": f(pos.fees),
            }
        )
    equity = None if missing else q(D(account.cash) + long_value - short_liability)
    return {
        "cash": f(account.cash),
        "equity": f(equity) if equity is not None else None,
        "equity_decimal": equity,
        "unrealized_pnl": None if missing else f(unrealized),
        "long_value": f(long_value),
        "short_liability": f(short_liability),
        "missing_marks": missing,
        "positions": rows,
        "open_count": len(positions),
    }


def refresh_account(db: Session, account, positions: list[Position], marks: dict[str, Decimal]) -> dict:
    snap = portfolio_snapshot(account, positions, marks)
    equity = snap["equity_decimal"]
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    if equity is None:
        snap["lock_updated"] = False
        return snap
    if not account.day_key:
        account.day_key = today
        account.day_start_equity = equity
    elif account.day_key != today:
        account.day_key = today
        account.day_start_equity = equity
        if account.lock_reason.startswith("Daily loss"):
            account.trading_locked = False
            account.lock_reason = ""
    if D(account.equity_peak) <= 0 or equity > D(account.equity_peak):
        account.equity_peak = equity
    peak = D(account.equity_peak)
    if peak > 0 and (peak - equity) / peak >= D(account.max_drawdown_pct):
        account.trading_locked = True
        account.lock_reason = "Drawdown limit reached"
    day_start = D(account.day_start_equity)
    if day_start > 0 and (day_start - equity) / day_start >= D(account.max_daily_loss_pct):
        account.trading_locked = True
        account.lock_reason = "Daily loss limit reached"
    record_equity_point(db, account, equity)
    snap["trading_locked"] = account.trading_locked
    snap["lock_reason"] = account.lock_reason
    snap["kill_switch"] = account.kill_switch
    return snap


def shift_capital_baselines(account, amount: Decimal) -> None:
    account.equity_peak = q(D(account.equity_peak) + amount)
    account.day_start_equity = q(D(account.day_start_equity) + amount)


def performance_windows(db: Session, account, equity: Decimal | None, closed: list[Position]) -> dict:
    now = datetime.now(timezone.utc)
    def realized_since(days: int | None) -> Decimal:
        total = ZERO
        for pos in closed:
            if pos.closed_at is None:
                continue
            closed_at = pos.closed_at if pos.closed_at.tzinfo else pos.closed_at.replace(tzinfo=timezone.utc)
            if days is None or closed_at >= now - timedelta(days=days):
                total += D(pos.realized_pnl)
        return total

    points = list(
        db.scalars(select(EquityPoint).where(EquityPoint.account_id == account.id).order_by(EquityPoint.day.asc()))
    )
    def change_over(days: int):
        if equity is None or not points:
            return None
        cutoff = (now - timedelta(days=days)).strftime("%Y-%m-%d")
        prior = None
        for point in points:
            if point.day <= cutoff:
                prior = point
        if prior is None or D(prior.equity) == 0:
            return None
        return f((equity - D(prior.equity)) / D(prior.equity))

    today_change = None
    if equity is not None and D(account.day_start_equity) > 0:
        today_change = f(equity - D(account.day_start_equity))
    contributed = ZERO
    # Net contributions are deposits minus withdrawals. The caller passes them if needed.
    return {
        "equity_change_today": today_change,
        "realized_today": f(realized_since(1)),
        "realized_7d": f(realized_since(7)),
        "realized_30d": f(realized_since(30)),
        "equity_change_7d": change_over(7),
        "equity_change_30d": change_over(30),
    }


def trade_payload(pos: Position) -> dict:
    return {
        "id": pos.id,
        "symbol": pos.symbol,
        "side": pos.side,
        "direction": "long" if pos.side == "long" else "short",
        "quantity": f(pos.quantity),
        "entry": f(pos.entry_price),
        "exit": f(pos.exit_price) if pos.status == "closed" else None,
        "opened_at": pos.opened_at.isoformat() if pos.opened_at else None,
        "closed_at": pos.closed_at.isoformat() if pos.closed_at else None,
        "gross_pnl": f(pos.gross_pnl) if pos.status == "closed" else None,
        "net_pnl": f(pos.realized_pnl) if pos.status == "closed" else None,
        "fees": f(pos.fees),
        "strategy": pos.strategy,
        "entry_reason": pos.entry_reason,
        "exit_reason": pos.exit_reason,
        "regime": getattr(pos, "regime", "") or "",
        "mfe": f(getattr(pos, "mfe", 0) or 0),
        "mae": f(getattr(pos, "mae", 0) or 0),
        "initial_risk": f(pos.initial_risk),
        "stop_loss": f(pos.stop_loss),
        "take_profit": f(pos.take_profit),
        "status": pos.status,
    }


def strategy_history(closed: list[Position]) -> dict[str, dict]:
    grouped: dict[str, list[Position]] = {}
    for pos in closed:
        grouped.setdefault(pos.strategy or "manual", []).append(pos)
    stats = {}
    for key, rows in grouped.items():
        nets = [D(row.realized_pnl) for row in rows]
        wins = [value for value in nets if value > 0]
        losses = [value for value in nets if value < 0]
        profit_factor = None
        if losses:
            profit_factor = float(sum(wins) / abs(sum(losses))) if wins else 0.0
        stats[key] = {
            "trades": len(rows),
            "win_rate": len(wins) / len(rows) if rows else None,
            "net_pnl": float(sum(nets)),
            "profit_factor": profit_factor,
            "expectancy": float(sum(nets) / len(nets)) if nets else None,
        }
    return stats
