"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { pct, signed, tone } from "@/lib/format";

type Strategy = {
  key: string;
  name: string;
  description: string;
  regimes: string[];
  requires: string[];
  enabled: boolean;
  performance: { trades: number; win_rate: number | null; profit_factor: number | null; net_pnl: number } | null;
};

export default function StrategiesPage() {
  const client = useQueryClient();
  const query = useQuery({ queryKey: ["strategies"], queryFn: () => api<Strategy[]>("/api/strategies") });
  const knowledge = useQuery({
    queryKey: ["research-knowledge"],
    queryFn: () => api<{ items: Array<{ id: string; source: string; status: string; rule: string }>; missing: string[] }>("/api/research/knowledge"),
  });
  const pairs = useQuery({
    queryKey: ["strategy-pairs"],
    queryFn: () => api<{ pairs: Array<{ symbol: string; market: string; strategy: string; why: string }>; note: string }>("/api/strategies/pairs"),
  });

  async function toggle(key: string) {
    await api(`/api/strategies/${key}/toggle`, { method: "POST" });
    client.invalidateQueries({ queryKey: ["strategies"] });
  }

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-2xl font-medium">Strategy laboratory</h1>
        <p className="text-sm text-mute">Crypto starts with time-series momentum and trend following. A later losing backtest can switch one of them off. Forex and options do not send orders from these rules. Gold uses its own 50-day paper rule. Performance is this account&apos;s closed sample, not a promised edge.</p>
      </div>
      {query.error && <div className="error">{(query.error as Error).message}</div>}
      <section className="panel">
        <h2 className="mb-2 text-lg">Pair strategies</h2>
        <p className="mb-3 text-sm text-mute">{pairs.data?.note}</p>
        <div className="table-wrap">
          <table className="table">
            <thead><tr><th>Market</th><th>Pair</th><th>Strategy</th><th>Why</th></tr></thead>
            <tbody>
              {(pairs.data?.pairs || []).map((row) => (
                <tr key={`${row.market}-${row.symbol}`}>
                  <td>{row.market}</td>
                  <td>{row.symbol}</td>
                  <td>{row.strategy}</td>
                  <td className="text-xs text-mute">{row.why}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
      <section className="panel space-y-3">
        <h2 className="text-lg">Research notes</h2>
        <p className="text-sm text-mute">These rules are stored as hypotheses. A named trader, a book, or a high win rate is not proof. Confluence price action stays off the live book until a paper sample exists.</p>
        {(knowledge.data?.items || []).map((item) => (
          <article key={item.id}>
            <p className="text-sm">{item.rule}</p>
            <p className="text-xs uppercase tracking-[0.12em] text-gold">{item.status} · {item.source}</p>
          </article>
        ))}
        {(knowledge.data?.missing || []).map((item) => <p key={item} className="text-xs text-mute">{item}</p>)}
      </section>
      <div className="grid gap-3">
        {(query.data || []).map((strategy) => (
          <article key={strategy.key} className="panel flex flex-col gap-3 md:flex-row md:items-start md:justify-between">
            <div>
              <h2 className="text-lg">{strategy.name}</h2>
              <p className="mt-1 max-w-3xl text-sm leading-6 text-mute">{strategy.description}</p>
              <p className="mt-2 text-xs uppercase tracking-[0.12em] text-gold">{strategy.regimes.join(" · ") || "unspecified"}</p>
              {!!strategy.requires.length && <p className="mt-1 text-xs text-mute">Needs {strategy.requires.join(", ")}</p>}
            </div>
            <div className="min-w-48 text-sm">
              <p>Trades {strategy.performance?.trades ?? 0}</p>
              <p>Win rate {pct(strategy.performance?.win_rate)}</p>
              <p>Profit factor {strategy.performance?.profit_factor == null ? "—" : strategy.performance.profit_factor.toFixed(2)}</p>
              <p className={tone(strategy.performance?.net_pnl)}>Net {signed(strategy.performance?.net_pnl)}</p>
              <button className={`btn mt-3 ${strategy.enabled ? "" : "secondary"}`} onClick={() => toggle(strategy.key)}>
                {strategy.enabled ? "Enabled" : "Disabled"}
              </button>
            </div>
          </article>
        ))}
      </div>
    </div>
  );
}
