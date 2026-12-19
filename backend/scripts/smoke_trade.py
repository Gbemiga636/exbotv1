"""One simulated round trip against the local API. Not part of the test suite."""

import httpx

client = httpx.Client(base_url="http://127.0.0.1:8000", timeout=30)
login = client.post("/api/auth/login", json={"email": "smoke@exbot.test", "password": "correct-horse"})
login.raise_for_status()
headers = {"Authorization": "Bearer " + login.json()["token"]}
account_id = client.get("/api/accounts", headers=headers).json()[0]["id"]
price = client.get("/api/market/tickers", params={"symbols": "BTC/USDT"}, headers=headers).json()[0]["price"]
print("price", price)
order = client.post(
    "/api/orders",
    headers=headers,
    json={
        "account_id": account_id,
        "symbol": "BTC/USDT",
        "side": "buy",
        "order_type": "market",
        "quantity": 0.001,
        "stop_loss": round(price * 0.97, 2),
        "take_profit": round(price * 1.06, 2),
        "strategy": "manual",
        "reason": "Smoke test",
    },
)
print("order", order.status_code, order.text[:600])
if order.status_code != 200:
    raise SystemExit(1)
positions = client.get("/api/portfolio/positions", params={"account_id": account_id}, headers=headers).json()
print("positions", positions)
if not positions:
    raise SystemExit("no position after a reported fill")
closed = client.post(f"/api/positions/{positions[0]['id']}/close", headers=headers)
print("close", closed.status_code, closed.text[:400])
overview = client.get("/api/portfolio/overview", params={"account_id": account_id}, headers=headers).json()
print(
    "after",
    "cash",
    overview["account"]["cash"],
    "win_rate",
    overview["win_rate"],
    "pnl",
    overview["total_pnl"],
    "trades",
    overview["total_trades"],
)
