import pandas as pd

from app.backtesting.engine import run_backtest
from app.intelligence.regime import RegimeSnapshot
from app.risk.engine import evaluate_order
from app.strategies.base import Evaluation, MarketContext, Signal, Strategy
from app.strategies.library import TrendFollowing, fits_playbook, select_signal


class CloseAboveFifty(Strategy):
    key = "peek"
    name = "Peek"
    description = "Buys only after a close above 50 is already in the frame."
    regimes = {"any"}

    def evaluate(self, ctx: MarketContext) -> Evaluation:
        if float(ctx.df["close"].iloc[-1]) <= 50:
            return self._reject("Last close is not above 50")
        entry = float(ctx.df["close"].iloc[-1])
        stop = entry * 0.95
        return self._signal(ctx, "long", entry, stop, entry + 2 * (entry - stop), 0.7, ["Close already above 50"])


def _frame(closes, opens):
    index = pd.date_range("2024-01-01", periods=len(closes), freq="h", tz="UTC")
    return pd.DataFrame(
        {
            "open": opens,
            "high": [max(o, c) + 0.2 for o, c in zip(opens, closes)],
            "low": [min(o, c) - 0.2 for o, c in zip(opens, closes)],
            "close": closes,
            "volume": [1_000] * len(closes),
        },
        index=index,
    )


def test_signal_fills_on_the_next_bar_not_the_signal_bar():
    closes = [10.0] * 40
    opens = [10.0] * 40
    closes[30] = 100
    opens[31] = 98
    closes[31] = 98
    report = run_backtest(
        _frame(closes, opens),
        CloseAboveFifty(),
        symbol="BTC/USDT",
        timeframe="1h",
        starting_balance=10_000,
        fee_rate=0,
        slippage_bps=0,
        spread_bps=0,
        risk_per_trade=0.01,
        max_position_pct=0.5,
    )
    assert report["trades"], "expected the rule to trade after the spike was known"
    assert report["trades"][0]["entry"] == 98
    assert "07:00:00" in report["trades"][0]["opened_at"]


class Account:
    def __init__(self, **kwargs):
        self.__dict__.update(kwargs)


def test_risk_blocks_kill_switch_shorts_and_missing_stop():
    account = Account(
        kill_switch=True,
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
        cash=1000,
    )
    killed = evaluate_order(
        account=account,
        symbol="BTC/USDT",
        side="long",
        entry=100,
        stop=95,
        target=110,
        requested_qty=None,
        equity=1000,
        marks_age_seconds=1,
        open_positions=[],
    )
    assert killed.approved is False
    account.kill_switch = False
    short = evaluate_order(
        account=account,
        symbol="BTC/USDT",
        side="short",
        entry=100,
        stop=105,
        target=90,
        requested_qty=None,
        equity=1000,
        marks_age_seconds=1,
        open_positions=[],
    )
    assert "Short sales" in short.reasons[0]
    stale = evaluate_order(
        account=account,
        symbol="BTC/USDT",
        side="long",
        entry=100,
        stop=95,
        target=112,
        requested_qty=None,
        equity=1000,
        marks_age_seconds=60,
        open_positions=[],
    )
    assert stale.approved is False
    account.environment = "live"
    account.live_authorized = True
    live = evaluate_order(
        account=account,
        symbol="BTC/USDT",
        side="long",
        entry=100,
        stop=95,
        target=112,
        requested_qty=None,
        equity=1000,
        marks_age_seconds=1,
        open_positions=[],
        allow_live_server=False,
    )
    assert live.approved is False
    assert "EXBOT_ALLOW_LIVE" in live.reasons[0]


def test_daily_loss_blocks_new_risk():
    account = Account(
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
        max_drawdown_pct="0.20",
        max_daily_loss_pct="0.02",
        risk_per_trade="0.005",
        max_position_pct="0.10",
        max_portfolio_exposure="0.50",
        max_correlated_exposure="0.35",
        min_reward_risk="1.3",
        fee_rate="0.001",
        cash=970,
    )
    decision = evaluate_order(
        account=account,
        symbol="ETH/USDT",
        side="long",
        entry=100,
        stop=95,
        target=112,
        requested_qty=None,
        equity=970,
        marks_age_seconds=1,
        open_positions=[],
    )
    assert decision.approved is False
    assert "Daily loss" in decision.reasons[0]


def test_a_trend_playbook_stands_aside_in_a_sideways_market():
    sideways = RegimeSnapshot("sideways", "normal")
    assert "stands aside" in fits_playbook(TrendFollowing(), sideways)
    assert fits_playbook(TrendFollowing(), RegimeSnapshot("bull", "high", tags=["high_volatility"])) is None
    signal = Signal("trend_following", "BTC/USDT", "long", 100, 90, 130, 0.8, ["test"])
    best, rejections = select_signal([Evaluation("trend_following", signal)], sideways, {})
    assert best is None
    assert any("stands aside" in row["reason"] for row in rejections)


def test_time_series_momentum_stands_aside_when_the_month_is_down():
    from app.intelligence.indicators import add_indicators
    from app.strategies.library import TimeSeriesMomentum

    index = pd.date_range("2026-01-01", periods=50, freq="D", tz="UTC")
    rising = pd.DataFrame({
        "open": range(100, 150),
        "high": range(101, 151),
        "low": range(99, 149),
        "close": range(100, 150),
        "volume": [1000] * 50,
    }, index=index)
    falling = rising.copy()
    falling["close"] = list(range(150, 100, -1))
    falling["open"] = falling["close"]
    falling["high"] = falling["close"] + 1
    falling["low"] = falling["close"] - 1
    regime = RegimeSnapshot("bull", "normal")
    up = TimeSeriesMomentum().evaluate(MarketContext("BTC/USDT", "1d", add_indicators(rising), regime))
    down = TimeSeriesMomentum().evaluate(MarketContext("BTC/USDT", "1d", add_indicators(falling), regime))
    assert up.signal is not None
    assert up.signal.side == "long"
    assert down.signal is None
    assert "cash" in (down.rejection or "")
