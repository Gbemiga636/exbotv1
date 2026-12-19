"""Dependency health. Unavailable services are reported, not hidden."""

from sqlalchemy import text

from app.config import get_settings
from app.database import SessionLocal
from app.market_data.service import STREAM


def database_status() -> str:
    try:
        db = SessionLocal()
        try:
            db.execute(text("SELECT 1"))
        finally:
            db.close()
        return "ok"
    except Exception as exc:
        return f"unavailable: {exc.__class__.__name__}"


def redis_status() -> str:
    try:
        import redis

        client = redis.Redis.from_url(get_settings().redis_url, socket_connect_timeout=0.4, socket_timeout=0.4)
        client.ping()
        return "ok"
    except Exception as exc:
        return f"unavailable: {exc.__class__.__name__}"


def supabase_status() -> str:
    """Confirm the project API answers. This does not replace the SQL ledger."""
    settings = get_settings()
    if not settings.supabase_url or not settings.supabase_service_role_key:
        return "not_configured"
    try:
        import httpx

        response = httpx.get(
            settings.supabase_url.rstrip("/") + "/auth/v1/health",
            headers={"apikey": settings.supabase_anon_key or settings.supabase_service_role_key},
            timeout=4,
        )
        if response.status_code < 500:
            return "api_ok"
        return f"unavailable: HTTP {response.status_code}"
    except Exception as exc:
        return f"unavailable: {exc.__class__.__name__}"


def health_payload() -> dict:
    from app import __version__

    settings = get_settings()
    database = database_status()
    return {
        "status": "ok" if database == "ok" else "degraded",
        "version": __version__,
        "environment": settings.exbot_env,
        "database": database,
        "database_engine": "sqlite" if settings.is_sqlite else "postgres",
        "supabase": supabase_status(),
        "redis": redis_status(),
        "live_trading_enabled": bool(settings.exbot_allow_live),
        "market_stream": STREAM.get("state"),
        "market_stream_error": STREAM.get("error") or "",
    }
