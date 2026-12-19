"use client";

import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useDesk } from "@/components/Shell";
import { api } from "@/lib/api";

type Scan = {
  source: string;
  as_of: string | null;
  sessions: Array<{ name: string; open: boolean; utc: string }>;
  calendar: string;
  pairs: Array<{ symbol: string; mid: number; bid: number; ask: number; spread_pips: number; abstain: boolean; reason: string }>;
};

export default function ForexPage() {
  const desk = useDesk();
  const client = useQueryClient();
  const scan = useQuery({ queryKey: ["forex-scan"], queryFn: () => api<Scan>("/api/forex/scan") });
  const [amount, setAmount] = useState("10000");
  const [symbol, setSymbol] = useState("EUR/USD");
  const [quantity, setQuantity] = useState("100");
  const [stop, setStop] = useState("1.07");
  const [target, setTarget] = useState("1.10");
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");

  async function openBook() {
    setError("");
    try {
      const book = await api<{ id: string }>("/api/accounts", {
        method: "POST",
        body: JSON.stringify({ environment: "simulated", market: "forex", starting_balance: Number(amount), name: "Forex paper" }),
      });
      desk.setAccountId(book.id);
      await desk.refresh();
      client.invalidateQueries({ queryKey: ["markets"] });
      setMessage("Forex paper book opened. Fills use the reference rate plus spread, not a broker.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not open the book");
    }
  }

  async function sendOrder(event: React.FormEvent) {
    event.preventDefault();
    if (!desk.account) return;
    setError("");
    try {
      const order = await api<{ status: string; note: string; price_source: string }>("/api/forex/orders", {
        method: "POST",
        body: JSON.stringify({
          account_id: desk.account.id,
          symbol,
          side: "buy",
          quantity: Number(quantity),
          stop_loss: Number(stop),
          take_profit: Number(target),
          strategy: "forex_manual",
        }),
      });
      setMessage(`${order.status}. Source ${order.price_source}. ${order.note}`);
      desk.refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Order rejected");
    }
  }

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-2xl font-medium">Forex</h1>
        <p className="text-sm text-mute">EUR/USD, GBP/USD, USD/JPY, and the other listed pairs are monitored. None is assumed to be profitable. OANDA and Interactive Brokers are not connected.</p>
      </div>
      <section className="panel flex flex-wrap items-end gap-3">
        <label className="text-sm">Paper capital
          <input className="field mt-1" value={amount} onChange={(event) => setAmount(event.target.value)} />
        </label>
        <button className="btn" onClick={openBook}>Open Forex paper book</button>
        <p className="text-sm text-mute">Selected book: {desk.account ? `${desk.account.name} · ${desk.account.market || "crypto"}` : "none"}</p>
      </section>
      <section className="panel">
        <h2 className="mb-2 text-sm uppercase tracking-[0.14em] text-mute">Sessions · {scan.data?.source || "…"} {scan.data?.as_of || ""}</h2>
        <div className="flex flex-wrap gap-2">
          {(scan.data?.sessions || []).map((session) => (
            <span key={session.name} className={`pill ${session.open ? "demo" : ""}`}>{session.name} {session.open ? "open" : "closed"} {session.utc}</span>
          ))}
        </div>
        <p className="mt-3 text-sm text-mute">{scan.data?.calendar}</p>
      </section>
      {scan.error && <div className="error">{(scan.error as Error).message}</div>}
      <section className="panel">
        <table className="table">
          <thead><tr><th>Pair</th><th>Bid</th><th>Ask</th><th>Spread</th><th>Decision</th></tr></thead>
          <tbody>
            {(scan.data?.pairs || []).map((pair) => (
              <tr key={pair.symbol}>
                <td>{pair.symbol}</td>
                <td>{pair.bid.toFixed(pair.symbol.endsWith("JPY") ? 3 : 5)}</td>
                <td>{pair.ask.toFixed(pair.symbol.endsWith("JPY") ? 3 : 5)}</td>
                <td>{pair.spread_pips} pips</td>
                <td>{pair.abstain ? pair.reason : "Signal"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
      <form onSubmit={sendOrder} className="panel grid gap-3 md:grid-cols-4">
        <select className="select" value={symbol} onChange={(event) => setSymbol(event.target.value)}>
          {(scan.data?.pairs || [{ symbol: "EUR/USD" }]).map((pair) => <option key={pair.symbol}>{pair.symbol}</option>)}
        </select>
        <input className="field" value={quantity} onChange={(event) => setQuantity(event.target.value)} placeholder="Base units" />
        <input className="field" value={stop} onChange={(event) => setStop(event.target.value)} placeholder="Stop" />
        <input className="field" value={target} onChange={(event) => setTarget(event.target.value)} placeholder="Target" />
        <button className="btn">Paper buy</button>
      </form>
      {message && <p className="text-sm">{message}</p>}
      {error && <div className="error">{error}</div>}
    </div>
  );
}
