"""Order placement, paper fills, and the scanner.

Simulated orders stay inside this process. Demo and live orders are sent only
through the matching adapter, and a successful HTTP response is not treated as
a fill until the venue reports executed quantity.
"""

from __future__ import annotations

import os
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.execution.simulator import execution_price, walk_book
from app.exchanges.binance import BinanceDemoClient, BinanceLiveClient
from app.exchanges.bybit import BybitDemoClient, BybitLiveClient
from app.exchanges.okx import OkxDemoClient, OkxLiveClient
from app.exchanges.base import SafetyError
from app.intelligence.decision import PAPER_ONLY_STRATEGIES, decide
from app.intelligence.orchestrator import rank_book
from app.intelligence.structure import structure_features
from app.intelligence.indicators import add_indicators, drop_forming_candle
from app.intelligence.regime import detect_regime
from app.market_data.service import MarketDataError, fetch_funding, fetch_klines, fetch_order_book, get_quote
from app.news.service import news_blocks_entry
from app.models import Account, Order, Position, User, utcnow
from app.money import D, ZERO, f, q
from app.portfolio.ledger import post
from app.risk.engine import evaluate_order
from app.security import decrypt_secret
from app.services.common import (
    audit,
    closed_positions,
    notify,
    open_positions,
    portfolio_snapshot,
    refresh_account,
    strategy_history,
)
from app.strategies.base import MarketContext
from app.news.service import list_news
from app.strategies.library import REGISTRY, select_signal
from app.models import ExchangeCredential


class TradingError(Exception):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.status_code = status_code


def refresh_forex_quote(symbol: str):
    from app.market_data.service import QUOTES, Quote
    from app.markets.forex import quote_pair
    import time

    quote = quote_pair(symbol)
    QUOTES[symbol] = Quote(symbol, quote["mid"], quote["bid"], quote["ask"], None, None, str(quote["source"]), time.time())
    return QUOTES[symbol]


def refresh_gold_quote(symbol: str = "XAU/USD"):
    from app.market_data.service import QUOTES, Quote
    from app.markets.gold import quote_gold
    import time

    quote = quote_gold(symbol)
    QUOTES[quote["symbol"]] = Quote(quote["symbol"], quote["mid"], quote["bid"], quote["ask"], None, None, str(quote["source"]), time.time())
    return QUOTES[quote["symbol"]]


def _quote_for(symbol: str):
    from app.markets.forex import PAIRS as FOREX_PAIRS
    from app.markets.gold import is_gold_symbol

    if symbol in FOREX_PAIRS:
        try:
            return refresh_forex_quote(symbol)
        except Exception as exc:
            raise TradingError(str(exc), 503) from exc
    if is_gold_symbol(symbol):
        try:
            return refresh_gold_quote(symbol)
        except Exception as exc:
            raise TradingError(str(exc), 503) from exc
    try:
        return get_quote(symbol)
    except MarketDataError as exc:
        raise TradingError(str(exc), 503) from exc


def _marks_for(symbols: list[str]) -> dict:
    marks = {}
    errors = []
    for symbol in symbols:
        try:
            quote = _quote_for(symbol)
        except TradingError as exc:
            errors.append(str(exc))
            continue
        marks[symbol] = D(quote.price)
    return marks, errors


def account_for_user(db: Session, user: User, account_id: str) -> Account:
    account = db.get(Account, account_id)
    if not account or account.user_id != user.id:
        raise TradingError("Account not found", 404)
    return account


def load_credentials(db: Session, user: User, exchange: str, environment: str) -> tuple[str, str, str]:
    """Return this user's stored keys only. Server environment variables are never a fallback."""
    row = db.scalar(
        select(ExchangeCredential).where(
            ExchangeCredential.user_id == user.id,
            ExchangeCredential.exchange == exchange,
            ExchangeCredential.environment == environment,
        )
    )
    if not row:
        return "", "", ""
    return (
        decrypt_secret(row.api_key_encrypted),
        decrypt_secret(row.api_secret_encrypted),
        decrypt_secret(row.passphrase_encrypted),
    )


def build_client(exchange: str, environment: str, key: str, secret: str, passphrase: str, *, orders_enabled: bool):
    if environment == "demo":
        if exchange == "binance":
            return BinanceDemoClient(key, secret)
        if exchange == "bybit":
            return BybitDemoClient(key, secret)
        if exchange == "okx":
            return OkxDemoClient(key, secret, passphrase)
    if environment == "live":
        if exchange == "binance":
            return BinanceLiveClient(key, secret, allow_live=orders_enabled)
        if exchange == "bybit":
            return BybitLiveClient(key, secret, allow_live=orders_enabled)
        if exchange == "okx":
            return OkxLiveClient(key, secret, passphrase, allow_live=orders_enabled)
    raise TradingError(f"No adapter for {exchange} {environment}")


def venue_client(db: Session, user: User, account: Account):
    if account.environment == "simulated":
        return None
    key, secret, passphrase = load_credentials(db, user, account.exchange, account.environment)
    orders_enabled = account.environment == "demo" or (
        get_settings().exbot_allow_live and account.live_authorized
    )
    return build_client(
        account.exchange,
        account.environment,
        key,
        secret,
        passphrase,
        orders_enabled=orders_enabled,
    )


