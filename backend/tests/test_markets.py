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


def test_modes_keep_unavailable_brokers_from_starting(client, auth):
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
        "gold_simulated",
        "gold_live",
    }
    assert modes["crypto_simulated"]["can_execute"] is True
    assert modes["forex_simulated"]["can_execute"] is True
    assert modes["options_simulated"]["can_execute"] is True
    assert modes["gold_simulated"]["can_execute"] is True
    assert modes["crypto_simulated"]["cash"] == 1000
    assert modes["forex_simulated"]["cash"] == 1000
    assert modes["options_simulated"]["cash"] == 1000
    assert modes["gold_simulated"]["cash"] == 1000
    assert modes["forex_live"]["can_execute"] is False
    assert modes["options_live"]["can_execute"] is False
    assert modes["gold_live"]["can_execute"] is False
    assert modes["forex_live"]["account_id"] is None
    assert modes["options_live"]["connection"] == "unavailable"
    assert modes["gold_live"]["connection"] == "unavailable"
    assert modes["gold_live"]["group"] == "XAUUSD"
    assert modes["crypto_testnet"]["credentials_required"] is True
    assert modes["crypto_simulated"]["account_id"] != modes["forex_simulated"]["account_id"]
    assert modes["gold_simulated"]["account_id"] != modes["forex_simulated"]["account_id"]
    paused = client.post("/api/bot/pause")
    assert paused.status_code == 400


def test_desk_has_four_paper_books_and_bot_start_is_honest(client, auth):
    books = client.get("/api/accounts")
    assert books.status_code == 200, books.text
    markets = {row["market"] for row in books.json() if row["environment"] == "simulated"}
    assert markets == {"crypto", "forex", "options", "gold"}
    forex = next(row for row in books.json() if row["market"] == "forex" and row["environment"] == "simulated")
    started = client.post("/api/bot/start", json={"account_id": forex["id"], "timeframe": "15m", "interval_seconds": 60})
    assert started.status_code == 200, started.text
    assert started.json()["executes_orders"] is True
    status = client.get("/api/bot/status")
    assert status.json()["running"] is True
    assert status.json()["last_run_at"]
    options = next(row for row in books.json() if row["market"] == "options" and row["environment"] == "simulated")
    options_start = client.post("/api/bot/start", json={"account_id": options["id"], "timeframe": "15m", "interval_seconds": 60})
    assert options_start.status_code == 200, options_start.text
    assert options_start.json()["executes_orders"] is False
    forex_status = client.get(f"/api/bot/status?account_id={forex['id']}")
    assert forex_status.json()["running"] is True
    crypto = next(row for row in books.json() if row["market"] == "crypto" and row["environment"] == "simulated")
    crypto_start = client.post("/api/bot/start", json={"account_id": crypto["id"]})
    assert crypto_start.status_code == 200, crypto_start.text
    assert crypto_start.json()["executes_orders"] is True
    both = client.get("/api/bot/status")
    assert both.json()["running_count"] >= 3
    strategies = client.get("/api/strategies")
    assert strategies.status_code == 200, strategies.text
    enabled = {row["key"] for row in strategies.json() if row["enabled"]}
    assert "trend_following" in enabled
    assert "time_series_momentum" in enabled
    assert "order_book_imbalance" not in enabled


def test_start_all_runs_every_simulated_book(client, auth):
    started = client.post("/api/bot/start-all")
    assert started.status_code == 200, started.text
    body = started.json()
    assert len(body["started"]) == 4
    markets = {row["market"] for row in body["started"]}
    assert markets == {"crypto", "forex", "options", "gold"}
    status = client.get("/api/bot/status")
    assert status.json()["running_count"] == 4
    modes = {row["id"]: row for row in client.get("/api/modes").json()["modes"]}
    assert modes["crypto_simulated"]["bot_running"] is True
    assert modes["forex_simulated"]["bot_running"] is True
    assert modes["options_simulated"]["bot_running"] is True
    assert modes["gold_simulated"]["bot_running"] is True
    books = client.get("/api/accounts").json()
    gold = next(row for row in books if row["market"] == "gold" and row["environment"] == "simulated")
    stopped = client.post(f"/api/bot/stop?account_id={gold['id']}")
    assert stopped.status_code == 200, stopped.text
    after = client.get("/api/bot/status")
    assert after.json()["running_count"] == 3
    gold_status = client.get(f"/api/bot/status?account_id={gold['id']}")
    assert gold_status.json()["running"] is False
    forex = next(row for row in books if row["market"] == "forex" and row["environment"] == "simulated")
    forex_status = client.get(f"/api/bot/status?account_id={forex['id']}")
    assert forex_status.json()["running"] is True


