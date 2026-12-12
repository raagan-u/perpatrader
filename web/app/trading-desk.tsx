"use client";

import { FormEvent, useCallback, useState } from "react";

import { AppShell } from "./components/app-shell";
import { EmptyState, Metric } from "./components/ui";
import { money, shortTime } from "./lib/format";
import type {
  Approval,
  Desk,
  Run,
  Tab,
} from "./lib/types";
import type { Pipeline } from "./lib/types";
import { RunScreen } from "./screens/run-screen";

const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
const DEFAULT_TOKEN = "local-dev-trader-token";
export function TradingDesk() {
  const [token, setToken] = useState("");
  const [tokenInput, setTokenInput] = useState(DEFAULT_TOKEN);
  const [tab, setTab] = useState<Tab>("run");
  const [runs, setRuns] = useState<Run[]>([]);
  const [activeRun, setActiveRun] = useState<Run | null>(null);
  const [selectedSymbol, setSelectedSymbol] = useState("BTC");
  const [pipeline, setPipeline] = useState<Pipeline | null>(null);
  const [approval, setApproval] = useState<Approval | null>(null);
  const [desk, setDesk] = useState<Desk | null>(null);
  const [size, setSize] = useState("1000");
  const [busy, setBusy] = useState(false);
  const [phase, setPhase] = useState("Ready to open a point-in-time run.");
  const [error, setError] = useState<string | null>(null);

  const request = useCallback(async <T,>(path: string, init?: RequestInit): Promise<T> => {
    const response = await fetch(`${API_URL}${path}`, { ...init, headers: { Authorization: `Bearer ${token}`, ...(init?.body ? { "Content-Type": "application/json" } : {}), ...init?.headers } });
    if (!response.ok) {
      const payload = await response.json().catch(() => ({ detail: response.statusText }));
      throw new Error(String(payload.detail ?? response.statusText));
    }
    return response.json() as Promise<T>;
  }, [token]);

  const refresh = useCallback(async () => {
    if (!token) return;
    const [nextDesk, nextRuns] = await Promise.all([request<Desk>("/api/v1/desk"), request<Run[]>("/api/v1/runs")]);
    setDesk(nextDesk); setRuns(nextRuns);
  }, [request, token]);

  async function signIn(event: FormEvent) {
    event.preventDefault();
    const candidate = tokenInput.trim();
    setError(null);
    try {
      const headers = { Authorization: `Bearer ${candidate}` };
      const [deskResponse, runsResponse] = await Promise.all([
        fetch(`${API_URL}/api/v1/desk`, { headers }),
        fetch(`${API_URL}/api/v1/runs`, { headers }),
      ]);
      if (!deskResponse.ok || !runsResponse.ok) throw new Error("Invalid token or API unavailable");
      setDesk(await deskResponse.json() as Desk);
      setRuns(await runsResponse.json() as Run[]);
      setToken(candidate);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Sign in failed");
    }
  }

  async function startRun() {
    setBusy(true); setError(null); setApproval(null); setPipeline(null);
    try {
      setPhase("Collecting live Hyperliquid evidence…");
      await request(`/api/v1/market/${selectedSymbol}/collect`, { method: "POST" });
      setPhase("Freezing the run clock…");
      const run = await request<Run>("/api/v1/runs", { method: "POST", body: JSON.stringify({ symbol: selectedSymbol, trader_brief: { source: "desk-ui" } }) });
      setActiveRun(run); setPhase("Checking point-in-time readiness and crowding…");
      await request(`/api/v1/runs/${run.id}/prepare`, { method: "POST" });
      setPhase("Analysts are reviewing; Bull and Bear are preparing cases…");
      const result = await request<Pipeline>(`/api/v1/runs/${run.id}/analyze`, { method: "POST" });
      setPipeline(result); if (result.intent) setSize(result.intent.notional);
      setPhase(result.intent ? "Proposal ready for your review." : `Run closed as ${result.decision.outcome}.`);
      setActiveRun(await request<Run>(`/api/v1/runs/${run.id}`)); await refresh();
    } catch (cause) { setError(cause instanceof Error ? cause.message : "Run failed"); setPhase("The run stopped safely."); }
    finally { setBusy(false); }
  }

  async function decide(action: "APPROVE" | "REJECT") {
    if (!activeRun || !pipeline?.intent) return;
    setBusy(true); setError(null);
    try {
      setPhase(action === "APPROVE" ? "Re-running every risk check…" : "Recording rejection…");
      const result = await request<Approval>(`/api/v1/runs/${activeRun.id}/approval`, { method: "POST", body: JSON.stringify({ action, notional: action === "APPROVE" ? size : null }) });
      setApproval(result); setPhase(result.message); setActiveRun(await request<Run>(`/api/v1/runs/${activeRun.id}`)); await refresh();
    } catch (cause) { setError(cause instanceof Error ? cause.message : "Approval failed"); }
    finally { setBusy(false); }
  }

  async function toggleKillSwitch() {
    if (!desk) return; setBusy(true);
    try { setDesk(await request<Desk>("/api/v1/desk/kill-switch", { method: "PUT", body: JSON.stringify({ active: !desk.account.kill_switch_active }) })); }
    catch (cause) { setError(cause instanceof Error ? cause.message : "Kill switch failed"); }
    finally { setBusy(false); }
  }

  if (!token) return <main className="login-shell"><form className="login-card" onSubmit={signIn}><div className="brand-mark">PT</div><p className="kicker">CONTROLLED ACCESS</p><h1>Enter the trading desk</h1><p className="muted">One authenticated trader. Every write is capability checked and audited.</p>{error && <div className="error-banner"><span>{error}</span></div>}<label htmlFor="token">Trader access token</label><input id="token" value={tokenInput} onChange={(event) => setTokenInput(event.target.value)} /><button className="primary" type="submit">Open desk <span aria-hidden>→</span></button></form></main>;

  return <AppShell activeTab={tab} desk={desk} busy={busy} connected={!error} onNavigate={setTab} onKill={toggleKillSwitch}>
    {error && <div className="error-banner"><strong>Run stopped safely</strong><span>{error}</span></div>}
    {tab === "run" && <RunScreen activeRun={activeRun} pipeline={pipeline} approval={approval} phase={phase} busy={busy} selectedSymbol={selectedSymbol} size={size} onSymbolChange={setSelectedSymbol} onSizeChange={setSize} onStart={startRun} onDecide={decide} />}
    {tab === "desk" && <DeskView desk={desk} />}
    {tab === "history" && <HistoryView runs={runs} onOpen={(run) => { setActiveRun(run); setTab("run"); }} />}
  </AppShell>;
}

