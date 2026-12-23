"""Database engine, sessions, and an exact decimal column type."""

import socket
from collections.abc import Generator
from decimal import Decimal
from urllib.parse import urlparse

from sqlalchemy import String, TypeDecorator, create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import BACKEND_ROOT, get_settings


class Base(DeclarativeBase):
    pass


class Money(TypeDecorator):
    """Store decimals as plain strings so SQLite and Postgres stay exact."""

    impl = String(48)
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        return format(Decimal(str(value)), "f")

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        return Decimal(value)


def _postgres_connect_args(url: str) -> dict:
    """Use the IPv6 address when Supabase publishes no IPv4 record."""
    args: dict = {"connect_timeout": 15, "gssencmode": "disable"}
    host = urlparse(url.replace("postgresql+psycopg", "postgresql", 1)).hostname
    if not host:
        return args
    try:
        socket.getaddrinfo(host, 5432, socket.AF_INET, socket.SOCK_STREAM)
        return args
    except socket.gaierror:
        pass
    try:
        args["hostaddr"] = socket.getaddrinfo(host, 5432, socket.AF_INET6, socket.SOCK_STREAM)[0][4][0]
    except socket.gaierror:
        return args
    return args


def _engine_kwargs(url: str) -> dict:
    if url.startswith("sqlite"):
        return {"connect_args": {"check_same_thread": False}}
    return {
        "pool_pre_ping": True,
        "pool_size": 2,
        "max_overflow": 0,
        "connect_args": _postgres_connect_args(url),
    }


def _use_exbot_schema(engine) -> None:
    """Keep EXBOT tables out of public. Supabase already uses public for other objects."""
    from sqlalchemy import event

    @event.listens_for(engine, "connect")
    def _prepare(dbapi_connection, _record):
        # Schema exbot is created by scripts/link_supabase.py. Doing that on
        # every checkout leaves a transaction open and the pooler drops it.
        cursor = dbapi_connection.cursor()
        cursor.execute("SET search_path TO exbot")
        cursor.close()
        dbapi_connection.commit()


def make_engine(url: str | None = None):
    settings = get_settings()
    database_url = url or settings.database_url
    if database_url.startswith("sqlite:///./"):
        path = BACKEND_ROOT / database_url.removeprefix("sqlite:///./")
        path.parent.mkdir(parents=True, exist_ok=True)
        database_url = f"sqlite:///{path.as_posix()}"
    engine = create_engine(database_url, **_engine_kwargs(database_url))
    if not database_url.startswith("sqlite"):
        _use_exbot_schema(engine)
    return engine


ENGINE = make_engine()
SessionLocal = sessionmaker(bind=ENGINE, autoflush=False, autocommit=False, expire_on_commit=False)


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def ensure_schema() -> None:
    """Add columns introduced after the first release without dropping data."""
    from sqlalchemy import inspect, text

    inspector = inspect(ENGINE)
    if not inspector.has_table("accounts"):
        return
    columns = {column["name"] for column in inspector.get_columns("accounts")}
    if "market" not in columns:
        with ENGINE.begin() as connection:
            connection.execute(text("ALTER TABLE accounts ADD COLUMN market VARCHAR(16) NOT NULL DEFAULT 'crypto'"))
    if "display_currency" not in columns:
        with ENGINE.begin() as connection:
            connection.execute(text("ALTER TABLE accounts ADD COLUMN display_currency VARCHAR(8) NOT NULL DEFAULT 'USD'"))
    if "forex_lot_units" not in columns:
        with ENGINE.begin() as connection:
            connection.execute(text("ALTER TABLE accounts ADD COLUMN forex_lot_units VARCHAR(48) NOT NULL DEFAULT '1000'"))
    if inspector.has_table("bot_states"):
        bot_columns = {column["name"] for column in inspector.get_columns("bot_states")}
        dialect = ENGINE.dialect.name
        with ENGINE.begin() as connection:
            if "paused" not in bot_columns:
                default = "FALSE" if dialect == "postgresql" else "0"
                connection.execute(text(f"ALTER TABLE bot_states ADD COLUMN paused BOOLEAN NOT NULL DEFAULT {default}"))
            if "started_at" not in bot_columns:
                stamp = "TIMESTAMPTZ" if dialect == "postgresql" else "DATETIME"
                connection.execute(text(f"ALTER TABLE bot_states ADD COLUMN started_at {stamp}"))
        _migrate_bot_states_per_book()
    if inspector.has_table("positions"):
        position_columns = {column["name"] for column in inspector.get_columns("positions")}
        with ENGINE.begin() as connection:
            if "regime" not in position_columns:
                connection.execute(text("ALTER TABLE positions ADD COLUMN regime VARCHAR(32) NOT NULL DEFAULT ''"))
            if "mfe" not in position_columns:
                connection.execute(text("ALTER TABLE positions ADD COLUMN mfe VARCHAR(48) NOT NULL DEFAULT '0'"))
            if "mae" not in position_columns:
                connection.execute(text("ALTER TABLE positions ADD COLUMN mae VARCHAR(48) NOT NULL DEFAULT '0'"))


