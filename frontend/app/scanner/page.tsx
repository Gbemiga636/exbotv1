"use client";

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useDesk } from "@/components/Shell";
import { api } from "@/lib/api";
import { num } from "@/lib/format";

export default function ScannerPage() {
  const { account } = useDesk();
  const [timeframe, setTimeframe] = useState("15m");
  const query = useQuery({
    queryKey: ["scanner", account?.id, timeframe],
    enabled: Boolean(account?.id),
    queryFn: () => api<{ opportunities: Array<Record<string, unknown>>; errors: Array<{ symbol: string; error: string }> }>(`/api/scanner?account_id=${account?.id}&timeframe=${timeframe}`),
  });
  const rows = query.data?.opportunities || [];

  return (
    <div className="space-y-4">
      <div className="flex items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-medium">Scanner</h1>
          <p className="text-sm text-mute">The orchestrator ranks accepted setups and can still return NO TRADE. The score is a ranking aid, not a chance of profit.</p>
        </div>
        <select className="select w-auto" value={timeframe} onChange={(event) => setTimeframe(event.target.value)}>
          {["5m", "15m", "30m", "1h", "4h", "1d", "1w"].map((frame) => <option key={frame}>{frame}</option>)}
        </select>
      </div>
      {query.isFetching && <p className="text-sm text-mute">Scanning closed candles…</p>}
      {query.error && <div className="error">{(query.error as Error).message}</div>}
      <div className="panel overflow-x-auto">
        <table className="table">
          <thead>
            <tr><th>Rank</th><th>Pair</th><th>Decision</th><th>Regime</th><th>Direction</th><th>Strategy</th><th>Entry</th><th>Stop</th><th>Target</th><th>R</th><th>Score</th><th>Why</th></tr>
          </thead>
          <tbody>
            {rows.map((row) => {
              const signal = row.signal as { side?: string; strategy?: string; entry?: number; stop?: number; target?: number; reward_risk?: number; confidence?: number; reasons?: string[] } | null;
              const decision = row.decision as { decision?: string; supporting?: string[]; conflicting?: string[]; probability_note?: string } | undefined;
              const orchestrator = row.orchestrator as { score?: number; reasons?: string[]; conflicts?: string[]; accepted?: boolean } | undefined;
              const structure = row.structure as { trend?: string; fair_value_gap?: { side?: string } | null; order_block?: { side?: string } | null } | undefined;
              const rejections = (row.rejections as { strategy: string; reason: string }[]) || [];
              return (
                <tr key={String(row.symbol)}>
                  <td>{row.rank == null ? "—" : String(row.rank)}</td>
                  <td>{String(row.symbol)}</td>
                  <td>{decision?.decision || "NO TRADE"}</td>
                  <td>{[(row.regime as { primary?: string } | undefined)?.primary, ...(((row.regime as { tags?: string[] } | undefined)?.tags) || [])].filter(Boolean).join(" · ") || "—"}</td>
                  <td>{signal?.side || "abstain"}</td>
                  <td>{signal?.strategy || String(row.strategy || "—")}</td>
                  <td>{num(signal?.entry, 2)}</td>
                  <td>{num(signal?.stop, 2)}</td>
                  <td>{num(signal?.target, 2)}</td>
                  <td>{signal?.reward_risk == null ? "—" : signal.reward_risk.toFixed(2)}</td>
                  <td>{orchestrator?.score == null ? "—" : orchestrator.score.toFixed(2)}</td>
                  <td className="max-w-md text-xs text-mute">
                    {(decision?.supporting || []).join(" ")} {(decision?.conflicting || []).join(" ")} {(orchestrator?.reasons || []).join(" ")}
                    {structure?.trend ? ` Structure ${structure.trend}.` : ""}
                    {structure?.fair_value_gap ? ` Gap ${structure.fair_value_gap.side}.` : ""}
                    {structure?.order_block ? ` Order block ${structure.order_block.side}.` : ""}
                    {!decision && (signal?.reasons || []).join(" ")}
                    {!signal && rejections.slice(0, 2).map((item) => `${item.strategy}: ${item.reason}`).join(" · ")}
                    {!signal && typeof row.why === "string" ? ` ${row.why}` : ""}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {(query.data?.errors || []).length > 0 && (
        <div className="error">{query.data?.errors.map((item) => `${item.symbol}: ${item.error}`).join(" ")}</div>
      )}
    </div>
  );
}
