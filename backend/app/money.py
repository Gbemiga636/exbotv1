"""Decimal helpers for cash, quantities, and prices."""

from decimal import Decimal, ROUND_HALF_UP

Q = Decimal("0.00000001")
ZERO = Decimal("0")


def D(value) -> Decimal:
    if isinstance(value, Decimal):
        return value
    if value is None:
        return ZERO
    return Decimal(str(value))


def q(value) -> Decimal:
    return D(value).quantize(Q, rounding=ROUND_HALF_UP)


def f(value) -> float | None:
    if value is None:
        return None
    return float(value)
