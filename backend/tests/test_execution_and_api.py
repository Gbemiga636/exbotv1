from decimal import Decimal

from app.exchanges.binance import BinanceDemoClient, BinanceLiveClient
from app.exchanges.bybit import BybitDemoClient, BybitLiveClient
from app.exchanges.base import SafetyError, assert_okx_demo_header
from app.exchanges.okx import OkxDemoClient, OkxLiveClient
from app.market_data.service import QUOTES, Quote
from app.models import Account, Order, User
from app.money import D
from app.services.trading import apply_fill
import time


def test_demo_clients_cannot_point_at_production_and_live_orders_stay_locked():
    assert BinanceDemoClient.base_url == "https://testnet.binance.vision"
    assert BybitDemoClient.base_url == "https://api-demo.bybit.com"
    assert OkxDemoClient.simulated is True
    assert_okx_demo_header({"x-simulated-trading": "1"})
    try:
        assert_okx_demo_header({})
        raise AssertionError("missing OKX demo header should fail")
    except SafetyError:
        pass
    locked = [
        BinanceLiveClient("key", "secret", allow_live=False),
        BybitLiveClient("key", "secret", allow_live=False),
        OkxLiveClient("key", "secret", "phrase", allow_live=False),
    ]
    try:
        for live in locked:
            try:
                live.place_order("BTC/USDT", "buy", "market", "0.001", None, "cid")
                raise AssertionError("live order should refuse while orders are disabled")
            except SafetyError:
                pass
    finally:
        for live in locked:
            live.close()
    for cls in (BinanceDemoClient, BinanceLiveClient, BybitDemoClient, BybitLiveClient, OkxDemoClient, OkxLiveClient):
        assert not any("withdraw" in name.lower() for name in dir(cls))


def test_round_trip_accounting_is_exact(client):
    from app.database import SessionLocal
    from app.portfolio.ledger import post

    db = SessionLocal()
    user = User(email="acct@exbot.test", password_hash="x")
    db.add(user)
    db.flush()
    account = Account(user_id=user.id, name="Sim", environment="simulated", cash="0", equity_peak="1000", day_start_equity="1000")
    db.add(account)
    db.flush()
    post(db, account, Decimal("1000"), "deposit", "start")
    buy = Order(
        account_id=account.id,
        client_order_id="buy1",
        symbol="BTC/USDT",
        side="buy",
        order_type="market",
        quantity="1",
        stop_loss="90",
        take_profit="130",
        strategy="manual",
        reason="test",
        environment="simulated",
    )
    db.add(buy)
    db.flush()
    apply_fill(db, account, buy, Decimal("1"), Decimal("100"), Decimal("0.1"))
    sell = Order(
        account_id=account.id,
        client_order_id="sell1",
        symbol="BTC/USDT",
        side="sell",
        order_type="market",
        quantity="1",
        strategy="manual",
        reason="target",
        environment="simulated",
    )
    db.add(sell)
    db.flush()
    position = apply_fill(db, account, sell, Decimal("1"), Decimal("110"), Decimal("0.11"))
    assert D(account.cash) == Decimal("1009.79")
    assert position.status == "closed"
    assert D(position.realized_pnl) == Decimal("9.79")
    db.close()


