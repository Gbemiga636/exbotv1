"use client";

import { useEffect, useState } from "react";
import { ExchangeKeys } from "@/components/ExchangeKeys";
import { api } from "@/lib/api";

export default function SettingsPage() {
  const [watchlist, setWatchlist] = useState("BTC/USDT,ETH/USDT,SOL/USDT,BNB/USDT,XRP/USDT");
  const [timeframe, setTimeframe] = useState("1h");
  const [base, setBase] = useState("");
  const [model, setModel] = useState("");
  const [key, setKey] = useState("");
  const [live, setLive] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    api<{ watchlist: string; default_timeframe: string; llm_base_url: string; llm_model: string; llm_configured: boolean; live_trading_enabled: boolean }>("/api/settings").then((settings) => {
      setWatchlist(settings.watchlist);
      setTimeframe(settings.default_timeframe);
      setBase(settings.llm_base_url);
      setModel(settings.llm_model);
      setLive(settings.live_trading_enabled);
      if (settings.llm_configured) setMessage("An LLM key is already stored on the server.");
    }).catch((err) => setError(err.message));
  }, []);

  async function save(event: React.FormEvent) {
    event.preventDefault();
    setError("");
    try {
      await api("/api/settings", {
        method: "PUT",
        body: JSON.stringify({
          watchlist,
          default_timeframe: timeframe,
          llm_base_url: base,
          llm_model: model,
          llm_api_key: key || null,
        }),
      });
      setKey("");
      setMessage("Settings saved. API keys remain on the server.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Save failed");
    }
  }

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-2xl font-medium">Settings</h1>
        <p className="text-sm text-mute">Server live trading is {live ? "enabled" : "disabled"}. That flag is an environment variable, not a browser switch.</p>
      </div>
      <form onSubmit={save} className="panel space-y-3">
        <label className="block text-sm">Watchlist<input className="field mt-1" value={watchlist} onChange={(event) => setWatchlist(event.target.value)} /></label>
        <label className="block text-sm">Default timeframe
          <select className="select mt-1" value={timeframe} onChange={(event) => setTimeframe(event.target.value)}>
            {["1m", "5m", "15m", "1h", "4h", "1d"].map((frame) => <option key={frame}>{frame}</option>)}
          </select>
        </label>
        <label className="block text-sm">LLM base URL<input className="field mt-1" placeholder="https://api.openai.com/v1" value={base} onChange={(event) => setBase(event.target.value)} /></label>
        <label className="block text-sm">LLM model<input className="field mt-1" value={model} onChange={(event) => setModel(event.target.value)} /></label>
        <label className="block text-sm">LLM API key<input className="field mt-1" type="password" value={key} onChange={(event) => setKey(event.target.value)} placeholder="Leave blank to keep the stored key" /></label>
        <button className="btn">Save</button>
      </form>
      {message && <p className="text-sm">{message}</p>}
      {error && <div className="error">{error}</div>}
      <ExchangeKeys />
    </div>
  );
}
