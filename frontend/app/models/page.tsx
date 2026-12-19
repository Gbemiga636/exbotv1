"use client";

import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";

type ModelRow = {
  id: string;
  name: string;
  algorithm: string;
  symbol: string;
  timeframe: string;
  status: string;
  metrics: { brier?: number; baseline_brier?: number; beats_baseline?: boolean; accuracy?: number; test_rows?: number; note?: string };
  feature_importance: { logistic_coefficients?: Array<{ feature: string; coefficient: number }> };
};

export default function ModelsPage() {
  const client = useQueryClient();
  const [symbol, setSymbol] = useState("BTC/USDT");
  const [timeframe, setTimeframe] = useState("1h");
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [pending, setPending] = useState(false);
  const query = useQuery({ queryKey: ["models"], queryFn: () => api<ModelRow[]>("/api/models") });

  async function train() {
    setPending(true);
    setError("");
    try {
      const result = await api<{ status: string; metrics: ModelRow["metrics"] }>("/api/models/train", {
        method: "POST",
        body: JSON.stringify({ symbol, timeframe }),
      });
      setMessage(`Candidate saved. Brier ${result.metrics.brier?.toFixed(4)} versus base rate ${result.metrics.baseline_brier?.toFixed(4)}.`);
      client.invalidateQueries({ queryKey: ["models"] });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Training failed");
    } finally {
      setPending(false);
    }
  }

  async function act(id: string, action: "promote" | "rollback") {
    setError("");
    try {
      await api(`/api/models/${id}/${action}`, { method: "POST" });
      client.invalidateQueries({ queryKey: ["models"] });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Update failed");
    }
  }

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-2xl font-medium">Model management</h1>
        <p className="text-sm text-mute">Training uses a time-ordered holdout. A model that loses to the base rate cannot be promoted, and promotion still cannot place an order.</p>
      </div>
      <div className="panel flex flex-wrap gap-2">
        <input className="field max-w-40" value={symbol} onChange={(event) => setSymbol(event.target.value.toUpperCase())} />
        <select className="select w-auto" value={timeframe} onChange={(event) => setTimeframe(event.target.value)}>
          {["15m", "1h", "4h", "1d"].map((frame) => <option key={frame}>{frame}</option>)}
        </select>
        <button className="btn" disabled={pending} onClick={train}>{pending ? "Training" : "Train candidate"}</button>
      </div>
      {message && <p className="text-sm">{message}</p>}
      {error && <div className="error">{error}</div>}
      <div className="space-y-3">
        {(query.data || []).map((model) => (
          <article key={model.id} className="panel">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="text-lg">{model.name}</h2>
              <span className="pill">{model.status}</span>
            </div>
            <p className="mt-2 text-sm text-mute">{model.metrics.note}</p>
            <p className="mt-2 text-sm">Accuracy {model.metrics.accuracy == null ? "—" : model.metrics.accuracy.toFixed(3)} · beats baseline {String(model.metrics.beats_baseline)} · test rows {model.metrics.test_rows ?? "—"}</p>
            <p className="mt-2 text-xs text-mute">{(model.feature_importance.logistic_coefficients || []).slice(0, 5).map((item) => `${item.feature} ${item.coefficient.toFixed(3)}`).join(" · ")}</p>
            <div className="mt-3 flex gap-2">
              <button className="btn secondary" onClick={() => act(model.id, "promote")}>Promote</button>
              <button className="btn secondary" onClick={() => act(model.id, "rollback")}>Roll back</button>
            </div>
          </article>
        ))}
        {!query.data?.length && <p className="text-sm text-mute">No models trained.</p>}
      </div>
    </div>
  );
}
