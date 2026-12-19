"use client";

import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { EquityChart } from "@/components/Chart";
import { api } from "@/lib/api";
import { money, num, pct, when } from "@/lib/format";

type Run = {
  id: string;
  metrics: Record<string, number | null>;
  monthly: Array<{ month: string; return: number | null; equity: number }>;
  equity: Array<{ time: string; equity: number }>;
  trades: Array<Record<string, string | number>>;
  extra: {
    overfitting?: { possible_overfit: boolean; reasons: string[] };
    monte_carlo?: { status: string; median_net_profit?: number; fraction_net_positive?: number; note?: string };
    out_of_sample?: Record<string, number | null>;
    walk_forward?: { status: string; folds?: Array<{ fold: number; metrics: { total_return: number | null; total_trades: number } }> };
    assumptions?: Record<string, unknown>;
    bars?: number;
    candle_source?: string;
    validation?: { status: string; live_eligible: boolean; note: string; out_of_sample_trades?: number; out_of_sample_return?: number | null };
  };
};

export default function BacktestPage() {
  const client = useQueryClient();
  const [form, setForm] = useState({
    strategy: "trend_following",
    symbol: "BTC/USDT",
    timeframe: "1h",
    start: "2024-10-01",
    end: "2024-12-01",
    starting_balance: "10000",
    fee_rate: "0.001",
    slippage_bps: "5",
    spread_bps: "2",
    allow_short: false,
  });
  const [run, setRun] = useState<Run | null>(null);
  const [error, setError] = useState("");
  const [pending, setPending] = useState(false);
  const history = useQuery({ queryKey: ["backtests"], queryFn: () => api<Array<{ id: string; strategy: string; symbol: string; metrics: { total_return: number | null } }>>("/api/backtests") });
  const strategies = useQuery({ queryKey: ["strategies"], queryFn: () => api<Array<{ key: string; name: string }>>("/api/strategies") });

  function update(key: string, value: string | boolean) {
    setForm((current) => ({ ...current, [key]: value }));
  }

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setPending(true);
    setError("");
    try {
      const result = await api<Run>("/api/backtests", {
        method: "POST",
        body: JSON.stringify({
          ...form,
          starting_balance: Number(form.starting_balance),
          fee_rate: Number(form.fee_rate),
          slippage_bps: Number(form.slippage_bps),
          spread_bps: Number(form.spread_bps),
          start: new Date(form.start).toISOString(),
          end: new Date(form.end).toISOString(),
        }),
      });
      setRun(result);
      client.invalidateQueries({ queryKey: ["backtests"] });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Backtest failed");
    } finally {
      setPending(false);
    }
  }

  const metrics = run?.metrics;

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-2xl font-medium">Backtesting</h1>
        <p className="text-sm text-mute">Candles are fetched from Binance public data. Decisions at a close fill on the next open. Stops win when a bar touches both stop and target.</p>
      </div>
      <form onSubmit={submit} className="panel grid gap-3 md:grid-cols-4">
        <select className="select" value={form.strategy} onChange={(event) => update("strategy", event.target.value)}>
          {(strategies.data || []).map((item) => <option key={item.key} value={item.key}>{item.name}</option>)}
        </select>
        <input className="field" value={form.symbol} onChange={(event) => update("symbol", event.target.value.toUpperCase())} />
        <select className="select" value={form.timeframe} onChange={(event) => update("timeframe", event.target.value)}>
          {["15m", "30m", "1h", "4h", "1d", "1w"].map((frame) => <option key={frame}>{frame}</option>)}
        </select>
        <input className="field" type="date" value={form.start} onChange={(event) => update("start", event.target.value)} />
        <input className="field" type="date" value={form.end} onChange={(event) => update("end", event.target.value)} />
        <input className="field" value={form.starting_balance} onChange={(event) => update("starting_balance", event.target.value)} />
        <input className="field" value={form.fee_rate} onChange={(event) => update("fee_rate", event.target.value)} />
        <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={form.allow_short} onChange={(event) => update("allow_short", event.target.checked)} /> Allow shorts in this test</label>
        <button className="btn" disabled={pending}>{pending ? "Running" : "Run backtest"}</button>
      </form>
      {error && <div className="error">{error}</div>}
      {run && metrics && (
        <section className="space-y-4">
          <div className="grid gap-3 md:grid-cols-4">
            {[
              ["Return", pct(metrics.total_return)],
              ["Net profit", money(metrics.net_profit)],
              ["Win rate", pct(metrics.win_rate)],
              ["Profit factor", metrics.profit_factor == null ? "—" : Number(metrics.profit_factor).toFixed(2)],
              ["Expectancy", money(metrics.expectancy)],
              ["Max drawdown", pct(metrics.max_drawdown)],
              ["Sharpe", metrics.sharpe == null ? "—" : Number(metrics.sharpe).toFixed(2)],
              ["Sortino", metrics.sortino == null ? "—" : Number(metrics.sortino).toFixed(2)],
              ["Calmar", metrics.calmar == null ? "—" : Number(metrics.calmar).toFixed(2)],
              ["Recovery", metrics.recovery_factor == null ? "—" : Number(metrics.recovery_factor).toFixed(2)],
              ["Average win", money(metrics.average_win)],
              ["Average loss", money(metrics.average_loss)],
              ["Trades", String(metrics.total_trades ?? "—")],
              ["Fees", money(metrics.fees_paid)],
              ["Bars", String(run.extra.bars ?? "—")],
            ].map(([label, value]) => (
              <div key={label} className="panel"><div className="text-[11px] uppercase tracking-[0.14em] text-mute">{label}</div><div className="stat-value mt-2 text-lg">{value}</div></div>
            ))}
          </div>
          <div className="panel">
            <h2 className="mb-2 text-sm uppercase tracking-[0.14em] text-mute">Equity</h2>
            <EquityChart points={run.equity} />
            <p className="mt-2 text-xs text-mute">Source {run.extra.candle_source}. {run.extra.overfitting?.reasons.join(" ")}</p>
            {run.extra.validation && <p className="text-xs text-mute">Validation {run.extra.validation.status}. {run.extra.validation.note}</p>}
            <p className="text-xs text-mute">Monte Carlo: {run.extra.monte_carlo?.status}. {run.extra.monte_carlo?.note}</p>
            {run.extra.monte_carlo?.status === "ok" && <p className="text-xs text-mute">Median resampled net {money(run.extra.monte_carlo.median_net_profit)} · fraction positive {pct(run.extra.monte_carlo.fraction_net_positive)}</p>}
          </div>
          <div className="panel overflow-x-auto">
            <table className="table">
              <thead><tr><th>Side</th><th>Entry</th><th>Exit</th><th>Net</th><th>Opened</th><th>Reason</th></tr></thead>
              <tbody>
                {run.trades.slice(0, 40).map((trade, index) => (
                  <tr key={index}>
                    <td>{trade.side}</td>
                    <td>{num(Number(trade.entry), 2)}</td>
                    <td>{num(Number(trade.exit), 2)}</td>
                    <td>{money(Number(trade.net_pnl))}</td>
                    <td>{when(String(trade.opened_at))}</td>
                    <td className="max-w-sm text-xs text-mute">{trade.exit_reason}</td>
                  </tr>
                ))}
                {!run.trades.length && <tr><td colSpan={6} className="text-mute">The rules produced no trades in this window.</td></tr>}
              </tbody>
            </table>
          </div>
        </section>
      )}
      <div className="panel">
        <h2 className="mb-2 text-sm uppercase tracking-[0.14em] text-mute">Saved runs</h2>
        {(history.data || []).map((item) => <p key={item.id} className="text-sm">{item.symbol} · {item.strategy} · {pct(item.metrics.total_return)}</p>)}
        {!history.data?.length && <p className="text-sm text-mute">No saved runs.</p>}
      </div>
    </div>
  );
}
