"""Background bot cycles and the public market stream."""

from __future__ import annotations

import asyncio
import json
import logging

from sqlalchemy import select

import os

from app.config import get_settings
from app.database import SessionLocal
from app.market_data.service import STREAM, from_binance, update_quote_from_stream
from app.models import Account, BotState, StrategySetting, User, utcnow
from app.news.service import refresh_news
from app.services.trading import TradingError, run_cycle

logger = logging.getLogger("exbot.runtime")


def run_due_bots() -> None:
    db = SessionLocal()
    try:
        states = list(db.scalars(select(BotState).where(BotState.running.is_(True))))
        for state in states:
            if state.last_run_at is not None:
                elapsed = (utcnow() - state.last_run_at).total_seconds()
                if elapsed < max(15, state.interval_seconds):
                    continue
            user = db.get(User, state.user_id)
            account = db.get(Account, state.account_id) if state.account_id else None
            if not user or not account or account.user_id != user.id:
                state.last_error = "Bot has no valid account"
                state.last_run_at = utcnow()
                continue
            if account.environment == "live" and not get_settings().exbot_allow_live:
                state.last_error = "Live trading is disabled on this server. The bot will not send live orders."
                state.last_run_at = utcnow()
                continue
            enabled = {
                row.strategy_key
                for row in db.scalars(
                    select(StrategySetting).where(StrategySetting.user_id == user.id, StrategySetting.enabled.is_(True))
                )
            }
            symbols = [item.strip().upper() for item in (state.watchlist or "").split(",") if item.strip()]
            try:
                execute = not bool(getattr(state, "paused", False))
                result = run_cycle(db, user, account, symbols, state.timeframe, enabled, execute=execute)
                if not execute:
                    result["notes"] = ["Paused. Open positions are still managed. No new entry was sent.", *result["notes"]]
                state.last_error = ""
                state.last_summary = json.dumps(
                    {"placed": result["placed"], "notes": result["notes"], "ranked": len(result["scan"]["ranked"])}
                )[:4000]
            except (TradingError, Exception) as exc:
                logger.warning("bot cycle failed: %s", exc)
                state.last_error = str(exc)[:500]
            state.last_run_at = utcnow()
            db.commit()
    finally:
        db.close()


def refresh_public_news() -> None:
    if os.environ.get("EXBOT_OFFLINE") == "1":
        return
    db = SessionLocal()
    try:
        from app.news.service import refresh_news

        refresh_news(db)
    except Exception:
        logger.exception("news refresh")
    finally:
        db.close()


async def news_loop() -> None:
    while True:
        try:
            await asyncio.to_thread(refresh_public_news)
        except Exception:
            logger.exception("news loop")
        await asyncio.sleep(900)


async def bot_loop() -> None:
    while True:
        await asyncio.sleep(5)
        try:
            await asyncio.to_thread(run_due_bots)
        except Exception:
            logger.exception("bot loop")


async def stream_loop() -> None:
    settings = get_settings()
    if not settings.exbot_enable_streams:
        STREAM["state"] = "disabled"
        STREAM["error"] = ""
        return
    import websockets

    symbols = ["btcusdt", "ethusdt", "solusdt", "bnbusdt", "xrpusdt"]
    url = "wss://stream.binance.com:9443/stream?streams=" + "/".join(f"{symbol}@miniTicker" for symbol in symbols)
    backoff = 1
    while True:
        try:
            STREAM["state"] = "connecting"
            async with websockets.connect(url, ping_interval=20, open_timeout=10) as socket:
                STREAM["state"] = "connected"
                STREAM["error"] = ""
                backoff = 1
                async for message in socket:
                    payload = json.loads(message)
                    data = payload.get("data") or {}
                    symbol = from_binance(data.get("s") or "")
                    if symbol and data.get("c"):
                        update_quote_from_stream(symbol, float(data["c"]))
                        STREAM["updated_at"] = utcnow().isoformat()
        except Exception as exc:
            STREAM["state"] = "reconnecting"
            STREAM["error"] = str(exc)[:300]
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, 30)
