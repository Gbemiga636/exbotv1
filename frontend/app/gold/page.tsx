"use client";

import { useEffect, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useDesk } from "@/components/Shell";
import { api } from "@/lib/api";
import { shown, signed, tone, when } from "@/lib/format";

type Scan = {
  symbol: string;
  source: string;
  as_of: string | null;
  bid: number;
  ask: number;
  mid: number;
  sma50: number | null;
  close: number | null;
  abstain: boolean;
  reason: string;
  strategy: string;
  why: string;
  window?: { entries_allowed: boolean; reason: string };
};

type Research = {
  source: string;
  bars: number;
  from: string;
  to: string;
  chosen_label: string;
  notes: string[];
  rules: Array<{
    key: string;
    label: string;
    full_return: number;
    full_drawdown: number;
    full_trades: number;
    in_sample_return: number;
    out_of_sample_return: number;
    out_of_sample_drawdown: number;
    out_of_sample_trades: number;
  }>;
};

type Position = {
  id: string;
  symbol: string;
  side: string;
  quantity: number;
  entry_price: number;
  mark: number | null;
  unrealized_pnl: number | null;
};

type Overview = {
  account: { equity: number | null; cash: number; unrealized_pnl?: number | null };
  total_pnl: number | null;
  windows: { equity_change_today: number | null };
};

type Bot = {
  running: boolean;
  paused?: boolean;
  account_id?: string;
  last_run_at?: string | null;
  last_error?: string;
  last_summary?: string;
};

function pct(value: number) {
  return `${(value * 100).toFixed(2)}%`;
}

