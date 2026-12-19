"use client";

import { useState } from "react";
import { useDesk } from "@/components/Shell";
import { api } from "@/lib/api";
import { when } from "@/lib/format";

type Report = {
  generated_at: string;
  narrative: string | null;
  llm: { status: string; detail?: string; model?: string };
  risk_notes: string[];
  limits: string[];
  news: Array<{ title: string; source: string; url: string; published_at: string | null }>;
  scanner: { ranked: Array<{ symbol: string; signal?: { strategy: string; side: string; reasons: string[] } }>; errors: Array<{ symbol: string; error: string }> };
  strategy_history: Record<string, { trades: number; net_pnl: number }>;
};

export default function AnalystPage() {
  const { account } = useDesk();
  const [report, setReport] = useState<Report | null>(null);
  const [error, setError] = useState("");
  const [pending, setPending] = useState(false);

  async function generate() {
    if (!account) return;
    setPending(true);
    setError("");
    try {
      setReport(await api<Report>(`/api/analyst/report?account_id=${account.id}&timeframe=1h`, { method: "POST" }));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Report failed");
    } finally {
      setPending(false);
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-medium">AI market analyst</h1>
          <p className="text-sm text-mute">The structured report is built from the desk. An optional model may narrate it and cannot submit an order.</p>
        </div>
        <button className="btn" onClick={generate} disabled={pending}>{pending ? "Writing" : "Generate report"}</button>
      </div>
      {error && <div className="error">{error}</div>}
      {report && (
        <div className="space-y-4">
          <section className="panel space-y-2">
            <p className="text-xs uppercase tracking-[0.14em] text-mute">{when(report.generated_at)} · LLM {report.llm.status}{report.llm.model ? ` · ${report.llm.model}` : ""}</p>
            {report.llm.detail && <p className="text-sm text-mute">{report.llm.detail}</p>}
            <p className="whitespace-pre-wrap text-sm leading-6">{report.narrative || "No narrative was generated. The sections below are the source of record."}</p>
          </section>
          <section className="panel">
            <h2 className="mb-2 text-sm uppercase tracking-[0.14em] text-mute">Risk notes</h2>
            {report.risk_notes.map((note) => <p key={note} className="text-sm">{note}</p>)}
            {report.limits.map((note) => <p key={note} className="text-xs text-mute">{note}</p>)}
          </section>
          <section className="panel">
            <h2 className="mb-2 text-sm uppercase tracking-[0.14em] text-mute">Scanner context</h2>
            {(report.scanner.ranked || []).map((row) => (
              <p key={row.symbol} className="text-sm">{row.symbol} · {row.signal?.strategy} · {row.signal?.side} · {(row.signal?.reasons || []).join(" ")}</p>
            ))}
            {!report.scanner.ranked.length && <p className="text-sm text-mute">No ranked opportunity.</p>}
            {report.scanner.errors.map((item) => <p key={item.symbol} className="text-xs text-down">{item.symbol}: {item.error}</p>)}
          </section>
          <section className="panel">
            <h2 className="mb-2 text-sm uppercase tracking-[0.14em] text-mute">Sources</h2>
            {report.news.map((item) => (
              <p key={item.url} className="text-sm"><a className="hover:text-gold" href={item.url} target="_blank" rel="noreferrer">{item.title}</a> · {item.source} · {when(item.published_at)}</p>
            ))}
            {!report.news.length && <p className="text-sm text-mute">No stored articles. Refresh news before asking for a sourced narrative.</p>}
          </section>
        </div>
      )}
    </div>
  );
}
