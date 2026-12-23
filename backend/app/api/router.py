"""HTTP routes. Responses are computed from the database and live data."""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import client_ip, current_user, rate_limit
from app.config import get_settings
from app.database import get_db
from app.exchanges.balances import permission_verdict, quote_free, read_venue
from app.exchanges.base import SafetyError
from app.market_data.service import (
    DEFAULT_SYMBOLS,
    QUOTES,
    MarketDataError,
    Quote,
    TIMEFRAMES,
    fetch_funding,
    fetch_klines,
    fetch_order_book,
    fetch_tickers,
    klines_payload,
)
from app.markets.forex import PAIRS as FOREX_PAIRS
from app.markets.forex import quote_pair, reference_rates, sessions, trade_window, usd_ngn
from app.markets.gold import SYMBOL as GOLD_SYMBOL
from app.markets.gold import quote_gold, research as gold_research
from app.markets.options import defined_risk, estimate_contract, scan_underlyings
from app.models import (
    Account,
    AuditLog,
    BacktestRun,
    BotState,
    ExchangeCredential,
    LedgerEntry,
    ModelVersion,
    Notification,
    Order,
    Position,
    StrategySetting,
    User,
    UserSetting,
    utcnow,
)
from app.money import D, f, q
from app.news.service import list_news, refresh_news
from app.portfolio.ledger import post
from app.portfolio.metrics import compute_metrics
from app.security import create_access_token, decrypt_secret, encrypt_secret, hash_password, mask_secret, verify_password
from app.services.analyst import build_report
from app.services.common import (
    audit,
    closed_positions,
    notify,
    open_positions,
    performance_windows,
    portfolio_snapshot,
    refresh_account,
    shift_capital_baselines,
    strategy_history,
    trade_payload,
)
from app.services.health import health_payload
from app.services.trading import (
    TradingError,
    account_for_user,
    build_client,
    cancel_order,
    close_position,
    load_credentials,
    place_order,
    protect_positions,
    run_cycle,
    scan_markets,
    venue_client,
)
from app.intelligence.decision import KNOWLEDGE, validation_status
from app.strategies.library import get_strategy, list_strategies
from app.strategies.pairs import CRYPTO_PAIRS, pair_notes

router = APIRouter(prefix="/api")


class RegisterBody(BaseModel):
    email: str
    password: str = Field(min_length=10, max_length=200)


class LoginBody(BaseModel):
    email: str
    password: str


class AccountBody(BaseModel):
    environment: str
    starting_balance: float = Field(gt=0, le=10_000_000)
    exchange: str = ""
    name: str = ""
    market: str = "crypto"


class CashBody(BaseModel):
    amount: float = Field(gt=0, le=10_000_000)


class ResetBody(BaseModel):
    starting_balance: float = Field(gt=0, le=10_000_000)


class SimulatedBalanceBody(BaseModel):
    amount: float = Field(gt=0)
    currency: str = "USD"


class DisplayCurrencyBody(BaseModel):
    currency: str


class SettingsBody(BaseModel):
    fee_rate: float | None = None
    slippage_bps: float | None = None
    spread_bps: float | None = None
    allow_short: bool | None = None


class OrderBody(BaseModel):
    account_id: str
    symbol: str
    side: str
    order_type: str = "market"
    quantity: float | None = None
    price: float | None = None
    stop_price: float | None = None
    stop_loss: float | None = None
    take_profit: float | None = None
    strategy: str = "manual"
    reason: str = ""
    client_order_id: str | None = None


class RiskBody(BaseModel):
    account_id: str
    risk_per_trade: float = Field(gt=0, le=0.02)
    max_position_pct: float = Field(gt=0, le=1)
    forex_lot_units: float | None = Field(default=None, gt=0, le=100000)
    max_daily_loss_pct: float = Field(gt=0, le=0.2)
    max_drawdown_pct: float = Field(gt=0, le=0.5)
    max_open_positions: int = Field(ge=1, le=10)
    max_leverage: float = Field(ge=1, le=1)
    max_portfolio_exposure: float = Field(gt=0, le=1)
    max_correlated_exposure: float = Field(gt=0, le=1)
    min_reward_risk: float = Field(ge=1, le=5)


class ArmBody(BaseModel):
    account_id: str
    confirmation: str
    acknowledge_risk: bool


class CredentialBody(BaseModel):
    exchange: str
    environment: str
    api_key: str = ""
    api_secret: str = ""
    passphrase: str = ""


class UseExchangeBody(BaseModel):
    exchange: str
    environment: str


class BacktestBody(BaseModel):
    strategy: str
    symbol: str
    timeframe: str
    start: datetime
    end: datetime
    starting_balance: float = 10_000
    fee_rate: float = 0.001
    slippage_bps: float = 5
    spread_bps: float = 2
    allow_short: bool = False


class TrainBody(BaseModel):
    symbol: str = "BTC/USDT"
    timeframe: str = "1h"


class PrefBody(BaseModel):
    watchlist: str | None = None
    default_timeframe: str | None = None
    llm_base_url: str | None = None
    llm_model: str | None = None
    llm_api_key: str | None = None


class BotBody(BaseModel):
    account_id: str
    timeframe: str = "15m"
    interval_seconds: int = 60
    watchlist: str | None = None


class OptionEstimateBody(BaseModel):
    spot: float = Field(gt=0)
    strike: float = Field(gt=0)
    days: int = Field(ge=1, le=1000)
    volatility: float = Field(gt=0, le=300)
    rate: float = 0.04
    right: str = "call"
    contracts: int = Field(default=1, ge=1, le=100)


class OptionStructureBody(BaseModel):
    structure: str
    spot: float = Field(gt=0)
    days: int = Field(ge=1, le=1000)
    volatility: float = Field(gt=0, le=300)
    rate: float = 0.04
    contracts: int = Field(default=1, ge=1, le=100)
    strikes: list[float]


def _guard(action):
    try:
        return action()
    except TradingError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    except SafetyError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except MarketDataError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


def _money_account(account: Account, snap: dict | None = None) -> dict:
    payload = {
        "id": account.id,
        "name": account.name,
        "environment": account.environment,
        "market": getattr(account, "market", None) or "crypto",
        "display_currency": getattr(account, "display_currency", None) or "USD",
        "exchange": account.exchange,
        "cash": f(account.cash),
        "equity": snap.get("equity") if snap else None,
        "unrealized_pnl": snap.get("unrealized_pnl") if snap else None,
        "missing_marks": snap.get("missing_marks") if snap else [],
        "fee_rate": f(account.fee_rate),
        "slippage_bps": f(account.slippage_bps),
        "spread_bps": f(account.spread_bps),
        "allow_short": account.allow_short,
        "kill_switch": account.kill_switch,
        "trading_locked": account.trading_locked,
        "lock_reason": account.lock_reason,
        "risk_configured": account.risk_configured,
        "live_authorized": account.live_authorized,
        "risk_per_trade": f(account.risk_per_trade),
        "max_position_pct": f(account.max_position_pct),
        "max_daily_loss_pct": f(account.max_daily_loss_pct),
        "max_drawdown_pct": f(account.max_drawdown_pct),
        "max_open_positions": account.max_open_positions,
        "forex_lot_units": f(getattr(account, "forex_lot_units", None) or 1000),
        "max_leverage": f(account.max_leverage),
        "max_portfolio_exposure": f(account.max_portfolio_exposure),
        "max_correlated_exposure": f(account.max_correlated_exposure),
        "min_reward_risk": f(account.min_reward_risk),
    }
    return payload


def _order_payload(order: Order) -> dict:
    return {
        "id": order.id,
        "client_order_id": order.client_order_id,
        "exchange_order_id": order.exchange_order_id,
        "symbol": order.symbol,
        "side": order.side,
        "order_type": order.order_type,
        "quantity": f(order.quantity),
        "price": f(order.price),
        "stop_loss": f(order.stop_loss),
        "take_profit": f(order.take_profit),
        "filled_qty": f(order.filled_qty),
        "avg_fill_price": f(order.avg_fill_price),
        "fee": f(order.fee),
        "status": order.status,
        "strategy": order.strategy,
        "reason": order.reason,
        "reject_reason": order.reject_reason,
        "environment": order.environment,
        "created_at": order.created_at.isoformat() if order.created_at else None,
    }


def _owned_account(db: Session, user: User, account_id: str) -> Account:
    return _guard(lambda: account_for_user(db, user, account_id))


def _marked(db: Session, account: Account) -> dict:
    positions = open_positions(db, account.id)
    from app.market_data.service import get_quote

    marks = {}
    from app.services.trading import _quote_for

    for pos in positions:
        try:
            marks[pos.symbol] = D(_quote_for(pos.symbol).price)
        except Exception:
            continue
    return refresh_account(db, account, positions, marks)


CRYPTO_BOT_STRATEGIES = (
    "time_series_momentum",
    "trend_following",
)
CRYPTO_WATCHLIST = "BTC/USDT,ETH/USDT,SOL/USDT,BNB/USDT,XRP/USDT"


def _open_simulated_book(db: Session, user: User, market: str, name: str, balance: Decimal = Decimal("1000")) -> Account:
    account = Account(
        user_id=user.id,
        name=name,
        environment="simulated",
        market=market,
        cash="0",
        equity_peak=q(balance),
        day_start_equity=q(balance),
        day_key=datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        allow_short=market in {"forex", "gold"},
        max_position_pct=q("1") if market in {"forex", "gold"} else q("0.10"),
        max_portfolio_exposure=q("1") if market in {"forex", "gold"} else q("0.50"),
        forex_lot_units=q("1000"),
    )
    db.add(account)
    db.flush()
    post(db, account, balance, "deposit", f"Opening {market} simulated balance")
    return account


