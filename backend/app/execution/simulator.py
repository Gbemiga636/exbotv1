"""Internal exchange. It never sends an order to a venue."""

from decimal import Decimal

from app.money import D, ZERO, q


def execution_price(side: str, mid: Decimal, bid: Decimal | None, ask: Decimal | None, slippage_bps: Decimal, spread_bps: Decimal) -> Decimal:
    slip = D(slippage_bps) / Decimal("10000")
    if side == "buy" and ask is not None and ask > 0:
        return q(ask * (1 + slip))
    if side == "sell" and bid is not None and bid > 0:
        return q(bid * (1 - slip))
    half = D(spread_bps) / Decimal("20000")
    if side == "buy":
        return q(mid * (1 + slip + half))
    return q(mid * (1 - slip - half))


def walk_book(side: str, quantity: Decimal, book: dict | None, slippage_bps: Decimal) -> tuple[Decimal, Decimal, Decimal] | None:
    """Fill against visible depth. Returns filled qty, average price, unfilled qty."""
    if not book:
        return None
    levels = book.get("asks") if side == "buy" else book.get("bids")
    if not levels:
        return None
    slip = D(slippage_bps) / Decimal("10000")
    remaining = D(quantity)
    filled = ZERO
    cost = ZERO
    for level in levels:
        price = D(level[0])
        size = D(level[1])
        take = min(remaining, size)
        if take <= 0 or price <= 0:
            continue
        px = price * (1 + slip) if side == "buy" else price * (1 - slip)
        cost += take * px
        filled += take
        remaining -= take
        if remaining <= 0:
            break
    if filled <= 0:
        return None
    return q(filled), q(cost / filled), q(remaining)