def _risk_positions(positions: list[Position], marks: dict[str, Decimal]) -> list[dict]:
    rows = []
    for pos in positions:
        mark = marks.get(pos.symbol, D(pos.entry_price))
        row = {"symbol": pos.symbol, "quantity": D(pos.quantity), "mark": mark, "status": "open"}
        from app.markets.forex import PAIRS as FOREX_PAIRS
        from app.markets.forex import usd_notional

        if pos.symbol in FOREX_PAIRS:
            row["notional"] = usd_notional(pos.symbol, D(pos.quantity), mark)
        rows.append(row)
    return rows


def _trade_notional(symbol: str, quantity: Decimal, price: Decimal) -> Decimal:
    from app.markets.forex import PAIRS as FOREX_PAIRS
    from app.markets.forex import usd_notional

    if symbol in FOREX_PAIRS:
        return usd_notional(symbol, D(quantity), D(price))
    return D(quantity) * D(price)


def _trade_pnl(symbol: str, side: str, entry: Decimal, exit_price: Decimal, quantity: Decimal) -> Decimal:
    from app.markets.forex import PAIRS as FOREX_PAIRS
    from app.markets.forex import usd_pnl

    if symbol in FOREX_PAIRS:
        return usd_pnl(symbol, side, D(entry), D(exit_price), D(quantity))
    move = (D(exit_price) - D(entry)) if side == "long" else (D(entry) - D(exit_price))
    return move * D(quantity)


def apply_fill(db: Session, account: Account, order: Order, fill_qty: Decimal, fill_price: Decimal, fee: Decimal) -> Position | None:
    delta = q(D(fill_qty) - D(order.filled_qty))
    if delta <= 0:
        return None
    price = q(fill_price)
    fee_delta = q(D(fee) - D(order.fee))
    previous = D(order.filled_qty)
    order.filled_qty = q(previous + delta)
    order.avg_fill_price = q(((previous * D(order.avg_fill_price)) + (delta * price)) / D(order.filled_qty))
    order.fee = q(D(order.fee) + fee_delta)
    order.updated_at = utcnow()
    order.status = "filled" if D(order.filled_qty) + Decimal("0.00000001") >= D(order.quantity) else "partially_filled"

    closing = db.scalar(
        select(Position).where(
            Position.account_id == account.id,
            Position.symbol == order.symbol,
            Position.status == "open",
            Position.side == ("long" if order.side == "sell" else "short"),
        )
    )
    if closing is not None:
        if delta > D(closing.quantity) + Decimal("0.00000001"):
            raise TradingError("Fill is larger than the open position. The remainder was not reversed.")
        close_qty = min(delta, D(closing.quantity))
        entry_fee = D(closing.fees) * close_qty / D(closing.quantity)
        close_notional = _trade_notional(order.symbol, close_qty, price)
        if closing.side == "long":
            gross = _trade_pnl(order.symbol, "long", D(closing.entry_price), price, close_qty)
            post(db, account, close_notional, "trade_notional", f"Sell {order.symbol}", order.id)
        else:
            gross = _trade_pnl(order.symbol, "short", D(closing.entry_price), price, close_qty)
            post(db, account, -close_notional, "trade_notional", f"Buy to cover {order.symbol}", order.id)
        if fee_delta != 0:
            post(db, account, -fee_delta, "fee", f"Fee {order.symbol}", order.id)
        net = gross - entry_fee - fee_delta
        closing.realized_pnl = q(D(closing.realized_pnl) + net)
        closing.gross_pnl = q(D(closing.gross_pnl) + gross)
        remaining = q(D(closing.quantity) - close_qty)
        if remaining <= Decimal("0.00000001"):
            closing.fees = q(D(closing.fees) + fee_delta)
            closing.status = "closed"
            closing.exit_price = price
            closing.closed_at = utcnow()
            closing.exit_reason = order.reason or "Closed"
        else:
            closing.fees = q(D(closing.fees) - entry_fee)
            closing.quantity = remaining
        return closing

    side = "long" if order.side == "buy" else "short"
    existing = db.scalar(
        select(Position).where(
            Position.account_id == account.id,
            Position.symbol == order.symbol,
            Position.status == "open",
            Position.side == side,
        )
    )
    if existing is not None:
        old_qty = D(existing.quantity)
        new_qty = old_qty + delta
        existing.entry_price = q(((old_qty * D(existing.entry_price)) + (delta * price)) / new_qty)
        existing.quantity = q(new_qty)
        existing.fees = q(D(existing.fees) + fee_delta)
        existing.initial_risk = q(abs(D(existing.entry_price) - D(order.stop_loss)) * new_qty)
        open_notional = _trade_notional(order.symbol, delta, price)
        post(
            db,
            account,
            open_notional if side == "short" else -open_notional,
            "trade_notional",
            f"Open {side} {order.symbol}",
            order.id,
        )
        if fee_delta != 0:
            post(db, account, -fee_delta, "fee", f"Fee {order.symbol}", order.id)
        return existing

    open_notional = _trade_notional(order.symbol, delta, price)
    post(db, account, open_notional if side == "short" else -open_notional, "trade_notional", f"Open {side} {order.symbol}", order.id)
    if fee_delta != 0:
        post(db, account, -fee_delta, "fee", f"Fee {order.symbol}", order.id)
    stop = D(order.stop_loss)
    risk = abs(price - stop) * delta
    position = Position(
        account_id=account.id,
        symbol=order.symbol,
        side=side,
        quantity=delta,
        entry_price=price,
        stop_loss=q(stop),
        take_profit=q(D(order.take_profit)),
        initial_risk=q(risk),
        fees=fee_delta,
        strategy=order.strategy or "manual",
        entry_reason=order.reason or "",
        regime="",
        mfe="0",
        mae="0",
        status="open",
    )
    db.add(position)
    return position


