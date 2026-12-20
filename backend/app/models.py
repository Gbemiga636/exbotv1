"""Persistence models. Cash and prices are exact decimal strings."""

from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base, Money


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_id() -> str:
    return str(uuid4())


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(32), default="owner")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    accounts: Mapped[list["Account"]] = relationship(back_populates="user")


class Account(Base):
    __tablename__ = "accounts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    name: Mapped[str] = mapped_column(String(80))
    environment: Mapped[str] = mapped_column(String(16), default="simulated")
    market: Mapped[str] = mapped_column(String(16), default="crypto")
    display_currency: Mapped[str] = mapped_column(String(8), default="USD")
    exchange: Mapped[str] = mapped_column(String(32), default="")
    cash: Mapped[object] = mapped_column(Money, default="0")
    equity_peak: Mapped[object] = mapped_column(Money, default="0")
    day_start_equity: Mapped[object] = mapped_column(Money, default="0")
    day_key: Mapped[str] = mapped_column(String(10), default="")
    fee_rate: Mapped[object] = mapped_column(Money, default="0.001")
    slippage_bps: Mapped[object] = mapped_column(Money, default="5")
    spread_bps: Mapped[object] = mapped_column(Money, default="2")
    risk_per_trade: Mapped[object] = mapped_column(Money, default="0.005")
    max_position_pct: Mapped[object] = mapped_column(Money, default="0.10")
    max_daily_loss_pct: Mapped[object] = mapped_column(Money, default="0.02")
    max_drawdown_pct: Mapped[object] = mapped_column(Money, default="0.10")
    max_open_positions: Mapped[int] = mapped_column(Integer, default=3)
    forex_lot_units: Mapped[object] = mapped_column(Money, default="1000")
    max_leverage: Mapped[object] = mapped_column(Money, default="1")
    max_portfolio_exposure: Mapped[object] = mapped_column(Money, default="0.50")
    max_correlated_exposure: Mapped[object] = mapped_column(Money, default="0.35")
    min_reward_risk: Mapped[object] = mapped_column(Money, default="1.3")
    allow_short: Mapped[bool] = mapped_column(Boolean, default=False)
    kill_switch: Mapped[bool] = mapped_column(Boolean, default=False)
    trading_locked: Mapped[bool] = mapped_column(Boolean, default=False)
    lock_reason: Mapped[str] = mapped_column(String(255), default="")
    risk_configured: Mapped[bool] = mapped_column(Boolean, default=False)
    live_authorized: Mapped[bool] = mapped_column(Boolean, default=False)
    live_authorized_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    user: Mapped[User] = relationship(back_populates="accounts")