def test_api_simulation_flow(client, auth):
    accounts = client.get("/api/accounts")
    assert accounts.status_code == 200
    account = accounts.json()[0]
    assert account["environment"] == "simulated"
    assert account["cash"] == 1000
    overview = client.get("/api/portfolio/overview", params={"account_id": account["id"]})
    assert overview.status_code == 200
    body = overview.json()
    assert body["win_rate"] is None
    assert body["total_return"] == 0
    reset = client.post(f"/api/accounts/{account['id']}/reset", json={"starting_balance": 500})
    assert reset.status_code == 200
    assert reset.json()["cash"] == 500
    deposit = client.post(f"/api/accounts/{account['id']}/deposit", json={"amount": 25})
    assert deposit.status_code == 200
    assert deposit.json()["cash"] == 525
    live = client.post("/api/accounts", json={"environment": "live", "starting_balance": 1000, "exchange": "binance"})
    assert live.status_code == 403
    QUOTES["BTC/USDT"] = Quote("BTC/USDT", 100, 99.9, 100.1, 0, 1_000_000, "test", time.time())
    rejected = client.post(
        "/api/orders",
        json={"account_id": account["id"], "symbol": "BTC/USDT", "side": "buy", "order_type": "market", "quantity": 1},
    )
    assert rejected.status_code == 400
    assert "stop" in rejected.json()["detail"].lower()
    killed = client.post("/api/risk/kill", params={"account_id": account["id"]})
    assert killed.status_code == 200
    blocked = client.post(
        "/api/orders",
        json={
            "account_id": account["id"],
            "symbol": "BTC/USDT",
            "side": "buy",
            "order_type": "market",
            "quantity": 0.1,
            "stop_loss": 90,
            "take_profit": 120,
        },
    )
    assert blocked.status_code == 400
    assert "Kill switch" in blocked.json()["detail"]
    health = client.get("/api/health")
    keepalive = client.get("/api/keepalive")
    assert keepalive.status_code == 200
    assert keepalive.text == "ok"
    head = client.head("/api/keepalive")
    assert head.status_code == 200
    assert health.status_code == 200
    assert health.json()["live_trading_enabled"] is False
    assert health.json()["database"] == "ok"


class _FakeVenue:
    def account(self):
        return {
            "balances": [
                {"asset": "USDT", "free": "1500", "locked": "0"},
                {"asset": "BTC", "free": "0.01", "locked": "0"},
            ],
            "permissions": ["SPOT"],
        }

    def close(self):
        return None


def test_exchange_keys_belong_to_each_user(client, auth, monkeypatch):
    import os

    from app.config import reset_settings_cache

    os.environ["BINANCE_DEMO_API_KEY"] = "shared-not-used"
    os.environ["BINANCE_DEMO_API_SECRET"] = "shared-secret"
    reset_settings_cache()
    monkeypatch.setattr("app.api.router.build_client", lambda *args, **kwargs: _FakeVenue())

    refused = client.post("/api/exchanges/use", json={"exchange": "binance", "environment": "demo"})
    assert refused.status_code == 400
    assert "own API key" in refused.json()["detail"]

    saved = client.put(
        "/api/exchanges/credentials",
        json={"exchange": "binance", "environment": "demo", "api_key": "user-a-key-123456", "api_secret": "user-a-secret"},
    )
    assert saved.status_code == 200
    assert "user-a-secret" not in saved.text
    assert "user-a-key-123456" not in saved.text

    other = client.post("/api/auth/register", json={"email": "other@exbot.test", "password": "correct-horse"})
    assert other.status_code == 200
    client.headers["Authorization"] = f"Bearer {other.json()['token']}"
    assert client.get("/api/exchanges").json()["credentials"] == []
    stolen = client.post("/api/exchanges/use", json={"exchange": "binance", "environment": "demo"})
    assert stolen.status_code == 400

    client.headers["Authorization"] = f"Bearer {auth['token']}"
    used = client.post("/api/exchanges/use", json={"exchange": "binance", "environment": "demo"})
    assert used.status_code == 200, used.text
    body = used.json()
    assert body["cash"] == 1500
    assert body["orders_enabled"] is True
    assert body["balances"][0]["asset"] == "USDT"
    books = client.get("/api/accounts").json()
    demo = next(item for item in books if item["environment"] == "demo")
    assert demo["exchange"] == "binance"
    assert demo["cash"] == 1500
    assert demo["user_id"] if "user_id" in demo else True

    live_saved = client.put(
        "/api/exchanges/credentials",
        json={"exchange": "binance", "environment": "live", "api_key": "live-key-12345678", "api_secret": "live-secret"},
    )
    assert live_saved.status_code == 200
    live = client.post("/api/exchanges/use", json={"exchange": "binance", "environment": "live"})
    assert live.status_code == 200, live.text
    assert live.json()["orders_enabled"] is False
    assert live.json()["live_authorized"] is False
    QUOTES["BTC/USDT"] = Quote("BTC/USDT", 100, 99.9, 100.1, 0, 1, "test", time.time())
    blocked = client.post(
        "/api/orders",
        json={
            "account_id": live.json()["account_id"],
            "symbol": "BTC/USDT",
            "side": "buy",
            "order_type": "market",
            "quantity": 0.01,
            "stop_loss": 90,
            "take_profit": 120,
        },
    )
    assert blocked.status_code == 400
    assert "Live trading is disabled" in blocked.json()["detail"]