def _sync_venue_fill(db: Session, account: Account, order: Order, payload: dict) -> None:
    """Translate a venue acknowledgement into fills. Missing executed quantity stays open."""
    if account.exchange == "binance":
        executed = D(payload.get("executedQty") or 0)
        quote_qty = D(payload.get("cummulativeQuoteQty") or 0)
        status = str(payload.get("status") or "")
        order.exchange_order_id = str(payload.get("orderId") or "")
        fee = ZERO
        for fill in payload.get("fills") or []:
            fee += D(fill.get("commission") or 0)
        if executed > 0 and quote_qty > 0:
            apply_fill(db, account, order, executed, quote_qty / executed, fee)
        elif status in {"NEW", "PARTIALLY_FILLED"}:
            order.status = "open" if executed == 0 else order.status
        elif status in {"CANCELED", "REJECTED", "EXPIRED"}:
            order.status = status.lower()
        else:
            order.status = "open"
        return
    if account.exchange == "bybit":
        result = payload.get("result") or {}
        order.exchange_order_id = str(result.get("orderId") or "")
        order.status = "open"
        return
    if account.exchange == "okx":
        data = (payload.get("data") or [{}])[0]
        order.exchange_order_id = str(data.get("ordId") or "")
        order.status = "open"
        return
    order.status = "open"


