"use client";

import { FormEvent, useCallback, useMemo, useState } from "react";

import { AppShell } from "./components/app-shell";
import { EmptyState, Metric } from "./components/ui";
import { money, shortTime, sumCost, title } from "./lib/format";
import type {
  Approval,
  Desk,
  Intent,
  Pipeline,
  Run,
  Tab,
} from "./lib/types";

const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
const DEFAULT_TOKEN = "local-dev-trader-token";
const stages = ["MARKET_ANALYST", "DERIVATIVES_ANALYST", "SENTIMENT_ANALYST", "BULL_RESEARCHER", "BEAR_RESEARCHER", "JUDGE", "TRADER", "PORTFOLIO_MANAGER"];

export function TradingDesk() {
  const [token, setToken] = useState("");
  const [tokenInput, setTokenInput] = useState(DEFAULT_TOKEN);
  const [tab, setTab] = useState<Tab>("run");
  const [runs, setRuns] = useState<Run[]>([]);
  const [activeRun, setActiveRun] = useState<Run | null>(null);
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
      await request("/api/v1/market/BTC/collect", { method: "POST" });
      setPhase("Freezing the run clock…");
      const run = await request<Run>("/api/v1/runs", { method: "POST", body: JSON.stringify({ symbol: "BTC", trader_brief: { source: "desk-ui" } }) });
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
    {tab === "run" && <RunView activeRun={activeRun} pipeline={pipeline} approval={approval} phase={phase} busy={busy} size={size} setSize={setSize} startRun={startRun} decide={decide} />}
    {tab === "desk" && <DeskView desk={desk} />}
    {tab === "history" && <HistoryView runs={runs} onOpen={(run) => { setActiveRun(run); setTab("run"); }} />}
  </AppShell>;
}

function RunView(props: { activeRun: Run | null; pipeline: Pipeline | null; approval: Approval | null; phase: string; busy: boolean; size: string; setSize: (value: string) => void; startRun: () => void; decide: (action: "APPROVE" | "REJECT") => void }) {
  const artifacts = useMemo(() => new Map(props.pipeline?.artifacts.map((a) => [a.role, a])), [props.pipeline]);
  return <><div className="page-head"><div><p className="kicker">LIVE DECISION RUN</p><h1>Evidence to execution</h1><p className="muted">Follow every hand-off. Nothing reaches the paper venue without your approval.</p></div><button className="primary" onClick={props.startRun} disabled={props.busy}>{props.busy ? "Running…" : "+ New BTC run"}</button></div>
    <div className="run-meta"><div><span>Status</span><strong>{props.activeRun?.status ?? "NOT STARTED"}</strong></div><div><span>Run clock</span><strong>{props.activeRun ? shortTime(props.activeRun.as_of) : "—"}</strong></div><div><span>Outcome</span><strong>{props.pipeline?.decision.outcome ?? "—"}</strong></div><div><span>Confidence</span><strong>{props.pipeline ? `${props.pipeline.decision.confidence}%` : "—"}</strong></div></div>
    <section className="panel pipeline-panel"><div className="panel-head"><div><p className="kicker">AGENT PIPELINE</p><h2>{props.phase}</h2></div><span className={props.busy ? "pulse" : "status-dot"} /></div><div className="stage-grid">{stages.map((stage, index) => { const artifact = artifacts.get(stage); const running = props.busy && !props.pipeline && index === 0; return <article className={artifact ? "stage done" : running ? "stage running" : "stage"} key={stage}><div className="stage-number">{artifact ? "✓" : index + 1}</div><div><strong>{title(stage)}</strong><span>{artifact ? `${artifact.model} · ${artifact.latency_ms}ms` : running ? "Working…" : "Waiting"}</span></div></article>; })}</div>{props.pipeline && <div className="decision-callout"><span className={`side ${props.pipeline.decision.outcome.toLowerCase()}`}>{props.pipeline.decision.outcome}</span><div><strong>{props.pipeline.decision.summary}</strong><span>{props.pipeline.decision.evidence_ids.length} evidence items cited · {sumCost(props.pipeline.artifacts)} model cost</span></div></div>}</section>
    {props.pipeline?.intent && <ApprovalTicket intent={props.pipeline.intent} decision={props.pipeline.decision} review={props.pipeline.portfolio_review} approval={props.approval} size={props.size} setSize={props.setSize} busy={props.busy} decide={props.decide} />}
  </>;
}

