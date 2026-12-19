"""Cash journal. Every change to account.cash goes through post()."""

from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import EquityPoint, LedgerEntry, utcnow
from app.money import D, q


def post(db: Session, account, amount, entry_type: str, note: str = "", ref_id: str = "") -> LedgerEntry:
    amount = q(amount)
    account.cash = q(D(account.cash) + amount)
    entry = LedgerEntry(
        account_id=account.id,
        entry_type=entry_type,
        amount=amount,
        balance_after=account.cash,
        note=note[:400],
        ref_id=ref_id,
    )
    db.add(entry)
    return entry


def record_equity_point(db: Session, account, equity: Decimal) -> None:
    day = utcnow().strftime("%Y-%m-%d")
    existing = db.scalar(select(EquityPoint).where(EquityPoint.account_id == account.id, EquityPoint.day == day))
    if existing:
        existing.equity = q(equity)
        return
    db.add(EquityPoint(account_id=account.id, day=day, equity=q(equity)))
