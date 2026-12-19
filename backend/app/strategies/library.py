"""Research strategies.

Each one returns a signal only when its own rules line up, and otherwise
explains the rejection. Heuristic confidence is not a probability of profit.
"""

from __future__ import annotations

import pandas as pd

from app.intelligence.structure import candle_formation, candle_patterns, liquidity_sweep, structure_snapshot, support_resistance
from app.strategies.base import MarketContext, Strategy, last_two


def _ready(df: pd.DataFrame, minimum: int) -> bool:
    return len(df) >= minimum and not df.iloc[-1].isna().any()


class TrendFollowing(Strategy):
    key = "trend_following"
    name = "Trend Following"
    description = "Pullback to EMA20 only when EMA20, EMA50, EMA100, and EMA200 are stacked with ADX and directional movement."
    regimes = {"bull", "bear"}

    def evaluate(self, ctx: MarketContext) -> Evaluation:
        if not _ready(ctx.df, 220):
            return self._reject("Need 220 closed bars")
        row = ctx.df.iloc[-1]
        if row["adx_14"] < 22:
            return self._reject("ADX is below 22")
        bull = row["ema_50"] > row["ema_200"] and row["plus_di"] > row["minus_di"]
        bear = row["ema_50"] < row["ema_200"] and row["minus_di"] > row["plus_di"]
        if "ema_100" in row and pd.notna(row["ema_100"]):
            bull = bull and row["ema_20"] > row["ema_50"] > row["ema_100"] > row["ema_200"]
            bear = bear and row["ema_20"] < row["ema_50"] < row["ema_100"] < row["ema_200"]
        entry = float(row["close"])
        atr = float(row["atr_14"])
        if bull and ctx.regime.primary == "bull":
            touched = float(ctx.df["low"].iloc[-3:].min()) <= float(row["ema_20"]) * 1.003
            if not touched or entry < row["ema_20"]:
                return self._reject("No completed pullback to EMA20")
            if not 45 <= row["rsi_14"] <= 68:
                return self._reject("RSI is outside the trend-pullback band")
            stop = min(float(ctx.df["low"].iloc[-8:-1].min()), entry - 1.6 * atr)
            return self._signal(ctx, "long", entry, stop, entry + 2.4 * (entry - stop), 0.56 + min(row["adx_14"] - 22, 20) / 100, [
                "Uptrend: EMA50 above EMA200 with rising directional movement",
                "Price pulled back to EMA20 and closed back above it",
            ])
        if bear and ctx.regime.primary == "bear":
            touched = float(ctx.df["high"].iloc[-3:].max()) >= float(row["ema_20"]) * 0.997
            if not touched or entry > row["ema_20"]:
                return self._reject("No completed rally to EMA20")
            stop = max(float(ctx.df["high"].iloc[-8:-1].max()), entry + 1.6 * atr)
            return self._signal(ctx, "short", entry, stop, entry - 2.4 * (stop - entry), 0.56, [
                "Downtrend: EMA50 below EMA200",
                "Price rallied into EMA20 and closed back below it",
            ])
        return self._reject("Trend and regime are not aligned")

    def exit_reason(self, ctx, side, entry):
        row = ctx.df.iloc[-1]
        if side == "long" and row["close"] < row["ema_50"]:
            return "Close fell through EMA50"
        if side == "short" and row["close"] > row["ema_50"]:
            return "Close reclaimed EMA50"
        return None


class Momentum(Strategy):
    key = "momentum"
    name = "Momentum"
    description = "Rate-of-change continuation while RSI and MACD histogram agree."
    regimes = {"bull", "bear"}

    def evaluate(self, ctx: MarketContext):
        if not _ready(ctx.df, 220):
            return self._reject("Need 220 closed bars")
        row, prev = last_two(ctx.df)
        entry = float(row["close"])
        atr = float(row["atr_14"])
        if ctx.regime.primary == "bull" and row["roc_10"] > 0.01 and 55 <= row["rsi_14"] <= 72 and row["macd_hist"] > prev["macd_hist"] > 0:
            stop = entry - 1.8 * atr
            return self._signal(ctx, "long", entry, stop, entry + 2.2 * (entry - stop), 0.58, [
                "10-bar rate of change is positive",
                "RSI is in the 55–72 momentum band and MACD histogram is rising",
            ])
        if ctx.regime.primary == "bear" and row["roc_10"] < -0.01 and 28 <= row["rsi_14"] <= 45 and row["macd_hist"] < prev["macd_hist"] < 0:
            stop = entry + 1.8 * atr
            return self._signal(ctx, "short", entry, stop, entry - 2.2 * (stop - entry), 0.58, [
                "10-bar rate of change is negative",
                "MACD histogram is falling below zero",
            ])
        return self._reject("Momentum conditions are not aligned")