export default function GoldPage() {
  const desk = useDesk();
  const client = useQueryClient();
  const scan = useQuery({ queryKey: ["gold-scan"], queryFn: () => api<Scan>("/api/gold/scan"), refetchInterval: 20000 });
  const research = useQuery({ queryKey: ["gold-research"], queryFn: () => api<Research>("/api/gold/research") });
  const books = useQuery({ queryKey: ["accounts"], queryFn: () => api<Array<{ id: string; market?: string; environment: string; equity: number | null; cash: number }>>("/api/accounts") });
  const goldBook = (books.data || []).find((book) => (book.market || "crypto") === "gold" && book.environment === "simulated");
  const bot = useQuery({
    queryKey: ["bot", goldBook?.id],
    enabled: Boolean(goldBook?.id),
    queryFn: () => api<Bot>(`/api/bot/status?account_id=${goldBook?.id}`),
    refetchInterval: 15000,
  });
  const overview = useQuery({
    queryKey: ["gold-overview", goldBook?.id],
    enabled: Boolean(goldBook?.id),
    queryFn: () => api<Overview>(`/api/portfolio/overview?account_id=${goldBook?.id}`),
    refetchInterval: 15000,
  });
  const positions = useQuery({
    queryKey: ["gold-positions", goldBook?.id],
    enabled: Boolean(goldBook?.id),
    queryFn: () => api<Position[]>(`/api/portfolio/positions?account_id=${goldBook?.id}`),
    refetchInterval: 15000,
  });
  const [amount, setAmount] = useState("1000");
  const [quantity, setQuantity] = useState("0.05");
  const [stop, setStop] = useState("");
  const [target, setTarget] = useState("");
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [pending, setPending] = useState("");
  const goldBotRunning = Boolean(bot.data?.running && goldBook);

  useEffect(() => {
    if (goldBook?.id) desk.setAccountId(goldBook.id);
  }, [goldBook?.id, desk.setAccountId]);

  async function setBot(action: "start" | "stop") {
    if (!goldBook) return;
    setPending(action);
    setError("");
    try {
      if (action === "start") {
        await api("/api/bot/start", {
          method: "POST",
          body: JSON.stringify({ account_id: goldBook.id, timeframe: "1d", interval_seconds: 60 }),
        });
        setMessage("Gold simulated bot started. Crypto, Forex, and options bots can keep running. Come back later and read Gold equity for profit or loss.");
      } else {
        await api(`/api/bot/stop?account_id=${goldBook.id}`, { method: "POST" });
        setMessage("Gold bot stopped. Other books keep running. Open gold positions stay on the book until they hit a stop, a target, or the trend changes.");
      }
      desk.setAccountId(goldBook.id);
      await desk.refresh();
      client.invalidateQueries({ queryKey: ["bot"] });
      client.invalidateQueries({ queryKey: ["gold-overview"] });
      client.invalidateQueries({ queryKey: ["gold-positions"] });
      client.invalidateQueries({ queryKey: ["modes"] });
    } catch (err) {
      setError(err instanceof Error ? err.message : "The gold bot did not change state");
    } finally {
      setPending("");
    }
  }

  async function openBook() {
    setError("");
    try {
      if (!goldBook) throw new Error("No gold simulated book is available");
      await api(`/api/accounts/${goldBook.id}/simulated-balance`, {
        method: "POST",
        body: JSON.stringify({ amount: Number(amount), currency: "USD" }),
      });
      desk.setAccountId(goldBook.id);
      await desk.refresh();
      client.invalidateQueries({ queryKey: ["markets"] });
      client.invalidateQueries({ queryKey: ["modes"] });
      client.invalidateQueries({ queryKey: ["gold-overview"] });
      setMessage("Gold paper balance set. Fills use the public spot plus spread, not a broker.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not set the gold balance");
    }
  }

  async function sendOrder(side: "buy" | "sell") {
    if (!goldBook) return;
    setError("");
    try {
      const price = scan.data?.mid || 0;
      const order = await api<{ status: string; note: string; price_source: string }>("/api/gold/orders", {
        method: "POST",
        body: JSON.stringify({
          account_id: goldBook.id,
          symbol: "XAU/USD",
          side,
          quantity: Number(quantity),
          stop_loss: Number(stop || (side === "buy" ? price * 0.988 : price * 1.012)),
          take_profit: Number(target || (side === "buy" ? price * 1.018 : price * 0.982)),
          strategy: "gold_manual",
        }),
      });
      setMessage(`${order.status}. Source ${order.price_source}. ${order.note}`);
      desk.refresh();
      client.invalidateQueries({ queryKey: ["gold-positions"] });
      client.invalidateQueries({ queryKey: ["gold-overview"] });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Order rejected");
    }
  }

  const equity = overview.data?.account.equity ?? goldBook?.equity ?? null;

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-2xl font-medium">XAUUSD</h1>
        <p className="text-sm text-mute">This desk trades gold only. Simulated paper fills use a public spot reference. Real gold stays unavailable because no gold broker is connected. No strategy is a promise of profit, and this desk does not claim to beat the best gold traders.</p>
      </div>
      <section className="grid gap-3 md:grid-cols-3">
        <div className="panel">
          <div className="eyebrow">Gold equity</div>
          <div className="stat-value mt-2">{shown(equity)}</div>
          <p className="mt-2 text-xs text-mute">Come back later and this figure is the paper profit or loss versus the balance you set. Cash {shown(overview.data?.account.cash ?? goldBook?.cash)}. A short credits sale proceeds to cash. Equity is the account value.</p>
        </div>
        <div className="panel">
          <div className="eyebrow">Today</div>
          <div className={`stat-value mt-2 ${tone(overview.data?.windows.equity_change_today)}`}>{signed(overview.data?.windows.equity_change_today)}</div>
        </div>
        <div className="panel">
          <div className="eyebrow">Closed P&amp;L</div>
          <div className={`stat-value mt-2 ${tone(overview.data?.total_pnl)}`}>{signed(overview.data?.total_pnl)}</div>
        </div>
      </section>
      <section className="panel space-y-3">
        <div className="flex flex-wrap items-end gap-3">
          <label className="text-sm">Paper capital
            <input className="field mt-1" value={amount} onChange={(event) => setAmount(event.target.value)} />
          </label>
          <button className="btn" onClick={openBook}>Set gold paper balance</button>
          <button className="btn" disabled={!goldBook || pending !== ""} onClick={() => setBot("start")}>{pending === "start" ? "Starting" : "Start gold bot"}</button>
          <button className="btn secondary" disabled={pending !== ""} onClick={() => setBot("stop")}>{pending === "stop" ? "Stopping" : "Stop bot"}</button>
        </div>
        <p className="text-sm text-mute">Selected book: {desk.account ? `${desk.account.name} · ${desk.account.market || "crypto"}` : "none"}. Simulated gold can start. Real gold stays unavailable until a gold broker is connected.</p>
        <p className="text-sm text-mute">Bot {goldBotRunning ? "running on this gold book" : "stopped"}. Last cycle {when(bot.data?.last_run_at)}.</p>
        {bot.data?.last_error && goldBotRunning && <div className="error">{bot.data.last_error}</div>}
      </section>
      <section className="panel">
        <h2 className="mb-2 text-sm uppercase tracking-[0.14em] text-mute">Spot · {scan.data?.source || "…"} {scan.data?.as_of || ""}</h2>
        <p className="text-sm">Bid {scan.data ? scan.data.bid.toFixed(2) : "—"} · Ask {scan.data ? scan.data.ask.toFixed(2) : "—"} · 50-day average {scan.data?.sma50 ? scan.data.sma50.toFixed(2) : "—"}</p>
        <p className="mt-2 text-sm text-mute">{scan.data?.window?.reason}</p>
        <p className="mt-2 text-sm">{scan.data?.strategy}. {scan.data?.reason}</p>
        <p className="mt-2 text-sm text-mute">{scan.data?.why} Paper fills are not broker fills.</p>
      </section>
      {scan.error && <div className="error">{(scan.error as Error).message}</div>}
      <section className="panel">
        <h2 className="mb-2 text-sm uppercase tracking-[0.14em] text-mute">Research · {research.data?.bars || "…"} daily bars {research.data ? `${research.data.from} to ${research.data.to}` : ""}</h2>
        <p className="mb-3 text-sm text-mute">Paper rule: {research.data?.chosen_label || "50-day average, long or short"}. The table is this history only.</p>
        <table className="table">
          <thead><tr><th>Rule</th><th>Full return</th><th>Drawdown</th><th>Trades</th><th>Later slice</th></tr></thead>
          <tbody>
            {(research.data?.rules || []).map((rule) => (
              <tr key={rule.key}>
                <td>{rule.label}</td>
                <td>{pct(rule.full_return)}</td>
                <td>{pct(rule.full_drawdown)}</td>
                <td>{rule.full_trades}</td>
                <td>{pct(rule.out_of_sample_return)}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <div className="mt-3 space-y-1">
          {(research.data?.notes || []).map((note) => <p key={note} className="text-xs leading-5 text-mute">{note}</p>)}
        </div>
      </section>
      {research.error && <div className="error">{(research.error as Error).message}</div>}
      <section className="panel grid gap-3 md:grid-cols-4">
        <input className="field" value={quantity} onChange={(event) => setQuantity(event.target.value)} placeholder="Ounces" />
        <input className="field" value={stop} onChange={(event) => setStop(event.target.value)} placeholder="Stop, blank uses 1.2%" />
        <input className="field" value={target} onChange={(event) => setTarget(event.target.value)} placeholder="Target, blank uses 1.8%" />
        <div className="flex gap-2">
          <button className="btn" type="button" onClick={() => sendOrder("buy")}>Paper buy</button>
          <button className="btn secondary" type="button" onClick={() => sendOrder("sell")}>Paper sell</button>
        </div>
      </section>
      <section className="panel">
        <h2 className="mb-2 text-sm uppercase tracking-[0.14em] text-mute">Open gold positions</h2>
        <table className="table">
          <thead><tr><th>Side</th><th>Ounces</th><th>Entry</th><th>Mark</th><th>Unrealized</th></tr></thead>
          <tbody>
            {(positions.data || []).map((row) => (
              <tr key={row.id}>
                <td>{row.side}</td>
                <td>{row.quantity}</td>
                <td>{row.entry_price}</td>
                <td>{row.mark ?? "—"}</td>
                <td className={tone(row.unrealized_pnl)}>{signed(row.unrealized_pnl)}</td>
              </tr>
            ))}
            {!(positions.data || []).length && <tr><td colSpan={5} className="text-mute">No open gold position. Start the simulated bot from Overview, then return here to see equity.</td></tr>}
          </tbody>
        </table>
      </section>
      {message && <p className="text-sm">{message}</p>}
      {error && <div className="error">{error}</div>}
    </div>
  );
}
