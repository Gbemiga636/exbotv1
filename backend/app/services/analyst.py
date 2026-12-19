"""Structured market commentary.

The deterministic sections are always produced from platform data. An optional
LLM may write a narrative from those sections. It cannot submit orders.
"""

from __future__ import annotations

from datetime import datetime, timezone

import httpx
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import UserSetting
from app.security import decrypt_secret
from app.services.common import closed_positions, open_positions, strategy_history


def build_report(db: Session, user, account, scan: dict | None, news: list[dict]) -> dict:
    closed = closed_positions(db, account.id)
    history = strategy_history(closed)
    open_rows = open_positions(db, account.id)
    settings = get_settings()
    user_settings = db.get(UserSetting, user.id)
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "account": {
            "id": account.id,
            "environment": account.environment,
            "kill_switch": account.kill_switch,
            "trading_locked": account.trading_locked,
            "lock_reason": account.lock_reason,
        },
        "positions": [
            {
                "symbol": pos.symbol,
                "side": pos.side,
                "entry": float(pos.entry_price),
                "strategy": pos.strategy,
                "entry_reason": pos.entry_reason,
            }
            for pos in open_rows
        ],
        "strategy_history": history,
        "scanner": {
            "ranked": (scan or {}).get("ranked", [])[:5],
            "errors": (scan or {}).get("errors", []),
        },
        "news": [
            {
                "title": item["title"],
                "source": item["source"],
                "url": item["url"],
                "published_at": item["published_at"],
                "sentiment": item["sentiment"],
                "sentiment_method": item["sentiment_method"],
                "assets": item["assets"],
            }
            for item in news[:8]
        ],
        "risk_notes": _risk_notes(account, news),
        "limits": [
            "This report does not authorize an order.",
            "The risk engine remains the only path to an execution.",
            "Heuristic confidence is not a probability of profit.",
        ],
    }
    narrative, llm_status = _narrative(report, settings, user_settings)
    report["llm"] = llm_status
    report["narrative"] = narrative
    return report


def _risk_notes(account, news: list[dict]) -> list[str]:
    notes = []
    if account.environment == "live":
        notes.append("This account is marked live. Orders still require server unlock and explicit arming.")
    else:
        notes.append(f"Operating environment is {account.environment}.")
    if account.kill_switch:
        notes.append("Kill switch is on. New risk is blocked.")
    if account.trading_locked:
        notes.append(account.lock_reason or "Trading is locked.")
    tagged = [item for item in news if item.get("event_tags")]
    if tagged:
        notes.append("Recent items include tagged events. They adjust interpretation, not permission to trade.")
    if not notes:
        notes.append("No additional risk notes.")
    return notes


def _narrative(report: dict, settings, user_settings: UserSetting | None) -> tuple[str | None, dict]:
    base = (user_settings.llm_base_url if user_settings and user_settings.llm_base_url else "") or settings.llm_base_url
    model = (user_settings.llm_model if user_settings and user_settings.llm_model else "") or settings.llm_model
    encrypted = user_settings.llm_api_key_encrypted if user_settings else ""
    key = decrypt_secret(encrypted) if encrypted else settings.llm_api_key
    if not base or not model or not key:
        return None, {"status": "not_configured", "detail": "No LLM base URL, model, and key are configured."}
    prompt = {
        "model": model,
        "temperature": 0.2,
        "messages": [
            {
                "role": "system",
                "content": (
                    "You explain a trading research report. Use only the JSON facts provided. "
                    "Cite news with source and timestamp. Do not invent prices, returns, or articles. "
                    "Do not instruct the user to place an order. State uncertainty plainly."
                ),
            },
            {"role": "user", "content": str(report)},
        ],
    }
    try:
        with httpx.Client(timeout=30) as client:
            response = client.post(
                base.rstrip("/") + "/chat/completions",
                headers={"Authorization": f"Bearer {key}"},
                json=prompt,
            )
            response.raise_for_status()
            content = response.json()["choices"][0]["message"]["content"]
        return content, {"status": "ok", "model": model}
    except Exception as exc:
        return None, {"status": "unavailable", "detail": str(exc)[:300]}