class MeanReversion(Strategy):
    key = "mean_reversion"
    name = "Mean Reversion"
    description = "Fade a Bollinger extreme only in a sideways market, with a stretched z-score, VWAP deviation, and a strong-trend rejection."
    regimes = {"sideways"}

    def evaluate(self, ctx: MarketContext):
        if not _ready(ctx.df, 220):
            return self._reject("Need 220 closed bars")
        if ctx.regime.primary != "sideways":
            return self._reject("Mean reversion is limited to sideways regimes")
        row = ctx.df.iloc[-1]
        if row["adx_14"] >= 25:
            return self._reject("ADX is 25 or higher, so a strong trend is rejected")
        entry = float(row["close"])
        std = float(ctx.df["close"].tail(20).std(ddof=1) or 0)
        zscore = (entry - float(row["sma_20"])) / std if std > 0 and pd.notna(row["sma_20"]) else 0
        vwap_dev = (entry - float(row["vwap"])) / entry if pd.notna(row.get("vwap")) else 0
        if row["close"] <= row["bb_lower"] and row["rsi_14"] < 32:
            if zscore > -1.5:
                return self._reject(f"Z-score {zscore:.2f} is not stretched enough")
            if vwap_dev > -0.002:
                return self._reject("Price is not far enough below VWAP")
            stop = float(row["bb_lower"]) - float(row["atr_14"])
            target = float(row["bb_mid"])
            return self._signal(ctx, "long", entry, stop, target, 0.57, [
                "Close is at or below the lower Bollinger band",
                "RSI is below 32 and ADX indicates a sideways regime",
            ])
        if row["close"] >= row["bb_upper"] and row["rsi_14"] > 68:
            if zscore < 1.5:
                return self._reject(f"Z-score {zscore:.2f} is not stretched enough")
            if vwap_dev < 0.002:
                return self._reject("Price is not far enough above VWAP")
            stop = float(row["bb_upper"]) + float(row["atr_14"])
            target = float(row["bb_mid"])
            return self._signal(ctx, "short", entry, stop, target, 0.57, [
                "Close is at or above the upper Bollinger band",
                "RSI is above 68 in a sideways regime",
            ])
        return self._reject("Price is not at a band extreme")


class Breakout(Strategy):
    key = "breakout"
    name = "Breakout"
    description = "Donchian-style close beyond the prior 20-bar range, with volume confirmation and a false-breakout rejection."
    regimes = {"bull", "bear", "breakout"}

    def evaluate(self, ctx: MarketContext):
        if not _ready(ctx.df, 80):
            return self._reject("Need 80 closed bars")
        row = ctx.df.iloc[-1]
        prior_high = float(ctx.df["high"].iloc[-21:-1].max())
        prior_low = float(ctx.df["low"].iloc[-21:-1].min())
        prev = ctx.df.iloc[-2]
        if float(prev["high"]) > prior_high and float(row["close"]) < prior_high:
            return self._reject("The prior bar broke the range and this close returned inside it")
        if float(prev["low"]) < prior_low and float(row["close"]) > prior_low:
            return self._reject("The prior bar broke the range and this close returned inside it")
        vol_avg = float(row["vol_sma_20"]) if pd.notna(row["vol_sma_20"]) else 0
        if vol_avg <= 0 or row["volume"] < vol_avg * 1.5:
            return self._reject("Volume is below 1.5 times its 20-bar average")
        entry = float(row["close"])
        atr = float(row["atr_14"])
        if entry > prior_high and ctx.regime.primary != "bear":
            stop = max(prior_high - atr, entry - 1.5 * atr)
            return self._signal(ctx, "long", entry, stop, entry + 2.3 * (entry - stop), 0.6, [
                "Close broke the prior 20-bar high",
                "Volume expanded above 1.5 times average",
            ])
        if entry < prior_low and ctx.regime.primary != "bull":
            stop = min(prior_low + atr, entry + 1.5 * atr)
            return self._signal(ctx, "short", entry, stop, entry - 2.3 * (stop - entry), 0.6, [
                "Close broke the prior 20-bar low",
                "Volume expanded above 1.5 times average",
            ])
        return self._reject("No 20-bar range break")


class VwapStrategy(Strategy):
    key = "vwap"
    name = "VWAP Reclaim"
    description = "Trade a reclaim or loss of rolling VWAP with the higher-timeframe regime."
    regimes = {"bull", "bear", "sideways"}

    def evaluate(self, ctx: MarketContext):
        if not _ready(ctx.df, 80):
            return self._reject("Need 80 closed bars")
        row, prev = last_two(ctx.df)
        if pd.isna(row["vwap"]) or pd.isna(prev["vwap"]):
            return self._reject("VWAP is not ready")
        entry = float(row["close"])
        atr = float(row["atr_14"])
        reclaimed = prev["close"] < prev["vwap"] and row["close"] > row["vwap"]
        lost = prev["close"] > prev["vwap"] and row["close"] < row["vwap"]
        if reclaimed and ctx.regime.primary != "bear":
            stop = float(min(row["vwap"], row["low"]) - 0.6 * atr)
            return self._signal(ctx, "long", entry, stop, entry + 2.0 * (entry - stop), 0.55, [
                "Price reclaimed rolling 48-bar VWAP",
            ])
        if lost and ctx.regime.primary != "bull":
            stop = float(max(row["vwap"], row["high"]) + 0.6 * atr)
            return self._signal(ctx, "short", entry, stop, entry - 2.0 * (stop - entry), 0.55, [
                "Price lost rolling 48-bar VWAP",
            ])
        return self._reject("No VWAP reclaim or loss")


