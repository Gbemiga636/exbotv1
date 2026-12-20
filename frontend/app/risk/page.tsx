"use client";

import { useEffect, useState } from "react";
import { useDesk } from "@/components/Shell";
import { api } from "@/lib/api";

export default function RiskPage() {
  const desk = useDesk();
  const account = desk.account;
  const [form, setForm] = useState({
    risk_per_trade: "0.005",
    max_position_pct: "0.10",
    max_daily_loss_pct: "0.02",
    max_drawdown_pct: "0.10",
    max_open_positions: "3",
    forex_lot_units: "1000",
    max_leverage: "1",
    max_portfolio_exposure: "0.50",
    max_correlated_exposure: "0.35",
    min_reward_risk: "1.3",
  });
  const [phrase, setPhrase] = useState("");
  const [ack, setAck] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    if (!account) return;
    api<Record<string, number>>(`/api/risk?account_id=${account.id}`).then((risk) => {
      setForm({
        risk_per_trade: String(risk.risk_per_trade),
        max_position_pct: String(risk.max_position_pct),
        max_daily_loss_pct: String(risk.max_daily_loss_pct),
        max_drawdown_pct: String(risk.max_drawdown_pct),
        max_open_positions: String(risk.max_open_positions),
        forex_lot_units: String(risk.forex_lot_units ?? 1000),
        max_leverage: String(risk.max_leverage),
        max_portfolio_exposure: String(risk.max_portfolio_exposure),
        max_correlated_exposure: String(risk.max_correlated_exposure),
        min_reward_risk: String(risk.min_reward_risk),
      });
    }).catch(() => undefined);
  }, [account]);

  async function save(event: React.FormEvent) {
    event.preventDefault();
    if (!account) return;
    setError("");
    try {
      await api("/api/risk", {
        method: "PUT",
        body: JSON.stringify({
          account_id: account.id,
          ...Object.fromEntries(Object.entries(form).map(([key, value]) => [key, Number(value)])),
        }),
      });
      setMessage("Risk configuration saved.");
      desk.refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Save failed");
    }
  }

  async function action(path: string, body?: unknown) {
    if (!account) return;
    setError("");
    try {
      await api(`${path}?account_id=${account.id}`, { method: "POST", body: body ? JSON.stringify(body) : undefined });
      setMessage("Updated.");
      desk.refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Action failed");
    }
  }

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-2xl font-medium">Risk centre</h1>
        <p className="text-sm text-mute">Spot, one-times leverage, no martingale. Every new order is checked here. Three consecutive losses pause new entries. Leverage above 1 cannot be saved.</p>
      </div>
      <form onSubmit={save} className="panel grid gap-3 md:grid-cols-3">
        {Object.entries(form).map(([key, value]) => (
          <label key={key} className="text-xs uppercase tracking-[0.08em] text-mute">
            {key.replaceAll("_", " ")}
            <input className="field mt-1 normal-case" value={value} onChange={(event) => setForm((current) => ({ ...current, [key]: event.target.value }))} />
          </label>
        ))}
        <button className="btn w-fit">Save risk</button>
      </form>
      <section className="panel flex flex-wrap gap-2">
        <button className="btn danger" onClick={() => action("/api/risk/kill")}>Kill switch</button>
        <button className="btn secondary" onClick={() => action("/api/risk/flatten")}>Flatten positions</button>
        <button className="btn secondary" onClick={() => action("/api/risk/unlock")}>Acknowledge and unlock</button>
      </section>
      <section className="panel space-y-3">
        <h2 className="text-sm uppercase tracking-[0.14em] text-mute">Live arming</h2>
        <p className="text-sm text-mute">This does nothing while the server has EXBOT_ALLOW_LIVE unset. Simulated and demo books cannot be promoted.</p>
        <input className="field" placeholder="ENABLE LIVE TRADING" value={phrase} onChange={(event) => setPhrase(event.target.value)} />
        <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={ack} onChange={(event) => setAck(event.target.checked)} /> I understand live orders can lose capital.</label>
        <button className="btn danger" onClick={() => account && action("/api/risk/live/arm", { account_id: account.id, confirmation: phrase, acknowledge_risk: ack })}>Arm live trading</button>
      </section>
      {message && <p className="text-sm text-up">{message}</p>}
      {error && <div className="error">{error}</div>}
    </div>
  );
}
