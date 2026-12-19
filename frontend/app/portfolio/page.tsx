"use client";

import { useQuery } from "@tanstack/react-query";
import { useDesk } from "@/components/Shell";
import { api } from "@/lib/api";
import { money, signed, tone, when } from "@/lib/format";

export default function PortfolioPage() {
  const { account } = useDesk();
  const ledger = useQuery({
    queryKey: ["ledger", account?.id],
    enabled: Boolean(account?.id),
    queryFn: () => api<Array<{ id: string; type: string; amount: number; balance_after: number; note: string; created_at: string }>>(`/api/portfolio/ledger?account_id=${account?.id}`),
  });
  const positions = useQuery({
    queryKey: ["positions", account?.id],
    enabled: Boolean(account?.id),
    queryFn: () => api<Array<Record<string, number | string | null>>>(`/api/portfolio/positions?account_id=${account?.id}`),
  });

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-2xl font-medium">Portfolio</h1>
        <p className="text-sm text-mute">Cash changes are journaled. Equity marks open positions with the latest public price when one is available.</p>
      </div>
      <div className="grid gap-3 md:grid-cols-3">
        <div className="panel"><div className="text-[11px] uppercase tracking-[0.14em] text-mute">Cash</div><div className="stat-value mt-2">{money(account?.cash)}</div></div>
        <div className="panel"><div className="text-[11px] uppercase tracking-[0.14em] text-mute">Equity</div><div className="stat-value mt-2">{money(account?.equity)}</div></div>
        <div className="panel"><div className="text-[11px] uppercase tracking-[0.14em] text-mute">Environment</div><div className="stat-value mt-2 text-lg capitalize">{account?.environment}</div></div>
      </div>
      <div className="panel overflow-x-auto">
        <h2 className="mb-2 text-sm uppercase tracking-[0.14em] text-mute">Open positions</h2>
        <table className="table">
          <thead><tr><th>Pair</th><th>Side</th><th>Entry</th><th>Mark</th><th>Unrealized</th><th>Stop</th><th>Target</th></tr></thead>
          <tbody>
            {(positions.data || []).map((pos) => (
              <tr key={String(pos.id)}>
                <td>{pos.symbol}</td><td>{pos.side}</td><td>{money(Number(pos.entry_price))}</td><td>{pos.mark == null ? "—" : money(Number(pos.mark))}</td>
                <td className={tone(Number(pos.unrealized_pnl))}>{signed(pos.unrealized_pnl == null ? null : Number(pos.unrealized_pnl))}</td>
                <td>{money(Number(pos.stop_loss))}</td><td>{money(Number(pos.take_profit))}</td>
              </tr>
            ))}
            {!positions.data?.length && <tr><td colSpan={7} className="text-mute">No open positions.</td></tr>}
          </tbody>
        </table>
      </div>
      <div className="panel overflow-x-auto">
        <h2 className="mb-2 text-sm uppercase tracking-[0.14em] text-mute">Ledger</h2>
        {ledger.error && <div className="error">{(ledger.error as Error).message}</div>}
        <table className="table">
          <thead><tr><th>When</th><th>Type</th><th>Amount</th><th>Balance</th><th>Note</th></tr></thead>
          <tbody>
            {(ledger.data || []).map((row) => (
              <tr key={row.id}><td>{when(row.created_at)}</td><td>{row.type}</td><td className={tone(row.amount)}>{signed(row.amount)}</td><td>{money(row.balance_after)}</td><td>{row.note}</td></tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