class EmaCrossover(Strategy):
    key = "ema_crossover"
    name = "EMA Crossover"
    description = "EMA 9 crossing EMA 21, filtered by EMA200 direction."
    regimes = {"bull", "bear"}

    def evaluate(self, ctx: MarketContext):
        if not _ready(ctx.df, 220):
            return self._reject("Need 220 closed bars")
        row, prev = last_two(ctx.df)
        entry = float(row["close"])
        atr = float(row["atr_14"])
        cross_up = prev["ema_9"] <= prev["ema_21"] and row["ema_9"] > row["ema_21"]
        cross_down = prev["ema_9"] >= prev["ema_21"] and row["ema_9"] < row["ema_21"]
        if cross_up and row["close"] > row["ema_200"]:
            stop = entry - 1.7 * atr
            return self._signal(ctx, "long", entry, stop, entry + 2.2 * (entry - stop), 0.57, [
                "EMA9 crossed above EMA21 while price is above EMA200",
            ])
        if cross_down and row["close"] < row["ema_200"]:
            stop = entry + 1.7 * atr
            return self._signal(ctx, "short", entry, stop, entry - 2.2 * (stop - entry), 0.57, [
                "EMA9 crossed below EMA21 while price is below EMA200",
            ])
        return self._reject("No fresh EMA9/EMA21 cross in the higher-trend direction")

    def exit_reason(self, ctx, side, entry):
        row = ctx.df.iloc[-1]
        if side == "long" and row["ema_9"] < row["ema_21"]:
            return "EMA9 crossed back below EMA21"
        if side == "short" and row["ema_9"] > row["ema_21"]:
            return "EMA9 crossed back above EMA21"
        return None


class MacdMomentum(Strategy):
    key = "macd_momentum"
    name = "MACD Momentum"
    description = "MACD histogram crossing through zero with ADX confirmation."
    regimes = {"bull", "bear"}

    def evaluate(self, ctx: MarketContext):
        if not _ready(ctx.df, 220):
            return self._reject("Need 220 closed bars")
        row, prev = last_two(ctx.df)
        if row["adx_14"] < 18:
            return self._reject("ADX is below 18")
        entry = float(row["close"])
        atr = float(row["atr_14"])
        if prev["macd_hist"] <= 0 < row["macd_hist"] and row["ema_50"] > row["ema_200"]:
            stop = entry - 1.8 * atr
            return self._signal(ctx, "long", entry, stop, entry + 2.1 * (entry - stop), 0.56, [
                "MACD histogram crossed above zero in an uptrend",
            ])
        if prev["macd_hist"] >= 0 > row["macd_hist"] and row["ema_50"] < row["ema_200"]:
            stop = entry + 1.8 * atr
            return self._signal(ctx, "short", entry, stop, entry - 2.1 * (stop - entry), 0.56, [
                "MACD histogram crossed below zero in a downtrend",
            ])
        return self._reject("No zero-line MACD cross with the trend")


class BollingerStrategy(Strategy):
    key = "bollinger"
    name = "Bollinger Expansion"
    description = "Enter when bands expand after a squeeze and price closes outside the band with trend."
    regimes = {"breakout", "bull", "bear", "high_volatility"}

    def evaluate(self, ctx: MarketContext):
        if not _ready(ctx.df, 80):
            return self._reject("Need 80 closed bars")
        width = ctx.df["bb_width"].dropna()
        if len(width) < 40:
            return self._reject("Bollinger width is not ready")
        squeezed = float(width.iloc[-10:-1].mean()) <= float(width.tail(80).quantile(0.3))
        row = ctx.df.iloc[-1]
        if not squeezed:
            return self._reject("No recent band squeeze")
        entry = float(row["close"])
        atr = float(row["atr_14"])
        if row["close"] > row["bb_upper"] and row["bb_width"] > width.iloc[-10:-1].mean():
            stop = float(row["bb_mid"])
            return self._signal(ctx, "long", entry, stop, entry + 2.0 * (entry - stop), 0.58, [
                "Bands expanded after a squeeze and price closed above the upper band",
            ])
        if row["close"] < row["bb_lower"] and row["bb_width"] > width.iloc[-10:-1].mean():
            stop = float(row["bb_mid"])
            return self._signal(ctx, "short", entry, stop, entry - 2.0 * (stop - entry), 0.58, [
                "Bands expanded after a squeeze and price closed below the lower band",
            ])
        return self._reject("Squeeze did not resolve outside the bands")


