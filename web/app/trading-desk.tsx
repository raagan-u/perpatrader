"use client";

import { usePathname } from "next/navigation";
import { FormEvent, useCallback, useEffect, useRef, useState } from "react";

import { AppShell } from "./components/app-shell";
import { ConfirmDialog } from "./components/confirm-dialog";
import { Button } from "./components/ui";
import { ApiError, apiJson, followRunEvents, loadRunEvents } from "./lib/api";
import { money } from "./lib/format";
import type {
  Approval,
  CopilotAnswer,
  Desk,
  LatencyReport,
  PastResults,
  LiveFeedStatus,
  LiveMarketQuote,
  MarketCollection,
  Pipeline,
  Reconciliation,
  Reduction,
  Run,
  RunEvent,
  RunPreparation,
  Tab,
} from "./lib/types";
import { DeskScreen } from "./screens/desk-screen";
import { StatesScreen } from "./screens/states-screen";
import { CopilotScreen } from "./screens/copilot-screen";
import { HistoryScreen } from "./screens/history-screen";
import { RunScreen } from "./screens/run-screen";

const DEFAULT_TOKEN = "local-dev-trader-token";

type PendingReduction = { symbol: string; fraction: number };

export function TradingDesk() {
  const [token, setToken] = useState("");
  const [tokenInput, setTokenInput] = useState(DEFAULT_TOKEN);
  const pathname = usePathname();
  const tab = tabFromPath(pathname);
  const setTab = useCallback((next: Tab) => {
    if (window.location.pathname !== `/${next}`) window.history.pushState(null, "", `/${next}`);
  }, []);
  const [runs, setRuns] = useState<Run[]>([]);
  const [activeRun, setActiveRun] = useState<Run | null>(null);
  const [historyRun, setHistoryRun] = useState<Run | null>(null);
  const [loadedEvents, setLoadedEvents] = useState<{ runId: string; events: RunEvent[] } | null>(null);
  const historyEvents = loadedEvents && loadedEvents.runId === historyRun?.id ? loadedEvents.events : [];
  const loadingHistory = Boolean(historyRun) && loadedEvents?.runId !== historyRun?.id;
  const [selectedSymbol, setSelectedSymbol] = useState("BTC");
  const [market, setMarket] = useState<MarketCollection | null>(null);
  const [preparation, setPreparation] = useState<RunPreparation | null>(null);
  const [pipeline, setPipeline] = useState<Pipeline | null>(null);
  const [approval, setApproval] = useState<Approval | null>(null);
  const [desk, setDesk] = useState<Desk | null>(null);
  const [liveFeed, setLiveFeed] = useState<LiveFeedStatus | null>(null);
  const [liveQuote, setLiveQuote] = useState<LiveMarketQuote | null>(null);
  const [reconciliation, setReconciliation] = useState<Reconciliation | null>(null);
  const [latency, setLatency] = useState<LatencyReport | null>(null);
  const [outcomes, setOutcomes] = useState<PastResults | null>(null);
  const [size, setSize] = useState("1000");
  const [busyAction, setBusyAction] = useState<string | null>(null);
  const [phase, setPhase] = useState("Ready to open a point-in-time run.");
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [connected, setConnected] = useState(false);
  const [killDialogOpen, setKillDialogOpen] = useState(false);
  const [flattenOnKill, setFlattenOnKill] = useState(false);
  const [pendingReduction, setPendingReduction] = useState<PendingReduction | null>(null);
  const streamAbort = useRef<AbortController | null>(null);

  const request = useCallback(
    <T,>(path: string, init?: RequestInit) => apiJson<T>(token, path, init),
    [token],
  );

  const handleFailure = useCallback((cause: unknown, fallback: string) => {
    if (cause instanceof ApiError && cause.status === 401) {
      setToken("");
      setError("Session expired. Sign in to continue. Nothing was submitted.");
      return;
    }
    const message = cause instanceof Error ? cause.message : fallback;
    setError(message || fallback);
    if (!(cause instanceof ApiError) || cause.status >= 500) setConnected(false);
  }, []);

  const refresh = useCallback(async (silent = false) => {
    if (!token) return;
    if (!silent) setBusyAction("refresh");
    try {
      const [nextDesk, nextRuns, nextLiveFeed, nextLatency, nextOutcomes] = await Promise.all([
        apiJson<Desk>(token, "/api/v1/desk"),
        apiJson<Run[]>(token, "/api/v1/runs"),
        apiJson<LiveFeedStatus>(token, "/api/v1/market/live/status"),
        apiJson<LatencyReport>(token, "/api/v1/desk/latency").catch(() => null),
        apiJson<PastResults>(token, "/api/v1/desk/outcomes").catch(() => null),
      ]);
      setDesk(nextDesk);
      setRuns(nextRuns);
      setLiveFeed(nextLiveFeed);
      setLatency(nextLatency);
      setOutcomes(nextOutcomes);
      setConnected(true);
      setHistoryRun((current) => current ?? nextRuns[0] ?? null);
    } catch (cause) {
      handleFailure(cause, "Could not refresh the desk");
    } finally {
      if (!silent) setBusyAction(null);
    }
  }, [handleFailure, token]);

  useEffect(() => {
    if (!token) return;
    const interval = window.setInterval(() => void refresh(true), 15_000);
    return () => window.clearInterval(interval);
  }, [refresh, token]);

  useEffect(() => {
    if (!token) return;
    let active = true;
    let inFlight = false;
    const updateQuote = async () => {
      if (!active || inFlight || document.visibilityState === "hidden") return;
      inFlight = true;
      try {
        const quote = await apiJson<LiveMarketQuote>(
          token,
          `/api/v1/market/${selectedSymbol}/quote`,
          { cache: "no-store" },
        );
        if (active) setLiveQuote(quote);
      } catch {
        // Feed health is rendered separately; a missing quote must not log the trader out.
      } finally {
        inFlight = false;
      }
    };
    void updateQuote();
    const interval = window.setInterval(() => void updateQuote(), 1_000);
    return () => {
      active = false;
      window.clearInterval(interval);
    };
  }, [selectedSymbol, token]);

  useEffect(() => {
    if (!token || !historyRun) return;
    let current = true;
    loadRunEvents(token, historyRun.id)
      .then((events) => {
        if (current) {
          setLoadedEvents({ runId: historyRun.id, events });
          setConnected(true);
        }
      })
      .catch((cause: unknown) => {
        if (!current) return;
        setLoadedEvents({ runId: historyRun.id, events: [] });
        handleFailure(cause, "Could not load the run audit trail");
      });
    return () => {
      current = false;
    };
  }, [handleFailure, historyRun, token]);

  useEffect(() => () => streamAbort.current?.abort(), []);

  async function signIn(event: FormEvent) {
    event.preventDefault();
    const candidate = tokenInput.trim();
    setError(null);
    setBusyAction("sign-in");
    try {
      const [nextDesk, nextRuns, nextLiveFeed, nextLatency, nextOutcomes] = await Promise.all([
        apiJson<Desk>(candidate, "/api/v1/desk"),
        apiJson<Run[]>(candidate, "/api/v1/runs"),
        apiJson<LiveFeedStatus>(candidate, "/api/v1/market/live/status"),
        apiJson<LatencyReport>(candidate, "/api/v1/desk/latency").catch(() => null),
        apiJson<PastResults>(candidate, "/api/v1/desk/outcomes").catch(() => null),
      ]);
      setToken(candidate);
      setDesk(nextDesk);
      setRuns(nextRuns);
      setLiveFeed(nextLiveFeed);
      setLatency(nextLatency);
      setOutcomes(nextOutcomes);
      setHistoryRun(nextRuns[0] ?? null);
      setConnected(true);
    } catch (cause) {
      handleFailure(cause, "Sign in failed");
    } finally {
      setBusyAction(null);
    }
  }

  async function startRun() {
    setBusyAction("run");
    setError(null);
    setNotice(null);
    setApproval(null);
    setPipeline(null);
    setPreparation(null);
    setMarket(null);
    streamAbort.current?.abort();

    try {
      setPhase("Collecting live Hyperliquid evidence…");
      const collected = await request<MarketCollection>(`/api/v1/market/${selectedSymbol}/collect`, {
        method: "POST",
      });
      setMarket(collected);

      setPhase("Freezing the run clock…");
      const run = await request<Run>("/api/v1/runs", {
        method: "POST",
        body: JSON.stringify({ symbol: selectedSymbol, trader_brief: { source: "desk-ui" } }),
      });
      setActiveRun(run);

      const controller = new AbortController();
      streamAbort.current = controller;
      void followRunEvents(token, run.id, controller.signal, (runEvent) => {
        if (runEvent.event_type === "RUN_PREPARED") setPhase("Evidence is frozen; starting independent analysts…");
        if (runEvent.event_type === "PIPELINE_COMPLETED") setPhase("The agent pipeline completed and persisted its decision.");
      }).catch((cause: unknown) => {
        if (!controller.signal.aborted) handleFailure(cause, "Run event stream disconnected");
      });

      setPhase("Checking point-in-time readiness and deterministic features…");
      const prepared = await request<RunPreparation>(`/api/v1/runs/${run.id}/prepare`, {
        method: "POST",
      });
      setPreparation(prepared);
      if (!prepared.readiness.ready) {
        setPhase(`Run closed safely as ${prepared.readiness.no_decision_reason ?? "NO_DECISION"}.`);
        setActiveRun(await request<Run>(`/api/v1/runs/${run.id}`));
        await refresh(true);
        return;
      }

      setPhase("Analysts are reviewing; Bull and Bear are preparing cases…");
      const result = await request<Pipeline>(`/api/v1/runs/${run.id}/analyze`, { method: "POST" });
      setPipeline(result);
      if (result.intent) setSize(result.intent.notional);
      setPhase(result.intent ? "Proposal ready for your review." : `Run closed as ${result.decision.outcome}.`);
      setActiveRun(await request<Run>(`/api/v1/runs/${run.id}`));
      await refresh(true);
      setConnected(true);
    } catch (cause) {
      handleFailure(cause, "Run failed");
      setPhase("The run stopped safely. No order was submitted.");
    } finally {
      streamAbort.current?.abort();
      streamAbort.current = null;
      setBusyAction(null);
    }
  }

  async function decide(action: "APPROVE" | "REJECT", reason?: string) {
    if (!activeRun || !pipeline?.intent) return;
    const requestedNotional = Number(size);
    if (action === "APPROVE" && (!Number.isFinite(requestedNotional) || requestedNotional <= 0 || requestedNotional > Number(pipeline.intent.notional))) {
      setError(`Approved notional must be between $1 and ${money(pipeline.intent.notional)}.`);
      return;
    }
    setBusyAction("approval");
    setError(null);
    try {
      setPhase(action === "APPROVE" ? "Re-running every deterministic risk check…" : "Recording trader rejection…");
      const result = await request<Approval>(`/api/v1/runs/${activeRun.id}/approval`, {
        method: "POST",
        body: JSON.stringify({ action, notional: action === "APPROVE" ? size : null, reason: reason ?? null }),
      });
      setApproval(result);
      setPhase(result.message);
      setNotice(result.message);
      setActiveRun(await request<Run>(`/api/v1/runs/${activeRun.id}`));
      await refresh(true);
    } catch (cause) {
      handleFailure(cause, "Approval failed");
    } finally {
      setBusyAction(null);
    }
  }

  async function reconcile() {
    setBusyAction("reconcile");
    setError(null);
    try {
      const result = await request<Reconciliation>("/api/v1/desk/reconciliation");
      setReconciliation(result);
      setNotice(result.healthy ? "Paper positions and protective orders reconciled." : "Reconciliation found differences that need attention.");
    } catch (cause) {
      handleFailure(cause, "Reconciliation failed");
    } finally {
      setBusyAction(null);
    }
  }

  async function reducePosition(requested: PendingReduction | null = pendingReduction) {
    if (!requested) return;
    const action = requested;
    setBusyAction(`reduce:${action.symbol}`);
    setError(null);
    try {
      const result = await request<Reduction>(`/api/v1/desk/positions/${action.symbol}/reduce`, {
        method: "POST",
        body: JSON.stringify({ fraction: String(action.fraction) }),
      });
      setNotice(`${result.message} Realised PnL ${money(result.realized_pnl)}; fee ${money(result.fee)}.`);
      setPendingReduction(null);
      await refresh(true);
      await reconcileAfterMutation();
    } catch (cause) {
      handleFailure(cause, "Position reduction failed");
    } finally {
      setBusyAction(null);
    }
  }

  async function reconcileAfterMutation() {
    try {
      setReconciliation(await request<Reconciliation>("/api/v1/desk/reconciliation"));
    } catch {
      setReconciliation(null);
    }
  }

  async function updateKillSwitch() {
    if (!desk) return;
    const activating = !desk.account.kill_switch_active;
    setBusyAction("kill-switch");
    setError(null);
    try {
      const nextDesk = await request<Desk>("/api/v1/desk/kill-switch", {
        method: "PUT",
        body: JSON.stringify({
          active: activating,
          flatten_positions: activating && flattenOnKill,
        }),
      });
      setDesk(nextDesk);
      setNotice(
        activating
          ? flattenOnKill
            ? `Kill switch activated and ${nextDesk.network} positions flattened.`
            : "Kill switch activated. New exposure is blocked; protective orders remain."
          : `${nextDesk.network} trading re-armed.`,
      );
      setKillDialogOpen(false);
      setFlattenOnKill(false);
      await reconcileAfterMutation();
    } catch (cause) {
      handleFailure(cause, "Kill-switch action failed");
    } finally {
      setBusyAction(null);
    }
  }

  async function openHistoricalRun(run: Run) {
    setActiveRun(run);
    setSelectedSymbol(run.symbol);
    setApproval(null);
    setPreparation(null);
    setMarket(null);
    setPhase("Loaded from durable run history.");
    try {
      const events = historyRun?.id === run.id ? historyEvents : await loadRunEvents(token, run.id);
      const restored = pipelineFromEvents(run, events);
      setPipeline(restored);
      // A reopened ticket must carry its size, or Approve silently does nothing.
      if (restored?.intent) setSize(restored.intent.notional);
      setApproval(approvalFromEvents(run, events));
    } catch (cause) {
      handleFailure(cause, "Could not restore the historical run");
      setPipeline(null);
    }
    setTab("run");
  }

  function navigate(nextTab: Tab) {
    setTab(nextTab);
    setError(null);
    if (nextTab === "history" && !historyRun && runs.length > 0) setHistoryRun(runs[0]);
  }

  if (!token) {
    return (
      <main className="grid min-h-screen place-items-center bg-canvas p-4 text-ink">
        <form className="animate-scale-in w-full max-w-md rounded-2xl border border-line bg-panel p-7 shadow-2xl sm:p-9" onSubmit={signIn}>
          <div className="grid size-11 place-items-center rounded-xl bg-accent text-base font-black text-canvas">P</div>
          <p className="mt-7 text-[10px] font-extrabold tracking-[0.14em] text-accent uppercase">Controlled access</p>
          <h1 className="mt-2 text-3xl font-semibold tracking-[-0.045em]">Enter the trading desk</h1>
          <p className="mt-3 text-sm leading-6 text-muted">One authenticated trader. Every write is capability checked and audited.</p>
          {error && <div className="mt-5 rounded-lg border border-negative/40 bg-negative/10 p-3 text-xs text-negative" role="alert">{error}</div>}
          <label className="mt-7 block text-[10px] font-bold tracking-[0.08em] text-ink-soft uppercase" htmlFor="token">Trader access token</label>
          <input className="mt-2 w-full rounded-lg border border-line-strong bg-canvas px-3 py-3 text-sm outline-none focus:border-accent" id="token" type="password" value={tokenInput} onChange={(event) => setTokenInput(event.target.value)} autoComplete="current-password" />
          <Button className="mt-3 w-full justify-between" variant="primary" type="submit" disabled={busyAction === "sign-in"}>
            {busyAction === "sign-in" ? "Connecting…" : "Open desk"}<span aria-hidden>→</span>
          </Button>
        </form>
      </main>
    );
  }

  const busy = busyAction !== null;
  const killActive = desk?.account.kill_switch_active ?? false;
  const executionNetwork = desk?.network ?? activeRun?.execution_network ?? "PAPER";

  return (
    <>
      <AppShell activeTab={tab} desk={desk} liveFeed={liveFeed} busy={busy} connected={connected} onNavigate={navigate} onKill={() => setKillDialogOpen(true)}>
        {error && (
          <div className="animate-slide-down mb-4 flex items-start justify-between gap-3 rounded-lg border border-negative/40 bg-negative/10 p-3 text-xs text-negative" role="alert">
            <div><strong className="block text-ink">Action stopped safely</strong><span className="mt-1 block">{error}</span></div>
            <button className="text-ink" onClick={() => setError(null)} aria-label="Dismiss error">×</button>
          </div>
        )}
        {notice && (
          <div className="animate-slide-down mb-4 flex items-start justify-between gap-3 rounded-lg border border-positive/30 bg-positive/10 p-3 text-xs text-positive" role="status">
            <span>{notice}</span><button className="text-ink" onClick={() => setNotice(null)} aria-label="Dismiss notice">×</button>
          </div>
        )}
        {tab === "run" && (
          <RunScreen
            activeRun={activeRun}
            pipeline={pipeline}
            approval={approval}
            market={market}
            liveQuote={liveQuote}
            preparation={preparation}
            phase={phase}
            busy={busyAction === "run" || busyAction === "approval"}
            selectedSymbol={selectedSymbol}
            size={size}
            onSymbolChange={setSelectedSymbol}
            onSizeChange={setSize}
            onStart={startRun}
            onDecide={decide}
            executionNetwork={executionNetwork}
          />
        )}
        {tab === "desk" && (
          <DeskScreen
            desk={desk}
            reconciliation={reconciliation}
            busyAction={busyAction}
            onRefresh={() => void refresh()}
            onReconcile={() => void reconcile()}
            onReduce={(symbol, fraction) => setPendingReduction({ symbol, fraction })}
            onOpenHistory={() => navigate("history")}
          />
        )}
        {tab === "history" && (
          <HistoryScreen
            latency={latency}
            pastResults={outcomes}
            runs={runs}
            selectedRun={historyRun}
            events={historyEvents}
            loadingEvents={loadingHistory}
            onSelect={setHistoryRun}
            onOpenRun={(run) => void openHistoricalRun(run)}
          />
        )}
        {tab === "copilot" && (
          <CopilotScreen
            onNavigate={navigate}
            onAsk={(question) => request<CopilotAnswer>("/api/v1/copilot/query", {
              method: "POST",
              body: JSON.stringify({ question }),
            })}
          />
        )}
        {tab === "states" && <StatesScreen />}
      </AppShell>

      <ConfirmDialog
        open={killDialogOpen}
        eyebrow={killActive ? "Re-arm trading" : "Emergency control"}
        title={killActive ? `Allow new ${executionNetwork} exposure again?` : "Activate the kill switch?"}
        description={killActive ? `Re-arming permits newly approved orders to reach the ${executionNetwork} venue again.` : "New exposure is blocked immediately. Entry orders are cancelled and venue protection remains active unless you explicitly flatten."}
        details={!killActive ? <label className="flex cursor-pointer items-start gap-3"><input className="mt-0.5 accent-negative" type="checkbox" checked={flattenOnKill} onChange={(event) => setFlattenOnKill(event.target.checked)} /><span><strong className="block text-ink">Also flatten open positions</strong><small className="mt-1 block leading-4 text-muted">Creates reduce-only {executionNetwork} orders. This is explicit and audited.</small></span></label> : undefined}
        confirmLabel={killActive ? `Re-arm ${executionNetwork} desk` : flattenOnKill ? "Kill and flatten" : "Activate kill switch"}
        confirmTone={killActive ? "primary" : "danger"}
        busy={busyAction === "kill-switch"}
        onConfirm={() => void updateKillSwitch()}
        onClose={() => { setKillDialogOpen(false); setFlattenOnKill(false); }}
      />

      <ConfirmDialog
        open={pendingReduction !== null}
        eyebrow="Reduce-only execution"
        title={pendingReduction ? `${pendingReduction.fraction === 1 ? "Close" : `Reduce ${pendingReduction.fraction * 100}% of`} ${pendingReduction.symbol}?` : "Reduce position?"}
        description={`This creates a typed reduce-only intent and passes it through the deterministic gate before ${executionNetwork} execution. The position cannot flip.`}
        confirmLabel={pendingReduction?.fraction === 1 ? "Confirm full close" : "Confirm reduction"}
        confirmTone="danger"
        busy={busyAction?.startsWith("reduce:") ?? false}
        onConfirm={() => void reducePosition(pendingReduction)}
        onClose={() => setPendingReduction(null)}
      />
    </>
  );
}