def test_forex_quantity_leaves_room_for_later_positions():
    from decimal import Decimal
    from types import SimpleNamespace

    from app.services.trading import _forex_quantity

    account = SimpleNamespace(forex_lot_units="1000", max_open_positions=3, cash="100")
    qty = _forex_quantity(account, "GBP/USD", Decimal("1.28"), Decimal("100"))
    assert qty < Decimal("40")
    assert qty > Decimal("20")


def test_forex_usd_notional_keeps_usdjpy_cash_in_dollars():
    from decimal import Decimal

    from app.markets.forex import usd_notional, usd_pnl

    assert usd_notional("EUR/USD", Decimal("1000"), Decimal("1.08")) == Decimal("1080.00")
    assert usd_notional("USD/JPY", Decimal("1000"), Decimal("155")) == Decimal("1000")
    pnl = usd_pnl("USD/JPY", "long", Decimal("155"), Decimal("155.30"), Decimal("1000"))
    assert Decimal("1.9") < pnl < Decimal("2.0")


def test_usdjpy_paper_order_locks_dollar_notional_not_yen_price(client, auth):
    opened = client.post("/api/accounts", json={"environment": "simulated", "market": "forex", "starting_balance": 5000, "name": "Forex yen paper"})
    assert opened.status_code == 200, opened.text
    book = opened.json()
    before = book["cash"]
    order = client.post(
        "/api/forex/orders",
        json={"account_id": book["id"], "symbol": "USD/JPY", "side": "buy", "quantity": 1000, "stop_loss": 154.80, "take_profit": 155.30},
    )
    assert order.status_code == 200, order.text
    assert order.json()["status"] == "filled"
    after = next(row for row in client.get("/api/accounts").json() if row["id"] == book["id"])
    spent = float(before) - float(after["cash"])
    assert 990 < spent < 1020
    positions = client.get(f"/api/portfolio/positions?account_id={book['id']}")
    assert positions.status_code == 200, positions.text
    assert positions.json()[0]["symbol"] == "USD/JPY"
    overview = client.get(f"/api/portfolio/overview?account_id={book['id']}")
    assert overview.status_code == 200, overview.text
    equity = overview.json()["account"]["equity"]
    assert equity is not None
    assert 4900 < float(equity) < 5100
    assert overview.json()["account"]["missing_marks"] == []


def test_forex_short_keeps_equity_near_starting_balance_while_cash_rises(client, auth):
    books = client.get("/api/accounts").json()
    book = next(row for row in books if row["market"] == "forex" and row["environment"] == "simulated")
    funded = client.post(f"/api/accounts/{book['id']}/simulated-balance", json={"amount": 100, "currency": "USD"})
    assert funded.status_code == 200, funded.text
    order = client.post(
        "/api/forex/orders",
        json={"account_id": book["id"], "symbol": "GBP/USD", "side": "sell", "quantity": 20, "stop_loss": 1.29, "take_profit": 1.24},
    )
    assert order.status_code == 200, order.text
    assert order.json()["status"] == "filled"
    after = next(row for row in client.get("/api/accounts").json() if row["id"] == book["id"])
    assert float(after["cash"]) > 120
    assert after["equity"] is not None
    assert 98 < float(after["equity"]) < 101
    modes = client.get("/api/modes").json()["modes"]
    forex = next(row for row in modes if row["account_id"] == book["id"])
    assert forex["equity"] is not None
    assert 98 < float(forex["equity"]) < 101
    assert float(forex["cash"]) > 120


def test_forex_scan_abstains_and_paper_order_is_not_a_broker_fill(client, auth):
    scan = client.get("/api/forex/scan")
    assert scan.status_code == 200, scan.text
    assert scan.json()["source"] == "fixture"
    assert all(pair.get("strategy") and pair.get("why") for pair in scan.json()["pairs"])
    assert "window" in scan.json()
    if not scan.json()["window"]["entries_allowed"]:
        assert all(pair["abstain"] and pair["signal"] is None for pair in scan.json()["pairs"])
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
    for market in ("crypto", "forex", "options", "gold"):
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