class VolumeBreakout(Strategy):
    key = "volume_breakout"
    name = "Volume Breakout"
    description = "Unusually high volume with a close in the top or bottom quartile of the bar."
    regimes = {"bull", "bear", "breakout", "high_volatility"}

    def evaluate(self, ctx: MarketContext):
        if not _ready(ctx.df, 40):
            return self._reject("Need 40 closed bars")
        row = ctx.df.iloc[-1]
        vol = ctx.df["volume"].tail(40)
        std = float(vol.std(ddof=1))
        if std <= 0 or pd.isna(row["vol_sma_20"]):
            return self._reject("Volume distribution is degenerate")
        z = (float(row["volume"]) - float(row["vol_sma_20"])) / std
        if z < 2:
            return self._reject("Volume z-score is below 2")
        span = float(row["high"] - row["low"])
        if span <= 0:
            return self._reject("Bar range is zero")
        location = (float(row["close"]) - float(row["low"])) / span
        entry = float(row["close"])
        atr = float(row["atr_14"])
        if location >= 0.75:
            stop = float(row["low"])
            return self._signal(ctx, "long", entry, stop, entry + 2.0 * (entry - stop), 0.6, [
                f"Volume z-score is {z:.1f} and the close is in the top quarter of the bar",
            ])
        if location <= 0.25:
            stop = float(row["high"])
            return self._signal(ctx, "short", entry, stop, entry - 2.0 * (stop - entry), 0.6, [
                f"Volume z-score is {z:.1f} and the close is in the bottom quarter of the bar",
            ])
        return self._reject("High volume without a directional close")


class OrderBookImbalance(Strategy):
    key = "order_book_imbalance"
    name = "Order-Book Imbalance"
    description = "Uses the live top-of-book bid/ask size. Candle history cannot reconstruct the book, so backtests abstain."
    regimes = {"any"}
    requires = {"order_book"}

    def evaluate(self, ctx: MarketContext):
        book = ctx.order_book
        if not book or not book.get("bids") or not book.get("asks"):
            return self._reject("No live order book. This strategy does not invent one from candles.")
        bid_size = sum(level[1] for level in book["bids"][:10])
        ask_size = sum(level[1] for level in book["asks"][:10])
        if bid_size + ask_size <= 0:
            return self._reject("Order book size is zero")
        imbalance = (bid_size - ask_size) / (bid_size + ask_size)
        if abs(imbalance) < 0.35:
            return self._reject(f"Top-of-book imbalance {imbalance:.2f} is below 0.35")
        if not _ready(ctx.df, 30):
            return self._reject("Need price history for the stop")
        row = ctx.df.iloc[-1]
        entry = float(row["close"])
        atr = float(row["atr_14"])
        if imbalance > 0 and ctx.regime.primary != "bear":
            stop = entry - atr
            return self._signal(ctx, "long", entry, stop, entry + 1.6 * atr, 0.54, [
                f"Bid size exceeds ask size by {imbalance:.0%} on the top 10 levels",
            ])
        if imbalance < 0 and ctx.regime.primary != "bull":
            stop = entry + atr
            return self._signal(ctx, "short", entry, stop, entry - 1.6 * atr, 0.54, [
                f"Ask size exceeds bid size by {abs(imbalance):.0%} on the top 10 levels",
            ])
        return self._reject("Imbalance conflicts with the regime")


class FundingRateStrategy(Strategy):
    key = "funding_rate"
    name = "Funding Rate"
    description = "Research-only fade of an extreme perpetual funding rate. It does not trade spot by itself."
    regimes = {"any"}
    requires = {"funding"}

    def evaluate(self, ctx: MarketContext):
        if ctx.funding_rate is None:
            return self._reject("Funding rate is unavailable")
        rate = ctx.funding_rate
        if abs(rate) < 0.0005:
            return self._reject(f"Funding {rate:.5f} is inside the normal band")
        if not _ready(ctx.df, 30):
            return self._reject("Need price history for the stop")
        row = ctx.df.iloc[-1]
        entry = float(row["close"])
        atr = float(row["atr_14"])
        # Positive funding means longs pay shorts; the fade is short, which spot mode will reject.
        if rate >= 0.0005:
            stop = entry + 1.2 * atr
            return self._signal(ctx, "short", entry, stop, entry - 1.8 * atr, 0.52, [
                f"Perpetual funding is elevated at {rate:.5f}; this is a research fade, not an automatic short",
            ])
        stop = entry - 1.2 * atr
        return self._signal(ctx, "long", entry, stop, entry + 1.8 * atr, 0.52, [
            f"Perpetual funding is deeply negative at {rate:.5f}",
        ])