function pipelineFromEvents(run: Run, events: RunEvent[]): Pipeline | null {
  const event = [...events].reverse().find((candidate) => candidate.event_type === "PIPELINE_COMPLETED");
  if (!event) return null;
  const payload = event.payload;
  if (!isRecord(payload.decision) || !Array.isArray(payload.agents)) return null;
  return {
    run_id: run.id,
    status: typeof payload.status === "string" ? payload.status : run.status,
    decision: payload.decision as Pipeline["decision"],
    intent: isRecord(payload.intent) ? (payload.intent as Pipeline["intent"]) : null,
    sizing: isRecord(payload.sizing) ? (payload.sizing as Pipeline["sizing"]) : null,
    risk_reviews: Array.isArray(payload.risk_reviews)
      ? (payload.risk_reviews as Pipeline["risk_reviews"])
      : [],
    portfolio_review: isRecord(payload.portfolio_review)
      ? (payload.portfolio_review as Pipeline["portfolio_review"])
      : null,
    budget: isRecord(payload.budget)
      ? (payload.budget as Pipeline["budget"])
      : {
          call_limit: 0,
          calls_used: 0,
          token_limit: 0,
          tokens_used: 0,
          cost_limit_usd: "0",
          cost_used_usd: "0",
        },
    artifacts: payload.agents as Pipeline["artifacts"],
  };
}