def _ensure_market_books(db: Session, user: User) -> None:
    """Give every desk a paper book for each market. Demo and live stay opt-in."""
    rows = list(db.scalars(select(Account).where(Account.user_id == user.id)))
    present = {(getattr(row, "market", None) or "crypto") for row in rows if row.environment == "simulated"}
    for row in rows:
        if row.environment == "simulated" and (getattr(row, "market", None) or "crypto") == "crypto" and row.name == "Simulated":
            row.name = "Crypto simulated"
        if row.environment == "simulated" and (getattr(row, "market", None) or "crypto") == "forex":
            row.allow_short = True
            if D(row.max_position_pct) <= D("0.10"):
                row.max_position_pct = q("1")
            if D(row.max_portfolio_exposure) <= D("0.50"):
                row.max_portfolio_exposure = q("1")
            if not getattr(row, "forex_lot_units", None):
                row.forex_lot_units = q("1000")
        if row.environment == "simulated" and (getattr(row, "market", None) or "crypto") == "gold":
            row.allow_short = True
            if D(row.max_position_pct) <= D("0.10"):
                row.max_position_pct = q("1")
            if D(row.max_portfolio_exposure) <= D("0.50"):
                row.max_portfolio_exposure = q("1")
    if "crypto" not in present:
        _open_simulated_book(db, user, "crypto", "Crypto simulated")
    if "forex" not in present:
        _open_simulated_book(db, user, "forex", "Forex simulated")
    if "options" not in present:
        _open_simulated_book(db, user, "options", "Options simulated")
    if "gold" not in present:
        _open_simulated_book(db, user, "gold", "Gold simulated")


def _enable_crypto_bot(db: Session, user: User) -> None:
    chosen = set(CRYPTO_BOT_STRATEGIES)
    runs = list(db.scalars(select(BacktestRun).where(BacktestRun.user_id == user.id).order_by(BacktestRun.created_at.desc()).limit(30)))
    seen = set()
    for run in runs:
        if run.strategy_key not in chosen or run.strategy_key in seen:
            continue
        seen.add(run.strategy_key)
        metrics = json.loads(run.metrics_json or "{}")
        trades = int(metrics.get("trades") or metrics.get("total_trades") or 0)
        total_return = metrics.get("total_return")
        if trades >= 8 and total_return is not None and float(total_return) < 0:
            chosen.discard(run.strategy_key)
    if not chosen:
        chosen = {"time_series_momentum"}
    for strategy in list_strategies():
        row = db.scalar(select(StrategySetting).where(StrategySetting.user_id == user.id, StrategySetting.strategy_key == strategy["key"]))
        enabled = strategy["key"] in chosen
        if row is None:
            db.add(StrategySetting(user_id=user.id, strategy_key=strategy["key"], enabled=enabled))
        else:
            row.enabled = enabled


def _provision(db: Session, user: User, balance: Decimal = Decimal("1000")) -> Account:
    account = Account(
        user_id=user.id,
        name="Simulated",
        environment="simulated",
        cash="0",
        equity_peak=q(balance),
        day_start_equity=q(balance),
        day_key=datetime.now(timezone.utc).strftime("%Y-%m-%d"),
    )
    db.add(account)
    db.flush()
    post(db, account, balance, "deposit", "Opening simulated balance")
    db.add(BotState(user_id=user.id, account_id=account.id))
    db.add(UserSetting(user_id=user.id))
    for strategy in list_strategies():
        db.add(StrategySetting(user_id=user.id, strategy_key=strategy["key"], enabled=False))
    return account


@router.get("/health")
def health():
    return health_payload()


@router.api_route("/keepalive", methods=["GET", "HEAD"])
def keepalive():
    """Cheap inbound ping so a free host can stay awake. This does not trade."""
    return PlainTextResponse("ok")


@router.post("/auth/register")
def register(body: RegisterBody, request: Request, db: Session = Depends(get_db)):
    rate_limit(f"register:{client_ip(request)}", 5)
    email = body.email.strip().lower()
    if "@" not in email or len(email) > 255:
        raise HTTPException(status_code=400, detail="Enter a valid email")
    if db.scalar(select(User).where(User.email == email)):
        raise HTTPException(status_code=400, detail="An account with that email already exists")
    user = User(email=email, password_hash=hash_password(body.password), role="owner")
    db.add(user)
    db.flush()
    account = _provision(db, user)
    _ensure_market_books(db, user)
    audit(db, user.id, "register", email, client_ip(request))
    db.commit()
    token = create_access_token(user.id, user.role)
    return {"token": token, "user": {"id": user.id, "email": user.email, "role": user.role}, "account_id": account.id}