class StatisticalArbitrage(Strategy):
    key = "statistical_arbitrage"
    name = "Statistical Arbitrage"
    description = "Residual z-score of the asset versus a BTC benchmark. Requires both series and, for a short residual, shorting permission."
    regimes = {"any"}
    requires = {"benchmark"}

    def evaluate(self, ctx: MarketContext):
        bench = ctx.benchmark_df
        if bench is None or len(bench) < 80 or len(ctx.df) < 80:
            return self._reject("Need the asset and a BTC benchmark history")
        if ctx.symbol == "BTC/USDT":
            return self._reject("BTC has no self-spread")
        joined = ctx.df[["close"]].join(bench[["close"]].rename(columns={"close": "bench"}), how="inner")
        if len(joined) < 80:
            return self._reject("Asset and benchmark clocks do not overlap enough")
        y = joined["close"].pct_change().dropna()
        x = joined["bench"].pct_change().reindex(y.index).dropna()
        y = y.reindex(x.index)
        var = float(x.var())
        if var <= 0 or len(x) < 40:
            return self._reject("Benchmark variance is degenerate")
        corr = float(x.corr(y))
        if not pd.notna(corr) or abs(corr) < 0.4:
            return self._reject(f"Return correlation {corr:.2f} is too weak for a residual trade")
        beta = float((x * y).mean() / var)
        residual_price = joined["close"] - beta * joined["bench"]
        window = residual_price.tail(60).dropna()
        std = float(window.std(ddof=1))
        if std <= 0:
            return self._reject("Residual deviation is zero")
        z = float((window.iloc[-1] - window.mean()) / std)
        if abs(z) < 2:
            return self._reject(f"Residual z-score {z:.2f} is inside ±2")
        row = ctx.df.iloc[-1]
        entry = float(row["close"])
        atr = float(row["atr_14"])
        if z <= -2:
            stop = entry - atr
            return self._signal(ctx, "long", entry, stop, entry + 1.6 * atr, 0.55, [
                f"Residual versus BTC is {z:.2f} standard deviations cheap, beta {beta:.2f}",
            ])
        stop = entry + atr
        return self._signal(ctx, "short", entry, stop, entry - 1.6 * atr, 0.55, [
            f"Residual versus BTC is {z:.2f} standard deviations rich, beta {beta:.2f}",
        ])


class MarketMaking(Strategy):
    key = "market_making"
    name = "Spread Capture"
    description = "Bar-based approximation of buying below and selling above VWAP in quiet markets. This is not a latency-sensitive market-making system."
    regimes = {"sideways", "low_volatility"}

    def evaluate(self, ctx: MarketContext):
        if "low_volatility" not in ctx.regime.tags and ctx.regime.volatility != "low":
            return self._reject("Spread capture is limited to low-volatility regimes")
        if ctx.regime.primary not in {"sideways", "unknown"} and "low_volatility" not in ctx.regime.tags:
            return self._reject("Trend is too directional for inventory-neutral capture")
        if not _ready(ctx.df, 60):
            return self._reject("Need 60 closed bars")
        row = ctx.df.iloc[-1]
        if pd.isna(row["vwap"]):
            return self._reject("VWAP is not ready")
        entry = float(row["close"])
        distance = (entry - float(row["vwap"])) / entry
        atr = float(row["atr_14"])
        if distance <= -0.004:
            stop = entry - 1.2 * atr
            return self._signal(ctx, "long", entry, stop, float(row["vwap"]), 0.53, [
                "Price is at least 40 bps below rolling VWAP in a quiet market",
                "This is a bar-based spread-capture rule, not an order-book market maker",
            ])
        if distance >= 0.004:
            stop = entry + 1.2 * atr
            return self._signal(ctx, "short", entry, stop, float(row["vwap"]), 0.53, [
                "Price is at least 40 bps above rolling VWAP in a quiet market",
            ])
        return self._reject("Price is too close to VWAP")


class VolatilityExpansion(Strategy):
    key = "volatility_expansion"
    name = "Volatility Expansion"
    description = "ATR breaking out of its recent range, traded in the direction of the bar."
    regimes = {"high_volatility", "breakout", "bull", "bear"}

    def evaluate(self, ctx: MarketContext):
        if not _ready(ctx.df, 80):
            return self._reject("Need 80 closed bars")
        atr_hist = ctx.df["atr_14"].tail(100).dropna()
        if len(atr_hist) < 40:
            return self._reject("ATR history is short")
        row = ctx.df.iloc[-1]
        rank = float((atr_hist <= row["atr_14"]).mean())
        if rank < 0.9:
            return self._reject("ATR is not in the top decile")
        entry = float(row["close"])
        atr = float(row["atr_14"])
        if row["close"] > row["open"] and ctx.regime.primary != "bear":
            stop = entry - atr
            return self._signal(ctx, "long", entry, stop, entry + 2.2 * atr, 0.57, [
                "ATR is in its top decile and the bar closed up",
            ])
        if row["close"] < row["open"] and ctx.regime.primary != "bull":
            stop = entry + atr
            return self._signal(ctx, "short", entry, stop, entry - 2.2 * atr, 0.57, [
                "ATR is in its top decile and the bar closed down",
            ])
        return self._reject("Volatility expanded without a clean directional close")