def place_order(
    db: Session,
    user: User,
    *,
    account_id: str,
    symbol: str,
    side: str,
    order_type: str,
    quantity: Decimal | None,
    price: Decimal | None,
    stop_loss: Decimal | None,
    take_profit: Decimal | None,
    strategy: str,
    reason: str,
    client_order_id: str | None = None,
    reduce_only: bool = False,
    stop_price: Decimal | None = None,
    ip: str = "",
    regime: str = "",
) -> Order:
    account = account_for_user(db, user, account_id)
    symbol = symbol.upper()
    side = side.lower()
    market = getattr(account, "market", None) or "crypto"
    if any(tag in symbol for tag in (":", "PERP", "SWAP")):
        raise TradingError("Futures and swaps are disabled. Spot is the only crypto execution path.")
    if market == "options":
        raise TradingError("Options are not sent through the spot engine. Use the options model, and do not treat it as an order.")
    from app.markets.forex import PAIRS as FOREX_PAIRS
    from app.markets.gold import SYMBOL as GOLD_SYMBOL
    from app.markets.gold import is_gold_symbol, normalize_symbol

    if is_gold_symbol(symbol):
        symbol = normalize_symbol(symbol)
    if market == "forex" and symbol not in FOREX_PAIRS:
        raise TradingError("This Forex book only accepts its configured currency pairs.")
    if market != "forex" and symbol in FOREX_PAIRS:
        raise TradingError("Forex pairs belong on a Forex book.")
    if market == "gold" and symbol != GOLD_SYMBOL:
        raise TradingError("This gold book only accepts XAU/USD.")
    if market != "gold" and symbol == GOLD_SYMBOL:
        raise TradingError("XAU/USD belongs on the gold book.")
    order_type = order_type.lower()
    if side not in {"buy", "sell"}:
        raise TradingError("Side must be buy or sell")
    if order_type not in {"market", "limit", "stop"}:
        raise TradingError("Order type must be market, limit, or stop")
    client_order_id = client_order_id or uuid4().hex
    existing = db.scalar(select(Order).where(Order.account_id == account.id, Order.client_order_id == client_order_id))
    if existing:
        return existing

    positions = open_positions(db, account.id)
    symbols = sorted({p.symbol for p in positions} | {symbol})
    marks, _errors = _marks_for(symbols)
    snap = refresh_account(db, account, positions, marks)
    quote = None
    age = None
    if symbol in marks or order_type == "market":
        try:
            quote = _quote_for(symbol)
            age = quote.age_seconds
            marks[symbol] = D(quote.price)
        except TradingError:
            if account.environment == "simulated" and order_type == "market":
                raise

    if reduce_only:
        closing = next((p for p in positions if p.symbol == symbol and ((p.side == "long" and side == "sell") or (p.side == "short" and side == "buy"))), None)
        if closing is None:
            raise TradingError("No open position to reduce")
        quantity = D(closing.quantity) if quantity is None else D(quantity)
        if quantity > D(closing.quantity):
            raise TradingError("Reduce quantity is larger than the position")
        decision_ok = True
    else:
        consecutive = 0
        for item in closed_positions(db, account.id):
            if D(item.realized_pnl) < 0:
                consecutive += 1
            else:
                break
        if snap["equity_decimal"] is None:
            raise TradingError("Cannot size risk because a mark price is missing for an open position")
        reference = D(price) if order_type == "limit" and price else (D(quote.price) if quote else None)
        if reference is None:
            raise TradingError("A reference price is required")
        if stop_loss is None:
            raise TradingError("A stop loss is required. EXBOT will not enter without one.")
        decision = evaluate_order(
            account=account,
            symbol=symbol,
            side="long" if side == "buy" else "short",
            entry=reference,
            stop=D(stop_loss),
            target=D(take_profit) if take_profit else None,
            requested_qty=D(quantity) if quantity is not None else None,
            equity=snap["equity_decimal"],
            marks_age_seconds=age,
            open_positions=_risk_positions(positions, marks),
            quote_required=order_type == "market",
            allow_live_server=get_settings().exbot_allow_live,
            consecutive_losses=consecutive,
        )
        if not decision.approved:
            order = Order(
                account_id=account.id,
                client_order_id=client_order_id,
                symbol=symbol,
                side=side,
                order_type=order_type,
                quantity=q(quantity or 0),
                price=q(price or 0),
                stop_loss=q(stop_loss or 0),
                take_profit=q(take_profit or 0),
                status="rejected",
                strategy=strategy,
                reason=reason,
                reject_reason="; ".join(decision.reasons),
                environment=account.environment,
            )
            db.add(order)
            notify(db, user.id, "Order rejected", order.reject_reason, "warning")
            audit(db, user.id, "order_rejected", f"{symbol} {side}: {order.reject_reason}", ip)
            db.commit()
            raise TradingError(order.reject_reason)
        quantity = decision.quantity
        decision_ok = True

    if not decision_ok:
        raise TradingError("Order was not approved")

    order = Order(
        account_id=account.id,
        client_order_id=client_order_id,
        symbol=symbol,
        side=side,
        order_type=order_type,
        quantity=q(quantity),
        price=q(price or (quote.price if quote else 0)),
        stop_price=q(stop_price or 0),
        stop_loss=q(stop_loss or 0),
        take_profit=q(take_profit or 0),
        status="pending",
        strategy=strategy or "manual",
        reason=reason,
        environment=account.environment,
    )
    db.add(order)
    db.flush()

    try:
        if account.environment == "simulated":
            _simulate(db, account, order, quote)
            if order.status == "rejected":
                raise TradingError(order.reject_reason or "Simulation rejected the order")
        else:
            if order_type == "stop" and account.exchange != "binance":
                raise TradingError(
                    "Native stop orders are sent only to Binance. Bybit and OKX stop orders are rejected here so they are not converted into market orders."
                )
            if order_type == "stop" and (not price or not stop_price):
                raise TradingError("A Binance stop order needs both a limit price and a stop price")
            client = venue_client(db, user, account)
            try:
                venue_type = "STOP_LOSS_LIMIT" if order_type == "stop" else order_type
                if order_type == "stop":
                    payload = client.place_order(
                        symbol,
                        side,
                        venue_type,
                        format(D(order.quantity), "f"),
                        format(D(price), "f"),
                        order.client_order_id,
                        stop_price=format(D(stop_price), "f"),
                    )
                else:
                    payload = client.place_order(
                        symbol,
                        side,
                        venue_type,
                        format(D(order.quantity), "f"),
                        format(D(order.price), "f") if order_type == "limit" else None,
                        order.client_order_id,
                    )
                _sync_venue_fill(db, account, order, payload)
            finally:
                client.close()
    except (SafetyError, TradingError, MarketDataError) as exc:
        order.status = "rejected"
        order.reject_reason = str(exc)
        notify(db, user.id, "Order rejected", str(exc), "warning")
        audit(db, user.id, "order_rejected", f"{symbol}: {exc}", ip)
        db.commit()
        raise TradingError(str(exc)) from exc

    if regime and not reduce_only:
        opened = next((item for item in open_positions(db, account.id) if item.symbol == symbol), None)
        if opened is not None:
            opened.regime = regime[:32]
    audit(db, user.id, "order_accepted", f"{account.environment} {symbol} {side} {order.quantity} status={order.status}", ip)
    if order.status == "filled":
        notify(db, user.id, "Order filled", f"{side} {f(order.filled_qty)} {symbol} @ {f(order.avg_fill_price)}", "info")
    db.commit()
    db.refresh(order)
    return order


