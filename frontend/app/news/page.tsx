"use client";

import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { when } from "@/lib/format";

type Article = {
  id: string;
  source: string;
  title: string;
  url: string;
  published_at: string | null;
  fetched_at: string;
  sentiment: number;
  sentiment_method: string;
  assets: string[];
  event_tags: string[];
  credibility: string;
};

export default function NewsPage() {
  const client = useQueryClient();
  const [asset, setAsset] = useState("");
  const [note, setNote] = useState("");
  const query = useQuery({
    queryKey: ["news", asset],
    queryFn: () => api<{ articles: Article[] }>(`/api/news${asset ? `?asset=${asset}` : ""}`),
  });

  async function refresh() {
    setNote("");
    try {
      const result = await api<{ added: number; errors: Array<{ source: string; error: string }> }>("/api/news/refresh", { method: "POST" });
      setNote(`Stored ${result.added} new articles. ${result.errors.map((item) => `${item.source}: ${item.error}`).join(" ")}`);
      client.invalidateQueries({ queryKey: ["news"] });
    } catch (err) {
      setNote(err instanceof Error ? err.message : "Refresh failed");
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-medium">News intelligence</h1>
          <p className="text-sm text-mute">Headlines keep their source time. Sentiment is a lexicon score, not permission to trade.</p>
        </div>
        <div className="flex gap-2">
          <select className="select w-auto" value={asset} onChange={(event) => setAsset(event.target.value)}>
            <option value="">All assets</option>
            {["BTC", "ETH", "SOL", "BNB", "XRP"].map((item) => <option key={item}>{item}</option>)}
          </select>
          <button className="btn" onClick={refresh}>Refresh sources</button>
        </div>
      </div>
      {note && <div className="panel text-sm">{note}</div>}
      <div className="space-y-3">
        {(query.data?.articles || []).map((article) => (
          <article key={article.id} className="panel">
            <div className="flex flex-wrap justify-between gap-2 text-xs uppercase tracking-[0.12em] text-mute">
              <span>{article.source} · {article.credibility}</span>
              <span>{when(article.published_at || article.fetched_at)}</span>
            </div>
            <a className="mt-2 block text-lg hover:text-gold" href={article.url} target="_blank" rel="noreferrer">{article.title}</a>
            <p className="mt-2 text-xs text-mute">
              {article.assets.join(", ") || "No mapped asset"} · sentiment {article.sentiment.toFixed(2)} via {article.sentiment_method}
              {article.event_tags.length ? ` · ${article.event_tags.join(", ")}` : ""}
            </p>
          </article>
        ))}
        {!(query.data?.articles || []).length && <p className="text-sm text-mute">No articles stored yet. Refresh sources to pull public feeds.</p>}
      </div>
    </div>
  );
}