function approvalFromEvents(run: Run, events: RunEvent[]): Approval | null {
  const event = [...events]
    .reverse()
    .find((candidate) => ["PAPER_ORDER_FILLED", "TESTNET_ORDER_ACKNOWLEDGED", "GATE_REJECTED"].includes(candidate.event_type));
  if (!event || !isRecord(event.payload.intent)) return null;
  return {
    run_id: run.id,
    status: typeof event.payload.status === "string" ? event.payload.status : run.status,
    intent: event.payload.intent as Approval["intent"],
    gate: isRecord(event.payload.gate) ? (event.payload.gate as Approval["gate"]) : null,
    order_id: typeof event.payload.order_id === "string" ? event.payload.order_id : null,
    fill_id: typeof event.payload.fill_id === "string" ? event.payload.fill_id : null,
    message: event.event_type === "PAPER_ORDER_FILLED"
      ? "Approved proposal filled on paper."
      : event.event_type === "TESTNET_ORDER_ACKNOWLEDGED"
        ? "TESTNET venue acknowledged the approved proposal. Test funds only."
        : "The deterministic gate rejected this proposal.",
  };
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

const tabs: Tab[] = ["run", "desk", "history", "copilot", "states"];

function tabFromPath(pathname: string): Tab {
  const segment = pathname.split("/").filter(Boolean)[0];
  return tabs.find((candidate) => candidate === segment) ?? "run";
}