def _migrate_bot_states_per_book() -> None:
    """One user used to have a single bot row. Each book now keeps its own bot."""
    from sqlalchemy import inspect, text

    inspector = inspect(ENGINE)
    if not inspector.has_table("bot_states"):
        return
    pk_cols = inspector.get_pk_constraint("bot_states").get("constrained_columns") or []
    if pk_cols == ["account_id"]:
        return
    dialect = ENGINE.dialect.name
    if dialect == "postgresql":
        with ENGINE.begin() as connection:
            connection.execute(text("DELETE FROM bot_states WHERE account_id IS NULL OR account_id = ''"))
            connection.execute(text("ALTER TABLE bot_states DROP CONSTRAINT IF EXISTS bot_states_pkey"))
            connection.execute(text("ALTER TABLE bot_states ALTER COLUMN account_id SET NOT NULL"))
            connection.execute(text("ALTER TABLE bot_states ADD PRIMARY KEY (account_id)"))
            connection.execute(text("CREATE INDEX IF NOT EXISTS ix_bot_states_user_id ON bot_states (user_id)"))
        return
    with ENGINE.begin() as connection:
        connection.execute(text("DELETE FROM bot_states WHERE account_id IS NULL OR account_id = ''"))
        connection.execute(
            text(
                """
                CREATE TABLE bot_states_book (
                    account_id VARCHAR(36) NOT NULL PRIMARY KEY,
                    user_id VARCHAR(36) NOT NULL,
                    running BOOLEAN NOT NULL DEFAULT 0,
                    paused BOOLEAN NOT NULL DEFAULT 0,
                    started_at DATETIME,
                    interval_seconds INTEGER NOT NULL DEFAULT 60,
                    timeframe VARCHAR(8) NOT NULL DEFAULT '15m',
                    watchlist TEXT NOT NULL DEFAULT 'BTC/USDT,ETH/USDT,SOL/USDT,BNB/USDT,XRP/USDT',
                    last_run_at DATETIME,
                    last_error TEXT NOT NULL DEFAULT '',
                    last_summary TEXT NOT NULL DEFAULT ''
                )
                """
            )
        )
        connection.execute(
            text(
                """
                INSERT INTO bot_states_book (
                    account_id, user_id, running, paused, started_at, interval_seconds,
                    timeframe, watchlist, last_run_at, last_error, last_summary
                )
                SELECT account_id, user_id, running, paused, started_at, interval_seconds,
                       timeframe, watchlist, last_run_at, last_error, last_summary
                FROM bot_states
                """
            )
        )
        connection.execute(text("DROP TABLE bot_states"))
        connection.execute(text("ALTER TABLE bot_states_book RENAME TO bot_states"))
        connection.execute(text("CREATE INDEX IF NOT EXISTS ix_bot_states_user_id ON bot_states (user_id)"))


def init_db() -> None:
    from sqlalchemy.exc import OperationalError

    from app import models  # noqa: F401

    last_error: Exception | None = None
    for _ in range(3):
        try:
            Base.metadata.create_all(bind=ENGINE)
            ensure_schema()
            return
        except OperationalError as exc:
            last_error = exc
            ENGINE.dispose()
    if last_error is not None:
        raise last_error


def reset_engine(url: str) -> None:
    """Point the process at a different database. Tests use this."""
    global ENGINE
    ENGINE.dispose()
    ENGINE = make_engine(url)
    SessionLocal.configure(bind=ENGINE)