class MultiTimeframe(Strategy):
    key = "multi_timeframe"
    name = "Multi-Timeframe"
    description = "Uses a slower EMA slope inside the same series as the higher-timeframe filter, then a faster pullback."
    regimes = {"bull", "bear"}

    def evaluate(self, ctx: MarketContext):
        if not _ready(ctx.df, 220):
            return self._reject("Need 220 closed bars")
        row = ctx.df.iloc[-1]
        slow_slope = float(ctx.df["ema_200"].iloc[-1] - ctx.df["ema_200"].iloc[-10])
        entry = float(row["close"])
        atr = float(row["atr_14"])
        if slow_slope > 0 and row["ema_20"] > row["ema_50"] and row["low"] <= row["ema_20"] and row["close"] > row["ema_20"]:
            stop = entry - 1.5 * atr
            return self._signal(ctx, "long", entry, stop, entry + 2.3 * (entry - stop), 0.6, [
                "EMA200 is rising and price pulled back to a rising EMA20",
            ])
        if slow_slope < 0 and row["ema_20"] < row["ema_50"] and row["high"] >= row["ema_20"] and row["close"] < row["ema_20"]:
            stop = entry + 1.5 * atr
            return self._signal(ctx, "short", entry, stop, entry - 2.3 * (stop - entry), 0.6, [
                "EMA200 is falling and price rallied into a falling EMA20",
            ])
        return self._reject("Higher-timeframe slope and pullback do not agree")


class SupportResistanceStrategy(Strategy):
    key = "support_resistance"
    name = "Support and Resistance"
    description = "Bounce off a confirmed swing level, with a Fibonacci context note when one is available."
    regimes = {"sideways", "bull", "bear"}

    def evaluate(self, ctx: MarketContext):
        if not _ready(ctx.df, 80):
            return self._reject("Need 80 closed bars")
        levels = support_resistance(ctx.df)
        row = ctx.df.iloc[-1]
        atr = float(row["atr_14"]) if pd.notna(row["atr_14"]) else None
        support = levels["nearest_support"]
        resistance = levels["nearest_resistance"]
        if atr is None or atr <= 0:
            return self._reject("ATR is not ready")
        entry = float(row["close"])
        formation = candle_formation(ctx.df)
        if support and row["low"] <= support * 1.002 and entry > support and formation in {"hammer", "bullish_engulfing"}:
            stop = float(support) - atr
            return self._signal(ctx, "long", entry, stop, entry + 2.2 * (entry - stop), 0.58, [
                f"Rejection from confirmed support near {support:.4f}",
                f"Candlestick formation: {formation}",
            ])
        if resistance and row["high"] >= resistance * 0.998 and entry < resistance and formation in {"shooting_star", "bearish_engulfing"}:
            stop = float(resistance) + atr
            fib = levels["structure"].get("fibonacci")
            reasons = [f"Rejection from confirmed resistance near {resistance:.4f}", f"Candlestick formation: {formation}"]
            if fib:
                reasons.append("Fibonacci levels are available as context, not as a trigger")
            return self._signal(ctx, "short", entry, stop, entry - 2.2 * (stop - entry), 0.58, reasons)
        return self._reject("No confirmed level rejection with a candlestick formation")


class LiquidityStrategy(Strategy):
    key = "liquidity"
    name = "Liquidity Sweep"
    description = "Wick through a confirmed swing, then close back inside the range."
    regimes = {"any"}

    def evaluate(self, ctx: MarketContext):
        if not _ready(ctx.df, 40):
            return self._reject("Need 40 closed bars")
        sweep = liquidity_sweep(ctx.df)
        if sweep is None:
            return self._reject("No confirmed liquidity sweep")
        row = ctx.df.iloc[-1]
        entry = float(row["close"])
        atr = float(row["atr_14"])
        snap = structure_snapshot(ctx.df)
        if sweep == "bullish_sweep" and snap["swing_low"]:
            stop = float(min(row["low"], snap["swing_low"])) - 0.2 * atr
            return self._signal(ctx, "long", entry, stop, entry + 2.4 * (entry - stop), 0.59, [
                "Wick traded through the last confirmed swing low and closed back above it",
            ])
        if sweep == "bearish_sweep" and snap["swing_high"]:
            stop = float(max(row["high"], snap["swing_high"])) + 0.2 * atr
            return self._signal(ctx, "short", entry, stop, entry - 2.4 * (stop - entry), 0.59, [
                "Wick traded through the last confirmed swing high and closed back below it",
            ])
        return self._reject("Sweep did not map to a usable stop")