function ApprovalTicket({ intent, decision, review, approval, size, setSize, busy, decide }: { intent: Intent; decision: Pipeline["decision"]; review: Pipeline["portfolio_review"]; approval: Approval | null; size: string; setSize: (value: string) => void; busy: boolean; decide: (action: "APPROVE" | "REJECT") => void }) {
  return <section className="panel ticket"><div className="panel-head"><div><p className="kicker">APPROVAL TICKET</p><h2>{intent.symbol} <span className={`side ${intent.side === "BUY" ? "long" : "short"}`}>{intent.side === "BUY" ? "LONG" : "SHORT"}</span></h2></div><span className="ticket-id">REV {intent.revision}</span></div><div className="ticket-grid"><div className="ticket-main"><div className="numbers"><Metric label="Limit" value={money(intent.limit_price)} /><Metric label="Leverage" value={`${intent.leverage}×`} /><Metric label="Stop loss" value={money(intent.stop_loss)} /><Metric label="Take profit" value={money(intent.take_profit)} /></div><h3>Why this trade</h3><p>{intent.thesis}</p><h3>Invalidation</h3><p>{intent.invalidation_condition}</p><div className="evidence-line"><span>{decision.confidence}% confidence</span><span>{decision.evidence_ids.length} cited inputs</span><span>PM: {review?.action ?? "—"}</span></div></div><div className="approval-box"><label htmlFor="size">Approved notional <span>max ${Number(intent.notional).toLocaleString()}</span></label><div className="money-input"><span>$</span><input id="size" type="number" min="1" max={intent.notional} value={size} onChange={(event) => setSize(event.target.value)} disabled={Boolean(approval)} /></div><p>Size can only be reduced. Approval expires with this intent revision.</p>{!approval && <div className="actions"><button className="reject" onClick={() => decide("REJECT")} disabled={busy}>Reject</button><button className="approve" onClick={() => decide("APPROVE")} disabled={busy}>Approve & gate</button></div>}{approval && <div className={approval.status === "FILLED" ? "result success" : "result failure"}><strong>{approval.status}</strong><span>{approval.message}</span></div>}</div></div>{approval?.gate && <div className="gate-list"><div className="gate-title"><strong>Deterministic risk gate</strong><span>{approval.gate.passed ? "ALL CHECKS PASSED" : "BLOCKED"}</span></div>{approval.gate.checks.map((check) => <div className="gate-row" key={check.code}><span className={check.passed ? "check pass" : "check fail"}>{check.passed ? "✓" : "×"}</span><strong>{title(check.code)}</strong><span>{check.observed}</span><span>{check.limit ? `limit ${check.limit}` : "policy"}</span></div>)}</div>}</section>;
}

function DeskView({ desk }: { desk: Desk | null }) {
  if (!desk) return <EmptyState title="Loading desk…" body="Fetching the paper ledger." />;
  return <><div className="page-head"><div><p className="kicker">PAPER PORTFOLIO</p><h1>Trading desk</h1><p className="muted">Capital, exposure, orders and fills from the same auditable ledger.</p></div></div><div className="stat-grid"><Metric label="Equity" value={money(desk.account.equity)} /><Metric label="Available margin" value={money(desk.account.available_margin)} /><Metric label="Daily PnL" value={money(desk.account.daily_pnl)} /><Metric label="Open positions" value={String(desk.positions.length)} /></div><Table title="Positions" empty="No paper positions yet." headers={["Market", "Side", "Size", "Entry", "Mark", "Liquidation", "uPnL", "Funding"]} rows={desk.positions.map((p) => [p.symbol, p.side, Number(p.quantity).toFixed(5), money(p.entry_price), money(p.mark_price), money(p.liquidation_price), money(p.unrealized_pnl), money(p.funding_paid)])} /><Table title="Recent fills" empty="No fills yet. Approve a proposal to populate this ledger." headers={["Time", "Market", "Side", "Quantity", "Price", "Fee"]} rows={desk.fills.map((f) => [shortTime(f.filled_at), f.symbol, f.side, Number(f.quantity).toFixed(5), money(f.price), money(f.fee)])} /></>;
}

function HistoryView({ runs, onOpen }: { runs: Run[]; onOpen: (run: Run) => void }) { return <><div className="page-head"><div><p className="kicker">AUDIT HISTORY</p><h1>Runs & decisions</h1><p className="muted">Every run remains findable, including safe stops and rejected proposals.</p></div></div><section className="panel"><div className="history-list">{runs.length === 0 ? <EmptyState title="No runs yet" body="Start a BTC run to create the first audit trail." /> : runs.map((run) => <button className="history-row" key={run.id} onClick={() => onOpen(run)}><span>{shortTime(run.created_at)}</span><strong>{run.symbol}</strong><span className={`side ${(run.analysis_outcome ?? "").toLowerCase()}`}>{run.analysis_outcome ?? "PENDING"}</span><span>{run.status}</span><span>↗</span></button>)}</div></section></>; }
function Table({ title: heading, headers, rows, empty }: { title: string; headers: string[]; rows: string[][]; empty: string }) { return <section className="panel table-panel"><div className="panel-head"><h2>{heading}</h2><span>{rows.length} records</span></div>{rows.length === 0 ? <p className="empty-copy">{empty}</p> : <div className="table-scroll"><table><thead><tr>{headers.map((h) => <th key={h}>{h}</th>)}</tr></thead><tbody>{rows.map((row, i) => <tr key={i}>{row.map((cell, j) => <td key={j}>{cell}</td>)}</tr>)}</tbody></table></div>}</section>; }
