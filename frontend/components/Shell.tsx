"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { createContext, useContext, useEffect, useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, clearToken, getToken } from "@/lib/api";
import { shown } from "@/lib/format";

type Account = {
  id: string;
  name: string;
  environment: string;
  market?: string;
  display_currency?: string;
  exchange: string;
  cash: number;
  equity: number | null;
  kill_switch: boolean;
  trading_locked: boolean;
  lock_reason: string;
  live_authorized: boolean;
};

type DeskValue = {
  account: Account | null;
  accounts: Account[];
  setAccountId: (id: string) => void;
  refresh: () => void;
};

const Desk = createContext<DeskValue | null>(null);

export function useDesk() {
  const value = useContext(Desk);
  if (!value) throw new Error("Desk is only available inside the terminal");
  return value;
}

const GROUPS = [
  ["Markets", [
    ["/", "Overview", "fa-gauge-high"],
    ["/crypto", "Crypto", "fa-coins"],
    ["/forex", "Forex", "fa-money-bill-transfer"],
    ["/options", "Options", "fa-chart-line"],
    ["/gold", "XAUUSD", "fa-coins"],
    ["/terminal", "Terminal", "fa-chart-column"],
    ["/scanner", "Scanner", "fa-magnifying-glass-chart"],
  ]],
  ["Research", [
    ["/analyst", "AI Intelligence", "fa-brain"],
    ["/strategies", "Strategies", "fa-layer-group"],
    ["/backtest", "Backtesting", "fa-clock-rotate-left"],
    ["/models", "Models", "fa-diagram-project"],
    ["/news", "News", "fa-newspaper"],
  ]],
  ["Book", [
    ["/paper", "Paper", "fa-flask"],
    ["/portfolio", "Portfolio", "fa-briefcase"],
    ["/history", "History", "fa-list"],
    ["/risk", "Risk", "fa-shield-halved"],
    ["/exchanges", "Exchanges", "fa-building-columns"],
    ["/notifications", "Notifications", "fa-bell"],
    ["/settings", "Settings", "fa-gear"],
  ]],
] as const;

const DOCK = [
  ["/", "Overview", "fa-gauge-high"],
  ["/crypto", "Crypto", "fa-coins"],
  ["/forex", "Forex", "fa-money-bill-transfer"],
  ["/options", "Options", "fa-chart-line"],
  ["/gold", "XAUUSD", "fa-coins"],
] as const;

export function Gate({ children }: { children: React.ReactNode }) {
  const path = usePathname();
  if (path === "/login") return <>{children}</>;
  return (
    <DeskProvider>
      <Shell>{children}</Shell>
    </DeskProvider>
  );
}

function DeskProvider({ children }: { children: React.ReactNode }) {
  const router = useRouter();
  const [accountId, setAccountId] = useState<string>("");
  const query = useQuery({
    queryKey: ["accounts"],
    queryFn: () => api<Account[]>("/api/accounts"),
  });

  useEffect(() => {
    if (!getToken()) router.replace("/login");
  }, [router]);

  useEffect(() => {
    if (!query.data?.length) return;
    const saved = sessionStorage.getItem("exbot_account") || "";
    const exists = query.data.some((item) => item.id === saved);
    setAccountId(exists ? saved : query.data[0].id);
  }, [query.data]);

  const value = useMemo<DeskValue>(() => {
    const accounts = query.data || [];
    return {
      accounts,
      account: accounts.find((item) => item.id === accountId) || accounts[0] || null,
      setAccountId: (id: string) => {
        sessionStorage.setItem("exbot_account", id);
        setAccountId(id);
      },
      refresh: () => query.refetch(),
    };
  }, [accountId, query]);

  return <Desk.Provider value={value}>{children}</Desk.Provider>;
}