function DeskView({ desk }: { desk: Desk | null }) {
  if (!desk) return <EmptyState title="Loading desk…" body="Fetching the paper ledger." />;
  return <><div className="page-head"><div><p className="kicker">PAPER PORTFOLIO</p><h1>Trading desk</h1><p className="muted">Capital, exposure, orders and fills from the same auditable ledger.</p></div></div><div className="stat-grid"><Metric label="Equity" value={money(desk.account.equity)} /><Metric label="Available margin" value={money(desk.account.available_margin)} /><Metric label="Daily PnL" value={money(desk.account.daily_pnl)} /><Metric label="Open positions" value={String(desk.positions.length)} /></div><Table title="Positions" empty="No paper positions yet." headers={["Market", "Side", "Size", "Entry", "Mark", "Liquidation", "uPnL", "Funding"]} rows={desk.positions.map((p) => [p.symbol, p.side, Number(p.quantity).toFixed(5), money(p.entry_price), money(p.mark_price), money(p.liquidation_price), money(p.unrealized_pnl), money(p.funding_paid)])} /><Table title="Recent fills" empty="No fills yet. Approve a proposal to populate this ledger." headers={["Time", "Market", "Side", "Quantity", "Price", "Fee"]} rows={desk.fills.map((f) => [shortTime(f.filled_at), f.symbol, f.side, Number(f.quantity).toFixed(5), money(f.price), money(f.fee)])} /></>;
}

function HistoryView({ runs, onOpen }: { runs: Run[]; onOpen: (run: Run) => void }) { return <><div className="page-head"><div><p className="kicker">AUDIT HISTORY</p><h1>Runs & decisions</h1><p className="muted">Every run remains findable, including safe stops and rejected proposals.</p></div></div><section className="panel"><div className="history-list">{runs.length === 0 ? <EmptyState title="No runs yet" body="Start a BTC run to create the first audit trail." /> : runs.map((run) => <button className="history-row" key={run.id} onClick={() => onOpen(run)}><span>{shortTime(run.created_at)}</span><strong>{run.symbol}</strong><span className={`side ${(run.analysis_outcome ?? "").toLowerCase()}`}>{run.analysis_outcome ?? "PENDING"}</span><span>{run.status}</span><span>↗</span></button>)}</div></section></>; }
function Table({ title: heading, headers, rows, empty }: { title: string; headers: string[]; rows: string[][]; empty: string }) { return <section className="panel table-panel"><div className="panel-head"><h2>{heading}</h2><span>{rows.length} records</span></div>{rows.length === 0 ? <p className="empty-copy">{empty}</p> : <div className="table-scroll"><table><thead><tr>{headers.map((h) => <th key={h}>{h}</th>)}</tr></thead><tbody>{rows.map((row, i) => <tr key={i}>{row.map((cell, j) => <td key={j}>{cell}</td>)}</tr>)}</tbody></table></div>}</section>; }
