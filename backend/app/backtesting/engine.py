"""Bar-by-bar backtester.

Decisions at the close of bar t are filled at the open of bar t+1.
Stop and target orders already resting in the market may fill inside a bar.
If both stop and target trade in the same bar, the stop is assumed to fill first.
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from app.intelligence.indicators import add_indicators
from app.intelligence.regime import detect_regime
from app.portfolio.metrics import compute_metrics, monte_carlo, monthly_returns, overfitting_flag
from app.strategies.base import MarketContext, Strategy
from app.strategies.library import fits_playbook


@dataclass
class OpenPosition:
    side: str
    quantity: float
    entry: float
    stop: float
    target: float
    fees: float
    opened_at: object
    reasons: list[str]
    initial_risk: float


def _fill_price(raw: float, side: str, is_buy: bool, slippage_bps: float, spread_bps: float) -> float:
    adjustment = slippage_bps / 10_000 + spread_bps / 20_000
    if is_buy:
        return raw * (1 + adjustment)
    return raw * (1 - adjustment)


def _size(equity: float, cash: float, entry: float, stop: float, risk_per_trade: float, max_position_pct: float, fee_rate: float) -> float:
    risk_amount = equity * risk_per_trade
    per_unit = abs(entry - stop)
    if per_unit <= 0 or entry <= 0:
        return 0.0
    qty = risk_amount / per_unit
    max_notional = equity * max_position_pct
    qty = min(qty, max_notional / entry)
    affordable = cash / (entry * (1 + fee_rate))
    qty = min(qty, affordable * 0.999)
    if qty * entry < 10:
        return 0.0
    return qty


def run_backtest(
    df: pd.DataFrame,
    strategy: Strategy,
    *,
    symbol: str,
    timeframe: str,
    starting_balance: float = 10_000,
    fee_rate: float = 0.001,
    slippage_bps: float = 5,
    spread_bps: float = 2,
    risk_per_trade: float = 0.005,
    max_position_pct: float = 0.1,
    allow_short: bool = False,
    funding_rate: float | None = None,
    benchmark_df: pd.DataFrame | None = None,
    order_book: dict | None = None,
    trade_from: int | None = None,
    trade_until: int | None = None,
) -> dict:
    if df.empty:
        raise ValueError("No candles were provided")
    data = add_indicators(df.sort_index())
    cash = float(starting_balance)
    position: OpenPosition | None = None
    pending: dict | None = None
    exit_next: str | None = None
    trades: list[dict] = []
    equity_points: list[dict] = []
    start = trade_from or 0
    end = trade_until or len(data)

    def mark(ts, price: float) -> float:
        if position is None:
            return cash
        if position.side == "long":
            return cash + position.quantity * price
        return cash - position.quantity * price

    def close_position(ts, raw_price: float, reason: str, is_buy_to_close: bool) -> None:
        nonlocal cash, position, exit_next
        assert position is not None
        exit_next = None
        price = _fill_price(raw_price, position.side, is_buy_to_close, slippage_bps, spread_bps)
        notional = position.quantity * price
        fee = notional * fee_rate
        if position.side == "long":
            cash += notional - fee
            gross = (price - position.entry) * position.quantity
        else:
            cash -= notional + fee
            gross = (position.entry - price) * position.quantity
        net = gross - position.fees - fee
        trades.append(
            {
                "symbol": symbol,
                "side": position.side,
                "quantity": position.quantity,
                "entry": position.entry,
                "exit": price,
                "opened_at": str(position.opened_at),
                "closed_at": str(ts),
                "gross_pnl": gross,
                "fees": position.fees + fee,
                "net_pnl": net,
                "strategy": strategy.key,
                "entry_reason": "; ".join(position.reasons),
                "exit_reason": reason,
                "stop_loss": position.stop,
                "take_profit": position.target,
                "initial_risk": position.initial_risk,
            }
        )
        position = None

    for i in range(len(data)):
        bar = data.iloc[i]
        ts = data.index[i]
        in_window = start <= i < end

        if pending and position is None and in_window:
            is_buy = pending["side"] == "long"
            price = _fill_price(float(bar["open"]), pending["side"], is_buy, slippage_bps, spread_bps)
            equity = mark(ts, price)
            qty = _size(equity, cash, price, pending["stop"], risk_per_trade, max_position_pct, fee_rate)
            stop = pending["stop"]
            valid = qty > 0 and ((pending["side"] == "long" and stop < price) or (pending["side"] == "short" and stop > price))
            if valid:
                notional = qty * price
                fee = notional * fee_rate
                if pending["side"] == "long":
                    cash -= notional + fee
                else:
                    cash += notional - fee
                risk_cash = abs(price - stop) * qty
                position = OpenPosition(
                    side=pending["side"],
                    quantity=qty,
                    entry=price,
                    stop=stop,
                    target=pending["target"],
                    fees=fee,
                    opened_at=ts,
                    reasons=pending["reasons"],
                    initial_risk=risk_cash,
                )
            pending = None

        if position is not None:
            if position.side == "long":
                stop_hit = float(bar["low"]) <= position.stop
                target_hit = float(bar["high"]) >= position.target
                if stop_hit:
                    raw = min(float(bar["open"]), position.stop)
                    close_position(ts, raw, "Stop loss", False)
                elif target_hit:
                    raw = float(bar["open"]) if float(bar["open"]) >= position.target else position.target
                    close_position(ts, raw, "Take profit", False)
                elif exit_next and in_window:
                    close_position(ts, float(bar["open"]), exit_next, False)
                    exit_next = None
            else:
                stop_hit = float(bar["high"]) >= position.stop
                target_hit = float(bar["low"]) <= position.target
                if stop_hit:
                    raw = max(float(bar["open"]), position.stop)
                    close_position(ts, raw, "Stop loss", True)
                elif target_hit:
                    raw = float(bar["open"]) if float(bar["open"]) <= position.target else position.target
                    close_position(ts, raw, "Take profit", True)
                elif exit_next and in_window:
                    close_position(ts, float(bar["open"]), exit_next, True)
                    exit_next = None

        if i >= 30 and in_window:
            history = data.iloc[: i + 1]
            regime = detect_regime(history)
            ctx = MarketContext(
                symbol=symbol,
                timeframe=timeframe,
                df=history,
                regime=regime,
                order_book=order_book,
                funding_rate=funding_rate,
                benchmark_df=benchmark_df,
                daily_df=history if timeframe == "1d" else None,
                allow_short=allow_short,
            )
            if position is not None:
                reason = strategy.exit_reason(ctx, position.side, position.entry)
                one_r = position.initial_risk / position.quantity if position.quantity else 0
                if position.side == "long" and one_r > 0:
                    favorable = float(bar["close"]) - position.entry
                    if favorable >= 2 * one_r and pd.notna(bar["atr_14"]):
                        position.stop = max(position.stop, float(bar["close"]) - float(bar["atr_14"]))
                    elif favorable >= one_r:
                        position.stop = max(position.stop, position.entry)
                if position.side == "short" and one_r > 0:
                    favorable = position.entry - float(bar["close"])
                    if favorable >= 2 * one_r and pd.notna(bar["atr_14"]):
                        position.stop = min(position.stop, float(bar["close"]) + float(bar["atr_14"]))
                    elif favorable >= one_r:
                        position.stop = min(position.stop, position.entry)
                if reason:
                    exit_next = reason
            elif pending is None:
                evaluation = strategy.evaluate(ctx)
                if evaluation.signal is not None and fits_playbook(strategy, regime) is None:
                    signal = evaluation.signal
                    pending = {
                        "side": signal.side,
                        "stop": signal.stop,
                        "target": signal.target,
                        "reasons": signal.reasons,
                    }

        equity_points.append({"time": str(ts), "equity": mark(ts, float(bar["close"]))})

    if position is not None:
        last = data.iloc[-1]
        close_position(data.index[-1], float(last["close"]), "End of test", position.side == "short")
        equity_points.append({"time": str(data.index[-1]), "equity": cash})

    equity = [point["equity"] for point in equity_points]
    metrics = compute_metrics(equity, trades, timeframe)
    return {
        "metrics": metrics,
        "trades": trades,
        "equity": equity_points,
        "monthly": monthly_returns(equity_points),
        "assumptions": {
            "fee_rate": fee_rate,
            "slippage_bps": slippage_bps,
            "spread_bps": spread_bps,
            "risk_per_trade": risk_per_trade,
            "allow_short": allow_short,
            "fill": "next_bar_open",
            "same_bar_stop_and_target": "stop_first",
            "funding_rate": funding_rate,
        },
    }


def walk_forward(df: pd.DataFrame, strategy: Strategy, *, folds: int = 4, **kwargs) -> dict:
    if folds < 2:
        raise ValueError("Walk-forward needs at least two folds")
    n = len(df)
    if n < folds * 50:
        return {"status": "insufficient_history", "bars": n, "folds": []}
    size = n // folds
    results = []
    for fold in range(folds):
        trade_from = fold * size
        trade_until = n if fold == folds - 1 else (fold + 1) * size
        # Warmup bars before the window remain visible; entries are restricted to the window.
        report = run_backtest(df, strategy, trade_from=max(trade_from, 1), trade_until=trade_until, **kwargs)
        results.append(
            {
                "fold": fold + 1,
                "trade_from_index": trade_from,
                "trade_until_index": trade_until,
                "metrics": report["metrics"],
            }
        )
    return {"status": "ok", "folds": results}


def research_bundle(df: pd.DataFrame, strategy: Strategy, **kwargs) -> dict:
    full = run_backtest(df, strategy, **kwargs)
    midpoint = len(df) // 2
    first = run_backtest(df, strategy, trade_from=0, trade_until=midpoint, **kwargs)
    second = run_backtest(df, strategy, trade_from=midpoint, trade_until=len(df), **kwargs)
    pnls = [trade["net_pnl"] for trade in full["trades"]]
    return {
        **full,
        "walk_forward": walk_forward(df, strategy, **kwargs),
        "in_sample": first["metrics"],
        "out_of_sample": second["metrics"],
        "overfitting": overfitting_flag(first["metrics"], second["metrics"]),
        "monte_carlo": monte_carlo(pnls),
    }
