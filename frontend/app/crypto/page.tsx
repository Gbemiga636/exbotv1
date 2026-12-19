"use client";

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { money } from "@/lib/format";

export default function CryptoPage() {
  const markets = useQuery({
    queryKey: ["markets"],
    queryFn: () => api<{ markets: Record<string, Array<{ id: string; name: string; environment: string; exchange: string; cash: number; equity: number | null }>> }>("/api/markets/summary"),
  });
  const books = markets.data?.markets.crypto || [];

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-2xl font-medium">Crypto</h1>
        <p className="text-sm text-mute">Spot only. Binance, Bybit, and OKX stay on the existing exchange screen. Futures and swaps are rejected.</p>
      </div>
      <section className="panel flex flex-wrap gap-2 text-sm">
        <Link className="btn" href="/terminal">Terminal</Link>
        <Link className="btn secondary" href="/scanner">Scanner</Link>
        <Link className="btn secondary" href="/strategies">Strategies</Link>
        <Link className="btn secondary" href="/exchanges">Exchanges</Link>
      </section>
      <section className="panel">
        <h2 className="mb-3 text-sm uppercase tracking-[0.14em] text-mute">Crypto books</h2>
        {books.map((book) => (
          <p key={book.id} className="text-sm">{book.name} · {book.environment}{book.exchange ? ` · ${book.exchange}` : ""} · {money(book.equity ?? book.cash)}</p>
        ))}
        {!books.length && <p className="text-sm text-mute">No crypto book yet.</p>}
      </section>
      <section className="panel space-y-2 text-sm text-mute">
        <p>Funding rates stay research context and are not used to send a spot order.</p>
        <p>The scanner can abstain. A quiet book is a valid result.</p>
      </section>
    </div>
  );
}
