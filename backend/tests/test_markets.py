from sqlalchemy import text

from app.markets.options import estimate_contract


def test_existing_database_gains_a_market_column(tmp_path):
    import app.database as database

    url = "sqlite:///" + (tmp_path / "legacy.db").as_posix()
    database.reset_engine(url)
    with database.ENGINE.begin() as connection:
        connection.execute(text("CREATE TABLE accounts (id VARCHAR(36) PRIMARY KEY, cash VARCHAR(48))"))
    database.ensure_schema()
    with database.ENGINE.begin() as connection:
        columns = [row[1] for row in connection.execute(text("PRAGMA table_info(accounts)"))]
    assert "market" in columns
    assert "display_currency" in columns


def test_eight_modes_keep_unavailable_brokers_from_starting(client, auth):
    response = client.get("/api/modes")
    assert response.status_code == 200, response.text
    modes = {row["id"]: row for row in response.json()["modes"]}
    assert set(modes) == {
        "crypto_simulated",
        "crypto_live",
        "crypto_testnet",
        "forex_simulated",
        "forex_live",
        "forex_testnet",
        "options_simulated",
        "options_live",
    }
    assert modes["crypto_simulated"]["can_execute"] is True
    assert modes["forex_simulated"]["can_execute"] is True
    assert modes["options_simulated"]["can_execute"] is True
    assert modes["crypto_simulated"]["cash"] == 1000
    assert modes["forex_simulated"]["cash"] == 1000
    assert modes["options_simulated"]["cash"] == 1000
    assert modes["forex_live"]["can_execute"] is False
    assert modes["options_live"]["can_execute"] is False
    assert modes["forex_live"]["account_id"] is None
    assert modes["options_live"]["connection"] == "unavailable"
    assert modes["crypto_testnet"]["credentials_required"] is True
    assert modes["crypto_simulated"]["account_id"] != modes["forex_simulated"]["account_id"]
    paused = client.post("/api/bot/pause")
    assert paused.status_code == 400


def test_desk_has_three_paper_books_and_bot_start_is_honest(client, auth):
    books = client.get("/api/accounts")
    assert books.status_code == 200, books.text
    markets = {row["market"] for row in books.json() if row["environment"] == "simulated"}
    assert markets == {"crypto", "forex", "options"}
    forex = next(row for row in books.json() if row["market"] == "forex" and row["environment"] == "simulated")
    started = client.post("/api/bot/start", json={"account_id": forex["id"], "timeframe": "15m", "interval_seconds": 60})
    assert started.status_code == 200, started.text
    assert started.json()["executes_orders"] is False
    status = client.get("/api/bot/status")
    assert status.json()["running"] is True
    assert status.json()["last_run_at"]
    options = next(row for row in books.json() if row["market"] == "options" and row["environment"] == "simulated")
    options_start = client.post("/api/bot/start", json={"account_id": options["id"], "timeframe": "15m", "interval_seconds": 60})
    assert options_start.status_code == 200, options_start.text
    assert options_start.json()["executes_orders"] is False
    crypto = next(row for row in books.json() if row["market"] == "crypto" and row["environment"] == "simulated")
    crypto_start = client.post("/api/bot/start", json={"account_id": crypto["id"]})
    assert crypto_start.status_code == 200, crypto_start.text
    assert crypto_start.json()["executes_orders"] is True
    strategies = client.get("/api/strategies")
    assert strategies.status_code == 200, strategies.text
    enabled = {row["key"] for row in strategies.json() if row["enabled"]}
    assert "trend_following" in enabled
    assert "time_series_momentum" in enabled
    assert "order_book_imbalance" not in enabled


def test_forex_scan_abstains_and_paper_order_is_not_a_broker_fill(client, auth):
    scan = client.get("/api/forex/scan")
    assert scan.status_code == 200, scan.text
    assert scan.json()["source"] == "fixture"
    assert all(pair["abstain"] and pair["signal"] is None for pair in scan.json()["pairs"])
    assert all(pair.get("strategy") and pair.get("why") for pair in scan.json()["pairs"])
    blocked = client.post("/api/accounts", json={"environment": "live", "market": "forex", "starting_balance": 10000, "exchange": "oanda"})
    assert blocked.status_code == 400
    opened = client.post("/api/accounts", json={"environment": "simulated", "market": "forex", "starting_balance": 10000, "name": "Forex paper"})
    assert opened.status_code == 200, opened.text
    book = opened.json()
    assert book["market"] == "forex"
    order = client.post(
        "/api/forex/orders",
        json={"account_id": book["id"], "symbol": "EUR/USD", "side": "buy", "quantity": 100, "stop_loss": 1.07, "take_profit": 1.10},
    )
    assert order.status_code == 200, order.text
    body = order.json()
    assert body["status"] == "filled"
    assert body["price_source"] == "fixture"
    assert "Not a broker fill" in body["note"]
    assert body["environment"] == "simulated"
    futures = client.post(
        "/api/orders",
        json={"account_id": auth["account_id"], "symbol": "BTC/USDT:USDT", "side": "buy", "order_type": "market", "quantity": 0.01, "stop_loss": 90, "take_profit": 120},
    )
    assert futures.status_code == 400
    assert "Futures" in futures.json()["detail"]


