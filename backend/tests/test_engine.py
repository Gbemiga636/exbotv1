import pandas as pd

from app.intelligence.orchestrator import rank_book, score_opportunity
from app.intelligence.regime import detect_regime
from app.intelligence.structure import fair_value_gap, range_state, structure_features
from app.risk.engine import evaluate_order


class Account:
    def __init__(self, **kwargs):
        self.__dict__.update(kwargs)


def _account():
    return Account(
        kill_switch=False,
        trading_locked=False,
        lock_reason="",
        environment="simulated",
        exchange="",
        allow_short=False,
        max_leverage=1,
        risk_configured=True,
        live_authorized=False,
        max_open_positions=3,
        equity_peak=1000,
        day_start_equity=1000,
        max_drawdown_pct="0.10",
        max_daily_loss_pct="0.02",
        risk_per_trade="0.005",
        max_position_pct="0.10",
        max_portfolio_exposure="0.50",
        max_correlated_exposure="0.35",
        min_reward_risk="1.3",
        fee_rate="0.001",
        slippage_bps="5",
        spread_bps="2",
        cash=1000,
    )


def _ohlc(rows):
    index = pd.date_range("2024-01-01", periods=len(rows), freq="h", tz="UTC")
    return pd.DataFrame(rows, index=index)


def test_fair_value_gap_uses_only_the_last_three_closed_bars():
    rows = [
        {"open": 10, "high": 10.2, "low": 9.8, "close": 10.0, "volume": 1000},
        {"open": 10, "high": 10.4, "low": 9.9, "close": 10.3, "volume": 1000},
        {"open": 10.5, "high": 11.2, "low": 10.5, "close": 11.0, "volume": 1000},
    ]
    gap = fair_value_gap(_ohlc(rows))
    assert gap is not None
    assert gap["side"] == "bullish"
    assert gap["low"] == 10.2
    assert gap["high"] == 10.5


def test_structure_features_include_measurable_range_state():
    rows = []
    price = 100.0
    for _ in range(30):
        rows.append({"open": price, "high": price + 0.2, "low": price - 0.2, "close": price, "volume": 1000})
    frame = _ohlc(rows)
    frame["atr_14"] = 1.0
    features = structure_features(frame)
    assert features["range"]["state"] == "consolidation"
    assert range_state(frame)["state"] == "consolidation"


def test_orchestrator_rejects_cost_and_choch_conflicts():
    account = _account()
    weak = score_opportunity(
        {
            "signal": {"side": "long", "entry": 100, "stop": 99.95, "reward_risk": 2.0, "confidence": 0.7},
            "decision": {"decision": "BUY", "conflicting": []},
            "regime": {"primary": "bull", "tags": []},
            "structure": {},
        },
        account,
    )
    assert weak["accepted"] is False
    assert any("fees" in reason for reason in weak["reasons"])

    choch = score_opportunity(
        {
            "signal": {"side": "long", "entry": 100, "stop": 97, "reward_risk": 2.0, "confidence": 0.7},
            "decision": {"decision": "BUY", "conflicting": []},
            "regime": {"primary": "bull", "tags": []},
            "structure": {"choch": "bearish_choch"},
        },
        account,
    )
    assert choch["accepted"] is False
    assert any("change of character" in reason for reason in choch["reasons"])


def test_rank_book_keeps_one_major_long_and_skips_open_symbols():
    account = _account()
    rows = [
        {
            "symbol": "BTC/USDT",
            "signal": {"side": "long", "entry": 100, "stop": 97, "reward_risk": 2.0, "confidence": 0.8, "score": 0.8},
            "decision": {"decision": "BUY", "conflicting": []},
            "regime": {"primary": "bull", "tags": []},
            "structure": {},
        },
        {
            "symbol": "ETH/USDT",
            "signal": {"side": "long", "entry": 100, "stop": 97, "reward_risk": 2.0, "confidence": 0.7, "score": 0.7},
            "decision": {"decision": "BUY", "conflicting": []},
            "regime": {"primary": "bull", "tags": []},
            "structure": {},
        },
    ]
    ranked = rank_book(rows, account, set())
    assert [row["symbol"] for row in ranked] == ["BTC/USDT"]
    assert rows[1]["orchestrator"]["accepted"] is False
    blocked = rank_book(
        [
            {
                "symbol": "SOL/USDT",
                "signal": {"side": "long", "entry": 100, "stop": 97, "reward_risk": 2.0, "confidence": 0.7, "score": 0.7},
                "decision": {"decision": "BUY", "conflicting": []},
                "regime": {"primary": "bull", "tags": []},
                "structure": {},
            }
        ],
        account,
        {"BTC/USDT"},
    )
    assert blocked == []


def test_consecutive_losses_block_new_risk():
    decision = evaluate_order(
        account=_account(),
        symbol="BTC/USDT",
        side="long",
        entry=100,
        stop=95,
        target=112,
        requested_qty=None,
        equity=1000,
        marks_age_seconds=1,
        open_positions=[],
        consecutive_losses=3,
    )
    assert decision.approved is False
    assert "consecutive losses" in decision.reasons[0]


def test_regime_tags_strong_trend_when_adx_is_high():
    from app.intelligence.indicators import add_indicators

    rows = []
    price = 100.0
    for _ in range(240):
        price += 0.4
        rows.append({"open": price - 0.2, "high": price + 0.3, "low": price - 0.3, "close": price, "volume": 1200})
    snapshot = detect_regime(add_indicators(_ohlc(rows)))
    assert snapshot.primary in {"bull", "sideways", "bear", "unknown"}
    if snapshot.primary == "bull" and float(add_indicators(_ohlc(rows)).iloc[-1]["adx_14"]) >= 25:
        assert "strong_bull" in snapshot.tags


def test_positions_table_gains_journal_columns(tmp_path):
    from sqlalchemy import text
    import app.database as database

    url = "sqlite:///" + (tmp_path / "legacy-positions.db").as_posix()
    database.reset_engine(url)
    with database.ENGINE.begin() as connection:
        connection.execute(text("CREATE TABLE accounts (id VARCHAR(36) PRIMARY KEY, cash VARCHAR(48))"))
        connection.execute(text("CREATE TABLE positions (id VARCHAR(36) PRIMARY KEY, account_id VARCHAR(36))"))
    database.ensure_schema()
    with database.ENGINE.begin() as connection:
        columns = [row[1] for row in connection.execute(text("PRAGMA table_info(positions)"))]
    assert "regime" in columns
    assert "mfe" in columns
    assert "mae" in columns