def _simulate(db: Session, account: Account, order: Order, quote) -> None:
    if quote is None:
        raise TradingError("Simulated order has no price")
    book = None
    if os.environ.get("EXBOT_OFFLINE") != "1":
        try:
            book = fetch_order_book(order.symbol)
        except MarketDataError:
            book = None
    slip = D(account.slippage_bps)
    if order.order_type == "limit":
        limit_price = D(order.price)
        market = D(quote.price)
        crossed = (order.side == "buy" and market <= limit_price) or (order.side == "sell" and market >= limit_price)
        if not crossed:
            order.status = "open"
            return
        raw = limit_price
    elif order.order_type == "stop":
        trigger = D(order.stop_price)
        market = D(quote.price)
        armed = (order.side == "buy" and market >= trigger) or (order.side == "sell" and market <= trigger)
        if not armed:
            order.status = "open"
            return
        raw = market
    else:
        raw = D(quote.price)

    walked = walk_book(order.side, D(order.quantity), book, slip) if order.order_type == "market" else None
    if walked is not None:
        filled, avg, _remaining = walked
        if filled <= 0:
            order.status = "rejected"
            order.reject_reason = "Order book had no usable depth"
            return
        fee = q(_trade_notional(order.symbol, filled, avg) * D(account.fee_rate))
        apply_fill(db, account, order, filled, avg, fee)
        if D(order.filled_qty) < D(order.quantity):
            order.status = "partially_filled"
        return

    bid = D(quote.bid) if quote.bid else None
    ask = D(quote.ask) if quote.ask else None
    fill = execution_price(order.side, raw, bid, ask, slip, D(account.spread_bps))
    if order.order_type == "limit":
        if order.side == "buy":
            fill = min(fill, D(order.price))
        else:
            fill = max(fill, D(order.price))
    fee = q(_trade_notional(order.symbol, D(order.quantity), fill) * D(account.fee_rate))
    apply_fill(db, account, order, D(order.quantity), fill, fee)


def cancel_order(db: Session, user: User, order_id: str) -> Order:
    order = db.get(Order, order_id)
    if not order:
        raise TradingError("Order not found", 404)
    account = account_for_user(db, user, order.account_id)
    if order.status not in {"open", "pending", "partially_filled"}:
        raise TradingError(f"Order is {order.status} and cannot be cancelled")
    if account.environment == "simulated":
        order.status = "cancelled"
        order.updated_at = utcnow()
    else:
        client = venue_client(db, user, account)
        try:
            client.cancel_order(order.symbol, order.client_order_id)
        finally:
            client.close()
        order.status = "cancelled"
        order.updated_at = utcnow()
    audit(db, user.id, "order_cancelled", order.id)
    db.commit()
    db.refresh(order)
    return order


def close_position(db: Session, user: User, position_id: str, reason: str, emergency: bool = False) -> Order:
    position = db.get(Position, position_id)
    if not position or position.status != "open":
        raise TradingError("Open position not found", 404)
    account = db.get(Account, position.account_id)
    if not account or account.user_id != user.id:
        raise TradingError("Open position not found", 404)
    if account.kill_switch and not emergency:
        # Protective closes remain available. Entries do not.
        pass
    side = "sell" if position.side == "long" else "buy"
    return place_order(
        db,
        user,
        account_id=account.id,
        symbol=position.symbol,
        side=side,
        order_type="market",
        quantity=D(position.quantity),
        price=None,
        stop_loss=None,
        take_profit=None,
        strategy=position.strategy,
        reason=reason,
        reduce_only=True,
    )


def protect_positions(db: Session, user: User, account: Account) -> list[str]:
    notes = []
    for position in open_positions(db, account.id):
        try:
            quote = _quote_for(position.symbol)
        except TradingError as exc:
            notes.append(f"{position.symbol}: mark unavailable ({exc})")
            continue
        mark = D(quote.price)
        if position.side == "long":
            excursion = mark - D(position.entry_price)
        else:
            excursion = D(position.entry_price) - mark
        favorable = _trade_pnl(position.symbol, position.side, D(position.entry_price), mark, D(position.quantity))
        if favorable > D(position.mfe or 0):
            position.mfe = q(favorable)
        if favorable < 0 and abs(favorable) > D(position.mae or 0):
            position.mae = q(abs(favorable))
        risk_unit = D(position.initial_risk) / D(position.quantity) if D(position.quantity) else ZERO
        if position.side == "long":
            favorable = mark - D(position.entry_price)
            if risk_unit > 0 and favorable >= risk_unit * 2:
                locked = D(position.entry_price) + risk_unit
                if locked > D(position.stop_loss):
                    position.stop_loss = q(locked)
                    notes.append(f"{position.symbol}: trailed stop to {f(position.stop_loss)}")
            elif risk_unit > 0 and favorable >= risk_unit and D(position.entry_price) > D(position.stop_loss):
                position.stop_loss = q(D(position.entry_price))
                notes.append(f"{position.symbol}: stop moved to entry")
            if mark <= D(position.stop_loss):
                close_position(db, user, position.id, "Stop loss", emergency=True)
                notes.append(f"{position.symbol}: stop filled")
                continue
            if D(position.take_profit) > 0 and mark >= D(position.take_profit):
                close_position(db, user, position.id, "Take profit", emergency=True)
                notes.append(f"{position.symbol}: target filled")
        else:
            favorable = D(position.entry_price) - mark
            if risk_unit > 0 and favorable >= risk_unit * 2:
                locked = D(position.entry_price) - risk_unit
                if locked < D(position.stop_loss):
                    position.stop_loss = q(locked)
            elif risk_unit > 0 and favorable >= risk_unit and D(position.entry_price) < D(position.stop_loss):
                position.stop_loss = q(D(position.entry_price))
            if mark >= D(position.stop_loss):
                close_position(db, user, position.id, "Stop loss", emergency=True)
                notes.append(f"{position.symbol}: stop filled")
                continue
            if D(position.take_profit) > 0 and mark <= D(position.take_profit):
                close_position(db, user, position.id, "Take profit", emergency=True)
                notes.append(f"{position.symbol}: target filled")
    return notes


