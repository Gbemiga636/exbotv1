import numpy as np
import pandas as pd

from app.intelligence.indicators import add_indicators, rsi
from app.portfolio.metrics import compute_metrics, max_drawdown, monte_carlo


def test_rsi_bounds_and_trend():
    rising = pd.Series(np.linspace(100, 200, 40))
    values = rsi(rising, 14).dropna()
    assert values.between(0, 100).all()
    assert values.iloc[-1] > 70


def test_indicators_attach_expected_columns():
    index = pd.date_range("2024-01-01", periods=30, freq="h", tz="UTC")
    frame = pd.DataFrame(
        {
            "open": np.linspace(10, 12, 30),
            "high": np.linspace(10.2, 12.2, 30),
            "low": np.linspace(9.8, 11.8, 30),
            "close": np.linspace(10, 12, 30),
            "volume": np.full(30, 1000.0),
        },
        index=index,
    )
    enriched = add_indicators(frame)
    for column in ("ema_20", "rsi_14", "macd_hist", "atr_14", "bb_upper", "vwap"):
        assert column in enriched.columns


def test_drawdown_and_trade_stats_are_not_invented():
    assert max_drawdown([100, 80, 90]) == 0.2
    empty = compute_metrics([10_000, 10_000], [], "1h")
    assert empty["win_rate"] is None
    assert empty["profit_factor"] is None
    assert empty["total_trades"] == 0
    stats = compute_metrics(
        [100, 110],
        [
            {"net_pnl": 20, "gross_pnl": 22, "fees": 2, "opened_at": "2024-01-01T00:00:00Z", "closed_at": "2024-01-01T02:00:00Z"},
            {"net_pnl": -10, "gross_pnl": -9, "fees": 1, "opened_at": "2024-01-02T00:00:00Z", "closed_at": "2024-01-02T01:00:00Z"},
        ],
        "1h",
    )
    assert stats["win_rate"] == 0.5
    assert stats["profit_factor"] == 2
    assert stats["expectancy"] == 5
    assert stats["fees_paid"] == 3


def test_flat_equity_has_no_sharpe():
    stats = compute_metrics([100, 100, 100, 100], [], "1d")
    assert stats["sharpe"] is None
    assert stats["total_return"] == 0


def test_monte_carlo_refuses_a_tiny_sample():
    report = monte_carlo([1, -1, 2])
    assert report["status"] == "insufficient_trades"
