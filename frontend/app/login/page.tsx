"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { api, setToken } from "@/lib/api";

export default function LoginPage() {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [mode, setMode] = useState<"login" | "register">("register");
  const [error, setError] = useState("");
  const [pending, setPending] = useState(false);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setPending(true);
    setError("");
    try {
      const path = mode === "login" ? "/api/auth/login" : "/api/auth/register";
      const result = await api<{ token: string }>(path, {
        method: "POST",
        body: JSON.stringify({ email, password }),
      });
      setToken(result.token);
      router.replace("/");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to continue");
    } finally {
      setPending(false);
    }
  }

  return (
    <main className="mx-auto flex min-h-screen max-w-xl flex-col justify-center px-6">
      <div className="orb mb-6" />
      <p className="text-xs uppercase tracking-[0.22em] text-gold">EXBOT</p>
      <h1 className="mt-3 text-4xl font-medium tracking-tight">A research desk for crypto, Forex, options, and gold.</h1>
      <p className="mt-4 text-sm leading-6 text-mute">
        Simulated trading is the default. Demo venues stay on their official hosts. Live orders stay off until the server flag and the in-app arming phrase are both present. Nothing here is a promise of profit.
      </p>
      <form onSubmit={submit} className="panel mt-8 space-y-4">
        <div className="flex gap-2">
          <button type="button" className={`btn ${mode === "register" ? "" : "secondary"}`} onClick={() => setMode("register")}>Create desk</button>
          <button type="button" className={`btn ${mode === "login" ? "" : "secondary"}`} onClick={() => setMode("login")}>Sign in</button>
        </div>
        <label className="block text-sm">
          Email
          <input className="field mt-1" value={email} onChange={(event) => setEmail(event.target.value)} type="email" required />
        </label>
        <label className="block text-sm">
          Password
          <input className="field mt-1" value={password} onChange={(event) => setPassword(event.target.value)} type="password" minLength={10} required />
        </label>
        {error && <div className="error">{error}</div>}
        <button className="btn" disabled={pending}>{pending ? "Working" : mode === "login" ? "Enter terminal" : "Open a $1,000 simulated book"}</button>
        <p className="text-xs text-mute">The opening balance can be reset to $100, $500, $1,000, $10,000, $100,000, or any custom amount.</p>
      </form>
    </main>
  );
}