def scan_markets(db: Session, user: User, account: Account, symbols: list[str], timeframe: str, enabled: set[str]) -> dict:
    closed = closed_positions(db, account.id)
    stats = strategy_history(closed)
    opportunities = []
    errors = []
    benchmark = None
    try:
        benchmark = drop_forming_candle(fetch_klines("BTC/USDT", timeframe, limit=400), timeframe)
        benchmark = add_indicators(benchmark)
    except MarketDataError as exc:
        errors.append({"symbol": "BTC/USDT", "error": str(exc)})
    for symbol in symbols:
        try:
            frame = drop_forming_candle(fetch_klines(symbol, timeframe, limit=400), timeframe)
            frame = add_indicators(frame)
            regime = detect_regime(frame)
        except MarketDataError as exc:
            errors.append({"symbol": symbol, "error": str(exc)})
            opportunities.append({
                "symbol": symbol,
                "abstained": True,
                "executable": False,
                "rejections": [{"strategy": "market_data", "reason": str(exc)}],
                "reasons": [],
            })
            continue
        book = None
        funding = None
        try:
            book = fetch_order_book(symbol)
        except MarketDataError as exc:
            errors.append({"symbol": symbol, "error": f"Order book unavailable: {exc}"})
        try:
            funding = fetch_funding(symbol)["funding_rate"]
        except MarketDataError as exc:
            errors.append({"symbol": symbol, "error": f"Funding unavailable: {exc}"})
        daily = None
        try:
            daily = drop_forming_candle(fetch_klines(symbol, "1d", limit=80), "1d")
        except MarketDataError as exc:
            errors.append({"symbol": symbol, "error": f"Daily candles unavailable: {exc}"})
        ctx = MarketContext(
            symbol=symbol,
            timeframe=timeframe,
            df=frame,
            regime=regime,
            order_book=book,
            funding_rate=funding,
            benchmark_df=None if symbol == "BTC/USDT" else benchmark,
            daily_df=daily,
            allow_short=bool(account.allow_short and account.environment == "simulated"),
        )
        blocked_news = news_blocks_entry(db, symbol)
        evaluations = []
        for key, strategy in REGISTRY.items():
            if key == "manual":
                continue
            if key not in enabled:
                evaluations.append(type("E", (), {"strategy": key, "signal": None, "rejection": "Strategy is switched off"})())
                continue
            evaluations.append(strategy.evaluate(ctx))
        best, rejections = select_signal(evaluations, regime, stats)
        if best and blocked_news:
            rejections.append({"strategy": "news", "reason": f"Stood aside after a risk headline. {blocked_news}"})
            best = None
        last = frame.iloc[-1]
        regime_payload = regime.as_dict()
        if blocked_news:
            regime_payload["tags"] = list(regime_payload.get("tags") or []) + ["news_driven"]
            regime_payload["notes"] = list(regime_payload.get("notes") or []) + ["A risk headline is active"]
        row = {
            "symbol": symbol,
            "regime": regime_payload,
            "last_close": float(last["close"]),
            "last_time": frame.index[-1].isoformat(),
            "change_features": {
                "rsi_14": None if last.isna().get("rsi_14", True) else float(last["rsi_14"]),
                "adx_14": None if pd_isna(last.get("adx_14")) else float(last["adx_14"]),
                "atr_14": None if pd_isna(last.get("atr_14")) else float(last["atr_14"]),
            },
            "funding_rate": funding,
            "abstained": best is None,
            "executable": bool(best) and best["side"] == "long" or (bool(best) and best["side"] == "short" and account.allow_short),
            "signal": best,
            "rejections": rejections,
            "reasons": best["reasons"] if best else [],
            "structure": structure_features(frame),
            "news_block": blocked_news,
            "decision": decide(
                symbol=symbol,
                timeframe=timeframe,
                df=frame,
                daily_df=daily,
                signal=best,
                news_block=blocked_news,
                regime=regime_payload,
            ),
        }
        if best:
            row["direction"] = best["side"]
            row["strategy"] = best["strategy"]
            row["entry_zone"] = [best["entry"] * 0.999, best["entry"] * 1.001]
            row["stop_loss"] = best["stop"]
            row["target"] = best["target"]
            row["reward_risk"] = best["reward_risk"]
            row["confidence"] = best["confidence"]
            row["confidence_type"] = "heuristic"
        opportunities.append(row)
    open_symbols = {item.symbol for item in open_positions(db, account.id)}
    ranked = rank_book(opportunities, account, open_symbols)
    return {"opportunities": opportunities, "ranked": ranked, "errors": errors, "timeframe": timeframe}