function Shell({ children }: { children: React.ReactNode }) {
  const path = usePathname();
  const router = useRouter();
  const desk = useDesk();
  const account = desk.account;
  const env = account?.environment || "simulated";
  const currency = account?.display_currency === "NGN" ? "NGN" : "USD";
  const fx = useQuery({
    queryKey: ["fx-usd-ngn"],
    queryFn: () => api<{ rate: number; date: string | null; source: string }>("/api/fx/usd-ngn"),
    enabled: currency === "NGN",
  });
  const [open, setOpen] = useState(false);
  const [theme, setTheme] = useState("dark");

  useEffect(() => {
    const saved = localStorage.getItem("exbot_theme") || "dark";
    setTheme(saved);
    document.documentElement.dataset.theme = saved;
  }, []);

  function toggleTheme() {
    const next = theme === "dark" ? "light" : "dark";
    setTheme(next);
    localStorage.setItem("exbot_theme", next);
    document.documentElement.dataset.theme = next;
  }

  return (
    <div className="shell">
      {open && <button className="scrim" aria-label="Close navigation" onClick={() => setOpen(false)} />}
      <aside className={`sidebar ${open ? "open" : ""}`}>
        <div className="brand">
          <div className="orb" aria-hidden="true" />
          <div>
            <div className="text-sm tracking-[0.18em]">EXBOT</div>
            <div className="text-[11px] text-mute">Research terminal</div>
          </div>
        </div>
        <nav className="nav flex min-h-0 flex-1 flex-col gap-1 overflow-y-auto">
          {GROUPS.map(([label, links]) => (
            <div key={label}>
              <div className="nav-label">{label}</div>
              {links.map(([href, name, icon]) => (
                <Link key={href} href={href} className={`nav-link ${path === href ? "active" : ""}`} onClick={() => setOpen(false)}>
                  <i className={`fa-solid ${icon}`} aria-hidden="true" />
                  {name}
                </Link>
              ))}
            </div>
          ))}
        </nav>
        <div className="mt-auto px-2 text-[11px] leading-5 text-mute">
          No strategy is assumed to have an edge until its own record says so.
        </div>
      </aside>
      <div className="main">
        <header className="topbar">
          <div>
            <div className="flex items-center gap-3">
              <button className="btn secondary md:hidden" onClick={() => setOpen(true)}><i className="fa-solid fa-bars" aria-hidden="true" /> Menu</button>
              <div className="text-xs uppercase tracking-[0.16em] text-mute">Selected book</div>
            </div>
            <div className="mt-1 flex flex-wrap items-center gap-3">
              <select className="select w-auto" value={account?.id || ""} onChange={(event) => desk.setAccountId(event.target.value)}>
                {desk.accounts.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.name} · {item.market || "crypto"} · {item.environment}{item.exchange ? ` · ${item.exchange}` : ""}
                  </option>
                ))}
              </select>
              <span className="text-xs text-mute">Demo and live appear after you load an exchange key on Exchanges.</span>
              <span className={`pill ${env === "live" ? "live" : env === "demo" ? "demo" : "sim"}`}>
                {env === "live" ? "Live" : env === "demo" ? "Demo" : "Simulated"}
              </span>
              {account?.kill_switch && <span className="pill live">Kill switch</span>}
              {account?.trading_locked && <span className="pill live">{account.lock_reason || "Locked"}</span>}
            </div>
          </div>
          <div className="flex items-center gap-3">
            <div className="text-right">
              <div className="text-[11px] uppercase tracking-[0.14em] text-mute">Equity</div>
              <div className="stat-value text-lg">{shown(account?.equity, currency, fx.data?.rate)}</div>
            </div>
            <button className="btn secondary" onClick={toggleTheme} aria-label={theme === "dark" ? "Switch to light theme" : "Switch to dark theme"}>
              <i className={`fa-solid ${theme === "dark" ? "fa-sun" : "fa-moon"}`} aria-hidden="true" />
            </button>
            <button className="btn secondary" onClick={() => { clearToken(); router.replace("/login"); }}>
              <i className="fa-solid fa-right-from-bracket" aria-hidden="true" /> Sign out
            </button>
          </div>
        </header>
        {children}
      </div>
      <nav className="dock">
        {DOCK.map(([href, name, icon]) => (
          <Link key={href} href={href} className={path === href ? "active" : ""}>
            <i className={`fa-solid ${icon}`} aria-hidden="true" /> {name}
          </Link>
        ))}
        <button className={open ? "active" : ""} onClick={() => setOpen(true)}><i className="fa-solid fa-ellipsis" aria-hidden="true" /> More</button>
      </nav>
    </div>
  );
}
