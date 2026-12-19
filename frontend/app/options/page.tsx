"use client";

import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useDesk } from "@/components/Shell";
import { api } from "@/lib/api";

type Estimate = {
  price: number;
  delta: number;
  gamma: number;
  theta: number;
  vega: number;
  premium: number;
  max_loss: number;
  note: string;
};

type Scan = {
  opportunities: Array<{
    symbol: string;
    strategy: string;
    why: string;
    spot: number | null;
    model: { premium: number; delta: number; note: string } | null;
  }>;
};

export default function OptionsPage() {
  const desk = useDesk();
  const client = useQueryClient();
  const scan = useQuery({ queryKey: ["options-scan"], queryFn: () => api<Scan>("/api/options/scan") });
  const [amount, setAmount] = useState("1000");
  const [form, setForm] = useState({ spot: "500", strike: "505", days: "30", volatility: "20", rate: "0.04", right: "call", contracts: "1" });
  const [estimate, setEstimate] = useState<Estimate | null>(null);
  const [structureNote, setStructureNote] = useState("");
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");

  async function setBalance() {
    setError("");
    setMessage("");
    try {
      const books = await api<Array<{ id: string; market?: string; environment: string }>>("/api/accounts");
      const existing = books.find((book) => (book.market || "crypto") === "options" && book.environment === "simulated");
      if (!existing) throw new Error("No options simulated book is available");
      await api(`/api/accounts/${existing.id}/simulated-balance`, {
        method: "POST",
        body: JSON.stringify({ amount: Number(amount), currency: "USD" }),
      });
      desk.setAccountId(existing.id);
      await desk.refresh();
      client.invalidateQueries({ queryKey: ["markets"] });
      client.invalidateQueries({ queryKey: ["modes"] });
      setMessage("Options paper balance set. This book still does not send contract orders.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not set the options balance");
    }
  }

  function update(key: string, value: string) {
    setForm((current) => ({ ...current, [key]: value }));
  }

  async function runEstimate(event: React.FormEvent) {
    event.preventDefault();
    setError("");
    try {
      const result = await api<Estimate>("/api/options/estimate", {
        method: "POST",
        body: JSON.stringify({
          spot: Number(form.spot),
          strike: Number(form.strike),
          days: Number(form.days),
          volatility: Number(form.volatility),
          rate: Number(form.rate),
          right: form.right,
          contracts: Number(form.contracts),
        }),
      });
      setEstimate(result);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Estimate failed");
    }
  }

  async function runStructure() {
    setError("");
    const spot = Number(form.spot);
    try {
      const result = await api<{ defined: boolean; max_loss: number | null; max_gain: number | null; reason: string }>("/api/options/structure", {
        method: "POST",
        body: JSON.stringify({
          structure: "debit_call_spread",
          spot,
          days: Number(form.days),
          volatility: Number(form.volatility),
          rate: Number(form.rate),
          contracts: Number(form.contracts),
          strikes: [spot, spot + 5],
        }),
      });
      setStructureNote(`${result.reason} Max loss ${result.max_loss ?? "—"}. Max gain ${result.max_gain ?? "—"}.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Structure refused");
    }
  }

  async function refuseBacktest() {
    setError("");
    try {
      await api("/api/options/backtest", { method: "POST" });
    } catch (err) {
      setStructureNote(err instanceof Error ? err.message : "Backtest refused");
    }
  }

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-2xl font-medium">Options</h1>
        <p className="text-sm text-mute">Interactive Brokers, Tradier, and tastytrade are not connected. Greeks below are Black-Scholes estimates from the numbers you enter. SPY, QQQ, and IWM are not quoted here.</p>
      </div>
      <section className="panel flex flex-wrap items-end gap-3">
        <label className="text-sm">Paper capital
          <input className="field mt-1" value={amount} onChange={(event) => setAmount(event.target.value)} />
        </label>
        <button className="btn" onClick={setBalance}>Set options paper balance</button>
        <p className="text-sm text-mute">Selected book: {desk.account ? `${desk.account.name} · ${desk.account.market || "crypto"}` : "none"}</p>
      </section>
      {message && <p className="text-sm">{message}</p>}
      <section className="panel">
        <h2 className="mb-2 text-sm uppercase tracking-[0.14em] text-mute">Underlying scan</h2>
        <table className="table">
          <thead><tr><th>Pair</th><th>Spot</th><th>Strategy</th><th>Why</th></tr></thead>
          <tbody>
            {(scan.data?.opportunities || []).map((row) => (
              <tr key={row.symbol}>
                <td>{row.symbol}</td>
                <td>{row.spot == null ? "—" : row.spot.toFixed(2)}</td>
                <td>{row.strategy}</td>
                <td className="text-xs text-mute">{row.why}{row.model ? ` Model premium ${row.model.premium.toFixed(2)}.` : ""}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
      <form onSubmit={runEstimate} className="panel grid gap-3 md:grid-cols-4">
        <label className="text-sm">Spot<input className="field mt-1" value={form.spot} onChange={(event) => update("spot", event.target.value)} /></label>
        <label className="text-sm">Strike<input className="field mt-1" value={form.strike} onChange={(event) => update("strike", event.target.value)} /></label>
        <label className="text-sm">Days<input className="field mt-1" value={form.days} onChange={(event) => update("days", event.target.value)} /></label>
        <label className="text-sm">Volatility %<input className="field mt-1" value={form.volatility} onChange={(event) => update("volatility", event.target.value)} /></label>
        <label className="text-sm">Rate<input className="field mt-1" value={form.rate} onChange={(event) => update("rate", event.target.value)} /></label>
        <label className="text-sm">Right
          <select className="select mt-1" value={form.right} onChange={(event) => update("right", event.target.value)}>
            <option value="call">Call</option>
            <option value="put">Put</option>
          </select>
        </label>
        <label className="text-sm">Contracts<input className="field mt-1" value={form.contracts} onChange={(event) => update("contracts", event.target.value)} /></label>
        <button className="btn self-end">Estimate</button>
      </form>
      {estimate && (
        <section className="panel grid gap-3 md:grid-cols-4 text-sm">
          <p>Price {estimate.price.toFixed(4)}</p>
          <p>Delta {estimate.delta.toFixed(4)}</p>
          <p>Gamma {estimate.gamma.toFixed(6)}</p>
          <p>Theta {estimate.theta.toFixed(4)}</p>
          <p>Vega {estimate.vega.toFixed(4)}</p>
          <p>Premium {estimate.premium.toFixed(2)}</p>
          <p>Max loss {estimate.max_loss.toFixed(2)}</p>
          <p className="md:col-span-4 text-mute">{estimate.note}</p>
        </section>
      )}
      <section className="panel flex flex-wrap gap-2">
        <button className="btn secondary" onClick={runStructure}>Model a 5-point debit call spread</button>
        <button className="btn secondary" onClick={refuseBacktest}>Run options backtest</button>
      </section>
      {structureNote && <p className="text-sm">{structureNote}</p>}
      {error && <div className="error">{error}</div>}
    </div>
  );
}
