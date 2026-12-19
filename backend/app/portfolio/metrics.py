"""Performance statistics computed from an equity curve and a trade list.

Ratios are omitted when the sample cannot support them. Nothing here is a
promise about future returns.
"""

from __future__ import annotations

from math import sqrt

import numpy as np
import pandas as pd


PERIODS_PER_YEAR = {
    "1m": 365 * 24 * 60,
    "5m": 365 * 24 * 12,
    "15m": 365 * 24 * 4,
    "1h": 365 * 24,
    "4h": 365 * 6,
    "1d": 365,
}


def _none_if_bad(value) -> float | None:
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not np.isfinite(number):
        return None
    return number


def max_drawdown(equity: list[float]) -> float | None:
    if len(equity) < 2:
        return None
    peak = equity[0]
    worst = 0.0
    for value in equity:
        if value > peak:
            peak = value
        if peak > 0:
            worst = max(worst, (peak - value) / peak)
    return worst


def compute_metrics(equity: list[float], trades: list[dict], timeframe: str) -> dict:
    ppy = PERIODS_PER_YEAR.get(timeframe, 365 * 24)
    result: dict = {
        "starting_equity": equity[0] if equity else None,
        "ending_equity": equity[-1] if equity else None,
        "total_return": None,
        "net_profit": None,
        "gross_profit": None,
        "total_losses": None,
        "win_rate": None,
        "loss_rate": None,
        "average_win": None,
        "average_loss": None,
        "profit_factor": None,
        "expectancy": None,
        "max_drawdown": max_drawdown(equity),
        "sharpe": None,
        "sortino": None,
        "calmar": None,
        "recovery_factor": None,
        "total_trades": len(trades),
        "average_holding_seconds": None,
        "fees_paid": None,
        "note": "Statistics describe this sample only.",
    }
    if len(equity) >= 2 and equity[0] != 0:
        result["total_return"] = equity[-1] / equity[0] - 1
        result["net_profit"] = equity[-1] - equity[0]
        returns = pd.Series(equity).pct_change().dropna()
        if len(returns) >= 2:
            std = float(returns.std(ddof=1))
            mean = float(returns.mean())
            if std > 0:
                result["sharpe"] = mean / std * sqrt(ppy)
            downside = returns[returns < 0]
            if len(downside) >= 1:
                downside_dev = float(np.sqrt(np.mean(np.square(downside.to_numpy()))))
                if downside_dev > 0:
                    result["sortino"] = mean / downside_dev * sqrt(ppy)
        years = len(returns) / ppy if len(returns) else 0
        # A handful of bars cannot be raised to a full year without overflowing
        # and without pretending a short sample is an annual result.
        if years >= 30 / 365 and equity[0] > 0 and equity[-1] > 0:
            annualized = (equity[-1] / equity[0]) ** (1 / years) - 1
            dd = result["max_drawdown"]
            if dd and dd > 0 and np.isfinite(annualized):
                result["calmar"] = annualized

    if trades:
        nets = [float(t["net_pnl"]) for t in trades]
        grosses = [float(t.get("gross_pnl", t["net_pnl"])) for t in trades]
        wins = [n for n in nets if n > 0]
        losses = [n for n in nets if n < 0]
        gross_wins = [g for g in grosses if g > 0]
        gross_losses = [g for g in grosses if g < 0]
        result["gross_profit"] = float(sum(gross_wins))
        result["total_losses"] = float(abs(sum(gross_losses)))
        result["win_rate"] = len(wins) / len(trades)
        result["loss_rate"] = len(losses) / len(trades)
        result["average_win"] = float(np.mean(wins)) if wins else None
        result["average_loss"] = float(np.mean(losses)) if losses else None
        result["expectancy"] = float(np.mean(nets))
        dd = result.get("max_drawdown")
        start = result.get("starting_equity")
        net = result.get("net_profit")
        if dd and start and net is not None and dd > 0:
            result["recovery_factor"] = float(net) / (float(start) * float(dd))
        if losses:
            result["profit_factor"] = float(sum(wins) / abs(sum(losses)))
        fees = [float(t.get("fees") or 0) for t in trades]
        result["fees_paid"] = float(sum(fees))
        holds = []
        for trade in trades:
            start = trade.get("opened_at")
            end = trade.get("closed_at")
            if start is None or end is None:
                continue
            delta = pd.Timestamp(end) - pd.Timestamp(start)
            holds.append(delta.total_seconds())
        if holds:
            result["average_holding_seconds"] = float(np.mean(holds))

    for key, value in list(result.items()):
        if isinstance(value, float):
            result[key] = _none_if_bad(value)
    return result


def monthly_returns(equity_points: list[dict]) -> list[dict]:
    if not equity_points:
        return []
    frame = pd.DataFrame(equity_points)
    frame["time"] = pd.to_datetime(frame["time"], utc=True)
    frame = frame.set_index("time").sort_index()
    monthly = frame["equity"].resample("ME").last().dropna()
    rows = []
    previous = None
    for ts, value in monthly.items():
        ret = None if previous in (None, 0) else float(value) / float(previous) - 1
        rows.append({"month": ts.strftime("%Y-%m"), "equity": float(value), "return": ret})
        previous = float(value)
    return rows


def monte_carlo(trade_pnls: list[float], runs: int = 500, seed: int = 7) -> dict:
    if len(trade_pnls) < 8:
        return {
            "status": "insufficient_trades",
            "minimum_trades": 8,
            "trades": len(trade_pnls),
            "note": "Resampling a handful of trades overstates certainty, so it is not reported.",
        }
    rng = np.random.default_rng(seed)
    samples = rng.choice(np.array(trade_pnls, dtype=float), size=(runs, len(trade_pnls)), replace=True)
    finals = samples.sum(axis=1)
    return {
        "status": "ok",
        "runs": runs,
        "median_net_profit": float(np.median(finals)),
        "p05_net_profit": float(np.percentile(finals, 5)),
        "p95_net_profit": float(np.percentile(finals, 95)),
        "fraction_net_positive": float(np.mean(finals > 0)),
        "note": "Trade-order resampling of this sample. It is not a forecast.",
    }


def overfitting_flag(in_sample: dict, out_of_sample: dict) -> dict:
    in_sharpe = in_sample.get("sharpe")
    out_sharpe = out_of_sample.get("sharpe")
    fragile = False
    reasons = []
    if in_sharpe is not None and out_sharpe is not None:
        if in_sharpe > 1 and out_sharpe <= 0:
            fragile = True
            reasons.append("In-sample Sharpe is above 1 while out-of-sample Sharpe is not positive")
        if in_sharpe > 0 and out_sharpe is not None and in_sharpe > abs(out_sharpe) * 2 and out_sharpe < in_sharpe / 2:
            fragile = True
            reasons.append("In-sample Sharpe is much higher than out-of-sample Sharpe")
    if not reasons:
        reasons.append("No strong in-sample versus out-of-sample divergence detected")
    return {"possible_overfit": fragile, "reasons": reasons}
