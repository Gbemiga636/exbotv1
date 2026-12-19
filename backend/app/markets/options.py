"""Model estimates for listed options.

These numbers are Black-Scholes calculations from inputs the caller supplies.
They are not broker quotes, and they are not a historical options chain.
"""

from __future__ import annotations

import math
from decimal import Decimal


def _cdf(value: float) -> float:
    return 0.5 * (1.0 + math.erf(value / math.sqrt(2.0)))


def _pdf(value: float) -> float:
    return math.exp(-0.5 * value * value) / math.sqrt(2.0 * math.pi)


def _as_decimal_vol(volatility: float) -> float:
    if volatility <= 0:
        raise ValueError("Volatility must be positive")
    return volatility / 100.0 if volatility > 3 else volatility


def estimate_contract(
    *,
    spot: float,
    strike: float,
    days: int,
    volatility: float,
    rate: float,
    right: str,
    contracts: int = 1,
) -> dict:
    if right not in {"call", "put"}:
        raise ValueError("Right must be call or put")
    if spot <= 0 or strike <= 0 or days <= 0 or contracts <= 0:
        raise ValueError("Spot, strike, days, and contracts must be positive")
    sigma = _as_decimal_vol(volatility)
    if rate < -0.05 or rate > 0.2:
        raise ValueError("Rate is outside the accepted calculation range")
    year = days / 365.0
    root = math.sqrt(year)
    d1 = (math.log(spot / strike) + (rate + 0.5 * sigma * sigma) * year) / (sigma * root)
    d2 = d1 - sigma * root
    discount = math.exp(-rate * year)
    if right == "call":
        price = spot * _cdf(d1) - strike * discount * _cdf(d2)
        delta = _cdf(d1)
    else:
        price = strike * discount * _cdf(-d2) - spot * _cdf(-d1)
        delta = _cdf(d1) - 1.0
    gamma = _pdf(d1) / (spot * sigma * root)
    vega = spot * _pdf(d1) * root / 100.0
    theta = (
        -(spot * _pdf(d1) * sigma) / (2.0 * root)
        - (rate * strike * discount * (_cdf(d2) if right == "call" else _cdf(-d2)) * (1 if right == "call" else -1))
    ) / 365.0
    multiplier = 100
    premium = price * multiplier * contracts
    return {
        "right": right,
        "model": "black_scholes",
        "source": "model_estimate",
        "spot": spot,
        "strike": strike,
        "days": days,
        "volatility": sigma,
        "rate": rate,
        "contracts": contracts,
        "price": price,
        "delta": delta,
        "gamma": gamma,
        "theta": theta,
        "vega": vega,
        "multiplier": multiplier,
        "premium": premium,
        "max_loss": premium,
        "note": "Model estimate from the inputs above. This is not a quoted contract and not a backtest.",
    }


def defined_risk(structure: str, legs: list[dict]) -> dict:
    """Max loss from modeled premiums and strike width. Refuses a credit that the model does not show."""
    if structure == "long_option":
        leg = legs[0]
        return {"structure": structure, "max_loss": leg["premium"], "max_gain": None, "defined": True, "reason": leg["note"]}
    if structure not in {"debit_call_spread", "credit_put_spread", "iron_condor"}:
        raise ValueError("Unsupported structure")
    if structure == "iron_condor":
        if len(legs) != 4:
            raise ValueError("An iron condor needs four modeled legs")
        credit = (legs[1]["premium"] + legs[3]["premium"] - legs[0]["premium"] - legs[2]["premium"])
        put_width = abs(legs[0]["strike"] - legs[1]["strike"]) * 100 * legs[0]["contracts"]
        call_width = abs(legs[2]["strike"] - legs[3]["strike"]) * 100 * legs[0]["contracts"]
        if credit <= 0:
            return {"structure": structure, "defined": False, "max_loss": None, "reason": "The model does not show a net credit, so this condor is not proposed."}
        width = max(put_width, call_width)
        return {"structure": structure, "defined": True, "max_loss": width - credit, "max_gain": credit, "reason": "Max loss is the wider wing minus the modeled credit. Assignment can still occur before expiration."}
    if len(legs) != 2:
        raise ValueError("A vertical spread needs two modeled legs")
    width = abs(Decimal(str(legs[0]["strike"])) - Decimal(str(legs[1]["strike"]))) * 100 * legs[0]["contracts"]
    debit = legs[0]["premium"] - legs[1]["premium"]
    if structure == "debit_call_spread":
        if debit <= 0:
            return {"structure": structure, "defined": False, "max_loss": None, "reason": "The model does not show a net debit, so this spread is not proposed."}
        return {"structure": structure, "defined": True, "max_loss": debit, "max_gain": float(width) - debit, "reason": "Max loss is the modeled debit. This is not a market quote."}
    credit = -debit
    if credit <= 0:
        return {"structure": structure, "defined": False, "max_loss": None, "reason": "The model does not show a net credit, so this spread is not proposed."}
    return {
        "structure": structure,
        "defined": True,
        "max_loss": float(width) - credit,
        "max_gain": credit,
        "reason": "Max loss is the strike width minus the modeled credit. Early assignment is not eliminated.",
    }