class TimeSeriesMomentum(Strategy):
    """Long or cash from the trailing 30-day return.

    This follows the time-series momentum rule studied by Moskowitz, Ooi, and
    Pedersen, and the crypto tests that used a fixed 30-day lookback. It is a
    risk rule, not a promise of profit.
    """

    key = "time_series_momentum"
    name = "Time-series momentum"
    description = "Hold the asset only while its trailing 30-day return is positive. Otherwise stand aside in cash."
    regimes = {"any"}

    def _daily(self, ctx: MarketContext) -> pd.DataFrame | None:
        if ctx.daily_df is not None and len(ctx.daily_df) >= 40:
            return ctx.daily_df
        if ctx.timeframe == "1d" and len(ctx.df) >= 40:
            return ctx.df
        return None

    def evaluate(self, ctx: MarketContext) -> Evaluation:
        daily = self._daily(ctx)
        if daily is None:
            return self._reject("Need 40 daily closes for the 30-day momentum lookback")
        close = daily["close"].astype(float)
        trailing = float(close.iloc[-1] / close.iloc[-31] - 1)
        entry = float(ctx.df.iloc[-1]["close"])
        atr = float(ctx.df.iloc[-1]["atr_14"]) if "atr_14" in ctx.df.columns and pd.notna(ctx.df.iloc[-1]["atr_14"]) else entry * 0.02
        if trailing > 0:
            stop = entry - 2.0 * atr
            return self._signal(ctx, "long", entry, stop, entry + 2.6 * (entry - stop), 0.57, [
                f"Trailing 30-day return is {trailing:.2%}",
                "Time-series momentum stays long only while that return is positive",
            ])
        if trailing < 0 and ctx.allow_short:
            stop = entry + 2.0 * atr
            return self._signal(ctx, "short", entry, stop, entry - 2.6 * (stop - entry), 0.57, [
                f"Trailing 30-day return is {trailing:.2%}",
            ])
        return self._reject(f"Trailing 30-day return is {trailing:.2%}, so the book stays in cash")

    def exit_reason(self, ctx, side, entry):
        daily = self._daily(ctx)
        if daily is None or len(daily) < 31:
            return None
        close = daily["close"].astype(float)
        trailing = float(close.iloc[-1] / close.iloc[-31] - 1)
        if side == "long" and trailing <= 0:
            return "Trailing 30-day return turned flat or negative"
        if side == "short" and trailing >= 0:
            return "Trailing 30-day return turned flat or positive"
        return None


