"use client";

import { useQuery } from "@tanstack/react-query";
import { useDesk } from "@/components/Shell";
import { api } from "@/lib/api";
import { money, num, signed, tone, when } from "@/lib/format";

type Trade = {
  id: string;
  symbol: string;
  side: string;
  quantity: number;
  entry: number;
  exit: number | null;
  opened_at: string | null;
  closed_at: string | null;
  gross_pnl: number | null;
  net_pnl: number | null;
  fees: number;
  strategy: string;
  entry_reason: string;
  exit_reason: string;
  regime?: string;
  mfe?: number;
  mae?: number;
  initial_risk: number;
  stop_loss: number;
  take_profit: number;
};

export default function HistoryPage() {
  const { account } = useDesk();
  const query = useQuery({
    queryKey: ["trades", account?.id],
    enabled: Boolean(account?.id),
    queryFn: () => api<Trade[]>(`/api/portfolio/trades?account_id=${account?.id}`),
  });

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-2xl font-medium">Trade history</h1>
        <p className="text-sm text-mute">Closed positions for the selected book, after fees.</p>
      </div>
      {query.error && <div className="error">{(query.error as Error).message}</div>}
      <div className="panel overflow-x-auto">
        <table className="table">
          <thead>
            <tr><th>Pair</th><th>Side</th><th>Qty</th><th>Entry</th><th>Exit</th><th>Opened</th><th>Closed</th><th>Gross</th><th>Net</th><th>Fees</th><th>Strategy</th><th>Regime</th><th>MFE</th><th>MAE</th><th>Entry reason</th><th>Exit reason</th><th>Risk</th><th>Stop</th><th>Target</th></tr>
          </thead>
          <tbody>
            {(query.data || []).map((trade) => (
              <tr key={trade.id}>
                <td>{trade.symbol}</td><td>{trade.side}</td><td>{num(trade.quantity)}</td><td>{num(trade.entry, 2)}</td><td>{num(trade.exit, 2)}</td>
                <td>{when(trade.opened_at)}</td><td>{when(trade.closed_at)}</td>
                <td className={tone(trade.gross_pnl)}>{signed(trade.gross_pnl)}</td>
                <td className={tone(trade.net_pnl)}>{signed(trade.net_pnl)}</td>
                <td>{money(trade.fees)}</td><td>{trade.strategy}</td>
                <td>{trade.regime || "—"}</td><td>{money(trade.mfe)}</td><td>{money(trade.mae)}</td>
                <td className="max-w-xs text-xs">{trade.entry_reason}</td>
                <td className="max-w-xs text-xs">{trade.exit_reason}</td>
                <td>{money(trade.initial_risk)}</td><td>{num(trade.stop_loss, 2)}</td><td>{num(trade.take_profit, 2)}</td>
              </tr>
            ))}
            {!query.data?.length && <tr><td colSpan={19} className="text-mute">No closed trades.</td></tr>}
          </tbody>
        </table>
      </div>
    </div>
  );
}