def test_simulated_market_order_updates_cash(client, auth):
    account = client.get("/api/accounts").json()[0]
    QUOTES["ETH/USDT"] = Quote("ETH/USDT", 100, 99.9, 100.1, 0, 1, "test", time.time())
    order = client.post(
        "/api/orders",
        json={
            "account_id": account["id"],
            "symbol": "ETH/USDT",
            "side": "buy",
            "order_type": "market",
            "quantity": 0.1,
            "stop_loss": 90,
            "take_profit": 130,
        },
    )
    assert order.status_code == 200, order.text
    payload = order.json()
    assert payload["status"] == "filled"
    assert payload["environment"] == "simulated"
    assert float(payload["filled_qty"]) == 0.1
    cash = client.get("/api/accounts").json()[0]["cash"]
    assert cash < 1000
    assert cash > 980


def test_permission_verdict_requires_spot_trade_and_refuses_withdraw():
    from app.exchanges.balances import permission_verdict

    class BinanceLive:
        base_url = "https://api.binance.com"

        def account(self):
            return {"permissions": ["SPOT"], "canTrade": True}

        def api_restrictions(self):
            return {"enableSpotAndMarginTrading": True, "enableWithdrawals": False}

    class BinanceWithdraw(BinanceLive):
        def api_restrictions(self):
            return {"enableSpotAndMarginTrading": True, "enableWithdrawals": True}

    class Bybit:
        def api_key_info(self):
            return {"result": {"readOnly": 0, "permissions": {"Spot": ["SpotTrade"], "Wallet": ["AccountTransfer"]}}}

    class BybitReadOnly(Bybit):
        def api_key_info(self):
            return {"result": {"readOnly": 1, "permissions": {"Spot": ["SpotTrade"], "Wallet": []}}}

    class Okx:
        def account_config(self):
            return {"data": [{"perm": "read_only,trade"}]}

    class OkxWithdraw(Okx):
        def account_config(self):
            return {"data": [{"perm": "read_only,withdraw,trade"}]}

    assert permission_verdict(BinanceLive(), "binance")["trade_ready"] is True
    assert permission_verdict(BinanceWithdraw(), "binance")["trade_ready"] is False
    assert permission_verdict(Bybit(), "bybit")["trade_ready"] is True
    assert permission_verdict(BybitReadOnly(), "bybit")["trade_ready"] is False
    assert permission_verdict(Okx(), "okx")["trade_ready"] is True
    assert permission_verdict(OkxWithdraw(), "okx")["trade_ready"] is False


class _WithdrawVenue:
    def account(self):
        return {"balances": [{"asset": "USDT", "free": "10", "locked": "0"}], "permissions": ["SPOT", "WITHDRAWALS"]}

    def close(self):
        return None


def test_withdraw_key_is_not_stored(client, auth, monkeypatch):
    monkeypatch.setattr("app.api.router.build_client", lambda *args, **kwargs: _WithdrawVenue())
    tested = client.post(
        "/api/exchanges/test",
        json={"exchange": "binance", "environment": "demo", "api_key": "withdraw-key-123", "api_secret": "withdraw-secret"},
    )
    assert tested.status_code == 200
    assert tested.json()["trade_ready"] is False
    saved = client.put(
        "/api/exchanges/credentials",
        json={"exchange": "binance", "environment": "demo", "api_key": "withdraw-key-123", "api_secret": "withdraw-secret"},
    )
    assert saved.status_code == 400
    assert client.get("/api/exchanges").json()["credentials"] == []
