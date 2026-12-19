"use client";

import { useEffect, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { useDesk } from "@/components/Shell";

type Credential = {
  exchange: string;
  environment: string;
  api_key_masked: string;
  last_test_status: string;
  last_test_message: string;
};

type TestResult = {
  ok: boolean;
  trade_ready?: boolean;
  message: string;
  checks?: string[];
  quote_cash?: number;
  balances?: Array<{ asset: string; free: number; locked: number }>;
};

type UseResult = {
  account_id: string;
  cash: number;
  balances: Array<{ asset: string; free: number; locked: number }>;
  message: string;
  note: string;
  orders_enabled: boolean;
  live_authorized: boolean;
  environment: string;
};

const GUIDES: Record<string, { title: string; steps: string[] }> = {
  "binance-demo": {
    title: "Binance testnet",
    steps: [
      "Open https://testnet.binance.vision and sign in with GitHub.",
      "Generate an HMAC key, then copy the API key and the secret.",
      "A testnet key only works on the testnet. A key from the main Binance site will fail here.",
    ],
  },
  "binance-live": {
    title: "Binance real",
    steps: [
      "Sign in at https://www.binance.com and open API Management.",
      "Create a system-generated key.",
      "Turn on Spot & Margin Trading. Leave Enable Withdrawals off.",
      "Restrict the key to your server IP if Binance asks for an IP.",
      "Copy the API key and the secret. Binance shows the secret once.",
    ],
  },
  "bybit-demo": {
    title: "Bybit testnet",
    steps: [
      "Open https://testnet.bybit.com and sign in. Create the key on the testnet site.",
      "Give the key read and write access, and enable Spot Trade.",
      "Leave Wallet Withdraw off. Copy the API key and the secret.",
    ],
  },
  "bybit-live": {
    title: "Bybit real",
    steps: [
      "Sign in at https://www.bybit.com and open API Management.",
      "Create a system-generated key with Read-Write access.",
      "Enable Spot Trade. Leave Wallet Withdraw off.",
      "Bind the key to your server IP if you can, then copy the API key and the secret.",
    ],
  },
  "okx-demo": {
    title: "OKX demo",
    steps: [
      "Sign in at https://www.okx.com and open the API page.",
      "Create a demo trading API key with Trade permission.",
      "Leave Withdraw off. Copy the API key, the secret, and the passphrase.",
    ],
  },
  "okx-live": {
    title: "OKX real",
    steps: [
      "Sign in at https://www.okx.com and open the API page.",
      "Create a key with Trade permission. Leave Withdraw off.",
      "Copy the API key, the secret, and the passphrase. The passphrase is required.",
    ],
  },
};

export function ExchangeKeys({
  environment,
  open,
  onClose,
}: {
  environment?: "demo" | "live";
  open?: boolean;
  onClose?: () => void;
}) {
  const desk = useDesk();
  const queryClient = useQueryClient();
  const query = useQuery({ queryKey: ["exchanges"], queryFn: () => api<{ credentials: Credential[]; live_trading_enabled: boolean }>("/api/exchanges") });
  const [form, setForm] = useState({ exchange: "binance", environment: environment || "demo", api_key: "", api_secret: "", passphrase: "" });
  const [checks, setChecks] = useState<string[]>([]);
  const [result, setResult] = useState<UseResult | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const modal = open !== undefined;
  const guide = GUIDES[`${form.exchange}-${form.environment}`];

  useEffect(() => {
    if (environment) setForm((current) => ({ ...current, environment }));
  }, [environment]);

  async function connect(event?: React.FormEvent) {
    event?.preventDefault();
    setError("");
    setChecks([]);
    setBusy(true);
    try {
      if (!form.api_key.trim() || !form.api_secret.trim()) {
        throw new Error("Enter the API key and secret for this exchange.");
      }
      if (form.exchange === "okx" && !form.passphrase.trim()) {
        throw new Error("OKX requires the passphrase from the API page.");
      }
      const tested = await api<TestResult>("/api/exchanges/test", {
        method: "POST",
        body: JSON.stringify(form),
      });
      setChecks(tested.checks || []);
      if (!tested.ok || tested.trade_ready === false) {
        throw new Error(tested.message || "The permission check failed. The key was not stored.");
      }
      await api("/api/exchanges/credentials", { method: "PUT", body: JSON.stringify(form) });
      setForm((current) => ({ ...current, api_key: "", api_secret: "", passphrase: "" }));
      const response = await api<UseResult>("/api/exchanges/use", {
        method: "POST",
        body: JSON.stringify({ exchange: form.exchange, environment: form.environment }),
      });
      setResult(response);
      desk.setAccountId(response.account_id);
      await desk.refresh();
      queryClient.invalidateQueries({ queryKey: ["exchanges"] });
      queryClient.invalidateQueries({ queryKey: ["modes"] });
      queryClient.invalidateQueries({ queryKey: ["accounts"] });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Connection failed");
    } finally {
      setBusy(false);
    }
  }

  const body = (
    <section className={modal ? "modal-card space-y-3" : "panel space-y-3"}>
      <div className="flex items-start justify-between gap-3">
        <div>
          <h2 className="text-lg font-medium">{modal ? "Connect an exchange" : "Your exchange"}</h2>
          <p className="text-sm text-mute">Choose Binance, Bybit, or OKX. The key is tested before it is stored, encrypted on the server, and kept on your user only.</p>
        </div>
        {modal && <button type="button" className="btn secondary" onClick={onClose}>Close</button>}
      </div>
      <div className="flex flex-wrap gap-2">
        {(["binance", "bybit", "okx"] as const).map((venue) => (
          <button
            key={venue}
            type="button"
            className={`btn ${form.exchange === venue ? "" : "secondary"}`}
            onClick={() => setForm({ ...form, exchange: venue })}
          >
            {venue === "okx" ? "OKX" : venue === "bybit" ? "Bybit" : "Binance"}
          </button>
        ))}
      </div>
      {guide && (
        <div className="text-sm">
          <p className="font-medium">{guide.title}</p>
          <ol className="mt-2 list-decimal space-y-1 pl-5 text-mute">
            {guide.steps.map((step) => <li key={step}>{step}</li>)}
          </ol>
        </div>
      )}
      <form onSubmit={connect} className="grid gap-3 md:grid-cols-2">
        {!environment && (
          <select className="select md:col-span-2" value={form.environment} onChange={(event) => setForm({ ...form, environment: event.target.value as "demo" | "live" })}>
            <option value="demo">Testnet</option>
            <option value="live">Real</option>
          </select>
        )}
        <input className="field" placeholder="API key" autoComplete="off" value={form.api_key} onChange={(event) => setForm({ ...form, api_key: event.target.value })} />
        <input className="field" placeholder="API secret" type="password" autoComplete="off" value={form.api_secret} onChange={(event) => setForm({ ...form, api_secret: event.target.value })} />
        <input className="field md:col-span-2" placeholder="OKX passphrase" type="password" autoComplete="off" value={form.passphrase} onChange={(event) => setForm({ ...form, passphrase: event.target.value })} />
        <button className="btn" disabled={busy}>{busy ? "Testing" : "Test and save"}</button>
      </form>
      <p className="text-sm text-mute">The key must be able to read the account and trade spot. A key that can withdraw is refused and is not stored. You can replace the key later by testing a new one.</p>
      {form.environment === "live" && (
        <p className="text-sm text-mute">A real key loads the real balance. Orders stay off until you arm the book with ENABLE LIVE TRADING.</p>
      )}
      {error && <div className="error">{error}</div>}
      {checks.length > 0 && (
        <ul className="space-y-1 text-sm">
          {checks.map((item) => <li key={item}>{item}</li>)}
        </ul>
      )}
      {result && (
        <div className="text-sm">
          <p>{result.message} Cash {result.cash}. {result.note}</p>
          <p className="mt-2 text-mute">After this, Start bot keeps running in the API process. Closing this page does not stop it. The computer or host running the API has to stay on.</p>
          <ul className="mt-2 space-y-1">
            {result.balances.map((row) => (
              <li key={row.asset}>{row.asset} free {row.free} locked {row.locked}</li>
            ))}
          </ul>
        </div>
      )}
      <div className="space-y-1 text-sm">
        {(query.data?.credentials || []).filter((row) => !environment || row.environment === environment).map((row) => (
          <p key={`${row.exchange}-${row.environment}`}>{row.exchange} {row.environment} · {row.api_key_masked} · {row.last_test_status} {row.last_test_message}</p>
        ))}
        {!(query.data?.credentials || []).length && <p className="text-mute">No keys stored for this user.</p>}
      </div>
    </section>
  );

  if (!modal) return body;
  if (!open) return null;
  return (
    <div className="modal-scrim" role="dialog" aria-modal="true" aria-label="Connect an exchange">
      {body}
    </div>
  );
}