@router.post("/auth/login")
def login(body: LoginBody, request: Request, db: Session = Depends(get_db)):
    rate_limit(f"login:{client_ip(request)}", 10)
    user = db.scalar(select(User).where(User.email == body.email.strip().lower()))
    if not user or not verify_password(body.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Email or password is incorrect")
    audit(db, user.id, "login", user.email, client_ip(request))
    db.commit()
    return {"token": create_access_token(user.id, user.role), "user": {"id": user.id, "email": user.email, "role": user.role}}


@router.get("/auth/me")
def me(user: User = Depends(current_user)):
    return {"id": user.id, "email": user.email, "role": user.role}


@router.get("/accounts")
def accounts(user: User = Depends(current_user), db: Session = Depends(get_db)):
    _ensure_market_books(db, user)
    rows = list(db.scalars(select(Account).where(Account.user_id == user.id).order_by(Account.created_at.asc())))
    payload = []
    for account in rows:
        snap = _marked(db, account)
        payload.append(_money_account(account, snap))
    db.commit()
    return payload


@router.post("/accounts")
def create_account(body: AccountBody, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    environment = body.environment.lower()
    market = body.market.lower()
    if environment not in {"simulated", "demo", "live"}:
        raise HTTPException(status_code=400, detail="Environment must be simulated, demo, or live")
    if market not in {"crypto", "forex", "options", "gold"}:
        raise HTTPException(status_code=400, detail="Market must be crypto, forex, options, or gold")
    if market != "crypto" and environment != "simulated":
        raise HTTPException(status_code=400, detail="Forex, options, and gold live brokers are not enabled. Create a simulated book.")
    exchange = body.exchange.lower()
    if environment != "simulated" and exchange not in {"binance", "bybit", "okx"}:
        raise HTTPException(status_code=400, detail="Choose binance, bybit, or okx")
    if environment == "live" and not get_settings().exbot_allow_live:
        raise HTTPException(
            status_code=403,
            detail="Live accounts cannot be created while EXBOT_ALLOW_LIVE is false.",
        )
    balance = q(body.starting_balance)
    account = Account(
        user_id=user.id,
        name=body.name or f"{market.title()} {environment}",
        environment=environment,
        market=market,
        exchange="" if environment == "simulated" else exchange,
        cash="0",
        equity_peak=balance,
        day_start_equity=balance,
        day_key=datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        live_authorized=False,
        allow_short=market in {"forex", "gold"},
        max_position_pct=q("1") if market in {"forex", "gold"} else q("0.10"),
        max_portfolio_exposure=q("1") if market in {"forex", "gold"} else q("0.50"),
        forex_lot_units=q("1000"),
    )
    db.add(account)
    db.flush()
    post(db, account, balance, "deposit", f"Opening {environment} balance")
    audit(db, user.id, "account_created", f"{environment} {exchange}", client_ip(request))
    db.commit()
    return _money_account(account, {"equity": f(balance), "unrealized_pnl": 0, "missing_marks": []})


@router.post("/accounts/{account_id}/deposit")
def deposit(account_id: str, body: CashBody, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    account = _owned_account(db, user, account_id)
    if account.environment != "simulated":
        raise HTTPException(status_code=400, detail="Deposits of virtual funds are only available on simulated accounts")
    amount = q(body.amount)
    post(db, account, amount, "deposit", "Simulated deposit")
    shift_capital_baselines(account, amount)
    audit(db, user.id, "deposit", str(amount), client_ip(request))
    db.commit()
    return {"cash": f(account.cash)}


@router.post("/accounts/{account_id}/withdraw")
def withdraw(account_id: str, body: CashBody, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    account = _owned_account(db, user, account_id)
    if account.environment != "simulated":
        raise HTTPException(status_code=400, detail="Virtual withdrawals are only available on simulated accounts. EXBOT never withdraws from an exchange.")
    amount = q(body.amount)
    if amount > D(account.cash):
        raise HTTPException(status_code=400, detail="Withdrawal exceeds available cash")
    post(db, account, -amount, "withdrawal", "Simulated withdrawal")
    shift_capital_baselines(account, -amount)
    audit(db, user.id, "withdraw", str(amount), client_ip(request))
    db.commit()
    return {"cash": f(account.cash)}


def _replace_simulated_cash(db: Session, account: Account, balance, note: str) -> None:
    """Set paper cash to the requested amount. This replaces the balance; it does not add to it."""
    balance = q(balance)
    account.cash = q(0)
    account.equity_peak = balance
    account.day_start_equity = balance
    account.day_key = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    account.trading_locked = False
    account.lock_reason = ""
    account.kill_switch = False
    db.flush()
    post(db, account, balance, "deposit", note)
    if q(account.cash) != balance:
        account.cash = balance


@router.post("/accounts/{account_id}/reset")
def reset_account(account_id: str, body: ResetBody, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    account = _owned_account(db, user, account_id)
    if account.environment != "simulated":
        raise HTTPException(status_code=400, detail="Only a simulated account can be reset")
    for model in (Position, Order, LedgerEntry):
        for row in db.scalars(select(model).where(model.account_id == account.id)):
            db.delete(row)
    from app.models import EquityPoint

    for row in db.scalars(select(EquityPoint).where(EquityPoint.account_id == account.id)):
        db.delete(row)
    balance = q(body.starting_balance)
    _replace_simulated_cash(db, account, balance, "Simulated account reset")
    audit(db, user.id, "account_reset", str(balance), client_ip(request))
    db.commit()
    return {"cash": f(account.cash), "starting_balance": f(balance)}


def _fx_payload() -> dict:
    try:
        quote = usd_ngn()
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"The USD to naira rate is unavailable: {str(exc)[:180]}") from exc
    return {"source": quote["source"], "date": quote["date"], "base": "USD", "quote": "NGN", "rate": f(quote["rate"])}


@router.get("/fx/usd-ngn")
def fx_usd_ngn(user: User = Depends(current_user)):
    return _fx_payload()


@router.post("/accounts/{account_id}/display-currency")
def set_display_currency(account_id: str, body: DisplayCurrencyBody, user: User = Depends(current_user), db: Session = Depends(get_db)):
    account = _owned_account(db, user, account_id)
    currency = body.currency.upper()
    if currency not in {"USD", "NGN"}:
        raise HTTPException(status_code=400, detail="Choose USD or NGN")
    if currency == "NGN":
        _fx_payload()
    account.display_currency = currency
    db.commit()
    return {"display_currency": currency}


@router.post("/accounts/{account_id}/simulated-balance")
def set_simulated_balance(account_id: str, body: SimulatedBalanceBody, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    account = _owned_account(db, user, account_id)
    if account.environment != "simulated":
        raise HTTPException(status_code=400, detail="Only a simulated book can change its paper balance")
    currency = body.currency.upper()
    if currency not in {"USD", "NGN"}:
        raise HTTPException(status_code=400, detail="Choose USD or NGN")
    state = db.get(BotState, account.id)
    if state and state.user_id == user.id and state.running:
        raise HTTPException(status_code=400, detail="Stop the bot before changing the simulated balance")
    if open_positions(db, account.id):
        raise HTTPException(status_code=400, detail="Close open positions before changing the simulated balance")
    entered = D(str(body.amount))
    rate = None
    fx = None
    if currency == "USD":
        if entered > D("10000000"):
            raise HTTPException(status_code=400, detail="A simulated dollar balance can be at most 10,000,000")
        balance = q(entered)
    else:
        fx = _fx_payload()
        rate = D(str(fx["rate"]))
        if entered > D("10000000") * rate:
            raise HTTPException(status_code=400, detail="That naira amount is above the simulated limit")
        balance = q(entered / rate)
        if balance <= 0:
            raise HTTPException(status_code=400, detail="That naira amount converts to less than one cent")
    for model in (Position, Order, LedgerEntry):
        for row in db.scalars(select(model).where(model.account_id == account.id)):
            db.delete(row)
    from app.models import EquityPoint

    for row in db.scalars(select(EquityPoint).where(EquityPoint.account_id == account.id)):
        db.delete(row)
    _replace_simulated_cash(db, account, balance, f"Simulated balance set in {currency}")
    account.display_currency = currency
    audit(db, user.id, "simulated_balance", f"{currency} {entered}", client_ip(request))
    db.commit()
    return {
        "cash": f(account.cash),
        "display_currency": currency,
        "entered": f(entered),
        "rate": f(rate) if rate is not None else None,
        "fx": fx,
    }


@router.patch("/accounts/{account_id}/settings")
def account_settings(account_id: str, body: SettingsBody, user: User = Depends(current_user), db: Session = Depends(get_db)):
    account = _owned_account(db, user, account_id)
    if body.fee_rate is not None:
        account.fee_rate = q(body.fee_rate)
    if body.slippage_bps is not None:
        account.slippage_bps = q(body.slippage_bps)
    if body.spread_bps is not None:
        account.spread_bps = q(body.spread_bps)
    if body.allow_short is not None:
        if body.allow_short and account.environment != "simulated":
            raise HTTPException(status_code=400, detail="Shorts can be enabled only on a simulated account")
        account.allow_short = body.allow_short
    db.commit()
    return _money_account(account)


@router.get("/portfolio/overview")
def overview(account_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    account = _owned_account(db, user, account_id)
    snap = _marked(db, account)
    closed = closed_positions(db, account.id)
    entries = list(db.scalars(select(LedgerEntry).where(LedgerEntry.account_id == account.id)))
    deposits = sum((D(row.amount) for row in entries if row.entry_type == "deposit"), D(0))
    withdrawals = sum((abs(D(row.amount)) for row in entries if row.entry_type == "withdrawal"), D(0))
    contributed = deposits - withdrawals
    equity = snap["equity_decimal"]
    total_pnl = None if equity is None else equity - contributed
    total_return = None if equity is None or contributed == 0 else (equity - contributed) / contributed
    trades = [
        {
            "net_pnl": float(pos.realized_pnl),
            "gross_pnl": float(pos.gross_pnl),
            "fees": float(pos.fees),
            "opened_at": pos.opened_at,
            "closed_at": pos.closed_at,
        }
        for pos in closed
    ]
    stats = compute_metrics([1.0, 1.0], trades, "1d")
    from app.models import EquityPoint

    points = list(db.scalars(select(EquityPoint).where(EquityPoint.account_id == account.id).order_by(EquityPoint.day.asc())))
    drawdown = compute_metrics([float(point.equity) for point in points], [], "1d").get("max_drawdown") if len(points) >= 2 else None
    windows = performance_windows(db, account, equity, closed)
    bot = db.get(BotState, account.id)
    db.commit()
    return {
        "account": _money_account(account, snap),
        "positions": snap["positions"],
        "total_pnl": f(total_pnl) if total_pnl is not None else None,
        "total_return": f(total_return) if total_return is not None else None,
        "net_contributions": f(contributed),
        "win_rate": stats["win_rate"],
        "loss_rate": stats["loss_rate"],
        "profit_factor": stats["profit_factor"],
        "expectancy": stats["expectancy"],
        "max_drawdown": drawdown,
        "fees_paid": stats["fees_paid"],
        "total_trades": stats["total_trades"],
        "average_win": stats["average_win"],
        "average_loss": stats["average_loss"],
        "windows": windows,
        "strategy_history": strategy_history(closed),
        "recent_trades": [trade_payload(pos) for pos in closed[:8]],
        "bot": {
            "running": bool(bot and bot.user_id == user.id and bot.running),
            "last_error": bot.last_error if bot and bot.user_id == user.id else "",
            "last_run_at": bot.last_run_at.isoformat() if bot and bot.user_id == user.id and bot.last_run_at else None,
            "last_summary": bot.last_summary if bot and bot.user_id == user.id else "",
        },
        "notes": [
            "Returns are equity minus net deposits and withdrawals.",
            "Win rate is omitted until a trade has closed.",
            "A backtest Sharpe ratio is not reused on this screen.",
        ],
    }


@router.get("/portfolio/ledger")
def ledger(account_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    account = _owned_account(db, user, account_id)
    rows = list(db.scalars(select(LedgerEntry).where(LedgerEntry.account_id == account.id).order_by(LedgerEntry.created_at.desc())))
    return [
        {
            "id": row.id,
            "type": row.entry_type,
            "amount": f(row.amount),
            "balance_after": f(row.balance_after),
            "note": row.note,
            "created_at": row.created_at.isoformat(),
        }
        for row in rows
    ]


@router.get("/portfolio/positions")
def positions(account_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    account = _owned_account(db, user, account_id)
    snap = _marked(db, account)
    db.commit()
    return snap["positions"]


@router.get("/portfolio/trades")
def trades(account_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    account = _owned_account(db, user, account_id)
    return [trade_payload(pos) for pos in closed_positions(db, account.id)]


@router.get("/orders")
def orders(account_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    account = _owned_account(db, user, account_id)
    rows = list(db.scalars(select(Order).where(Order.account_id == account.id).order_by(Order.created_at.desc())))
    return [_order_payload(row) for row in rows]


@router.post("/orders")
def submit_order(body: OrderBody, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    order = _guard(
        lambda: place_order(
            db,
            user,
            account_id=body.account_id,
            symbol=body.symbol,
            side=body.side,
            order_type=body.order_type,
            quantity=D(body.quantity) if body.quantity is not None else None,
            price=D(body.price) if body.price is not None else None,
            stop_loss=D(body.stop_loss) if body.stop_loss is not None else None,
            take_profit=D(body.take_profit) if body.take_profit is not None else None,
            strategy=body.strategy,
            reason=body.reason,
            client_order_id=body.client_order_id,
            stop_price=D(body.stop_price) if body.stop_price is not None else None,
            ip=client_ip(request),
        )
    )
    return _order_payload(order)


@router.post("/orders/{order_id}/cancel")
def cancel(order_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    order = _guard(lambda: cancel_order(db, user, order_id))
    return _order_payload(order)


@router.post("/positions/{position_id}/close")
def close(position_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    order = _guard(lambda: close_position(db, user, position_id, "Manual close"))
    return _order_payload(order)


@router.get("/market/symbols")
def symbols():
    return {"symbols": DEFAULT_SYMBOLS, "timeframes": list(TIMEFRAMES)}


@router.get("/market/tickers")
def tickers(symbols: str = "BTC/USDT,ETH/USDT,SOL/USDT,BNB/USDT,XRP/USDT"):
    requested = [item.strip().upper() for item in symbols.split(",") if item.strip()]
    return _guard(lambda: fetch_tickers(requested))


@router.get("/market/klines")
def klines(symbol: str, timeframe: str = "1h", limit: int = 300):
    frame = _guard(lambda: fetch_klines(symbol.upper(), timeframe, limit=limit))
    return {"symbol": symbol.upper(), "timeframe": timeframe, "candles": klines_payload(frame)}


@router.get("/market/orderbook")
def orderbook(symbol: str):
    return _guard(lambda: fetch_order_book(symbol.upper()))


@router.get("/market/funding")
def funding(symbol: str):
    return _guard(lambda: fetch_funding(symbol.upper()))


@router.get("/strategies/pairs")
def strategy_pairs(market: str | None = None, user: User = Depends(current_user)):
    chosen = market.lower() if market else None
    if chosen and chosen not in {"crypto", "forex", "options", "gold"}:
        raise HTTPException(status_code=400, detail="Market must be crypto, forex, options, or gold")
    return {
        "pairs": pair_notes(chosen),
        "note": "These are the rules the desk uses to watch each pair. None of them is a promised edge.",
    }


@router.get("/strategies")
def strategies(user: User = Depends(current_user), db: Session = Depends(get_db)):
    enabled = {
        row.strategy_key: row.enabled
        for row in db.scalars(select(StrategySetting).where(StrategySetting.user_id == user.id))
    }
    accounts = list(db.scalars(select(Account).where(Account.user_id == user.id)))
    closed = []
    for account in accounts:
        if account.environment == "simulated":
            closed.extend(closed_positions(db, account.id))
    history = strategy_history(closed)
    rows = []
    for strategy in list_strategies():
        stats = history.get(strategy["key"])
        rows.append({**strategy, "enabled": bool(enabled.get(strategy["key"], False)), "performance": stats})
    return rows


@router.post("/strategies/{key}/toggle")
def toggle_strategy(key: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    try:
        get_strategy(key)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if key == "manual":
        raise HTTPException(status_code=400, detail="Manual entry is always available from the terminal")
    row = db.scalar(select(StrategySetting).where(StrategySetting.user_id == user.id, StrategySetting.strategy_key == key))
    if not row:
        row = StrategySetting(user_id=user.id, strategy_key=key, enabled=True)
        db.add(row)
    else:
        row.enabled = not row.enabled
    db.commit()
    return {"key": key, "enabled": row.enabled}


@router.get("/research/knowledge")
def research_knowledge(user: User = Depends(current_user)):
    return {
        "items": KNOWLEDGE,
        "missing": [
            "The candlestick book was read. Its profit claims were not independently verified.",
            "No economic calendar feed is connected.",
            "No COT, options-chain, or institutional-position feed is connected.",
            "Named trader methods are not treated as proof.",
        ],
    }


@router.get("/scanner")
def scanner(account_id: str, timeframe: str = "15m", user: User = Depends(current_user), db: Session = Depends(get_db)):
    account = _owned_account(db, user, account_id)
    market = getattr(account, "market", None) or "crypto"
    if market in {"forex", "options", "gold"}:
        result = _guard(lambda: run_cycle(db, user, account, [], timeframe, set(), execute=False))
        return result["scan"]
    settings = db.get(UserSetting, user.id)
    symbols = [item.strip().upper() for item in (settings.watchlist if settings else "").split(",") if item.strip()] or DEFAULT_SYMBOLS
    enabled = {
        row.strategy_key
        for row in db.scalars(select(StrategySetting).where(StrategySetting.user_id == user.id, StrategySetting.enabled.is_(True)))
    }
    result = _guard(lambda: scan_markets(db, user, account, symbols, timeframe, enabled))
    return result


def _bot_payload(state: BotState | None) -> dict:
    if not state:
        return {"running": False, "paused": False, "state": "stopped"}
    paused = bool(getattr(state, "paused", False))
    return {
        "running": state.running,
        "paused": paused,
        "state": "paused" if state.running and paused else "running" if state.running else "stopped",
        "started_at": state.started_at.isoformat() if getattr(state, "started_at", None) else None,
        "account_id": state.account_id,
        "timeframe": state.timeframe,
        "interval_seconds": state.interval_seconds,
        "watchlist": state.watchlist,
        "last_run_at": state.last_run_at.isoformat() if state.last_run_at else None,
        "last_error": state.last_error,
        "last_summary": state.last_summary,
    }


def _user_bots(db: Session, user_id: str) -> list[BotState]:
    return list(db.scalars(select(BotState).where(BotState.user_id == user_id)))


def _owned_bot(db: Session, user: User, account_id: str | None) -> BotState | None:
    if not account_id:
        return None
    state = db.get(BotState, account_id)
    if state is None or state.user_id != user.id:
        return None
    return state


def _start_account_bot(db: Session, user: User, account: Account, timeframe: str, interval_seconds: int, watchlist: str | None = None) -> dict:
    market = getattr(account, "market", None) or "crypto"
    if market != "crypto" and account.environment != "simulated":
        raise HTTPException(status_code=400, detail="Forex, options, and gold real or demo brokers are not connected. This mode cannot start.")
    if account.environment == "live" and not (get_settings().exbot_allow_live and account.live_authorized):
        raise HTTPException(status_code=403, detail="The bot will not start on a live account that is not armed.")
    if account.kill_switch or account.trading_locked:
        raise HTTPException(status_code=400, detail=account.lock_reason or "This book is locked. Clear the lock before starting.")
    state = db.get(BotState, account.id) or BotState(user_id=user.id, account_id=account.id)
    state.user_id = user.id
    state.running = True
    state.paused = False
    state.started_at = utcnow()
    state.timeframe = timeframe
    state.interval_seconds = max(30, min(interval_seconds, 3600))
    if watchlist:
        state.watchlist = watchlist
    elif market == "crypto":
        state.watchlist = CRYPTO_WATCHLIST
    elif market == "forex":
        state.watchlist = ",".join(FOREX_PAIRS)
    elif market == "options":
        state.watchlist = ",".join(CRYPTO_PAIRS[:3])
    elif market == "gold":
        state.watchlist = GOLD_SYMBOL
    if market == "crypto":
        _enable_crypto_bot(db, user)
    note = "Scanning the crypto watchlist. A cycle takes the single best signal that clears risk, then exits at the stop, the target, or the trailed stop."
    if market == "forex":
        note = "This Forex book paper-trades weekday London and New York hours. Weekends and night hours stay closed. Fills are not broker fills."
    elif market == "options":
        note = "This options book is scanning model contracts. It will not send an order."
    elif market == "gold":
        note = "This gold book paper-trades XAU/USD on the 50-day trend. Weekends stay closed. Fills are not broker fills."
    elif account.environment == "demo":
        note = "Scanning the crypto watchlist on the demo venue. Orders go only to that venue's demo host."
    state.last_error = ""
    state.last_summary = json.dumps({"placed": None, "notes": [note], "ranked": 0})
    db.add(state)
    if market in {"forex", "options", "gold"}:
        enabled = {
            row.strategy_key
            for row in db.scalars(select(StrategySetting).where(StrategySetting.user_id == user.id, StrategySetting.enabled.is_(True)))
        }
        symbols = [item.strip().upper() for item in (state.watchlist or "").split(",") if item.strip()]
        try:
            result = run_cycle(db, user, account, symbols, state.timeframe, enabled, execute=True)
            state.last_summary = json.dumps(
                {"placed": result["placed"], "notes": result["notes"], "ranked": len(result["scan"]["ranked"])}
            )[:4000]
            state.last_error = ""
        except Exception as exc:
            state.last_error = str(exc)[:500]
        state.last_run_at = utcnow()
    audit(db, user.id, "bot_started", f"{account.environment} {market}")
    return {
        "running": True,
        "environment": account.environment,
        "market": market,
        "account_id": account.id,
        "executes_orders": market == "crypto" or (market in {"forex", "gold"} and account.environment == "simulated"),
        "note": note,
    }


def _paper_books_for_start(db: Session, user: User) -> list[Account]:
    _ensure_market_books(db, user)
    accounts = list(db.scalars(select(Account).where(Account.user_id == user.id, Account.environment == "simulated")))
    chosen = []
    for market in ("crypto", "forex", "options", "gold"):
        books = [row for row in accounts if (getattr(row, "market", None) or "crypto") == market]
        if not books:
            continue
        running = next((row for row in books if (state := db.get(BotState, row.id)) and state.running), None)
        chosen.append(running or books[0])
    return chosen


@router.post("/bot/start")
def start_bot(body: BotBody, user: User = Depends(current_user), db: Session = Depends(get_db)):
    account = _owned_account(db, user, body.account_id)
    payload = _start_account_bot(db, user, account, body.timeframe, body.interval_seconds, body.watchlist)
    db.commit()
    return payload


@router.post("/bot/start-all")
def start_all_bots(user: User = Depends(current_user), db: Session = Depends(get_db)):
    started = []
    skipped = []
    for account in _paper_books_for_start(db, user):
        try:
            started.append(_start_account_bot(db, user, account, "15m" if (account.market or "crypto") != "gold" else "1d", 60))
        except HTTPException as exc:
            skipped.append({"account_id": account.id, "market": account.market, "reason": exc.detail})
    db.commit()
    return {
        "running": True,
        "started": started,
        "skipped": skipped,
        "note": "Each simulated book keeps its own bot. Starting one book leaves the others running.",
    }


@router.post("/bot/stop")
def stop_bot(account_id: str | None = None, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if account_id:
        state = _owned_bot(db, user, account_id)
        if state:
            state.running = False
            state.paused = False
    else:
        for state in _user_bots(db, user.id):
            state.running = False
            state.paused = False
    db.commit()
    return {"running": False, "paused": False, "account_id": account_id}


@router.post("/bot/pause")
def pause_bot(account_id: str | None = None, user: User = Depends(current_user), db: Session = Depends(get_db)):
    states = [_owned_bot(db, user, account_id)] if account_id else [row for row in _user_bots(db, user.id) if row.running]
    states = [row for row in states if row and row.running]
    if not states:
        raise HTTPException(status_code=400, detail="The bot is not running.")
    for state in states:
        state.paused = True
    db.commit()
    return {"running": True, "paused": True, "account_id": account_id}


@router.post("/bot/resume")
def resume_bot(account_id: str | None = None, user: User = Depends(current_user), db: Session = Depends(get_db)):
    states = [_owned_bot(db, user, account_id)] if account_id else [row for row in _user_bots(db, user.id) if row.running]
    states = [row for row in states if row and row.running]
    if not states:
        raise HTTPException(status_code=400, detail="The bot is not running.")
    for state in states:
        state.paused = False
    db.commit()
    return {"running": True, "paused": False, "account_id": account_id}


@router.get("/bot/status")
def bot_status(account_id: str | None = None, user: User = Depends(current_user), db: Session = Depends(get_db)):
    bots = _user_bots(db, user.id)
    payload = [_bot_payload(row) | {"market": (db.get(Account, row.account_id).market if db.get(Account, row.account_id) else "")} for row in bots]
    if account_id:
        state = _owned_bot(db, user, account_id)
        body = _bot_payload(state)
        body["bots"] = payload
        body["running_count"] = sum(1 for row in bots if row.running)
        return body
    running = [row for row in bots if row.running]
    def _stamp(row: BotState):
        value = row.last_run_at or row.started_at
        if value is None:
            return ""
        return value.isoformat()

    latest = max(bots, key=_stamp, default=None) if bots else None
    body = _bot_payload(latest if running else None)
    if running:
        body["running"] = True
        body["paused"] = all(bool(row.paused) for row in running)
        body["state"] = "paused" if body["paused"] else "running"
        body["account_id"] = running[0].account_id
    body["bots"] = payload
    body["running_count"] = len(running)
    return body


@router.post("/bot/cycle")
def cycle(account_id: str, execute: bool = False, timeframe: str = "15m", user: User = Depends(current_user), db: Session = Depends(get_db)):
    account = _owned_account(db, user, account_id)
    if execute and account.environment == "live" and not (get_settings().exbot_allow_live and account.live_authorized):
        raise HTTPException(status_code=403, detail="Live execution is not authorized")
    settings = db.get(UserSetting, user.id)
    symbols = [item.strip().upper() for item in ((settings.watchlist if settings else "") or "").split(",") if item.strip()]
    enabled = {
        row.strategy_key
        for row in db.scalars(select(StrategySetting).where(StrategySetting.user_id == user.id, StrategySetting.enabled.is_(True)))
    }
    result = _guard(lambda: run_cycle(db, user, account, symbols or DEFAULT_SYMBOLS, timeframe, enabled, execute=execute))
    db.commit()
    return {"notes": result["notes"], "placed": result["placed"], "ranked": result["scan"]["ranked"], "errors": result["scan"]["errors"]}


@router.get("/risk")
def get_risk(account_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    account = _owned_account(db, user, account_id)
    return _money_account(account)


@router.put("/risk")
def save_risk(body: RiskBody, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    account = _owned_account(db, user, body.account_id)
    account.risk_per_trade = q(body.risk_per_trade)
    account.max_position_pct = q(body.max_position_pct)
    account.max_daily_loss_pct = q(body.max_daily_loss_pct)
    account.max_drawdown_pct = q(body.max_drawdown_pct)
    account.max_open_positions = body.max_open_positions
    account.max_leverage = q(body.max_leverage)
    account.max_portfolio_exposure = q(body.max_portfolio_exposure)
    account.max_correlated_exposure = q(body.max_correlated_exposure)
    account.min_reward_risk = q(body.min_reward_risk)
    if body.forex_lot_units is not None:
        account.forex_lot_units = q(body.forex_lot_units)
    account.risk_configured = True
    audit(db, user.id, "risk_saved", account.id, client_ip(request))
    db.commit()
    return _money_account(account)


@router.post("/risk/kill")
def kill(account_id: str, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    account = _owned_account(db, user, account_id)
    account.kill_switch = True
    for order in db.scalars(select(Order).where(Order.account_id == account.id, Order.status.in_(["open", "pending", "partially_filled"]))):
        if account.environment == "simulated":
            order.status = "cancelled"
    audit(db, user.id, "kill_switch", account.id, client_ip(request))
    notify(db, user.id, "Kill switch", "New risk is blocked and resting simulated orders were cancelled.", "critical")
    db.commit()
    return {"kill_switch": True}


@router.post("/risk/flatten")
def flatten(account_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    account = _owned_account(db, user, account_id)
    notes = _guard(lambda: protect_positions(db, user, account))
    closed = []
    for position in open_positions(db, account.id):
        order = _guard(lambda: close_position(db, user, position.id, "Emergency flatten", emergency=True))
        closed.append(order.id)
    return {"closed_orders": closed, "notes": notes}


@router.post("/risk/unlock")
def unlock(account_id: str, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    account = _owned_account(db, user, account_id)
    account.trading_locked = False
    account.lock_reason = ""
    account.kill_switch = False
    audit(db, user.id, "risk_unlock", account.id, client_ip(request))
    db.commit()
    return {"trading_locked": False, "kill_switch": False}


@router.post("/risk/live/arm")
def arm_live(body: ArmBody, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if not get_settings().exbot_allow_live:
        raise HTTPException(status_code=403, detail="EXBOT_ALLOW_LIVE is false. Live trading stays disabled.")
    if body.confirmation != "ENABLE LIVE TRADING" or not body.acknowledge_risk:
        raise HTTPException(status_code=400, detail="Type ENABLE LIVE TRADING and acknowledge the risk.")
    account = _owned_account(db, user, body.account_id)
    if account.environment != "live":
        raise HTTPException(status_code=400, detail="Only a live account can be armed. Simulated and demo accounts never become live.")
    if not account.risk_configured:
        raise HTTPException(status_code=400, detail="Save risk settings before arming live trading.")
    credential = db.scalar(
        select(ExchangeCredential).where(
            ExchangeCredential.user_id == user.id,
            ExchangeCredential.exchange == account.exchange,
            ExchangeCredential.environment == "live",
            ExchangeCredential.last_test_status == "ok",
        )
    )
    if not credential:
        raise HTTPException(status_code=400, detail="A successful live connection test is required before arming.")
    account.live_authorized = True
    account.live_authorized_at = utcnow()
    audit(db, user.id, "live_armed", account.exchange, client_ip(request))
    db.commit()
    return {"live_authorized": True}


@router.get("/exchanges")
def exchanges(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = list(db.scalars(select(ExchangeCredential).where(ExchangeCredential.user_id == user.id)))
    ccxt_info = {"available": False, "detail": ""}
    try:
        import ccxt

        ccxt_info = {"available": True, "version": ccxt.__version__}
    except Exception as exc:
        ccxt_info = {"available": False, "detail": str(exc.__class__.__name__)}
    return {
        "live_trading_enabled": get_settings().exbot_allow_live,
        "ccxt": ccxt_info,
        "credentials": [
            {
                "exchange": row.exchange,
                "environment": row.environment,
                "api_key_masked": row.api_key_masked,
                "last_test_status": row.last_test_status,
                "last_test_message": row.last_test_message,
                "last_tested_at": row.last_tested_at.isoformat() if row.last_tested_at else None,
            }
            for row in rows
        ],
        "venues": [
            {"id": "binance", "demo_host": "testnet.binance.vision", "live_host": "api.binance.com"},
            {"id": "bybit", "demo_host": "api-demo.bybit.com", "live_host": "api.bybit.com"},
            {"id": "okx", "demo_host": "www.okx.com", "demo_header": "x-simulated-trading: 1", "live_host": "www.okx.com"},
        ],
    }


@router.put("/exchanges/credentials")
def save_credentials(body: CredentialBody, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    exchange = body.exchange.lower()
    environment = body.environment.lower()
    if exchange not in {"binance", "bybit", "okx"} or environment not in {"demo", "live"}:
        raise HTTPException(status_code=400, detail="Unsupported exchange or environment")
    if not body.api_key.strip() or not body.api_secret.strip():
        raise HTTPException(status_code=400, detail="Enter the API key and secret for this user.")
    if exchange == "okx" and not body.passphrase.strip():
        raise HTTPException(status_code=400, detail="OKX requires a passphrase.")
    try:
        probe = build_client(exchange, environment, body.api_key.strip(), body.api_secret.strip(), body.passphrase.strip(), orders_enabled=False)
    except (SafetyError, TradingError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    try:
        read_venue(probe, exchange)
        verdict = permission_verdict(probe, exchange)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"The key was not stored. {str(exc)[:300]}") from exc
    finally:
        probe.close()
    if not verdict["trade_ready"]:
        raise HTTPException(status_code=400, detail=verdict["message"] + " " + " ".join(verdict["checks"]))
    row = db.scalar(
        select(ExchangeCredential).where(
            ExchangeCredential.user_id == user.id,
            ExchangeCredential.exchange == exchange,
            ExchangeCredential.environment == environment,
        )
    )
    if not row:
        row = ExchangeCredential(user_id=user.id, exchange=exchange, environment=environment)
        db.add(row)
    row.api_key_encrypted = encrypt_secret(body.api_key.strip())
    row.api_secret_encrypted = encrypt_secret(body.api_secret.strip())
    row.passphrase_encrypted = encrypt_secret(body.passphrase.strip())
    row.api_key_masked = mask_secret(body.api_key.strip())
    row.last_test_status = "ok"
    row.last_test_message = verdict["message"][:500]
    row.last_tested_at = utcnow()
    row.updated_at = utcnow()
    audit(db, user.id, "credentials_saved", f"{exchange} {environment}", client_ip(request))
    db.commit()
    return {"exchange": exchange, "environment": environment, "api_key_masked": row.api_key_masked}


def _stored_secrets(db: Session, user: User, exchange: str, environment: str, body: CredentialBody) -> tuple[str, str, str]:
    if body.api_key.strip():
        return body.api_key.strip(), body.api_secret.strip(), body.passphrase.strip()
    key, secret, passphrase = load_credentials(db, user, exchange, environment)
    if not key or not secret:
        raise HTTPException(
            status_code=400,
            detail="Save your own API key and secret first. EXBOT does not use a shared default key.",
        )
    return key, secret, passphrase


def _remember_test(db: Session, user: User, exchange: str, environment: str, status: str, message: str) -> None:
    row = db.scalar(
        select(ExchangeCredential).where(
            ExchangeCredential.user_id == user.id,
            ExchangeCredential.exchange == exchange,
            ExchangeCredential.environment == environment,
        )
    )
    if not row:
        return
    row.last_test_status = status
    row.last_test_message = message[:500]
    row.last_tested_at = utcnow()


@router.post("/exchanges/test")
def test_exchange(body: CredentialBody, user: User = Depends(current_user), db: Session = Depends(get_db)):
    exchange = body.exchange.lower()
    environment = body.environment.lower()
    if exchange not in {"binance", "bybit", "okx"} or environment not in {"demo", "live"}:
        raise HTTPException(status_code=400, detail="Unsupported exchange or environment")
    key, secret, passphrase = _stored_secrets(db, user, exchange, environment, body)
    try:
        client = build_client(exchange, environment, key, secret, passphrase, orders_enabled=False)
    except (SafetyError, TradingError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    try:
        balances, message, permissions = read_venue(client, exchange)
        verdict = permission_verdict(client, exchange)
        ready = bool(verdict["trade_ready"])
        result = {
            "ok": ready,
            "trade_ready": ready,
            "balances": balances[:20],
            "permissions": permissions,
            "checks": verdict["checks"],
            "message": verdict["message"] if not ready else message,
            "quote_cash": f(quote_free(balances)),
        }
        status = "ok" if ready else "failed"
    except Exception as exc:
        result = {"ok": False, "trade_ready": False, "message": str(exc)[:400], "checks": [str(exc)[:400]], "balances": [], "quote_cash": 0}
        status = "failed"
    finally:
        client.close()
    _remember_test(db, user, exchange, environment, status, result["message"])
    db.commit()
    return result


@router.post("/exchanges/use")
def use_exchange(body: UseExchangeBody, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Attach this user's saved keys to their own demo or live book and copy free quote cash."""
    exchange = body.exchange.lower()
    environment = body.environment.lower()
    if exchange not in {"binance", "bybit", "okx"} or environment not in {"demo", "live"}:
        raise HTTPException(status_code=400, detail="Unsupported exchange or environment")
    key, secret, passphrase = load_credentials(db, user, exchange, environment)
    if not key or not secret or (exchange == "okx" and not passphrase):
        raise HTTPException(
            status_code=400,
            detail="Save your own API key and secret first. EXBOT does not use a shared default key.",
        )
    try:
        client = build_client(exchange, environment, key, secret, passphrase, orders_enabled=False)
    except (SafetyError, TradingError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    try:
        balances, message, _permissions = read_venue(client, exchange)
        verdict = permission_verdict(client, exchange)
        if not verdict["trade_ready"]:
            _remember_test(db, user, exchange, environment, "failed", verdict["message"])
            db.commit()
            raise HTTPException(status_code=400, detail=verdict["message"] + " " + " ".join(verdict["checks"]))
    except HTTPException:
        raise
    except Exception as exc:
        _remember_test(db, user, exchange, environment, "failed", str(exc)[:500])
        db.commit()
        raise HTTPException(status_code=502, detail=f"Connection failed: {str(exc)[:300]}") from exc
    finally:
        client.close()
    _remember_test(db, user, exchange, environment, "ok", message)
    cash = q(quote_free(balances))
    account = db.scalar(
        select(Account).where(
            Account.user_id == user.id,
            Account.exchange == exchange,
            Account.environment == environment,
        )
    )
    if account and open_positions(db, account.id):
        db.commit()
        raise HTTPException(
            status_code=400,
            detail="This book has open positions. Close them before replacing cash with the venue balance.",
        )
    if account is None:
        account = Account(
            user_id=user.id,
            name=f"{exchange.title()} {environment}",
            environment=environment,
            exchange=exchange,
            cash="0",
            equity_peak=cash,
            day_start_equity=cash,
            day_key=datetime.now(timezone.utc).strftime("%Y-%m-%d"),
            live_authorized=False,
        )
        db.add(account)
        db.flush()
        if cash > 0:
            post(db, account, cash, "deposit", f"Opening balance from {exchange} {environment}")
    else:
        delta = q(cash - D(account.cash))
        if delta != 0:
            post(db, account, delta, "venue_sync", f"Synced free quote balance from {exchange}")
            shift_capital_baselines(account, delta)
        account.equity_peak = q(max(D(account.equity_peak), cash))
    orders_enabled = environment == "demo" or (get_settings().exbot_allow_live and account.live_authorized)
    note = (
        "Demo orders can only go to the official demo host."
        if environment == "demo"
        else "Balance is loaded. Live orders stay off until EXBOT_ALLOW_LIVE is true and you arm this book with ENABLE LIVE TRADING."
    )
    audit(db, user.id, "exchange_selected", f"{exchange} {environment} cash {f(account.cash)}", client_ip(request))
    db.commit()
    return {
        "account_id": account.id,
        "name": account.name,
        "environment": environment,
        "exchange": exchange,
        "cash": f(account.cash),
        "balances": balances[:20],
        "message": message,
        "live_authorized": account.live_authorized,
        "orders_enabled": orders_enabled,
        "note": note,
    }


@router.post("/exchanges/reconcile")
def reconcile(account_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    account = _owned_account(db, user, account_id)
    if account.environment == "simulated":
        local = [
            _order_payload(order)
            for order in db.scalars(select(Order).where(Order.account_id == account.id, Order.status.in_(["open", "partially_filled"])))
        ]
        return {"source": "simulator", "remote": None, "local_open_orders": local, "note": "The simulator is the book of record."}
    try:
        client = venue_client(db, user, account)
    except (SafetyError, TradingError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    try:
        if account.exchange == "binance":
            remote = client.open_orders()
        elif account.exchange == "bybit":
            remote = client.open_orders("BTC/USDT")
        else:
            remote = {"status": "unavailable", "detail": "OKX open-order reconciliation is not mapped yet. No orders were sent."}
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Reconciliation failed: {exc}") from exc
    finally:
        client.close()
    local = [
        _order_payload(order)
        for order in db.scalars(select(Order).where(Order.account_id == account.id, Order.status.in_(["open", "partially_filled"])))
    ]
    return {"source": account.exchange, "environment": account.environment, "remote": remote, "local_open_orders": local}


@router.post("/backtests")
def create_backtest(body: BacktestBody, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if body.end <= body.start:
        raise HTTPException(status_code=400, detail="End must be after start")
    try:
        strategy = get_strategy(body.strategy)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    start = body.start if body.start.tzinfo else body.start.replace(tzinfo=timezone.utc)
    end = body.end if body.end.tzinfo else body.end.replace(tzinfo=timezone.utc)
    frame = _guard(lambda: fetch_klines(body.symbol.upper(), body.timeframe, start=start, end=end))
    from app.backtesting.engine import research_bundle

    benchmark = None
    if body.strategy == "statistical_arbitrage":
        benchmark = _guard(lambda: fetch_klines("BTC/USDT", body.timeframe, start=start, end=end))
    report = research_bundle(
        frame,
        strategy,
        symbol=body.symbol.upper(),
        timeframe=body.timeframe,
        starting_balance=body.starting_balance,
        fee_rate=body.fee_rate,
        slippage_bps=body.slippage_bps,
        spread_bps=body.spread_bps,
        allow_short=body.allow_short,
        benchmark_df=benchmark,
    )
    run = BacktestRun(
        user_id=user.id,
        strategy_key=body.strategy,
        symbol=body.symbol.upper(),
        timeframe=body.timeframe,
        exchange="binance_public",
        start_at=start,
        end_at=end,
        starting_balance=q(body.starting_balance),
        params_json=json.dumps(body.model_dump(mode="json"), default=str),
        metrics_json=json.dumps(report["metrics"], default=str),
        trades_json=json.dumps(report["trades"], default=str),
        equity_json=json.dumps(report["equity"][:: max(1, len(report["equity"]) // 400)], default=str),
        monthly_json=json.dumps(report["monthly"], default=str),
        extra_json=json.dumps(
            {
                "walk_forward": report["walk_forward"],
                "in_sample": report["in_sample"],
                "out_of_sample": report["out_of_sample"],
                "overfitting": report["overfitting"],
                "monte_carlo": report["monte_carlo"],
                "assumptions": report["assumptions"],
                "candle_source": "binance_public_rest",
                "bars": len(frame),
                "validation": validation_status(report["metrics"], report),
            },
            default=str,
        ),
    )
    db.add(run)
    db.commit()
    return {"id": run.id, "metrics": report["metrics"], "monthly": report["monthly"], "extra": json.loads(run.extra_json), "trades": report["trades"][:200], "equity": json.loads(run.equity_json)}


@router.get("/backtests")
def backtests(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = list(db.scalars(select(BacktestRun).where(BacktestRun.user_id == user.id).order_by(BacktestRun.created_at.desc()).limit(20)))
    return [
        {
            "id": row.id,
            "strategy": row.strategy_key,
            "symbol": row.symbol,
            "timeframe": row.timeframe,
            "created_at": row.created_at.isoformat(),
            "metrics": json.loads(row.metrics_json or "{}"),
        }
        for row in rows
    ]


@router.get("/backtests/{run_id}")
def backtest_detail(run_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    row = db.get(BacktestRun, run_id)
    if not row or row.user_id != user.id:
        raise HTTPException(status_code=404, detail="Backtest not found")
    return {
        "id": row.id,
        "strategy": row.strategy_key,
        "symbol": row.symbol,
        "timeframe": row.timeframe,
        "metrics": json.loads(row.metrics_json or "{}"),
        "trades": json.loads(row.trades_json or "[]"),
        "equity": json.loads(row.equity_json or "[]"),
        "monthly": json.loads(row.monthly_json or "[]"),
        "extra": json.loads(row.extra_json or "{}"),
    }


@router.get("/news")
def news(asset: str | None = None, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return {"articles": list_news(db, asset=asset)}


@router.post("/news/refresh")
def news_refresh(user: User = Depends(current_user), db: Session = Depends(get_db)):
    result = refresh_news(db)
    notify(db, user.id, "News refresh", f"Stored {result['added']} new articles.", "info")
    db.commit()
    return result


@router.post("/analyst/report")
def analyst(account_id: str, timeframe: str = "1h", user: User = Depends(current_user), db: Session = Depends(get_db)):
    account = _owned_account(db, user, account_id)
    settings = db.get(UserSetting, user.id)
    symbols = [item.strip().upper() for item in ((settings.watchlist if settings else "") or "").split(",") if item.strip()]
    enabled = {
        row.strategy_key
        for row in db.scalars(select(StrategySetting).where(StrategySetting.user_id == user.id, StrategySetting.enabled.is_(True)))
    }
    scan = _guard(lambda: scan_markets(db, user, account, (symbols or DEFAULT_SYMBOLS)[:5], timeframe, enabled))
    articles = list_news(db)
    report = build_report(db, user, account, scan, articles)
    return report


@router.get("/models")
def models(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = list(db.scalars(select(ModelVersion).where(ModelVersion.user_id == user.id).order_by(ModelVersion.created_at.desc())))
    return [
        {
            "id": row.id,
            "name": row.name,
            "algorithm": row.algorithm,
            "symbol": row.symbol,
            "timeframe": row.timeframe,
            "status": row.status,
            "metrics": json.loads(row.metrics_json or "{}"),
            "feature_importance": json.loads(row.feature_importance_json or "{}"),
            "created_at": row.created_at.isoformat(),
        }
        for row in rows
    ]


@router.post("/models/train")
def train(body: TrainBody, user: User = Depends(current_user), db: Session = Depends(get_db)):
    frame = _guard(lambda: fetch_klines(body.symbol.upper(), body.timeframe, limit=800))
    from app.machine_learning.train import ModelError, dumps, save_artifact, train_models

    try:
        trained = train_models(frame, body.symbol.upper(), body.timeframe)
    except ModelError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    row = ModelVersion(
        user_id=user.id,
        name=f"{body.symbol.upper()} {body.timeframe} {trained['algorithm']}",
        algorithm=trained["algorithm"],
        symbol=body.symbol.upper(),
        timeframe=body.timeframe,
        status="candidate",
        metrics_json=dumps(trained["metrics"]),
        feature_importance_json=dumps(trained["feature_importance"]),
    )
    db.add(row)
    db.flush()
    row.artifact_path = save_artifact(trained["model"], row.id)
    db.commit()
    return {"id": row.id, "status": row.status, "metrics": trained["metrics"], "feature_importance": trained["feature_importance"]}


@router.post("/models/{model_id}/promote")
def promote(model_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    row = db.get(ModelVersion, model_id)
    if not row or row.user_id != user.id:
        raise HTTPException(status_code=404, detail="Model not found")
    metrics = json.loads(row.metrics_json or "{}")
    if not metrics.get("beats_baseline"):
        raise HTTPException(status_code=400, detail="Promotion refused. The held-out Brier score did not beat the base rate.")
    for other in db.scalars(select(ModelVersion).where(ModelVersion.user_id == user.id, ModelVersion.status == "active")):
        other.status = "archived"
    row.status = "active"
    audit(db, user.id, "model_promoted", row.id)
    db.commit()
    return {"id": row.id, "status": row.status, "note": "Active models are research context. They cannot place orders."}


@router.post("/models/{model_id}/rollback")
def rollback(model_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    row = db.get(ModelVersion, model_id)
    if not row or row.user_id != user.id:
        raise HTTPException(status_code=404, detail="Model not found")
    row.status = "rolled_back"
    audit(db, user.id, "model_rolled_back", row.id)
    db.commit()
    return {"id": row.id, "status": row.status}


@router.get("/notifications")
def notifications(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = list(db.scalars(select(Notification).where(Notification.user_id == user.id).order_by(Notification.created_at.desc()).limit(100)))
    return [
        {"id": row.id, "level": row.level, "title": row.title, "body": row.body, "read": row.read, "created_at": row.created_at.isoformat()}
        for row in rows
    ]


@router.post("/notifications/{note_id}/read")
def read_notification(note_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    row = db.get(Notification, note_id)
    if not row or row.user_id != user.id:
        raise HTTPException(status_code=404, detail="Notification not found")
    row.read = True
    db.commit()
    return {"id": row.id, "read": True}


@router.get("/settings")
def get_settings_route(user: User = Depends(current_user), db: Session = Depends(get_db)):
    row = db.get(UserSetting, user.id)
    return {
        "watchlist": row.watchlist if row else "",
        "default_timeframe": row.default_timeframe if row else "1h",
        "llm_base_url": row.llm_base_url if row else "",
        "llm_model": row.llm_model if row else "",
        "llm_configured": bool(row and row.llm_api_key_encrypted) or bool(get_settings().llm_api_key),
        "live_trading_enabled": get_settings().exbot_allow_live,
    }


@router.put("/settings")
def save_settings(body: PrefBody, user: User = Depends(current_user), db: Session = Depends(get_db)):
    row = db.get(UserSetting, user.id) or UserSetting(user_id=user.id)
    if body.watchlist is not None:
        symbols = [item.strip().upper() for item in body.watchlist.split(",") if item.strip()]
        for symbol in symbols:
            if "/" not in symbol:
                raise HTTPException(status_code=400, detail=f"Invalid symbol {symbol}")
        row.watchlist = ",".join(symbols)
    if body.default_timeframe is not None:
        if body.default_timeframe not in TIMEFRAMES:
            raise HTTPException(status_code=400, detail="Unsupported timeframe")
        row.default_timeframe = body.default_timeframe
    if body.llm_base_url is not None:
        row.llm_base_url = body.llm_base_url.strip()
    if body.llm_model is not None:
        row.llm_model = body.llm_model.strip()
    if body.llm_api_key:
        row.llm_api_key_encrypted = encrypt_secret(body.llm_api_key.strip())
    db.add(row)
    db.commit()
    return {"saved": True}


MODE_CATALOG = (
    ("crypto_simulated", "Crypto", "crypto", "simulated", "Simulated", False, True),
    ("crypto_live", "Crypto", "crypto", "live", "Real", True, True),
    ("crypto_testnet", "Crypto", "crypto", "demo", "Testnet", True, True),
    ("forex_simulated", "Forex", "forex", "simulated", "Simulated", False, True),
    ("forex_live", "Forex", "forex", "live", "Real", True, False),
    ("forex_testnet", "Forex", "forex", "demo", "Testnet", True, False),
    ("options_simulated", "Options", "options", "simulated", "Simulated", False, True),
    ("options_live", "Options", "options", "live", "Real", True, False),
    ("gold_simulated", "XAUUSD", "gold", "simulated", "Simulated", False, True),
    ("gold_live", "XAUUSD", "gold", "live", "Real", True, False),
)


@router.get("/modes")
def trading_modes(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Operating modes. Unavailable brokers stay unavailable."""
    _ensure_market_books(db, user)
    accounts = list(db.scalars(select(Account).where(Account.user_id == user.id)))
    credentials = list(db.scalars(select(ExchangeCredential).where(ExchangeCredential.user_id == user.id)))
    states = {
        row.account_id: row
        for row in db.scalars(select(BotState).where(BotState.user_id == user.id))
    }
    modes = []
    for mode_id, group, market, environment, label, needs_credentials, can_execute in MODE_CATALOG:
        book = next(
            (
                row
                for row in accounts
                if (getattr(row, "market", None) or "crypto") == market and row.environment == environment
            ),
            None,
        )
        credential = next(
            (row for row in credentials if row.environment == environment and (book is None or not book.exchange or row.exchange == book.exchange)),
            None,
        )
        connected = book is not None
        reason = ""
        if market != "crypto" and environment != "simulated":
            connected = False
            reason = "No forex, options, or gold broker is connected. OANDA, Interactive Brokers, MetaTrader, and a gold venue are not integrated."
        elif needs_credentials and (credential is None or credential.last_test_status != "ok"):
            reason = "Save a trade-only key and load the balance before this mode can start."
        elif environment == "live" and not get_settings().exbot_allow_live:
            reason = "Live orders are disabled on this server."
        elif environment == "live" and book is not None and not book.live_authorized:
            reason = "Arm this live book with ENABLE LIVE TRADING before the bot can start."
        elif market == "forex":
            reason = "Forex simulation can start. It paper-trades weekday London and New York hours, and it stays flat on weekends and at night."
        elif market == "options":
            reason = "Options simulation can start. It prices model contracts and does not send an order."
        elif market == "gold":
            reason = "Gold simulation can start. It paper-trades XAU/USD on the 50-day trend and stays flat on weekends."
        state = states.get(book.id) if book else None
        running = bool(state and state.running and not getattr(state, "paused", False))
        modes.append(
            {
                "id": mode_id,
                "group": group,
                "market": market,
                "environment": environment,
                "label": label,
                "credentials_required": needs_credentials,
                "can_execute": can_execute and connected and not reason.startswith("Save") and not reason.startswith("Arm") and not reason.startswith("Live orders") and not reason.startswith("No forex"),
                "connected": connected,
                "account_id": book.id if book else None,
                "cash": f(book.cash) if book else None,
                "equity": (_marked(db, book).get("equity") if book else None),
                "display_currency": (getattr(book, "display_currency", None) or "USD") if book else "USD",
                "exchange": book.exchange if book else "",
                "live_authorized": bool(book.live_authorized) if book else False,
                "connection": "connected" if connected and (not needs_credentials or (credential and credential.last_test_status == "ok")) else "credentials_required" if needs_credentials and not reason.startswith("No forex") else "unavailable",
                "reason": reason,
                "bot_running": running,
            }
        )
    db.commit()
    return {"modes": modes, "live_trading_enabled": get_settings().exbot_allow_live}


@router.get("/markets/summary")
def markets_summary(user: User = Depends(current_user), db: Session = Depends(get_db)):
    _ensure_market_books(db, user)
    grouped = {"crypto": [], "forex": [], "options": [], "gold": []}
    for account in db.scalars(select(Account).where(Account.user_id == user.id).order_by(Account.created_at.asc())):
        market = getattr(account, "market", None) or "crypto"
        snap = _marked(db, account)
        grouped.setdefault(market, []).append(_money_account(account, snap))
    db.commit()
    return {
        "markets": grouped,
        "live_trading_enabled": get_settings().exbot_allow_live,
        "notes": [
            "Crypto spot uses the existing engine. Futures and swaps stay disabled.",
            "Forex paper uses ECB reference rates plus a fixed spread. It is not a broker fill.",
            "Options figures are Black-Scholes estimates. Contract backtests stay refused without a historical chain.",
            "Live Forex and options brokers are not connected.",
            "Gold paper uses a public XAUUSD spot plus a fixed spread. It is not a broker fill. Real gold cannot start without a broker.",
        ],
    }


@router.get("/markets/rank")
def markets_rank(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = []
    for account in db.scalars(select(Account).where(Account.user_id == user.id)):
        history = strategy_history(closed_positions(db, account.id))
        market = getattr(account, "market", None) or "crypto"
        for key, stats in history.items():
            sample = int(stats["trades"])
            eligible = sample >= 30 and stats.get("profit_factor") is not None
            rows.append({
                "market": market,
                "account_id": account.id,
                "strategy": key,
                "trades": sample,
                "net_pnl": stats["net_pnl"],
                "win_rate": stats["win_rate"],
                "profit_factor": stats["profit_factor"],
                "expectancy": stats["expectancy"],
                "eligible": eligible,
                "reason": "Ranked only as a research record." if eligible else "Fewer than 30 closed trades. Not ranked as a robust strategy.",
            })
    rows.sort(key=lambda item: (item["eligible"], item["profit_factor"] or 0), reverse=True)
    return {"rankings": rows, "note": "A high in-sample profit factor is not a forecast. Thin samples are left unranked."}


@router.get("/forex/scan")
def forex_scan(user: User = Depends(current_user)):
    try:
        rates = reference_rates()
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Forex reference rates are unavailable: {exc}") from exc
    return {
        "source": rates["source"],
        "as_of": rates["date"],
        "sessions": sessions(),
        "pairs": [quote_pair(symbol, rates) for symbol in FOREX_PAIRS],
        "calendar": "Economic releases and central-bank decisions are not connected, so none are treated as a trade signal.",
        "window": trade_window(),
    }


@router.post("/forex/orders")
def forex_order(body: OrderBody, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    account = _owned_account(db, user, body.account_id)
    if (getattr(account, "market", None) or "crypto") != "forex" or account.environment != "simulated":
        raise HTTPException(status_code=400, detail="Forex paper orders require a simulated Forex book.")
    symbol = body.symbol.upper()
    try:
        quote = quote_pair(symbol)
    except KeyError as exc:
        raise HTTPException(status_code=400, detail="That pair is not in the Forex universe.") from exc
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Forex reference rates are unavailable: {exc}") from exc
    QUOTES[symbol] = Quote(symbol, quote["mid"], quote["bid"], quote["ask"], None, None, str(quote["source"]), time.time())
    order = _guard(
        lambda: place_order(
            db,
            user,
            account_id=account.id,
            symbol=symbol,
            side=body.side,
            order_type="market",
            quantity=D(body.quantity) if body.quantity is not None else None,
            price=None,
            stop_loss=D(body.stop_loss) if body.stop_loss is not None else None,
            take_profit=D(body.take_profit) if body.take_profit is not None else None,
            strategy=body.strategy or "forex_manual",
            reason=body.reason or "Forex paper order from a reference rate.",
            ip=client_ip(request),
        )
    )
    payload = _order_payload(order)
    payload["price_source"] = quote["source"]
    payload["note"] = "Paper fill from a reference rate plus spread and slippage. Not a broker fill."
    return payload


@router.get("/gold/scan")
def gold_scan(user: User = Depends(current_user)):
    try:
        quote = quote_gold()
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Gold spot is unavailable: {exc}") from exc
    return quote


@router.get("/gold/research")
def gold_research_report(user: User = Depends(current_user)):
    try:
        return gold_research()
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Gold research history is unavailable: {exc}") from exc


@router.post("/gold/orders")
def gold_order(body: OrderBody, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    account = _owned_account(db, user, body.account_id)
    if (getattr(account, "market", None) or "crypto") != "gold" or account.environment != "simulated":
        raise HTTPException(status_code=400, detail="Gold paper orders require a simulated gold book.")
    try:
        quote = quote_gold(body.symbol)
    except KeyError as exc:
        raise HTTPException(status_code=400, detail="This gold desk only accepts XAU/USD.") from exc
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Gold spot is unavailable: {exc}") from exc
    QUOTES[GOLD_SYMBOL] = Quote(GOLD_SYMBOL, quote["mid"], quote["bid"], quote["ask"], None, None, str(quote["source"]), time.time())
    order = _guard(
        lambda: place_order(
            db,
            user,
            account_id=account.id,
            symbol=GOLD_SYMBOL,
            side=body.side,
            order_type="market",
            quantity=D(body.quantity) if body.quantity is not None else None,
            price=None,
            stop_loss=D(body.stop_loss) if body.stop_loss is not None else None,
            take_profit=D(body.take_profit) if body.take_profit is not None else None,
            strategy=body.strategy or "gold_manual",
            reason=body.reason or "Gold paper order from a public spot.",
            ip=client_ip(request),
        )
    )
    payload = _order_payload(order)
    payload["price_source"] = quote["source"]
    payload["note"] = "Paper fill from a public gold spot plus spread and slippage. Not a broker fill."
    return payload


@router.get("/options/scan")
def options_scan(user: User = Depends(current_user)):
    return scan_underlyings()


@router.post("/options/estimate")
def options_estimate(body: OptionEstimateBody, user: User = Depends(current_user)):
    try:
        return estimate_contract(
            spot=body.spot,
            strike=body.strike,
            days=body.days,
            volatility=body.volatility,
            rate=body.rate,
            right=body.right.lower(),
            contracts=body.contracts,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/options/structure")
def options_structure(body: OptionStructureBody, user: User = Depends(current_user)):
    rights = {
        "long_option": ["call"],
        "debit_call_spread": ["call", "call"],
        "credit_put_spread": ["put", "put"],
        "iron_condor": ["put", "put", "call", "call"],
    }
    structure = body.structure.lower()
    if structure not in rights:
        raise HTTPException(status_code=400, detail="Unsupported options structure")
    needed = rights[structure]
    if len(body.strikes) != len(needed):
        raise HTTPException(status_code=400, detail=f"{structure} requires {len(needed)} strikes")
    try:
        legs = [
            estimate_contract(
                spot=body.spot,
                strike=strike,
                days=body.days,
                volatility=body.volatility,
                rate=body.rate,
                right=right,
                contracts=body.contracts,
            )
            for strike, right in zip(body.strikes, needed)
        ]
        report = defined_risk(structure, legs)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    report["legs"] = legs
    report["broker"] = "not_connected"
    return report


@router.post("/options/backtest")
def options_backtest(user: User = Depends(current_user)):
    raise HTTPException(
        status_code=400,
        detail="Options backtests require historical contract chains. Underlying price history is not a substitute, so this run was refused.",
    )


@router.get("/audit")
def audit_log(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = list(db.scalars(select(AuditLog).where(AuditLog.user_id == user.id).order_by(AuditLog.created_at.desc()).limit(100)))
    return [{"action": row.action, "detail": row.detail, "created_at": row.created_at.isoformat()} for row in rows]