def pd_isna(value) -> bool:
    try:
        import math
        if value is None:
            return True
        return math.isnan(float(value))
    except (TypeError, ValueError):
        return True


def run_cycle(db: Session, user: User, account: Account, symbols: list[str], timeframe: str, enabled: set[str], execute: bool) -> dict:
    market = getattr(account, "market", None) or "crypto"
    if market == "options":
        from app.markets.options import scan_underlyings

        scan = scan_underlyings(timeframe)
        notes = ["Options bot is scanning model contracts. No order is sent, because there is no broker chain."]
        notes.extend(f"{row['symbol']}: {row['strategy']}. {row['why']}" for row in scan["opportunities"][:3])
        return {"scan": scan, "notes": notes, "placed": None}
    if market == "forex":
        return _run_forex_cycle(db, user, account, timeframe, execute)
    if market == "gold":
        return _run_gold_cycle(db, user, account, timeframe, execute)
    notes = protect_positions(db, user, account)
    scan = scan_markets(db, user, account, symbols, timeframe, enabled)
    placed = None
    if execute and scan["ranked"]:
        top = scan["ranked"][0]
        signal = top["signal"]
        if signal["strategy"] in PAPER_ONLY_STRATEGIES and account.environment != "simulated":
            notes.append("Confluence price action is still a paper-only hypothesis. Live and demo orders stay blocked.")
        elif top.get("executable"):
            side = "buy" if signal["side"] == "long" else "sell"
            try:
                order = place_order(
                    db,
                    user,
                    account_id=account.id,
                    symbol=top["symbol"],
                    side=side,
                    order_type="market",
                    quantity=None,
                    price=None,
                    stop_loss=D(signal["stop"]),
                    take_profit=D(signal["target"]),
                    strategy=signal["strategy"],
                    reason="; ".join(signal["reasons"]),
                    regime=str(top.get("regime", {}).get("primary") or ""),
                )
                placed = {"id": order.id, "status": order.status, "symbol": order.symbol}
                regime_name = top.get("regime", {}).get("primary", "unknown")
                notes.append(
                    f"{signal['strategy']} matched a {regime_name} market. "
                    "The stop and target from that playbook are attached."
                )
            except TradingError as exc:
                notes.append(f"Execution abstained: {exc}")
        else:
            notes.append("Top signal is not executable in this account mode")
    elif execute:
        notes.append("No playbook matched this regime, so the desk stood aside.")
    return {"scan": scan, "notes": notes, "placed": placed}


def _forex_quantity(account: Account, symbol: str, price: Decimal, equity: Decimal | None = None, remaining: Decimal | None = None) -> Decimal:
    from app.markets.forex import usd_notional

    lot = D(getattr(account, "forex_lot_units", None) or "1000")
    if lot <= 0:
        lot = Decimal("1000")
    unit = usd_notional(symbol, Decimal("1"), price)
    buying_power = D(equity) if equity is not None else D(account.cash)
    slots = max(1, int(account.max_open_positions or 1))
    slot_budget = buying_power / Decimal(slots)
    if remaining is not None:
        slot_budget = min(slot_budget, D(remaining))
    affordable = (slot_budget * Decimal("0.98")) / unit if unit > 0 else ZERO
    return q(min(lot, affordable)) if affordable > 0 else ZERO


