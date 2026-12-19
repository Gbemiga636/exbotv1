"""Timestamped news from public feeds.

Sentiment is a transparent lexicon score. It is not a trade signal.
"""

from __future__ import annotations

from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

import feedparser
import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import NewsArticle, utcnow

RSS_FEEDS = [
    ("CoinDesk", "https://www.coindesk.com/arc/outboundfeeds/rss/", "high"),
    ("Cointelegraph", "https://cointelegraph.com/rss", "high"),
    ("Federal Reserve", "https://www.federalreserve.gov/feeds/press_all.xml", "high"),
]

ASSET_WORDS = {
    "BTC": ["bitcoin", "btc"],
    "ETH": ["ethereum", "ether", "eth"],
    "SOL": ["solana", "sol"],
    "BNB": ["bnb", "binance coin"],
    "XRP": ["xrp", "ripple"],
    "EUR": ["euro", "eur", "ecb"],
    "GBP": ["sterling", "pound", "gbp", "bank of england"],
    "JPY": ["yen", "jpy", "bank of japan"],
    "USD": ["dollar", "federal reserve", "fomc"],
}

EVENT_WORDS = {
    "hack": ["hack", "exploit", "stolen"],
    "regulation": ["sec", "regulation", "lawsuit", "cftc"],
    "etf": ["etf"],
    "listing": ["listing", "lists", "will list"],
    "delisting": ["delist"],
    "outage": ["outage", "downtime", "halted withdrawals"],
    "macro": ["inflation", "interest rate", "fomc", "cpi", "jobs report"],
    "liquidation": ["liquidation", "liquidated"],
}

POSITIVE = {"approval", "approved", "adopt", "partnership", "rally", "surge", "upgrade", "inflow", "record"}
NEGATIVE = {"hack", "exploit", "ban", "lawsuit", "charges", "outage", "delist", "crash", "halt", "stolen", "bankrupt"}


def score_sentiment(text: str) -> float:
    words = set(text.lower().replace("/", " ").split())
    pos = len(words & POSITIVE)
    neg = len(words & NEGATIVE)
    if pos == 0 and neg == 0:
        return 0.0
    return max(-1.0, min(1.0, (pos - neg) / (pos + neg)))


def detect_assets(text: str) -> list[str]:
    lowered = text.lower()
    return [asset for asset, words in ASSET_WORDS.items() if any(word in lowered for word in words)]


def detect_events(text: str) -> list[str]:
    lowered = text.lower()
    return [name for name, words in EVENT_WORDS.items() if any(word in lowered for word in words)]


def _parse_time(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        parsed = None
    if parsed is None:
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _save(db: Session, *, source: str, title: str, url: str, summary: str, published, credibility: str) -> bool:
    if not url or not title:
        return False
    if db.scalar(select(NewsArticle).where(NewsArticle.url == url)):
        return False
    text = f"{title} {summary}"
    db.add(
        NewsArticle(
            source=source,
            title=title[:500],
            url=url[:1000],
            summary=summary[:2000],
            published_at=published,
            fetched_at=utcnow(),
            sentiment=f"{score_sentiment(text):.4f}",
            sentiment_method="lexicon",
            assets=",".join(detect_assets(text)),
            event_tags=",".join(detect_events(text)),
            credibility=credibility,
        )
    )
    return True


def refresh_news(db: Session) -> dict:
    added = 0
    errors = []
    for source, url, credibility in RSS_FEEDS:
        try:
            parsed = feedparser.parse(url)
            if getattr(parsed, "bozo", False) and not parsed.entries:
                errors.append({"source": source, "error": str(getattr(parsed, "bozo_exception", "unreadable feed"))})
                continue
            for entry in parsed.entries[:30]:
                published = _parse_time(entry.get("published") or entry.get("updated"))
                summary = entry.get("summary") or ""
                if _save(
                    db,
                    source=source,
                    title=entry.get("title") or "",
                    url=entry.get("link") or "",
                    summary=summary,
                    published=published,
                    credibility=credibility,
                ):
                    added += 1
        except Exception as exc:
            errors.append({"source": source, "error": str(exc)})

    try:
        with httpx.Client(timeout=12) as client:
            response = client.get(
                "https://api.gdeltproject.org/api/v2/doc/doc",
                params={
                    "query": "bitcoin OR ethereum OR cryptocurrency",
                    "mode": "ArtList",
                    "maxrecords": "20",
                    "format": "json",
                    "sort": "DateDesc",
                },
            )
            response.raise_for_status()
            articles = response.json().get("articles") or []
        for article in articles:
            published = None
            seen = article.get("seendate")
            if seen and len(seen) >= 14:
                published = datetime.strptime(seen[:14], "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc)
            if _save(
                db,
                source=article.get("domain") or "GDELT",
                title=article.get("title") or "",
                url=article.get("url") or "",
                summary=article.get("seendate") or "",
                published=published,
                credibility="mixed",
            ):
                added += 1
    except Exception as exc:
        errors.append({"source": "GDELT", "error": str(exc)})

    token = get_settings().cryptopanic_token
    if not token:
        errors.append({"source": "CryptoPanic", "error": "CRYPTOPANIC_TOKEN is not configured"})
    else:
        try:
            with httpx.Client(timeout=12) as client:
                response = client.get(
                    "https://cryptopanic.com/api/v1/posts/",
                    params={"auth_token": token, "public": "true"},
                )
                response.raise_for_status()
                for post in (response.json().get("results") or [])[:30]:
                    published = _parse_time(post.get("published_at"))
                    if _save(
                        db,
                        source="CryptoPanic",
                        title=post.get("title") or "",
                        url=post.get("url") or "",
                        summary="",
                        published=published,
                        credibility="medium",
                    ):
                        added += 1
        except Exception as exc:
            errors.append({"source": "CryptoPanic", "error": str(exc)})

    db.commit()
    return {"added": added, "errors": errors}


def news_blocks_entry(db: Session, symbol: str) -> str | None:
    """Stand aside after a fresh hack, delisting, or outage headline for this asset."""
    asset = symbol.split("/")[0].upper()
    blocked_tags = {"hack", "delisting", "outage"}
    for article in list_news(db, asset=asset, limit=20):
        tags = set(article.get("event_tags") or [])
        if article.get("sentiment", 0) <= -0.4 and tags & blocked_tags:
            return f"{article['source']}: {article['title']}"
    return None


def list_news(db: Session, asset: str | None = None, limit: int = 50) -> list[dict]:
    rows = list(db.scalars(select(NewsArticle).order_by(NewsArticle.fetched_at.desc()).limit(200)))
    if asset:
        rows = [row for row in rows if asset.upper() in (row.assets or "")]
    payload = []
    for row in rows[:limit]:
        payload.append(
            {
                "id": row.id,
                "source": row.source,
                "title": row.title,
                "url": row.url,
                "summary": row.summary,
                "published_at": row.published_at.isoformat() if row.published_at else None,
                "fetched_at": row.fetched_at.isoformat() if row.fetched_at else None,
                "sentiment": float(row.sentiment),
                "sentiment_method": row.sentiment_method,
                "assets": [item for item in (row.assets or "").split(",") if item],
                "event_tags": [item for item in (row.event_tags or "").split(",") if item],
                "credibility": row.credibility,
            }
        )
    return payload
