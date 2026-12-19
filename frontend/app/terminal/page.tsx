"use client";

import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { CandleChart } from "@/components/Chart";
import { useDesk } from "@/components/Shell";
import { api } from "@/lib/api";
import { num, signed, tone } from "@/lib/format";

const PAIRS = ["BTC/USDT", "ETH/USDT", "SOL/USDT", "BNB/USDT", "XRP/USDT"];
const FRAMES = ["1m", "5m", "15m", "1h", "4h", "1d"];

export default function TerminalPage() {
  const { account, refresh } = useDesk();
  const client = useQueryClient();
  const [symbol, setSymbol] = useState("BTC/USDT");
  const [timeframe, setTimeframe] = useState("1h");
  const [quantity, setQuantity] = useState("0.01");
  const [stop, setStop] = useState("");
  const [target, setTarget] = useState("");
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");

  const candles = useQuery({
    queryKey: ["klines", symbol, timeframe],
    queryFn: () => api<{ candles: { time: number; open: number; high: number; low: number; close: number }[] }>(`/api/market/klines?symbol=${encodeURIComponent(symbol)}&timeframe=${timeframe}&limit=300`),
    refetchInterval: 20000,
  });
  const book = useQuery({
    queryKey: ["book", symbol],
    queryFn: () => api<{ bids: number[][]; asks: number[][] }>(`/api/market/orderbook?symbol=${encodeURIComponent(symbol)}`),
    refetchInterval: 5000,
  });
  const positions = useQuery({
    queryKey: ["positions", account?.id],
    enabled: Boolean(account?.id),
    queryFn: () => api<Array<Record<string, number | string | null>>>(`/api/portfolio/positions?account_id=${account?.id}`),
  });

  async function submit(side: "buy" | "sell") {
    if (!account) return;
    setError("");
    setMessage("");
    try {
      const order = await api<{ status: string; avg_fill_price: number; filled_qty: number }>("/api/orders", {
        method: "POST",
        body: JSON.stringify({
          account_id: account.id,
          symbol,
          side,
          order_type: "market",
          quantity: Number(quantity),
          stop_loss: Number(stop),
          take_profit: Number(target),
          strategy: "manual",
          reason: "Terminal order",
        }),
      });
      setMessage(`${order.status}: filled ${order.filled_qty} @ ${order.avg_fill_price}`);
      refresh();
      client.invalidateQueries({ queryKey: ["positions"] });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Order failed");
    }
  }

  async function close(id: string) {
    setError("");
    try {
      await api(`/api/positions/${id}/close`, { method: "POST" });
      refresh();
      client.invalidateQueries({ queryKey: ["positions"] });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Close failed");
    }
  }

  const last = candles.data?.candles.at(-1);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-medium">Terminal</h1>
          <p className="text-sm text-mute">Public Binance candles. Orders use the selected book and must pass the risk engine.</p>
        </div>
        <div className="flex gap-2">
          <select className="select w-auto" value={symbol} onChange={(event) => setSymbol(event.target.value)}>
            {PAIRS.map((pair) => <option key={pair}>{pair}</option>)}
          </select>
          <select className="select w-auto" value={timeframe} onChange={(event) => setTimeframe(event.target.value)}>
            {FRAMES.map((frame) => <option key={frame}>{frame}</option>)}
          </select>
        </div>
      </div>
      {candles.error && <div className="error">{(candles.error as Error).message}</div>}
      {book.error && <div className="error">Order book: {(book.error as Error).message}</div>}
      <div className="panel panel-solid">
        <div className="mb-2 flex justify-between text-sm text-mute">
          <span>{symbol}</span>
          <span className="font-mono text-base">{last ? num(last.close, 2) : "—"}</span>
        </div>
        {candles.isLoading && <p className="text-sm text-mute">Loading Binance candles…</p>}
        {candles.data?.candles.length ? <CandleChart candles={candles.data.candles} /> : !candles.isLoading && <p className="text-sm text-mute">No candles returned.</p>}
      </div>
      <div className="grid gap-4 lg:grid-cols-[280px_1fr_280px]">
        <div className="panel">
          <h2 className="mb-3 text-sm uppercase tracking-[0.14em] text-mute">Order</h2>
          <div className="space-y-3">
            <label className="block text-xs text-mute">Quantity<input className="field mt-1" value={quantity} onChange={(event) => setQuantity(event.target.value)} /></label>
            <label className="block text-xs text-mute">Stop<input className="field mt-1" value={stop} onChange={(event) => setStop(event.target.value)} /></label>
            <label className="block text-xs text-mute">Target<input className="field mt-1" value={target} onChange={(event) => setTarget(event.target.value)} /></label>
            <div className="flex gap-2">
              <button className="btn" onClick={() => submit("buy")}>Buy</button>
              <button className="btn secondary" onClick={() => submit("sell")}>Sell</button>
            </div>
            {message && <p className="text-sm text-up">{message}</p>}
            {error && <div className="error">{error}</div>}
            {account?.environment !== "simulated" && <p className="text-xs text-mute">This book is {account?.environment}. A market order will be sent only to that environment&apos;s adapter.</p>}
          </div>
        </div>
        <div className="panel">
          <h2 className="mb-3 text-sm uppercase tracking-[0.14em] text-mute">Open positions</h2>
          <table className="table">
            <thead><tr><th>Pair</th><th>Side</th><th>Qty</th><th>Entry</th><th>UPL</th><th></th></tr></thead>
            <tbody>
              {(positions.data || []).map((pos) => (
                <tr key={String(pos.id)}>
                  <td>{pos.symbol}</td>
                  <td>{pos.side}</td>
                  <td>{num(Number(pos.quantity))}</td>
                  <td>{num(Number(pos.entry_price), 2)}</td>
                  <td className={tone(Number(pos.unrealized_pnl))}>{signed(pos.unrealized_pnl == null ? null : Number(pos.unrealized_pnl))}</td>
                  <td><button className="btn secondary" onClick={() => close(String(pos.id))}>Close</button></td>
                </tr>
              ))}
              {!positions.data?.length && <tr><td colSpan={6} className="text-mute">Flat.</td></tr>}
            </tbody>
          </table>
        </div>
        <div className="panel">
          <h2 className="mb-3 text-sm uppercase tracking-[0.14em] text-mute">Book</h2>
          <div className="grid grid-cols-2 gap-3 font-mono text-xs">
            <div>
              {(book.data?.bids || []).slice(0, 8).map((level) => <div key={`b${level[0]}`} className="flex justify-between text-up"><span>{num(level[0], 2)}</span><span>{num(level[1], 3)}</span></div>)}
            </div>
            <div>
              {(book.data?.asks || []).slice(0, 8).map((level) => <div key={`a${level[0]}`} className="flex justify-between text-down"><span>{num(level[0], 2)}</span><span>{num(level[1], 3)}</span></div>)}
            </div>
          </div>
          {!book.data && <p className="text-sm text-mute">Order book unavailable.</p>}
        </div>
      </div>
    </div>
  );
}