def _run_forex_cycle(db: Session, user: User, account: Account, timeframe: str, execute: bool) -> dict:
    from app.markets.forex import PAIRS as FOREX_PAIRS
    from app.markets.forex import quote_pair, trade_window

    notes = protect_positions(db, user, account)
    window = trade_window()
    notes.append(window["reason"])
    opportunities = []
    errors = []
    from app.markets.forex import reference_rates

    rates = reference_rates()
    for symbol in FOREX_PAIRS:
        try:
            quote = quote_pair(symbol, rates)
            refresh_forex_quote(symbol)
            opportunities.append(quote)
        except Exception as exc:
            errors.append({"symbol": symbol, "error": str(exc)[:180]})
            notes.append(f"{symbol}: {exc.__class__.__name__}")
    ranked = [row for row in opportunities if row.get("signal")]
    placed = None
    opened = []
    held_now = open_positions(db, account.id)
    for item in held_now:
        notes.append(
            f"{item.symbol}: holding the open {item.side} from {item.entry_price}. "
            f"Stop {item.stop_loss}, target {item.take_profit}."
        )
    if not execute:
        notes.append("Paused. Open Forex positions are still managed. No new entry was sent.")
    elif not window["entries_allowed"]:
        notes.append("No new Forex trade was opened.")
    elif not ranked:
        notes.append("No pair had a usable weekday setup, so the Forex book stood aside.")
    else:
        for row in ranked:
            held = open_positions(db, account.id)
            if len(held) >= int(account.max_open_positions):
                notes.append("Maximum open Forex positions reached.")
                break
            if any(item.symbol == row["symbol"] for item in held):
                notes.append(f"{row['symbol']}: already open.")
                continue
            signal = row["signal"]
            price = D(row["ask"] if signal["side"] == "long" else row["bid"])
            marks, _mark_errors = _marks_for([item.symbol for item in held])
            snap = portfolio_snapshot(account, held, marks)
            equity = snap.get("equity_decimal")
            if equity is None:
                notes.append(f"{row['symbol']}: mark missing, so no new trade was sized.")
                continue
            gross = D(snap.get("long_value") or 0) + D(snap.get("short_liability") or 0)
            remaining = (D(equity) * D(account.max_portfolio_exposure)) - gross
            if remaining <= D(equity) * Decimal("0.02"):
                notes.append("Open Forex positions already use the book exposure, so no new pair was opened.")
                break
            quantity = _forex_quantity(account, row["symbol"], price, equity, remaining)
            if quantity <= 0:
                notes.append(f"{row['symbol']}: remaining exposure cannot cover another paper trade.")
                continue
            side = "buy" if signal["side"] == "long" else "sell"
            try:
                order = place_order(
                    db,
                    user,
                    account_id=account.id,
                    symbol=row["symbol"],
                    side=side,
                    order_type="market",
                    quantity=quantity,
                    price=None,
                    stop_loss=D(signal["stop"]),
                    take_profit=D(signal["target"]),
                    strategy=signal["strategy"],
                    reason=row["reason"],
                    regime="forex_session",
                )
            except TradingError as exc:
                if "risk sizing" in str(exc).lower() or "maximum quantity" in str(exc).lower():
                    try:
                        order = place_order(
                            db,
                            user,
                            account_id=account.id,
                            symbol=row["symbol"],
                            side=side,
                            order_type="market",
                            quantity=None,
                            price=None,
                            stop_loss=D(signal["stop"]),
                            take_profit=D(signal["target"]),
                            strategy=signal["strategy"],
                            reason=row["reason"],
                            regime="forex_session",
                        )
                    except TradingError as retry_exc:
                        notes.append(f"{row['symbol']}: {retry_exc}")
                        continue
                else:
                    notes.append(f"{row['symbol']}: {exc}")
                    continue
            opened.append({"id": order.id, "status": order.status, "symbol": order.symbol})
            notes.append(f"{row['symbol']}: paper {side} {order.quantity} units. Not a broker fill.")
        if opened:
            placed = opened[-1]
            notes.append(f"Opened {len(opened)} Forex paper position{'s' if len(opened) != 1 else ''}.")
    return {
        "scan": {"opportunities": opportunities, "ranked": ranked, "errors": errors, "timeframe": timeframe},
        "notes": notes,
        "placed": placed,
    }


def _run_gold_cycle(db: Session, user: User, account: Account, timeframe: str, execute: bool) -> dict:
    from app.markets.gold import SYMBOL, gold_setup, quote_gold, trade_window

    notes = protect_positions(db, user, account)
    window = trade_window()
    notes.append(window["reason"])
    opportunities = []
    errors = []
    try:
        quote = quote_gold(SYMBOL)
        refresh_gold_quote(SYMBOL)
        opportunities.append(quote)
    except Exception as exc:
        errors.append({"symbol": SYMBOL, "error": str(exc)[:180]})
        notes.append(f"{SYMBOL}: {exc.__class__.__name__}")
        quote = None
    ranked = [row for row in opportunities if row.get("signal")]
    placed = None
    held = [item for item in open_positions(db, account.id) if item.symbol == SYMBOL]
    if quote is not None:
        setup = gold_setup(quote)
        trend_side = setup.get("trend_side")
        for position in held:
            if trend_side and position.side == trend_side:
                notes.append(f"{SYMBOL}: holding the open {position.side} while the 50-day trend still agrees.")
                continue
            try:
                close_position(db, user, position.id, "Gold 50-day trend no longer agrees", emergency=True)
                notes.append(f"{SYMBOL}: closed the paper position because the daily trend changed.")
            except TradingError as exc:
                notes.append(f"{SYMBOL}: {exc}")
        held = [item for item in open_positions(db, account.id) if item.symbol == SYMBOL]
    if not execute:
        notes.append("Paused. Open gold positions are still managed. No new entry was sent.")
    elif not window["entries_allowed"]:
        notes.append("No new gold trade was opened.")
    elif held:
        notes.append("A gold position is already open.")
    elif not ranked:
        notes.append("Gold had no usable weekday setup, so the book stood aside.")
    else:
        signal = ranked[0]["signal"]
        side = "buy" if signal["side"] == "long" else "sell"
        try:
            order = place_order(
                db,
                user,
                account_id=account.id,
                symbol=SYMBOL,
                side=side,
                order_type="market",
                quantity=None,
                price=None,
                stop_loss=D(signal["stop"]),
                take_profit=D(signal["target"]),
                strategy=signal["strategy"],
                reason=ranked[0]["reason"],
                regime="gold_daily_trend",
            )
            placed = {"id": order.id, "status": order.status, "symbol": order.symbol}
            notes.append(f"{SYMBOL}: paper {side} {order.quantity} ounces. Not a broker fill.")
        except TradingError as exc:
            notes.append(f"{SYMBOL}: {exc}")
    return {
        "scan": {"opportunities": opportunities, "ranked": ranked, "errors": errors, "timeframe": timeframe},
        "notes": notes,
        "placed": placed,
    }
