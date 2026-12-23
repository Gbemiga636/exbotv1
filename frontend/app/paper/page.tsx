"use client";

import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useDesk } from "@/components/Shell";
import { api } from "@/lib/api";
import { money } from "@/lib/format";

const PRESETS = [100, 500, 1000, 10000, 100000];

export default function PaperPage() {
  const desk = useDesk();
  const client = useQueryClient();
  const account = desk.account;
  const [amount, setAmount] = useState("1000");
  const [fee, setFee] = useState("0.001");
  const [slip, setSlip] = useState("5");
  const [spread, setSpread] = useState("2");
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const status = useQuery({
    queryKey: ["bot", account?.id],
    enabled: Boolean(account?.id),
    queryFn: () => api<Record<string, unknown>>(`/api/bot/status?account_id=${account?.id}`),
  });

  async function call(path: string, body?: unknown) {
    if (!account) return;
    setError("");
    setMessage("");
    try {
      await api(path, { method: "POST", body: body ? JSON.stringify(body) : undefined });
      setMessage("Updated.");
      desk.refresh();
      client.invalidateQueries({ queryKey: ["bot"] });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Request failed");
    }
  }

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-2xl font-medium">Paper trading</h1>
        <p className="text-sm text-mute">Virtual cash never leaves this process. Set balance replaces the paper cash. Add deposit increases it. The bot evaluates enabled strategies and may abstain.</p>
      </div>
      {account?.environment !== "simulated" && <div className="error">The selected book is {account?.environment}. Switch to the simulated book to change virtual capital.</div>}
      <section className="panel space-y-4">
        <h2 className="text-sm uppercase tracking-[0.14em] text-mute">Virtual capital · cash {money(account?.cash)}</h2>
        <div className="flex flex-wrap gap-2">
          {PRESETS.map((preset) => (
            <button key={preset} className="btn secondary" onClick={() => account && call(`/api/accounts/${account.id}/reset`, { starting_balance: preset })}>
              Reset to {money(preset, 0)}
            </button>
          ))}
        </div>
        <div className="flex flex-wrap gap-2">
          <input className="field max-w-40" value={amount} onChange={(event) => setAmount(event.target.value)} />
          <button className="btn" onClick={() => account && call(`/api/accounts/${account.id}/simulated-balance`, { amount: Number(amount), currency: "USD" })}>Set balance</button>
          <button className="btn secondary" onClick={() => account && call(`/api/accounts/${account.id}/reset`, { starting_balance: Number(amount) })}>Reset to custom</button>
          <button className="btn secondary" onClick={() => account && call(`/api/accounts/${account.id}/deposit`, { amount: Number(amount) })}>Add deposit</button>
          <button className="btn secondary" onClick={() => account && call(`/api/accounts/${account.id}/withdraw`, { amount: Number(amount) })}>Withdraw</button>
        </div>
      </section>
      <section className="panel grid gap-3 md:grid-cols-3">
        <label className="text-sm">Fee rate<input className="field mt-1" value={fee} onChange={(event) => setFee(event.target.value)} /></label>
        <label className="text-sm">Slippage bps<input className="field mt-1" value={slip} onChange={(event) => setSlip(event.target.value)} /></label>
        <label className="text-sm">Spread bps<input className="field mt-1" value={spread} onChange={(event) => setSpread(event.target.value)} /></label>
        <button className="btn w-fit" onClick={() => account && api(`/api/accounts/${account.id}/settings`, { method: "PATCH", body: JSON.stringify({ fee_rate: Number(fee), slippage_bps: Number(slip), spread_bps: Number(spread) }) }).then(() => setMessage("Execution assumptions saved.")).catch((err) => setError(err.message))}>Save assumptions</button>
      </section>
      <section className="panel flex flex-wrap items-center gap-3">
        <button className="btn" onClick={() => account && call("/api/bot/start", { account_id: account.id, timeframe: "15m", interval_seconds: 60 })}>Start bot</button>
        <button className="btn secondary" onClick={() => account && call(`/api/bot/stop?account_id=${account.id}`)}>Stop bot</button>
        <button className="btn secondary" onClick={() => account && call(`/api/bot/cycle?account_id=${account.id}&execute=true&timeframe=15m`)}>Run one cycle</button>
        <p className="text-sm text-mute">Status: {status.data?.running ? "running" : "stopped"}</p>
      </section>
      {status.data?.last_error ? <div className="error">{String(status.data.last_error)}</div> : null}
      {message && <p className="text-sm text-up">{message}</p>}
      {error && <div className="error">{error}</div>}
    </div>
  );
}