def test_forex_weekend_blocks_entries_and_weekday_can_open_several_paper_positions(client, auth, monkeypatch):
    from datetime import datetime, timezone

    from app.markets import forex as forex_market

    books = client.get("/api/accounts").json()
    forex = next(row for row in books if row["market"] == "forex" and row["environment"] == "simulated")
    sunday = datetime(2026, 12, 20, 14, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(forex_market, "trade_window", lambda now=None: {
        "entries_allowed": False,
        "weekend": True,
        "night": False,
        "preferred": False,
        "reason": "Forex is closed for the weekend. No new trade is opened.",
        "utc_hour": 14,
        "weekday": 6,
    })
    weekend = client.post(f"/api/bot/cycle?account_id={forex['id']}&execute=true&timeframe=15m")
    assert weekend.status_code == 200, weekend.text
    assert weekend.json()["placed"] is None
    assert any("weekend" in note.lower() for note in weekend.json()["notes"])

    monkeypatch.setattr(forex_market, "trade_window", lambda now=None: {
        "entries_allowed": True,
        "weekend": False,
        "night": False,
        "preferred": True,
        "reason": "London and New York overlap. This is the preferred weekday window.",
        "utc_hour": 14,
        "weekday": 2,
    })
    saved = client.put("/api/risk", json={
        "account_id": forex["id"],
        "risk_per_trade": 0.005,
        "max_position_pct": 1,
        "max_daily_loss_pct": 0.02,
        "max_drawdown_pct": 0.1,
        "max_open_positions": 3,
        "max_leverage": 1,
        "max_portfolio_exposure": 1,
        "max_correlated_exposure": 0.35,
        "min_reward_risk": 1.3,
        "forex_lot_units": 400,
    })
    assert saved.status_code == 200, saved.text
    assert saved.json()["forex_lot_units"] == 400
    weekday = client.post(f"/api/bot/cycle?account_id={forex['id']}&execute=true&timeframe=15m")
    assert weekday.status_code == 200, weekday.text
    positions = client.get(f"/api/portfolio/positions?account_id={forex['id']}")
    assert positions.status_code == 200, positions.text
    assert 2 <= len(positions.json()) <= 3
    assert all(float(row["quantity"]) <= 400 for row in positions.json())
    again = client.put("/api/risk", json={
        "account_id": forex["id"],
        "risk_per_trade": 0.005,
        "max_position_pct": 1,
        "max_daily_loss_pct": 0.02,
        "max_drawdown_pct": 0.1,
        "max_open_positions": 4,
        "max_leverage": 1,
        "max_portfolio_exposure": 1,
        "max_correlated_exposure": 0.35,
        "min_reward_risk": 1.3,
        "forex_lot_units": 800,
    })
    assert again.status_code == 200, again.text
    assert again.json()["forex_lot_units"] == 800
    assert again.json()["max_open_positions"] == 4
    _ = sunday


def test_forex_full_book_skips_new_pairs_instead_of_retrying(client, auth, monkeypatch):
    from app.markets import forex as forex_market

    books = client.get("/api/accounts").json()
    forex = next(row for row in books if row["market"] == "forex" and row["environment"] == "simulated")
    funded = client.post(f"/api/accounts/{forex['id']}/simulated-balance", json={"amount": 100, "currency": "USD"})
    assert funded.status_code == 200, funded.text
    opened = client.post(
        "/api/forex/orders",
        json={"account_id": forex["id"], "symbol": "GBP/USD", "side": "sell", "quantity": 78, "stop_loss": 1.2725, "take_profit": 1.2665},
    )
    assert opened.status_code == 200, opened.text
    monkeypatch.setattr(forex_market, "trade_window", lambda now=None: {
        "entries_allowed": True,
        "weekend": False,
        "night": False,
        "preferred": True,
        "reason": "London and New York overlap. This is the preferred weekday window.",
        "utc_hour": 14,
        "weekday": 2,
    })
    cycle = client.post(f"/api/bot/cycle?account_id={forex['id']}&execute=true&timeframe=15m")
    assert cycle.status_code == 200, cycle.text
    notes = " ".join(cycle.json()["notes"])
    assert "already use the book exposure" in notes
    assert "holding the open short" in notes
    positions = client.get(f"/api/portfolio/positions?account_id={forex['id']}")
    assert positions.status_code == 200, positions.text
    assert len(positions.json()) == 1
    assert positions.json()[0]["symbol"] == "GBP/USD"


def test_gold_research_paper_fill_and_real_mode_stay_honest(client, auth, monkeypatch):
    from app.markets import gold as gold_market

    scan = client.get("/api/gold/scan")
    assert scan.status_code == 200, scan.text
    assert scan.json()["symbol"] == "XAU/USD"
    assert scan.json()["source"] == "fixture"
    research = client.get("/api/gold/research")
    assert research.status_code == 200, research.text
    assert research.json()["chosen"] == "sma50_long_short"
    assert research.json()["bars"] >= 60
    assert any(row["key"] == "buy_hold" for row in research.json()["rules"])
    blocked = client.post("/api/accounts", json={"environment": "live", "market": "gold", "starting_balance": 10000})
    assert blocked.status_code == 400
    books = client.get("/api/accounts").json()
    gold = next(row for row in books if row["market"] == "gold" and row["environment"] == "simulated")
    monkeypatch.setattr(gold_market, "trade_window", lambda now=None: {
        "entries_allowed": True,
        "weekend": False,
        "night": False,
        "preferred": True,
        "reason": "London and New York overlap. This is the preferred weekday gold window.",
        "utc_hour": 14,
        "weekday": 2,
    })
    order = client.post(
        "/api/gold/orders",
        json={"account_id": gold["id"], "symbol": "XAUUSD", "side": "buy", "quantity": 0.02, "stop_loss": 3400, "take_profit": 3900},
    )
    assert order.status_code == 200, order.text
    assert order.json()["status"] == "filled"
    assert order.json()["price_source"] == "fixture"
    assert "Not a broker fill" in order.json()["note"]
    after = next(row for row in client.get("/api/accounts").json() if row["id"] == gold["id"])
    assert after["equity"] is not None
    assert 980 < float(after["equity"]) < 1000
    positions = client.get(f"/api/portfolio/positions?account_id={gold['id']}")
    assert positions.status_code == 200, positions.text
    assert positions.json()[0]["symbol"] == "XAU/USD"
    overview = client.get(f"/api/portfolio/overview?account_id={gold['id']}")
    assert overview.status_code == 200, overview.text
    assert overview.json()["account"]["missing_marks"] == []
    started = client.post("/api/bot/start", json={"account_id": gold["id"], "timeframe": "1d", "interval_seconds": 60})
    assert started.status_code == 200, started.text
    assert started.json()["executes_orders"] is True
    cycle = client.post(f"/api/bot/cycle?account_id={gold['id']}&execute=true&timeframe=1d")
    assert cycle.status_code == 200, cycle.text
    client.post(f"/api/bot/stop?account_id={gold['id']}")
    modes = {row["id"]: row for row in client.get("/api/modes").json()["modes"]}
    assert modes["gold_live"]["can_execute"] is False
    crypto = next(row for row in books if row["market"] == "crypto" and row["environment"] == "simulated")
    wrong_book = client.post(
        "/api/gold/orders",
        json={"account_id": crypto["id"], "symbol": "XAU/USD", "side": "buy", "quantity": 0.02, "stop_loss": 3400, "take_profit": 3900},
    )
    assert wrong_book.status_code == 400


def test_gold_weekend_blocks_new_entries(client, auth, monkeypatch):
    from app.markets import gold as gold_market

    books = client.get("/api/accounts").json()
    gold = next(row for row in books if row["market"] == "gold" and row["environment"] == "simulated")
    monkeypatch.setattr(gold_market, "trade_window", lambda now=None: {
        "entries_allowed": False,
        "weekend": True,
        "night": False,
        "preferred": False,
        "reason": "Gold is closed for the weekend. No new trade is opened.",
        "utc_hour": 14,
        "weekday": 6,
    })
    weekend = client.post(f"/api/bot/cycle?account_id={gold['id']}&execute=true&timeframe=1d")
    assert weekend.status_code == 200, weekend.text
    assert weekend.json()["placed"] is None
    assert any("weekend" in note.lower() for note in weekend.json()["notes"])
