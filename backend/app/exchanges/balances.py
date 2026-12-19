"""Turn venue balance payloads into a small list and a quote-cash figure.

The quote cash is the free USDT, USDC, or USD balance. Other coins stay in
the balance list and are not invented as cash.
"""

from decimal import Decimal

from app.exchanges.base import SafetyError
from app.money import D, f

QUOTE_ASSETS = ("USDT", "USDC", "USD")


def permission_verdict(client, exchange: str) -> dict:
    """Read the venue's own permission record. A key must trade and must not withdraw."""
    checks: list[str] = []
    trade = False
    withdraw = False
    try:
        if exchange == "binance":
            account = client.account()
            names = [str(item).upper() for item in account.get("permissions") or []]
            trade = any("SPOT" in item for item in names) or account.get("canTrade") is True
            withdraw = any("WITHDRAW" in item for item in names)
            if str(getattr(client, "base_url", "")).startswith("https://api.binance.com"):
                limits = client.api_restrictions()
                if "enableSpotAndMarginTrading" in limits:
                    trade = bool(limits.get("enableSpotAndMarginTrading"))
                    checks.append("Binance reports spot trading permission from the API restriction record.")
                if "enableWithdrawals" in limits:
                    withdraw = bool(limits.get("enableWithdrawals"))
            else:
                checks.append("Binance testnet reports permissions on the account record.")
        elif exchange == "bybit":
            info = client.api_key_info().get("result") or {}
            permissions = info.get("permissions") or {}
            spot = permissions.get("Spot") or []
            wallet = permissions.get("Wallet") or []
            trade = "SpotTrade" in spot and int(info.get("readOnly") or 0) == 0
            withdraw = "Withdraw" in wallet
            checks.append("Bybit reports the key from /v5/user/query-api.")
        elif exchange == "okx":
            data = (client.account_config().get("data") or [{}])[0]
            parts = {item.strip() for item in str(data.get("perm") or "").split(",") if item.strip()}
            trade = "trade" in parts
            withdraw = "withdraw" in parts
            checks.append("OKX reports the key permission from /api/v5/account/config.")
        else:
            checks.append(f"No permission reader for {exchange}.")
    except Exception as exc:
        return {
            "trade_ready": False,
            "checks": [f"Permission check failed: {exc}"],
            "message": "The key signed in, but its permissions could not be confirmed.",
        }
    if trade:
        checks.append("Spot trading permission is present.")
    else:
        checks.append("Spot trading permission is missing.")
    if withdraw:
        checks.append("Withdrawal permission is present. Create a trade-only key.")
    else:
        checks.append("Withdrawal permission is absent.")
    ready = trade and not withdraw
    message = "The key can read the account and trade spot, and it cannot withdraw." if ready else "The key was not stored because the permission check failed."
    return {"trade_ready": ready, "checks": checks, "message": message}


def read_venue(client, exchange: str) -> tuple[list[dict], str, list]:
    if exchange == "binance":
        payload = client.account()
        balances = _positive(
            [
                {"asset": item.get("asset") or "", "free": item.get("free") or "0", "locked": item.get("locked") or "0"}
                for item in payload.get("balances") or []
            ]
        )
        permissions = list(payload.get("permissions") or [])
        message = "Connected"
        if any("WITHDRAW" in str(item).upper() for item in permissions):
            message = "Connected, but this key includes withdrawal permission. Create a trade-only key. EXBOT has no withdrawal method."
        return balances, message, permissions
    if exchange == "bybit":
        payload = client.wallet()
        lists = ((payload.get("result") or {}).get("list")) or []
        coins = lists[0].get("coin") if lists else []
        balances = _positive(
            [
                {
                    "asset": item.get("coin") or "",
                    "free": item.get("availableToWithdraw") or item.get("availableBalance") or item.get("walletBalance") or "0",
                    "locked": item.get("locked") or "0",
                }
                for item in coins or []
            ]
        )
        return balances, "Connected", []
    if exchange == "okx":
        payload = client.balance()
        data = payload.get("data") or []
        details = data[0].get("details") if data else []
        balances = _positive(
            [
                {
                    "asset": item.get("ccy") or "",
                    "free": item.get("availBal") or "0",
                    "locked": item.get("frozenBal") or "0",
                }
                for item in details or []
            ]
        )
        return balances, "Connected", []
    raise SafetyError(f"No balance reader for {exchange}")


def quote_free(balances: list[dict]) -> Decimal:
    for asset in QUOTE_ASSETS:
        for row in balances:
            if str(row.get("asset") or "").upper() == asset:
                return D(row.get("free") or 0)
    return Decimal("0")


def _positive(rows: list[dict]) -> list[dict]:
    kept = []
    for row in rows:
        free = D(row.get("free") or 0)
        locked = D(row.get("locked") or 0)
        if free == 0 and locked == 0:
            continue
        kept.append({"asset": str(row["asset"]).upper(), "free": f(free), "locked": f(locked)})
    return kept