def _closed_daily(ctx: MarketContext) -> pd.DataFrame | None:
    if ctx.daily_df is not None and len(ctx.daily_df) >= 20:
        return ctx.daily_df
    if ctx.timeframe == "1d" and len(ctx.df) >= 20:
        return ctx.df
    if not isinstance(ctx.df.index, pd.DatetimeIndex) or len(ctx.df) < 40:
        return None
    daily = ctx.df.resample("1D").agg({"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}).dropna()
    if len(daily) < 21:
        return None
    return daily.iloc[:-1]


class ConfluencePriceAction(Strategy):
    """Trend, level, and a closed candle. The book rules are hypotheses, not a proven edge."""

    key = "confluence_price_action"
    name = "Confluence price action"
    description = "Paper-only hypothesis: trade a closed candle only with the daily trend, near a swing or the 21-period average, and only if the planned reward is at least twice the risk."
    regimes = {"any"}

    def evaluate(self, ctx: MarketContext) -> Evaluation:
        if len(ctx.df) < 40 or "atr_14" not in ctx.df.columns or pd.isna(ctx.df.iloc[-1]["atr_14"]):
            return self._reject("Need 40 closed bars and ATR")
        daily = _closed_daily(ctx)
        if daily is None or len(daily) < 20:
            return self._reject("Need closed daily candles for the higher-timeframe trend")
        daily_trend = structure_snapshot(daily)["trend"]
        if daily_trend not in {"up", "down"}:
            return self._reject("Daily structure is not a clear trend")
        snap = structure_snapshot(ctx.df)
        row = ctx.df.iloc[-1]
        entry = float(row["close"])
        atr = float(row["atr_14"])
        ema = float(row["ema_21"]) if "ema_21" in ctx.df.columns and pd.notna(row["ema_21"]) else None
        patterns = set(candle_patterns(ctx.df))
        near_support = snap["swing_low"] is not None and abs(entry - float(snap["swing_low"])) <= atr
        near_resist = snap["swing_high"] is not None and abs(entry - float(snap["swing_high"])) <= atr
        near_average = ema is not None and abs(entry - ema) <= atr
        bullish = patterns & {"hammer", "bullish_engulfing", "morning_star", "tweezers_bottom", "dragonfly_doji"}
        bearish = patterns & {"shooting_star", "bearish_engulfing", "evening_star", "tweezers_top", "gravestone_doji"}
        if len(ctx.df) >= 3:
            mother = ctx.df.iloc[-3]
            inside = ctx.df.iloc[-2]
            inside_bar = float(inside["high"]) <= float(mother["high"]) and float(inside["low"]) >= float(mother["low"])
            if inside_bar and float(row["close"]) > float(mother["high"]):
                bullish.add("inside_bar_break")
            if inside_bar and float(row["close"]) < float(mother["low"]):
                bearish.add("inside_bar_break")
            if float(row["high"]) > float(mother["high"]) and float(row["close"]) < float(mother["high"]) and float(inside["high"]) <= float(mother["high"]):
                bearish.add("inside_bar_false_break")
            if float(row["low"]) < float(mother["low"]) and float(row["close"]) > float(mother["low"]) and float(inside["low"]) >= float(mother["low"]):
                bullish.add("inside_bar_false_break")
        if daily_trend == "up" and bullish and (near_support or near_average):
            stop = float(row["low"]) - 0.1 * atr
            target = float(snap["swing_high"]) if snap["swing_high"] and float(snap["swing_high"]) > entry else entry + 2.0 * (entry - stop)
            if (target - entry) / (entry - stop) < 2:
                return self._reject("Planned reward is less than twice the risk")
            return self._signal(ctx, "long", entry, stop, target, 0.55, [
                f"Daily structure is up",
                f"Closed pattern: {', '.join(sorted(bullish))}",
                "Price is near support or the 21-period average",
            ])
        if daily_trend == "down" and bearish and (near_resist or near_average):
            stop = float(row["high"]) + 0.1 * atr
            target = float(snap["swing_low"]) if snap["swing_low"] and float(snap["swing_low"]) < entry else entry - 2.0 * (stop - entry)
            if (entry - target) / (stop - entry) < 2:
                return self._reject("Planned reward is less than twice the risk")
            return self._signal(ctx, "short", entry, stop, target, 0.55, [
                "Daily structure is down",
                f"Closed pattern: {', '.join(sorted(bearish))}",
                "Price is near resistance or the 21-period average",
            ])
        return self._reject("No closed pattern at a level in the daily trend")


class ManualStrategy(Strategy):
    """Placeholder so manual terminal orders share the registry namespace."""

    key = "manual"
    name = "Manual"
    description = "User-entered orders. The strategy does not generate signals."
    regimes = set()

    def evaluate(self, ctx: MarketContext):
        return self._reject("Manual orders are entered from the terminal")


def _all() -> list[Strategy]:
    return [
        TrendFollowing(),
        Momentum(),
        MeanReversion(),
        Breakout(),
        VwapStrategy(),
        EmaCrossover(),
        MacdMomentum(),
        BollingerStrategy(),
        VolumeBreakout(),
        OrderBookImbalance(),
        FundingRateStrategy(),
        StatisticalArbitrage(),
        MarketMaking(),
        VolatilityExpansion(),
        MultiTimeframe(),
        SupportResistanceStrategy(),
        LiquidityStrategy(),
        TimeSeriesMomentum(),
        ConfluencePriceAction(),
        ManualStrategy(),
    ]


REGISTRY: dict[str, Strategy] = {item.key: item for item in _all()}


def get_strategy(key: str) -> Strategy:
    try:
        return REGISTRY[key]
    except KeyError as exc:
        raise KeyError(f"Unknown strategy '{key}'") from exc


def list_strategies() -> list[dict]:
    rows = []
    for strategy in REGISTRY.values():
        if strategy.key == "manual":
            continue
        rows.append(
            {
                "key": strategy.key,
                "name": strategy.name,
                "description": strategy.description,
                "regimes": sorted(strategy.regimes),
                "requires": sorted(strategy.requires),
            }
        )
    return rows


def fits_playbook(strategy: Strategy, regime) -> str | None:
    """Return a reason to stand aside, or None when this playbook may act.

    A strategy declares the regimes it understands. If the current market is
    not one of them, the desk does not take the trade.
    """
    allowed = set(getattr(strategy, "regimes", set()) or set())
    if not allowed or "any" in allowed:
        return None
    if isinstance(regime, str):
        labels = {regime}
    else:
        labels = {regime.primary, regime.volatility, *getattr(regime, "tags", [])}
    labels.discard("")
    labels.discard("unknown")
    if labels & allowed:
        return None
    primary = regime if isinstance(regime, str) else regime.primary
    return (
        f"{strategy.name} stands aside in a {primary} market. "
        f"That playbook is built for {', '.join(sorted(allowed))}."
    )


def select_signal(evaluations: list, regime, stats: dict[str, dict], min_confidence: float = 0.55) -> tuple[dict | None, list[dict]]:
    """Pick at most one candidate. Abstain when nothing clears the bar."""
    regime_name = regime if isinstance(regime, str) else regime.primary
    rejections = []
    candidates = []
    for evaluation in evaluations:
        if evaluation.signal is None:
            rejections.append({"strategy": evaluation.strategy, "reason": evaluation.rejection or "No signal"})
            continue
        strategy = REGISTRY.get(evaluation.strategy)
        if strategy is not None:
            blocked = fits_playbook(strategy, regime)
            if blocked:
                rejections.append({"strategy": evaluation.strategy, "reason": blocked})
                continue
        signal = evaluation.signal
        history = stats.get(signal.strategy) or {}
        trades = int(history.get("trades") or 0)
        profit_factor = history.get("profit_factor")
        if trades >= 30 and profit_factor is not None and profit_factor < 1:
            rejections.append({
                "strategy": signal.strategy,
                "reason": f"Disabled by its own sample: profit factor {profit_factor:.2f} over {trades} closed trades",
            })
            continue
        if signal.confidence < min_confidence:
            rejections.append({"strategy": signal.strategy, "reason": "Heuristic confidence is below the abstain threshold"})
            continue
        stability = 0.5
        if trades >= 10 and profit_factor is not None:
            stability = max(0.0, min(profit_factor / 2, 1))
        score = 0.45 * signal.confidence + 0.25 * min(signal.reward_risk / 3, 1) + 0.30 * stability
        candidates.append((score, signal))
    if not candidates:
        return None, rejections
    candidates.sort(key=lambda item: item[0], reverse=True)
    best = candidates[0][1]
    return best.as_dict() | {"score": candidates[0][0], "regime": regime_name}, rejections
