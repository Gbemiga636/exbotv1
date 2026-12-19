import pandas as pd

from app.intelligence.decision import decide, validation_status
from app.intelligence.indicators import add_indicators
from app.intelligence.regime import RegimeSnapshot
from app.intelligence.structure import candle_patterns
from app.strategies.base import MarketContext
from app.strategies.library import ConfluencePriceAction


def _frame(rows):
    index = pd.date_range("2024-01-01", periods=len(rows), freq="D", tz="UTC")
    return pd.DataFrame(rows, index=index)


def test_hammer_is_named_and_is_not_itself_a_trade():
    rows = []
    price = 100.0
    for _ in range(30):
        rows.append({"open": price, "high": price + 1, "low": price - 1, "close": price + 0.2, "volume": 1000})
        price += 0.4
    rows.append({"open": 111.5, "high": 112.2, "low": 108.0, "close": 112.0, "volume": 1400})
    names = candle_patterns(_frame(rows))
    assert "hammer" in names


def test_decision_stays_out_without_a_signal():
    rows = []
    price = 100.0
    for _ in range(40):
        rows.append({"open": price, "high": price + 1.2, "low": price - 0.8, "close": price + 0.3, "volume": 1000})
        price += 0.5
    frame = add_indicators(_frame(rows))
    result = decide(
        symbol="BTC/USDT",
        timeframe="1d",
        df=frame,
        daily_df=frame,
        signal=None,
        news_block=None,
        regime={"primary": "bull", "volatility": "normal"},
    )
    assert result["decision"] in {"NO TRADE", "WAIT"}
    assert result["probability"] is None
    assert result["entry"] is None


def test_confluence_rejects_a_market_without_a_daily_trend():
    rows = []
    for i in range(50):
        price = 100 + (i % 4)
        rows.append({"open": price, "high": price + 1, "low": price - 1, "close": price, "volume": 1000})
    frame = add_indicators(_frame(rows))
    ctx = MarketContext(
        symbol="BTC/USDT",
        timeframe="1d",
        df=frame,
        regime=RegimeSnapshot("sideways", "normal"),
        daily_df=frame,
    )
    result = ConfluencePriceAction().evaluate(ctx)
    assert result.signal is None
    assert result.rejection


def test_validation_never_marks_a_backtest_live_eligible():
    status = validation_status(
        {"total_trades": 20, "total_return": 0.1},
        {"out_of_sample": {"total_trades": 12, "total_return": 0.04}, "overfitting": {"possible_overfit": False}},
    )
    assert status["status"] == "paper_only"
    assert status["live_eligible"] is False


def test_research_knowledge_requires_login_and_lists_hypotheses(client):
    bare = client.get("/api/research/knowledge")
    assert bare.status_code == 401
    registered = client.post("/api/auth/register", json={"email": "research@exbot.test", "password": "correct-horse"})
    assert registered.status_code == 200, registered.text
    client.headers.update({"Authorization": f"Bearer {registered.json()['token']}"})
    response = client.get("/api/research/knowledge")
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["items"]
    assert all(item["status"] in {"hypothesis", "tested_sample"} for item in payload["items"])
    assert any("economic calendar" in item.lower() for item in payload["missing"])