class LedgerEntry(Base):
    __tablename__ = "ledger_entries"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"), index=True)
    entry_type: Mapped[str] = mapped_column(String(32))
    amount: Mapped[object] = mapped_column(Money)
    balance_after: Mapped[object] = mapped_column(Money)
    note: Mapped[str] = mapped_column(String(400), default="")
    ref_id: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Order(Base):
    __tablename__ = "orders"
    __table_args__ = (UniqueConstraint("account_id", "client_order_id", name="uq_client_order"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"), index=True)
    client_order_id: Mapped[str] = mapped_column(String(64))
    exchange_order_id: Mapped[str] = mapped_column(String(64), default="")
    symbol: Mapped[str] = mapped_column(String(32), index=True)
    side: Mapped[str] = mapped_column(String(8))
    order_type: Mapped[str] = mapped_column(String(16))
    quantity: Mapped[object] = mapped_column(Money)
    price: Mapped[object] = mapped_column(Money, default="0")
    stop_price: Mapped[object] = mapped_column(Money, default="0")
    stop_loss: Mapped[object] = mapped_column(Money, default="0")
    take_profit: Mapped[object] = mapped_column(Money, default="0")
    filled_qty: Mapped[object] = mapped_column(Money, default="0")
    avg_fill_price: Mapped[object] = mapped_column(Money, default="0")
    fee: Mapped[object] = mapped_column(Money, default="0")
    status: Mapped[str] = mapped_column(String(24), default="pending")
    strategy: Mapped[str] = mapped_column(String(64), default="manual")
    reason: Mapped[str] = mapped_column(Text, default="")
    reject_reason: Mapped[str] = mapped_column(Text, default="")
    environment: Mapped[str] = mapped_column(String(16), default="simulated")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Position(Base):
    __tablename__ = "positions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"), index=True)
    symbol: Mapped[str] = mapped_column(String(32), index=True)
    side: Mapped[str] = mapped_column(String(8))
    quantity: Mapped[object] = mapped_column(Money)
    entry_price: Mapped[object] = mapped_column(Money)
    stop_loss: Mapped[object] = mapped_column(Money, default="0")
    take_profit: Mapped[object] = mapped_column(Money, default="0")
    initial_risk: Mapped[object] = mapped_column(Money, default="0")
    fees: Mapped[object] = mapped_column(Money, default="0")
    strategy: Mapped[str] = mapped_column(String(64), default="manual")
    entry_reason: Mapped[str] = mapped_column(Text, default="")
    exit_reason: Mapped[str] = mapped_column(Text, default="")
    regime: Mapped[str] = mapped_column(String(32), default="")
    mfe: Mapped[object] = mapped_column(Money, default="0")
    mae: Mapped[object] = mapped_column(Money, default="0")
    status: Mapped[str] = mapped_column(String(16), default="open")
    exit_price: Mapped[object] = mapped_column(Money, default="0")
    realized_pnl: Mapped[object] = mapped_column(Money, default="0")
    gross_pnl: Mapped[object] = mapped_column(Money, default="0")
    opened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class StrategySetting(Base):
    __tablename__ = "strategy_settings"
    __table_args__ = (UniqueConstraint("user_id", "strategy_key", name="uq_user_strategy"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    strategy_key: Mapped[str] = mapped_column(String(64))
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)


class ExchangeCredential(Base):
    __tablename__ = "exchange_credentials"
    __table_args__ = (UniqueConstraint("user_id", "exchange", "environment", name="uq_credential"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    exchange: Mapped[str] = mapped_column(String(32))
    environment: Mapped[str] = mapped_column(String(16))
    api_key_encrypted: Mapped[str] = mapped_column(Text, default="")
    api_secret_encrypted: Mapped[str] = mapped_column(Text, default="")
    passphrase_encrypted: Mapped[str] = mapped_column(Text, default="")
    api_key_masked: Mapped[str] = mapped_column(String(32), default="")
    last_test_status: Mapped[str] = mapped_column(String(32), default="untested")
    last_test_message: Mapped[str] = mapped_column(Text, default="")
    last_tested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class BacktestRun(Base):
    __tablename__ = "backtest_runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    strategy_key: Mapped[str] = mapped_column(String(64))
    symbol: Mapped[str] = mapped_column(String(32))
    timeframe: Mapped[str] = mapped_column(String(8))
    exchange: Mapped[str] = mapped_column(String(32), default="binance")
    start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    end_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    starting_balance: Mapped[object] = mapped_column(Money)
    params_json: Mapped[str] = mapped_column(Text, default="{}")
    metrics_json: Mapped[str] = mapped_column(Text, default="{}")
    trades_json: Mapped[str] = mapped_column(Text, default="[]")
    equity_json: Mapped[str] = mapped_column(Text, default="[]")
    monthly_json: Mapped[str] = mapped_column(Text, default="[]")
    extra_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class NewsArticle(Base):
    __tablename__ = "news_articles"
    __table_args__ = (UniqueConstraint("url", name="uq_news_url"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    source: Mapped[str] = mapped_column(String(80))
    title: Mapped[str] = mapped_column(String(500))
    url: Mapped[str] = mapped_column(String(1000))
    summary: Mapped[str] = mapped_column(Text, default="")
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    sentiment: Mapped[object] = mapped_column(Money, default="0")
    sentiment_method: Mapped[str] = mapped_column(String(32), default="lexicon")
    assets: Mapped[str] = mapped_column(String(200), default="")
    event_tags: Mapped[str] = mapped_column(String(300), default="")
    credibility: Mapped[str] = mapped_column(String(16), default="unknown")


class Notification(Base):
    __tablename__ = "notifications"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    level: Mapped[str] = mapped_column(String(16), default="info")
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text, default="")
    read: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(String(36), default="")
    action: Mapped[str] = mapped_column(String(80), index=True)
    detail: Mapped[str] = mapped_column(Text, default="")
    ip: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class BotState(Base):
    __tablename__ = "bot_states"

    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), primary_key=True)
    running: Mapped[bool] = mapped_column(Boolean, default=False)
    paused: Mapped[bool] = mapped_column(Boolean, default=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    interval_seconds: Mapped[int] = mapped_column(Integer, default=60)
    timeframe: Mapped[str] = mapped_column(String(8), default="15m")
    watchlist: Mapped[str] = mapped_column(Text, default="BTC/USDT,ETH/USDT,SOL/USDT,BNB/USDT,XRP/USDT")
    account_id: Mapped[str] = mapped_column(String(36), default="")
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str] = mapped_column(Text, default="")
    last_summary: Mapped[str] = mapped_column(Text, default="")


class ModelVersion(Base):
    __tablename__ = "model_versions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    name: Mapped[str] = mapped_column(String(80))
    algorithm: Mapped[str] = mapped_column(String(40))
    symbol: Mapped[str] = mapped_column(String(32))
    timeframe: Mapped[str] = mapped_column(String(8))
    status: Mapped[str] = mapped_column(String(24), default="candidate")
    metrics_json: Mapped[str] = mapped_column(Text, default="{}")
    feature_importance_json: Mapped[str] = mapped_column(Text, default="{}")
    artifact_path: Mapped[str] = mapped_column(String(400), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class EquityPoint(Base):
    __tablename__ = "equity_points"
    __table_args__ = (UniqueConstraint("account_id", "day", name="uq_equity_day"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"), index=True)
    day: Mapped[str] = mapped_column(String(10))
    equity: Mapped[object] = mapped_column(Money)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class UserSetting(Base):
    __tablename__ = "user_settings"

    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), primary_key=True)
    watchlist: Mapped[str] = mapped_column(Text, default="BTC/USDT,ETH/USDT,SOL/USDT,BNB/USDT,XRP/USDT")
    default_timeframe: Mapped[str] = mapped_column(String(8), default="1h")
    llm_base_url: Mapped[str] = mapped_column(String(300), default="")
    llm_model: Mapped[str] = mapped_column(String(80), default="")
    llm_api_key_encrypted: Mapped[str] = mapped_column(Text, default="")
