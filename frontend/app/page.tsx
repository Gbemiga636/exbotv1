"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { pct, shown, signed, tone, when } from "@/lib/format";
import { ExchangeKeys } from "@/components/ExchangeKeys";
import { useDesk } from "@/components/Shell";

type Overview = {
  account: { environment: string; kill_switch: boolean; trading_locked: boolean; cash: number; missing_marks: string[] };
  total_pnl: number | null;
  total_return: number | null;
  win_rate: number | null;
  loss_rate: number | null;
  profit_factor: number | null;
  max_drawdown: number | null;
  total_trades: number;
  fees_paid: number | null;
  windows: { equity_change_today: number | null; realized_7d: number | null; realized_30d: number | null };
  strategy_history: Record<string, { trades: number; net_pnl: number; win_rate: number | null; profit_factor: number | null }>;
  recent_trades: Array<{ id: string; symbol: string; side: string; net_pnl: number | null; strategy: string; closed_at: string | null }>;
  bot: { running: boolean; last_error: string; last_run_at: string | null };
  notes: string[];
};

type Mode = {
  id: string;
  group: string;
  market: string;
  environment: string;
  label: string;
  credentials_required: boolean;
  can_execute: boolean;
  connected: boolean;
  account_id: string | null;
  cash: number | null;
  equity?: number | null;
  display_currency?: string;
  exchange: string;
  live_authorized: boolean;
  connection: string;
  reason: string;
  bot_running: boolean;
};

type Fx = { rate: number; date: string | null; source: string };

const MARKET_ICON: Record<string, string> = {
  crypto: "fa-coins",
  forex: "fa-money-bill-transfer",
  options: "fa-chart-line",
  gold: "fa-coins",
  xauusd: "fa-coins",
};

const ENV_ICON: Record<string, string> = {
  simulated: "fa-flask",
  demo: "fa-vial",
  live: "fa-bolt",
};

