"""Short pair notes for the desk.

These are monitoring rules, not a claim that any pair has an edge.
"""

from __future__ import annotations

CRYPTO_PAIRS = (
    "BTC/USDT",
    "ETH/USDT",
    "SOL/USDT",
    "BNB/USDT",
    "XRP/USDT",
)

FOREX_PLAYBOOKS = {
    "EUR/USD": {
        "strategy": "London and New York session watch",
        "why": "This is the tightest major, so it is scanned when London or New York is open. A daily ECB rate is still not a fill and not a trade signal.",
    },
    "GBP/USD": {
        "strategy": "London session watch",
        "why": "Sterling usually moves while London is open. The spread is wider than EUR/USD, and the daily reference rate is not used as an entry.",
    },
    "USD/JPY": {
        "strategy": "Tokyo and New York session watch",
        "why": "Yen pairs are most active in Tokyo and New York. The pip is 0.01, and the bot still abstains because there is no Forex broker quote.",
    },
    "AUD/USD": {
        "strategy": "Tokyo and London session watch",
        "why": "The Australian dollar is scanned across the Asia and London windows. No commodity or broker feed is connected, so no order is proposed.",
    },
    "USD/CHF": {
        "strategy": "London session watch",
        "why": "Franc liquidity is mainly a London-hours check. The daily rate cannot show an intraday edge, so the desk stands aside.",
    },
    "USD/CAD": {
        "strategy": "New York session watch",
        "why": "CAD is scanned in New York hours. Oil and a live broker book are not connected, so the reference rate is not treated as a signal.",
    },
    "NZD/USD": {
        "strategy": "Tokyo session watch",
        "why": "The New Zealand dollar is checked in the Asia window. Spreads are wider than the main majors, and no order is sent from a daily rate.",
    },
    "EUR/GBP": {
        "strategy": "London cross watch",
        "why": "This cross is a London-hours check. The modeled spread is wider than the dollar majors, and there is still no broker fill.",
    },
    "EUR/JPY": {
        "strategy": "London and Tokyo cross watch",
        "why": "Euro-yen is scanned when London or Tokyo is open. A crossed daily rate is not an executable quote.",
    },
    "GBP/JPY": {
        "strategy": "London and Tokyo cross watch",
        "why": "Sterling-yen can move quickly, so size would have to stay small even with a broker. This desk has no Forex broker, so it only monitors.",
    },
}

CRYPTO_PLAYBOOKS = {
    "BTC/USDT": {
        "strategy": "Time-series momentum and trend following",
        "why": "Bitcoin is the benchmark pair. The bot holds only while the 30-day return is positive, and it takes a trend pullback only when the EMA stack and ADX agree.",
    },
    "ETH/USDT": {
        "strategy": "Time-series momentum and trend following",
        "why": "Ether uses the same two rules as Bitcoin. Stops come from recent ATR, so a wider swing reduces size. That is risk control, not a separate edge.",
    },
    "SOL/USDT": {
        "strategy": "Time-series momentum and trend following",
        "why": "Solana uses the same rules. It often has a larger ATR than Bitcoin, so the same risk percent buys a smaller position.",
    },
    "BNB/USDT": {
        "strategy": "Time-series momentum and trend following",
        "why": "BNB stays on the same spot rules. A quieter tape can still produce no trade, and that abstain is kept.",
    },
    "XRP/USDT": {
        "strategy": "Time-series momentum and trend following",
        "why": "XRP uses the same spot rules. Headline risk can block a new entry, and the daily research sample did not justify a different playbook.",
    },
}

GOLD_PLAYBOOKS = {
    "XAU/USD": {
        "strategy": "50-day gold trend",
        "why": "Gold paper goes long when the daily close is above the 50-day average and short when it is below. The public spot is not a broker fill, and the rule is not a promise of profit.",
    },
}

OPTIONS_PLAYBOOKS = {
    "BTC/USDT": {
        "strategy": "Defined-risk model scan",
        "why": "Bitcoin spot can feed a Black-Scholes estimate. There is no options chain or broker, so the bot prices a model contract and does not send an order.",
        "model_vol": 40,
    },
    "ETH/USDT": {
        "strategy": "Defined-risk model scan",
        "why": "Ether is modeled the same way, with a higher assumed volatility input. That input is not implied volatility from a listed chain.",
        "model_vol": 55,
    },
    "SOL/USDT": {
        "strategy": "Defined-risk model scan",
        "why": "Solana is included only as a higher-volatility model check. Without a contract chain, a modeled premium is not a tradable quote.",
        "model_vol": 70,
    },
}


def pair_playbook(market: str, symbol: str) -> dict:
    table = {"crypto": CRYPTO_PLAYBOOKS, "forex": FOREX_PLAYBOOKS, "options": OPTIONS_PLAYBOOKS, "gold": GOLD_PLAYBOOKS}[market]
    row = table.get(symbol.upper())
    if row is None:
        return {
            "symbol": symbol.upper(),
            "market": market,
            "strategy": "Stand aside",
            "why": "This symbol is not on the desk watchlist, so no playbook is assigned.",
        }
    payload = {"symbol": symbol.upper(), "market": market, "strategy": row["strategy"], "why": row["why"]}
    if "model_vol" in row:
        payload["model_vol"] = row["model_vol"]
    return payload


def pair_notes(market: str | None = None) -> list[dict]:
    markets = [market] if market in {"crypto", "forex", "options", "gold"} else ["crypto", "forex", "options", "gold"]
    rows = []
    for name in markets:
        symbols = {"crypto": CRYPTO_PAIRS, "forex": tuple(FOREX_PLAYBOOKS), "options": tuple(OPTIONS_PLAYBOOKS), "gold": tuple(GOLD_PLAYBOOKS)}[name]
        rows.extend(pair_playbook(name, symbol) for symbol in symbols)
    return rows