def test_options_model_is_labeled_and_backtest_is_refused(client, auth):
    estimate = client.post("/api/options/estimate", json={"spot": 100, "strike": 100, "days": 30, "volatility": 20, "right": "call", "contracts": 1})
    assert estimate.status_code == 200, estimate.text
    body = estimate.json()
    assert 0 < body["delta"] < 1
    assert body["source"] == "model_estimate"
    assert body["max_loss"] == body["premium"]
    direct = estimate_contract(spot=100, strike=100, days=30, volatility=0.2, rate=0.04, right="put", contracts=1)
    assert direct["delta"] < 0
    refused = client.post("/api/options/backtest")
    assert refused.status_code == 400
    assert "historical contract chains" in refused.json()["detail"]
    summary = client.get("/api/markets/summary")
    assert summary.status_code == 200
    assert summary.json()["markets"]["crypto"]


def test_simulated_balance_can_be_set_in_dollars_or_naira(client, auth):
    books = client.get("/api/accounts").json()
    crypto = next(row for row in books if row["market"] == "crypto" and row["environment"] == "simulated")
    rate = client.get("/api/fx/usd-ngn")
    assert rate.status_code == 200, rate.text
    assert rate.json()["source"] == "fixture"
    assert rate.json()["rate"] == 1400

    dollars = client.post(f"/api/accounts/{crypto['id']}/simulated-balance", json={"amount": 2500, "currency": "USD"})
    assert dollars.status_code == 200, dollars.text
    assert dollars.json()["cash"] == 2500
    assert dollars.json()["display_currency"] == "USD"

    naira = client.post(f"/api/accounts/{crypto['id']}/simulated-balance", json={"amount": 2800000, "currency": "NGN"})
    assert naira.status_code == 200, naira.text
    assert naira.json()["cash"] == 2000
    assert naira.json()["display_currency"] == "NGN"
    assert naira.json()["rate"] == 1400

    switched = client.post(f"/api/accounts/{crypto['id']}/display-currency", json={"currency": "USD"})
    assert switched.status_code == 200
    assert switched.json()["display_currency"] == "USD"
    still = next(row for row in client.get("/api/accounts").json() if row["id"] == crypto["id"])
    assert still["cash"] == 2000
    assert still["display_currency"] == "USD"

    demo = client.post("/api/accounts", json={"environment": "demo", "market": "crypto", "starting_balance": 1000, "exchange": "binance"})
    assert demo.status_code == 200, demo.text
    refused = client.post(f"/api/accounts/{demo.json()['id']}/simulated-balance", json={"amount": 500, "currency": "USD"})
    assert refused.status_code == 400


def test_forex_and_options_balance_of_fifty_replaces_the_opening_thousand(client, auth):
    books = client.get("/api/accounts").json()
    for market in ("crypto", "forex", "options"):
        book = next(row for row in books if row["market"] == market and row["environment"] == "simulated")
        assert book["cash"] == 1000
        changed = client.post(f"/api/accounts/{book['id']}/simulated-balance", json={"amount": 50, "currency": "USD"})
        assert changed.status_code == 200, changed.text
        assert changed.json()["cash"] == 50
        after = next(row for row in client.get("/api/accounts").json() if row["id"] == book["id"])
        assert after["cash"] == 50
        mode = next(row for row in client.get("/api/modes").json()["modes"] if row["account_id"] == book["id"])
        assert mode["cash"] == 50
    pairs = client.get("/api/strategies/pairs")
    assert pairs.status_code == 200, pairs.text
    symbols = {row["symbol"] for row in pairs.json()["pairs"]}
    assert {"BTC/USDT", "EUR/USD", "USD/JPY", "ETH/USDT"} <= symbols
    options_scan = client.get("/api/options/scan")
    assert options_scan.status_code == 200, options_scan.text
    assert options_scan.json()["opportunities"]
    assert all(row["abstain"] for row in options_scan.json()["opportunities"])
