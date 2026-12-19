"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { when } from "@/lib/format";

type Note = { id: string; level: string; title: string; body: string; read: boolean; created_at: string };

export default function NotificationsPage() {
  const client = useQueryClient();
  const query = useQuery({ queryKey: ["notes"], queryFn: () => api<Note[]>("/api/notifications") });

  async function mark(id: string) {
    await api(`/api/notifications/${id}/read`, { method: "POST" });
    client.invalidateQueries({ queryKey: ["notes"] });
  }

  return (
    <div className="space-y-4">
      <h1 className="text-2xl font-medium">Notifications</h1>
      <div className="space-y-2">
        {(query.data || []).map((note) => (
          <article key={note.id} className="panel flex items-start justify-between gap-3">
            <div>
              <p className="text-xs uppercase tracking-[0.12em] text-mute">{note.level} · {when(note.created_at)}</p>
              <h2 className="mt-1">{note.title}</h2>
              <p className="text-sm text-mute">{note.body}</p>
            </div>
            {!note.read && <button className="btn secondary" onClick={() => mark(note.id)}>Mark read</button>}
          </article>
        ))}
        {!query.data?.length && <p className="text-sm text-mute">No notifications.</p>}
      </div>
    </div>
  );
}
