"use client";

import { useQuery } from "@tanstack/react-query";
import { ExchangeKeys } from "@/components/ExchangeKeys";
import { api } from "@/lib/api";

type ExchangeState = {
  live_trading_enabled: boolean;
  ccxt: { available: boolean; version?: string; detail?: string };
  venues: Array<{ id: string; demo_host: string; live_host: string; demo_header?: string }>;
};

export default function ExchangesPage() {
  const query = useQuery({ queryKey: ["exchanges"], queryFn: () => api<ExchangeState>("/api/exchanges") });

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-2xl font-medium">Exchanges</h1>
        <p className="text-sm text-mute">Each user stores their own keys. Demo Binance traffic is pinned to testnet.binance.vision. Demo Bybit traffic is pinned to api-demo.bybit.com. OKX demo requests must carry the simulated-trading header. There is no withdrawal call.</p>
      </div>
      <section className="panel text-sm">
        <p>Server live trading: {query.data?.live_trading_enabled ? "enabled" : "disabled"}</p>
        <p>CCXT: {query.data?.ccxt.available ? `available ${query.data.ccxt.version}` : `unavailable ${query.data?.ccxt.detail || ""}`}</p>
        <ul className="mt-2 space-y-1 text-mute">
          {(query.data?.venues || []).map((venue) => <li key={venue.id}>{venue.id} demo {venue.demo_host}{venue.demo_header ? ` (${venue.demo_header})` : ""} · live {venue.live_host}</li>)}
        </ul>
      </section>
      <ExchangeKeys />
    </div>
  );
}