export default function OverviewPage() {
  const { account, refresh, setAccountId } = useDesk();
  const client = useQueryClient();
  const [pending, setPending] = useState("");
  const [actionError, setActionError] = useState("");
  const [phrase, setPhrase] = useState("");
  const [ack, setAck] = useState(false);
  const [modeId, setModeId] = useState("crypto_simulated");
  const [connectOpen, setConnectOpen] = useState(false);
  const [clock, setClock] = useState("");
  const [timeframe, setTimeframe] = useState("15m");
  const [intervalSeconds, setIntervalSeconds] = useState("60");
  const [risk, setRisk] = useState("0.5");
  const [dailyLoss, setDailyLoss] = useState("2");
  const [maxPositions, setMaxPositions] = useState("3");
  const [lotSize, setLotSize] = useState("1000");
  const [amount, setAmount] = useState("");
  const [currency, setCurrency] = useState<"USD" | "NGN">("USD");
  const query = useQuery({
    queryKey: ["overview", account?.id],
    enabled: Boolean(account?.id),
    queryFn: () => api<Overview>(`/api/portfolio/overview?account_id=${account?.id}`),
    refetchInterval: 20000,
  });
  const health = useQuery({ queryKey: ["health"], queryFn: () => api<Record<string, string | boolean>>("/api/health"), refetchInterval: 15000 });
  const markets = useQuery({ queryKey: ["markets"], queryFn: () => api<{ markets: Record<string, Array<{ id: string; name: string; environment: string; cash: number; equity: number | null }>>; notes: string[] }>("/api/markets/summary") });
  const pairs = useQuery({
    queryKey: ["strategy-pairs", selectedMarket(modeId)],
    queryFn: () => api<{ pairs: Array<{ symbol: string; market: string; strategy: string; why: string }>; note: string }>(`/api/strategies/pairs?market=${selectedMarket(modeId)}`),
  });
  const bot = useQuery({
    queryKey: ["bot", account?.id],
    queryFn: () => api<{ running: boolean; paused?: boolean; state?: string; started_at?: string | null; account_id?: string; last_run_at?: string | null; last_error?: string; last_summary?: string; running_count?: number }>(account?.id ? `/api/bot/status?account_id=${account.id}` : "/api/bot/status"),
    refetchInterval: 15000,
  });
  const modes = useQuery({
    queryKey: ["modes"],
    queryFn: () => api<{ modes: Mode[]; live_trading_enabled: boolean }>("/api/modes"),
    refetchInterval: 15000,
  });
  const positions = useQuery({
    queryKey: ["positions", account?.id],
    enabled: Boolean(account?.id),
    queryFn: () => api<Array<{ id: string; symbol: string }>>(`/api/portfolio/positions?account_id=${account?.id}`),
    refetchInterval: 15000,
  });
  const fx = useQuery({
    queryKey: ["fx-usd-ngn"],
    queryFn: () => api<Fx>("/api/fx/usd-ngn"),
  });
  const news = useQuery({
    queryKey: ["news"],
    queryFn: () => api<{ articles: Array<{ id: string; source: string; title: string; url: string; published_at: string | null; sentiment: number }> }>("/api/news"),
    refetchInterval: 60000,
  });
  const selected = modes.data?.modes.find((item) => item.id === modeId) || modes.data?.modes[0];
  const display = currency;
  const rate = fx.data?.rate;

  useEffect(() => {
    const tick = () => setClock(new Date().toISOString().replace("T", " ").slice(0, 19) + " UTC");
    tick();
    const timer = window.setInterval(tick, 1000);
    return () => window.clearInterval(timer);
  }, []);

  useEffect(() => {
    if (selected?.account_id) setAccountId(selected.account_id);
  }, [selected?.account_id, setAccountId]);

  useEffect(() => {
    const next = account?.display_currency === "NGN" ? "NGN" : "USD";
    setCurrency(next);
    const value = account?.equity;
    if (value == null) return;
    setAmount(next === "NGN" && rate ? String(Math.round(value * rate)) : String(value));
  }, [account?.id, account?.display_currency, account?.equity, rate]);

  const data = query.data;
  const summary = readSummary(bot.data?.last_summary);
  const equity = account?.equity ?? selected?.equity ?? null;

  async function armLive() {
    if (!account) return;
    setPending("arm");
    setActionError("");
    try {
      await api("/api/risk", {
        method: "PUT",
        body: JSON.stringify({
          account_id: account.id,
          risk_per_trade: 0.005,
          max_position_pct: 0.1,
          max_daily_loss_pct: 0.02,
          max_drawdown_pct: 0.1,
          max_open_positions: 3,
          max_leverage: 1,
          max_portfolio_exposure: 0.5,
          max_correlated_exposure: 0.35,
          min_reward_risk: 1.3,
        }),
      });
      await api("/api/risk/live/arm", {
        method: "POST",
        body: JSON.stringify({ account_id: account.id, confirmation: phrase, acknowledge_risk: ack }),
      });
      refresh();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Live trading was not armed");
    } finally {
      setPending("");
    }
  }

  async function saveBalance() {
    if (!account || account.environment !== "simulated") return;
    setPending("balance");
    setActionError("");
    try {
      await api(`/api/accounts/${account.id}/simulated-balance`, {
        method: "POST",
        body: JSON.stringify({ amount: Number(amount), currency }),
      });
      await client.invalidateQueries({ queryKey: ["accounts"] });
      await client.invalidateQueries({ queryKey: ["modes"] });
      await client.invalidateQueries({ queryKey: ["overview"] });
      await client.invalidateQueries({ queryKey: ["markets"] });
      refresh();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "The simulated balance was not changed");
    } finally {
      setPending("");
    }
  }

  async function chooseCurrency(next: "USD" | "NGN") {
    setCurrency(next);
    if (!account || account.environment !== "simulated") return;
    setActionError("");
    try {
      await api(`/api/accounts/${account.id}/display-currency`, { method: "POST", body: JSON.stringify({ currency: next }) });
      refresh();
      await client.invalidateQueries({ queryKey: ["modes"] });
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "The display currency was not changed");
    }
  }

  async function saveDeskSettings() {
    if (!account) return;
    setPending("settings");
    setActionError("");
    try {
      const wide = ["forex", "gold"].includes(account.market || selected?.market || "");
      await api("/api/risk", {
        method: "PUT",
        body: JSON.stringify({
          account_id: account.id,
          risk_per_trade: Number(risk) / 100,
          max_position_pct: wide ? 1 : 0.1,
          max_daily_loss_pct: Number(dailyLoss) / 100,
          max_drawdown_pct: 0.1,
          max_open_positions: Number(maxPositions),
          max_leverage: 1,
          max_portfolio_exposure: wide ? 1 : 0.5,
          max_correlated_exposure: 0.35,
          min_reward_risk: 1.3,
          forex_lot_units: Number(lotSize),
        }),
      });
      await client.invalidateQueries({ queryKey: ["bot"] });
      await client.invalidateQueries({ queryKey: ["overview"] });
      refresh();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "The settings were not saved");
      throw err;
    } finally {
      setPending("");
    }
  }

  async function setBot(action: "start" | "pause" | "resume" | "stop" | "flatten") {
    if (!account && action !== "stop") return;
    setPending(action);
    setActionError("");
    try {
      if (action === "start" && account) {
        await saveDeskSettings();
        await api("/api/bot/start", { method: "POST", body: JSON.stringify({ account_id: account.id, timeframe, interval_seconds: Number(intervalSeconds) }) });
      } else if (action === "pause" && account) {
        await api(`/api/bot/pause?account_id=${account.id}`, { method: "POST" });
      } else if (action === "resume" && account) {
        await api(`/api/bot/resume?account_id=${account.id}`, { method: "POST" });
      } else if (action === "stop" && account) {
        await api(`/api/bot/stop?account_id=${account.id}`, { method: "POST" });
      } else if (action === "flatten" && account) {
        await api(`/api/risk/flatten?account_id=${account.id}`, { method: "POST" });
      }
      await client.invalidateQueries({ queryKey: ["bot"] });
      await client.invalidateQueries({ queryKey: ["overview"] });
      await client.invalidateQueries({ queryKey: ["modes"] });
      await client.invalidateQueries({ queryKey: ["positions"] });
      refresh();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "The bot did not change state");
    } finally {
      setPending("");
    }
  }

  return (
    <div className="desk space-y-4">
      <section className="desk-hero">
        <div>
          <p className="eyebrow"><i className="fa-solid fa-gauge-high" aria-hidden="true" /> Trading desk</p>
          <h1>Overview</h1>
          <p className="lede">Each book can run its own bot at the same time. Simulated, testnet, and real balances stay separate, and every figure comes from that book&apos;s ledger.</p>
        </div>
        <div className="hero-equity">
          <span>Equity</span>
          <strong>{shown(equity, display, rate)}</strong>
          <small>{selected?.label || "No book"}{display === "NGN" && rate ? ` · 1 USD = ${rate.toLocaleString("en-NG")} NGN` : ""}</small>
        </div>
      </section>

      <section className="status-row">
        <Status icon="fa-database" label="Database" value={String(health.data?.database || "…")} ok={health.data?.database === "ok"} />
        <Status icon="fa-tower-broadcast" label="Stream" value={String(health.data?.market_stream || "…")} ok={health.data?.market_stream === "connected"} />
        <Status icon="fa-robot" label="Bots" value={bot.data?.running_count ? `${bot.data.running_count} running` : bot.data?.state || "stopped"} ok={Boolean(bot.data?.running_count || bot.data?.running)} />
        <Status icon="fa-clock" label="Clock" value={clock || "…"} />
      </section>

      {["Crypto", "Forex", "Options", "XAUUSD"].map((group) => (
        <section key={group} className="space-y-2">
          <h2 className="section-label"><i className={`fa-solid ${MARKET_ICON[group.toLowerCase()]}`} aria-hidden="true" /> {group}</h2>
          <div className="mode-grid">
            {(modes.data?.modes || []).filter((item) => item.group === group).map((item) => (
              <button key={item.id} className={`mode-card ${modeId === item.id ? "active" : ""}`} onClick={() => {
                setModeId(item.id);
                setConnectOpen(item.market === "crypto" && (item.environment === "demo" || item.environment === "live"));
              }}>
                <span className="mode-top">
                  <i className={`fa-solid ${ENV_ICON[item.environment] || "fa-circle"}`} aria-hidden="true" />
                  <strong>{item.label}</strong>
                </span>
                <span className="mode-cash">{item.equity == null ? "—" : shown(item.equity, item.display_currency === "NGN" ? "NGN" : display, rate)}</span>
                <small>{item.connection.replace("_", " ")}</small>
                <small>{item.bot_running ? "Bot running" : item.credentials_required ? "Key required" : "Ready"}</small>
              </button>
            ))}
          </div>
        </section>
      ))}

      {selected && (
        <section className="panel desk-panel space-y-4">
          <div className="panel-head">
            <div>
              <h2 className="section-label">{selected.group} · {selected.label}</h2>
              <p className="text-sm text-mute">{selected.reason || "This mode uses its own book. Balances are not shared with the other modes."}</p>
            </div>
            <div className="text-right">
              <div className="eyebrow">Equity</div>
              <div className="stat-value">{selected.equity == null ? "—" : shown(selected.equity, display, rate)}</div>
              <div className="text-xs text-mute">Cash {selected.cash == null ? "—" : shown(selected.cash, display, rate)}. A short credits sale proceeds to cash. Equity is the account value.</div>
            </div>
          </div>

          {selected.environment === "simulated" && account?.environment === "simulated" && (
            <div className="balance-editor">
              <div>
                <h3><i className="fa-solid fa-wallet" aria-hidden="true" /> Simulated equity</h3>
                <p>Set the paper balance for this book. The trading ledger stays in dollars. Naira uses the Frankfurter USD/NGN reference rate{fx.data?.date ? ` for ${fx.data.date}` : ""}.</p>
              </div>
              <div className="currency-toggle" role="group" aria-label="Display currency">
                <button type="button" className={currency === "USD" ? "active" : ""} onClick={() => chooseCurrency("USD")}>USD</button>
                <button type="button" className={currency === "NGN" ? "active" : ""} onClick={() => chooseCurrency("NGN")}>NGN</button>
              </div>
              <label className="text-sm">Amount
                <input className="field mt-1" inputMode="decimal" value={amount} onChange={(event) => setAmount(event.target.value)} />
              </label>
              <button className="btn" disabled={pending !== "" || !amount} onClick={saveBalance}>
                <i className="fa-solid fa-check" aria-hidden="true" /> {pending === "balance" ? "Saving" : "Set balance"}
              </button>
              {currency === "NGN" && rate && Number(amount) > 0 && (
                <p className="text-xs text-mute">About {shown(Number(amount) / rate, "USD")} in the dollar ledger.</p>
              )}
            </div>
          )}

          <div className="grid gap-3 md:grid-cols-5">
            <label className="text-sm">Timeframe
              <select className="select mt-1" value={timeframe} onChange={(event) => setTimeframe(event.target.value)}>
                {["5m", "15m", "1h", "4h", "1d"].map((item) => <option key={item}>{item}</option>)}
              </select>
            </label>
            <label className="text-sm">Cycle seconds<input className="field mt-1" value={intervalSeconds} onChange={(event) => setIntervalSeconds(event.target.value)} /></label>
            <label className="text-sm">Risk per trade %<input className="field mt-1" value={risk} onChange={(event) => setRisk(event.target.value)} /></label>
            <label className="text-sm">Daily loss %<input className="field mt-1" value={dailyLoss} onChange={(event) => setDailyLoss(event.target.value)} /></label>
            <label className="text-sm">Max positions<input className="field mt-1" value={maxPositions} onChange={(event) => setMaxPositions(event.target.value)} /></label>
            <label className="text-sm">Forex lot units<input className="field mt-1" value={lotSize} onChange={(event) => setLotSize(event.target.value)} /></label>
          </div>
          <button className="btn secondary w-fit" disabled={!account || pending !== ""} onClick={saveDeskSettings}>{pending === "settings" ? "Saving" : "Save settings"}</button>
          <p className="text-xs text-mute">Save settings updates lot size and max positions on the running book. The bot does not need a restart. Forex paper uses the daily ECB rate, so those prices can stay unchanged until the next reference print. A new pair is skipped when open positions already use the book.</p>
          <p className="text-sm text-mute">Open positions {(positions.data || []).length}. Last cycle {when(bot.data?.last_run_at)}. {summary}</p>
          {bot.data?.last_error && <div className="error">{bot.data.last_error}</div>}
          <div className="desk-controls">
            <button className="btn" disabled={(!selected.can_execute && selected.environment !== "simulated") || pending !== ""} onClick={() => setBot("start")}><i className="fa-solid fa-play" aria-hidden="true" /> {pending === "start" ? "Starting" : "Start bot"}</button>
            <button className="btn" disabled={pending !== ""} onClick={async () => {
              setPending("start-all");
              setActionError("");
              try {
                await api("/api/bot/start-all", { method: "POST" });
                await client.invalidateQueries({ queryKey: ["bot"] });
                await client.invalidateQueries({ queryKey: ["modes"] });
                refresh();
              } catch (err) {
                setActionError(err instanceof Error ? err.message : "The paper bots did not start");
              } finally {
                setPending("");
              }
            }}><i className="fa-solid fa-play" aria-hidden="true" /> {pending === "start-all" ? "Starting all" : "Start all paper bots"}</button>
            <button className="btn secondary" disabled={!bot.data?.running || Boolean(bot.data?.paused) || pending !== ""} onClick={() => setBot("pause")}><i className="fa-solid fa-pause" aria-hidden="true" /> Pause</button>
            <button className="btn secondary" disabled={!bot.data?.paused || pending !== ""} onClick={() => setBot("resume")}><i className="fa-solid fa-forward" aria-hidden="true" /> Resume</button>
            <button className="btn secondary" disabled={pending !== ""} onClick={() => setBot("stop")}><i className="fa-solid fa-stop" aria-hidden="true" /> Stop</button>
            <button className="btn danger" disabled={!account || pending !== ""} onClick={() => setBot("flatten")}><i className="fa-solid fa-triangle-exclamation" aria-hidden="true" /> Emergency close</button>
          </div>
        </section>
      )}

      {(selected?.environment === "demo" || selected?.environment === "live") && selected.market === "crypto" && (
        <section className="panel flex flex-wrap items-center justify-between gap-3">
          <p className="text-sm text-mute">{selected.connection === "connected" ? `Connected to ${selected.exchange || "the saved exchange"}.` : "Connect Binance, Bybit, or OKX before this mode can start."}</p>
          <button className="btn secondary" onClick={() => setConnectOpen(true)}>
            <i className="fa-solid fa-key" aria-hidden="true" /> {selected.connection === "connected" ? "Change keys" : "Connect exchange"}
          </button>
        </section>
      )}
      {(selected?.environment === "demo" || selected?.environment === "live") && selected.market === "crypto" && (
        <ExchangeKeys
          environment={selected.environment === "live" ? "live" : "demo"}
          open={connectOpen}
          onClose={() => setConnectOpen(false)}
        />
      )}
      {account?.environment === "live" && (
        <section className="panel space-y-3">
          <h2 className="section-label"><i className="fa-solid fa-bolt" aria-hidden="true" /> Live trading</h2>
          <p className="text-sm leading-6 text-mute">
            {account.live_authorized
              ? "This live book is armed. Start bot can send real spot orders on the saved exchange. The risk limits still apply."
              : "Connect the real exchange, then type the phrase and confirm. Start stays locked until this book is armed."}
          </p>
          <p className="text-sm leading-6 text-mute">Real withdrawals stay on Binance, Bybit, or OKX. This site can show the balance and trade, and it has no button that sends coins off the exchange.</p>
          {!account.live_authorized && (
            <>
              <input className="field" placeholder="ENABLE LIVE TRADING" value={phrase} onChange={(event) => setPhrase(event.target.value)} autoComplete="off" />
              <label className="flex items-center gap-2 text-sm">
                <input type="checkbox" checked={ack} onChange={(event) => setAck(event.target.checked)} />
                I understand this can lose real money.
              </label>
              <button className="btn" disabled={pending !== ""} onClick={armLive}>{pending === "arm" ? "Arming" : "Arm live trading"}</button>
            </>
          )}
        </section>
      )}
      {actionError && <div className="error">{actionError}</div>}
      {query.error && <div className="error">{(query.error as Error).message}</div>}
      {fx.error && display === "NGN" && <div className="error">Naira display needs the USD/NGN rate. {(fx.error as Error).message}</div>}

      <section className="grid gap-3 md:grid-cols-4">
        {["crypto", "forex", "options", "gold"].map((market) => {
          const books = markets.data?.markets?.[market] || [];
          const book = books.find((item) => item.environment === "simulated") || books[0];
          return (
            <Link key={market} href={market === "gold" ? "/gold" : `/${market}`} className="panel market-tile">
              <div className="eyebrow"><i className={`fa-solid ${MARKET_ICON[market]}`} aria-hidden="true" /> {market === "gold" ? "XAUUSD" : market}</div>
              <div className="stat-value mt-2">{book ? shown(book.equity, display, rate) : "—"}</div>
              <p className="mt-2 text-xs text-mute">{book ? book.name : "No book"}</p>
            </Link>
          );
        })}
      </section>
      {(markets.data?.notes || []).length > 0 && (
        <section className="panel space-y-1">
          {markets.data?.notes.map((note) => <p key={note} className="text-xs leading-5 text-mute">{note}</p>)}
        </section>
      )}
      <section className="panel">
        <h2 className="section-label mb-3"><i className="fa-solid fa-layer-group" aria-hidden="true" /> Pair strategies</h2>
        <p className="mb-3 text-xs text-mute">{pairs.data?.note || "Each pair has a watch rule. None of these notes is a promised edge."}</p>
        <div className="table-wrap">
          <table className="table">
            <thead><tr><th>Pair</th><th>Strategy</th><th>Why</th></tr></thead>
            <tbody>
              {(pairs.data?.pairs || []).map((row) => (
                <tr key={`${row.market}-${row.symbol}`}>
                  <td>{row.symbol}</td>
                  <td>{row.strategy}</td>
                  <td className="text-xs text-mute">{row.why}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section className="panel space-y-2">
        <h2 className="section-label"><i className="fa-solid fa-newspaper" aria-hidden="true" /> News watch</h2>
        <p className="text-xs text-mute">Public headlines are refreshed while the API is running. A fresh hack, delisting, or outage headline can keep the bot from opening a new trade. Sentiment is not a buy signal.</p>
        {(news.data?.articles || []).slice(0, 4).map((article) => (
          <a key={article.id} className="block text-sm hover:text-gold" href={article.url} target="_blank" rel="noreferrer">
            {article.source}: {article.title}
          </a>
        ))}
        {!(news.data?.articles || []).length && <p className="text-sm text-mute">No headlines stored yet. The news loop fills this after the first refresh.</p>}
      </section>
      <section className="stat-grid">
        <Stat icon="fa-sack-dollar" label="Net P&L" value={signed(data?.total_pnl, display, rate)} className={tone(data?.total_pnl)} />
        <Stat icon="fa-percent" label="Total return" value={pct(data?.total_return)} className={tone(data?.total_return)} />
        <Stat icon="fa-calendar-day" label="Today" value={signed(data?.windows.equity_change_today, display, rate)} className={tone(data?.windows.equity_change_today)} />
        <Stat icon="fa-wallet" label="Cash" value={shown(data?.account.cash, display, rate)} />
        <Stat icon="fa-calendar-week" label="7-day realized" value={signed(data?.windows.realized_7d, display, rate)} className={tone(data?.windows.realized_7d)} />
        <Stat icon="fa-calendar" label="30-day realized" value={signed(data?.windows.realized_30d, display, rate)} className={tone(data?.windows.realized_30d)} />
        <Stat icon="fa-arrow-trend-up" label="Win rate" value={pct(data?.win_rate)} />
        <Stat icon="fa-arrow-trend-down" label="Loss rate" value={pct(data?.loss_rate)} />
        <Stat icon="fa-scale-balanced" label="Profit factor" value={data?.profit_factor == null ? "—" : data.profit_factor.toFixed(2)} />
        <Stat icon="fa-arrow-down-wide-short" label="Max drawdown" value={pct(data?.max_drawdown)} />
        <Stat icon="fa-receipt" label="Closed trades" value={String(data?.total_trades ?? "—")} />
        <Stat icon="fa-coins" label="Fees" value={shown(data?.fees_paid, display, rate)} />
      </section>

      <section className="grid gap-4 lg:grid-cols-3">
        <div className="panel lg:col-span-2">
          <h2 className="section-label mb-3"><i className="fa-solid fa-clock-rotate-left" aria-hidden="true" /> Recent closes</h2>
          <div className="table-wrap">
            <table className="table">
              <thead><tr><th>Pair</th><th>Side</th><th>Strategy</th><th className="num">Net</th><th>Closed</th></tr></thead>
              <tbody>
                {(data?.recent_trades || []).map((trade) => (
                  <tr key={trade.id}>
                    <td>{trade.symbol}</td>
                    <td className={trade.side === "buy" ? "text-up" : "text-down"}>{trade.side}</td>
                    <td>{trade.strategy}</td>
                    <td className={`num ${tone(trade.net_pnl)}`}>{signed(trade.net_pnl, display, rate)}</td>
                    <td>{when(trade.closed_at)}</td>
                  </tr>
                ))}
                {!(data?.recent_trades || []).length && <tr><td colSpan={5} className="text-mute">No closed trades.</td></tr>}
              </tbody>
            </table>
          </div>
        </div>
        <div className="panel space-y-3">
          <h2 className="section-label"><i className="fa-solid fa-heart-pulse" aria-hidden="true" /> Desk status</h2>
          <p className="text-sm">Bot {data?.bot.running ? "running" : "stopped"}</p>
          <p className="text-sm text-mute">Last cycle {when(data?.bot.last_run_at)}</p>
          {data?.bot.last_error && <div className="error">{data.bot.last_error}</div>}
          <p className="text-sm">Database {String(health.data?.database || "…")}</p>
          <p className="text-sm">Redis {String(health.data?.redis || "…")}</p>
          <p className="text-sm">Market stream {String(health.data?.market_stream || "…")}</p>
          <p className="text-sm">Live trading {health.data?.live_trading_enabled ? "armed on server" : "disabled on server"}</p>
          {!!data?.account.missing_marks.length && <div className="error">Mark unavailable for {data.account.missing_marks.join(", ")}. Equity is incomplete.</div>}
          {(data?.notes || []).map((note) => <p key={note} className="text-xs leading-5 text-mute">{note}</p>)}
        </div>
      </section>
      <section className="panel">
        <h2 className="section-label mb-3"><i className="fa-solid fa-layer-group" aria-hidden="true" /> Strategy record on this book</h2>
        <div className="table-wrap">
          <table className="table">
            <thead><tr><th>Strategy</th><th className="num">Trades</th><th className="num">Win rate</th><th className="num">Profit factor</th><th className="num">Net</th></tr></thead>
            <tbody>
              {Object.entries(data?.strategy_history || {}).map(([key, stats]) => (
                <tr key={key}>
                  <td>{key}</td>
                  <td className="num">{stats.trades}</td>
                  <td className="num">{pct(stats.win_rate)}</td>
                  <td className="num">{stats.profit_factor == null ? "—" : stats.profit_factor.toFixed(2)}</td>
                  <td className={`num ${tone(stats.net_pnl)}`}>{signed(stats.net_pnl, display, rate)}</td>
                </tr>
              ))}
              {!Object.keys(data?.strategy_history || {}).length && <tr><td colSpan={5} className="text-mute">No validated sample yet.</td></tr>}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}

function selectedMarket(modeId: string): string {
  if (modeId.startsWith("forex")) return "forex";
  if (modeId.startsWith("options")) return "options";
  if (modeId.startsWith("gold")) return "gold";
  return "crypto";
}

function readSummary(raw: string | undefined): string {
  if (!raw) return "";
  try {
    const parsed = JSON.parse(raw) as { notes?: string[]; placed?: { symbol?: string; status?: string } | null };
    const placed = parsed.placed?.symbol ? `Last order ${parsed.placed.symbol} ${parsed.placed.status || ""}. ` : "";
    return placed + (parsed.notes || []).slice(0, 6).join(" ");
  } catch {
    return raw;
  }
}

function Status({ icon, label, value, ok }: { icon: string; label: string; value: string; ok?: boolean }) {
  return (
    <div className="status-chip">
      <i className={`fa-solid ${icon}`} aria-hidden="true" />
      <span>{label}</span>
      <strong className={ok ? "text-up" : ""}>{value}</strong>
    </div>
  );
}

function Stat({ icon, label, value, className = "" }: { icon: string; label: string; value: string; className?: string }) {
  return (
    <div className="panel stat-tile">
      <div className="eyebrow"><i className={`fa-solid ${icon}`} aria-hidden="true" /> {label}</div>
      <div className={`stat-value mt-2 ${className}`}>{value}</div>
    </div>
  );
}
