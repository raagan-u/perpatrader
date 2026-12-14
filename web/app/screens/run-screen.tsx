import { useMemo, useState } from "react";

import { AnimatedNumber } from "../components/animated-number";
import { Badge } from "../components/ui";
import { money, shortId, shortTime, sumCost, title } from "../lib/format";
import type { Approval, Artifact, Intent, LiveMarketQuote, MarketCollection, Pipeline, Run, RunPreparation } from "../lib/types";

const symbols = ["BTC", "ETH", "SOL"] as const;
const analysts = ["MARKET_ANALYST", "DERIVATIVES_ANALYST", "SENTIMENT_ANALYST"];
const debaters = ["BULL_RESEARCHER", "BEAR_RESEARCHER"];
const proposers = ["JUDGE", "TRADER"];
const riskReviewers = ["RISK_ADVOCATE", "RISK_SKEPTIC"];
const portfolio = ["PORTFOLIO_MANAGER"];
const postDecisionRoles = new Set(["TRADER", "RISK_ADVOCATE", "RISK_SKEPTIC", "PORTFOLIO_MANAGER"]);
const agentTotal = analysts.length + debaters.length + proposers.length + riskReviewers.length + portfolio.length;

type EvidenceTab = "evidence" | "agents" | "debate";
type TicketStep = "idle" | "confirm" | "resize" | "reject";

export function RunScreen({
  activeRun,
  pipeline,
  approval,
  market,
  liveQuote,
  preparation,
  phase,
  busy,
  selectedSymbol,
  size,
  onSymbolChange,
  onSizeChange,
  onStart,
  onDecide,
  executionNetwork,
}: {
  activeRun: Run | null;
  pipeline: Pipeline | null;
  approval: Approval | null;
  market: MarketCollection | null;
  liveQuote: LiveMarketQuote | null;
  preparation: RunPreparation | null;
  phase: string;
  busy: boolean;
  selectedSymbol: string;
  size: string;
  onSymbolChange: (symbol: string) => void;
  onSizeChange: (value: string) => void;
  onStart: () => void;
  onDecide: (action: "APPROVE" | "REJECT", reason?: string) => void;
  executionNetwork: string;
}) {
  const [tab, setTab] = useState<EvidenceTab>("evidence");
  const artifacts = useMemo(() => new Map(pipeline?.artifacts.map((artifact) => [artifact.role, artifact])), [pipeline]);
  const intent = pipeline?.intent ?? null;
  const latency = pipeline ? pipeline.artifacts.reduce((sum, artifact) => sum + artifact.latency_ms, 0) / 1000 : null;
  const noTradeComplete = pipeline?.decision.outcome === "NO_TRADE";
  const agentProgress = noTradeComplete
    ? `${pipeline.artifacts.length} run · ${agentTotal - pipeline.artifacts.length} skipped`
    : `${pipeline?.artifacts.length ?? 0}/${agentTotal}`;

  return (
    <div className="flex flex-col gap-3">
      <section aria-label="Start a run" className="flex flex-wrap items-center gap-x-4 gap-y-2 px-1 py-1">
        <div className="flex gap-[3px] rounded-full bg-panel p-[3px]" role="group" aria-label="Select market">
          {symbols.map((symbol) => (
            <button
              key={symbol}
              className={`min-h-[30px] rounded-full border-0 px-4 text-sm font-bold transition ${selectedSymbol === symbol ? "bg-ink text-canvas" : "bg-transparent text-[#c9cad0] hover:text-ink"}`}
              onClick={() => onSymbolChange(symbol)}
              disabled={busy}
              aria-pressed={selectedSymbol === symbol}
            >
              {symbol}
            </button>
          ))}
        </div>
        <Fact label="As of" value={activeRun ? shortTime(activeRun.as_of) : "Now · on start"} />
        <Fact label="Analysis" value={activeRun ? `${title(activeRun.analysis_network)} public · live` : "Mainnet public · live"} />
        <Fact label="Execution" value={activeRun ? title(activeRun.execution_network) : "Paper"} />
        <span className="ml-auto text-muted">
          {activeRun ? `Run ${shortId(activeRun.id)}` : "No run yet"}
          {latency !== null && ` · ${latency.toFixed(0)}s · ${sumCost(pipeline!.artifacts)}`}
        </span>
        <button
          className="min-h-9 rounded-full border-[1.5px] border-accent bg-transparent px-5 text-sm font-bold text-accent transition hover:bg-accent/10 disabled:cursor-not-allowed disabled:opacity-50"
          onClick={onStart}
          disabled={busy}
        >
          {busy && <span className="mr-2 inline-block size-2 animate-pulse rounded-full bg-accent align-middle" aria-hidden />}{busy ? "Running analysis…" : "Run analysis"}
        </button>
      </section>

      <main className="grid gap-3 lg:grid-cols-[minmax(0,1fr)_384px]">
        <div className="flex min-w-0 flex-col gap-3">
          <OutcomeCard activeRun={activeRun} pipeline={pipeline} approval={approval} preparation={preparation} phase={phase} busy={busy} />
          <PlanCard symbol={selectedSymbol} market={market} liveQuote={liveQuote} intent={intent} />
        </div>

        {intent && pipeline ? (
          <ApprovalTicket intent={intent} pipeline={pipeline} approval={approval} preparation={preparation} liveQuote={liveQuote} size={size} busy={busy} onSizeChange={onSizeChange} onDecide={onDecide} executionNetwork={executionNetwork} />
        ) : (
          <section className="flex flex-col justify-center rounded-2xl bg-panel p-5" aria-label="Approval ticket">
            <h2 className="text-lg font-bold">Approval ticket</h2>
            <p className="mt-2 text-sm text-muted">
              {pipeline
                ? "No proposal was created, so there is nothing to approve."
                : "A proposal appears here after the Judge, Trader and Portfolio Manager finish. Nothing can be sent to the venue before you approve it."}
            </p>
          </section>
        )}

        <section aria-label="Evidence and agents" className="rounded-2xl bg-panel px-5 py-3.5 lg:col-span-2">
          <div className="flex flex-wrap items-center gap-1.5">
            <TabButton active={tab === "evidence"} onClick={() => setTab("evidence")}>Evidence</TabButton>
            <TabButton active={tab === "agents"} onClick={() => setTab("agents")}>Agents ({agentProgress})</TabButton>
            <TabButton active={tab === "debate"} onClick={() => setTab("debate")}>Bull vs Bear</TabButton>
            <ReadinessSummary preparation={preparation} />
          </div>
          <div className="mt-3 min-h-32" key={tab}>
            {tab === "evidence" && <EvidenceTabPanel market={market} preparation={preparation} />}
            {tab === "agents" && <AgentsTab artifacts={artifacts} noTradeComplete={noTradeComplete} />}
            {tab === "debate" && <DebateTab artifacts={artifacts} pipeline={pipeline} />}
          </div>
        </section>
      </main>
    </div>
  );
}

function Fact({ label, value }: { label: string; value: string }) {
  return (
    <span className="text-muted">
      {label} <b className="text-ink">{value}</b>
    </span>
  );
}

function TabButton({ active, onClick, children }: { active: boolean; onClick: () => void; children: React.ReactNode }) {
  return (
    <button
      className={`min-h-9 rounded-full border-0 px-[18px] text-sm font-bold transition ${active ? "bg-ink text-canvas" : "bg-[#2c2e35] text-ink hover:bg-[#363840]"}`}
      onClick={onClick}
      aria-pressed={active}
    >
      {children}
    </button>
  );
}

function ReadinessSummary({ preparation }: { preparation: RunPreparation | null }) {
  if (!preparation) return <span className="ml-auto text-muted">Evidence is collected when a run starts</span>;
  const failing = preparation.readiness.checks.filter((check) => !check.passed);
  const critical = failing.filter((check) => check.critical);
  if (!preparation.readiness.ready) {
    return <span className="ml-auto font-semibold text-negative">✕ Not ready · {critical.length} critical failure{critical.length === 1 ? "" : "s"}</span>;
  }
  return (
    <span className="ml-auto font-semibold text-positive">
      ✓ Evidence ready{failing.length > 0 ? ` · ${failing.length} optional warning${failing.length === 1 ? "" : "s"}` : ""}
    </span>
  );
}

function OutcomeCard({
  activeRun,
  pipeline,
  approval,
  preparation,
  phase,
  busy,
}: {
  activeRun: Run | null;
  pipeline: Pipeline | null;
  approval: Approval | null;
  preparation: RunPreparation | null;
  phase: string;
  busy: boolean;
}) {
  const outcome = pipeline?.decision.outcome ?? activeRun?.analysis_outcome ?? (preparation && !preparation.readiness.ready ? "NO_DECISION" : null);
  const notReady = preparation && !preparation.readiness.ready;
  const proposal = activeRun ? title(activeRun.proposal_disposition) : "Not created";
  const execution = approval?.status ? title(approval.status) : pipeline?.intent ? "Awaiting trader" : "Not submitted";
  const failedCritical = preparation?.readiness.checks.filter((check) => !check.passed && check.critical) ?? [];

  return (
    <section aria-label="Outcome" className="animate-fade-up rounded-2xl bg-panel px-4 py-3.5">
      <div className="flex flex-wrap items-center gap-x-5 gap-y-3">
        <div className="flex items-center gap-3">
          <span key={outcome ?? "none"} className={`animate-scale-in grid size-10 place-items-center rounded-xl text-lg font-bold ${outcomeIconTone(outcome)}`} aria-hidden>
            {outcomeIcon(outcome)}
          </span>
          <div>
            <div className="text-xs text-muted">Analysis outcome</div>
            <div className="text-lg font-bold">{outcome ? outcomeLabel(outcome) : busy ? "Analysing…" : "Not started"}</div>
          </div>
          {pipeline && <Badge tone="info">Confidence {pipeline.decision.confidence}</Badge>}
        </div>
        <div className="flex min-w-[260px] flex-1 flex-wrap gap-2">
          <Stage label="1 · Analysis" value={outcome ? outcomeLabel(outcome) : activeRun ? title(activeRun.status) : "Pending"} />
          <Stage label="2 · Proposal" value={proposal} />
          <Stage label="3 · Execution" value={execution} />
        </div>
      </div>
      {busy && <div className="mt-3 h-1 overflow-hidden rounded-full bg-line" role="progressbar" aria-label="Analysis in progress"><div className="animate-indeterminate h-full w-1/4 rounded-full bg-accent" /></div>}
      <p className="mt-2 text-[#d6d7dc]">
        {pipeline
          ? humaniseReportText(pipeline.decision.summary, pipeline.decision.evidence_ids)
          : notReady
            ? `${title(preparation.readiness.no_decision_reason ?? "Not ready")}. ${failedCritical.map((check) => `${title(check.name)}: ${title(check.reason)}`).join("; ")} No intent was created and this run is not counted as a win or a loss.`
            : phase}
      </p>
      {pipeline && !pipeline.intent && (
        <p className="mt-1 text-xs text-muted">
          {pipeline.decision.outcome === "NO_DECISION"
            ? "No trustworthy decision was reached."
            : pipeline.decision.outcome === "NO_TRADE"
              ? "No acceptable edge. This is a completed decision, not a failure."
              : pipeline.portfolio_review?.action === "REJECT"
                ? `The Portfolio Manager rejected this ${outcomeLabel(pipeline.decision.outcome)} call, so it was not proposed. The market judgment stands; only the proposal was vetoed.`
                : "This directional call produced no proposal."} No approval ticket or order was created.
        </p>
      )}
    </section>
  );
}

function Stage({ label, value }: { label: string; value: string }) {
  return (
    <div className="min-w-[130px] flex-1 rounded-[10px] border border-line px-2.5 py-1.5">
      <div className="text-[11px] text-muted">{label}</div>
      <div className="truncate font-bold">{value}</div>
    </div>
  );
}

function PlanCard({ symbol, market, liveQuote, intent }: { symbol: string; market: MarketCollection | null; liveQuote: LiveMarketQuote | null; intent: Intent | null }) {
  const live = liveQuote?.symbol === symbol ? liveQuote : null;
  const mark = live ? Number(live.mark_price) : market ? Number(market.mark_price) : intent ? Number(intent.limit_price) : null;
  const oraclePrice = live?.oracle_price ?? market?.oracle_price ?? null;
  const fundingPercent = live ? Number(live.funding_rate) * 100 : market ? Number(market.funding_rate) * 100 : null;
  const levels = intent
    ? [
        { key: "target", label: "Target", value: Number(intent.take_profit), tone: "#8fdcb0", dash: "6 5" },
        { key: "entry", label: "Entry", value: Number(intent.limit_price), tone: "#c9cad0", dash: "2 4" },
        { key: "stop", label: "Stop", value: Number(intent.stop_loss), tone: "#ff8f80", dash: "6 5" },
      ]
    : [];
  const all = [...levels.map((level) => level.value), ...(mark !== null ? [mark] : [])];
  const high = Math.max(...all, 0);
  const low = Math.min(...all, Infinity);
  const span = high - low || 1;
  const y = (value: number) => 12 + ((high - value) / span) * 176;

  return (
    <section aria-label="Price and plan" className="animate-fade-up flex min-h-[260px] flex-1 flex-col rounded-2xl bg-panel px-5 pt-[18px] pb-3 [animation-delay:60ms]">
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <span className="text-[34px] leading-tight font-bold">{mark !== null ? <AnimatedNumber value={mark} format={(value) => value.toLocaleString("en-US", { minimumFractionDigits: 1, maximumFractionDigits: 1 })} /> : "—"}</span>
        <span className="text-muted">{symbol} mark, USD</span>
        {fundingPercent !== null && <span className={fundingPercent > 0 ? "text-warning" : "text-positive"}>Funding {fundingPercent.toFixed(4)}%</span>}
        {oraclePrice !== null && <span className="text-muted">Oracle {money(oraclePrice)}</span>}
      </div>
      {levels.length > 0 && mark !== null ? (
        <div className="relative mt-5 min-h-[200px] flex-1">
          <svg className="absolute top-0 left-0 h-[200px] w-[calc(100%-120px)]" viewBox="0 0 620 200" preserveAspectRatio="none" role="img" aria-label={`${symbol} plan: target ${levels[0].value}, entry ${levels[1].value}, stop ${levels[2].value}`}>
            {levels.map((level) => (
              <path className="draw-line animate-draw" key={level.key} d={`M0 ${y(level.value)}H620`} stroke={level.tone} strokeDasharray={level.dash} vectorEffect="non-scaling-stroke" fill="none" />
            ))}
            <path d={`M0 ${y(mark)}H620`} stroke="#f2f2ee" strokeWidth="2" vectorEffect="non-scaling-stroke" fill="none" />
          </svg>
          {[...levels, { key: "mark", label: "Mark", value: mark, tone: "#f2f2ee", dash: "" }].map((level) => (
            <div
              key={level.key}
              className="absolute right-0 w-[108px] rounded-lg border bg-panel px-2 py-0.5 text-[11px] leading-snug"
              style={{ top: `${Math.min(y(level.value) - 17, 164)}px`, borderColor: level.tone, color: level.tone }}
            >
              <div>{level.label}</div>
              <b>{level.value.toLocaleString("en-US", { maximumFractionDigits: 1 })}</b>
            </div>
          ))}
        </div>
      ) : (
        <div className="mt-5 grid flex-1 place-items-center rounded-xl border border-dashed border-line-strong px-6 text-center text-sm text-muted">
          {mark !== null ? "Live mark is moving. Entry, target and stop appear after analysis." : "Waiting for the first live market quote."}
        </div>
      )}
      {live && (
        <div className="mt-2 flex flex-wrap justify-between gap-2 text-[11px] text-positive">
          <span>● LIVE MARK · updated {shortTime(live.available_at)}</span>
          <span>Open interest {Number(live.open_interest).toLocaleString("en-US", { maximumFractionDigits: 2 })}</span>
        </div>
      )}
      {market && (
        <div className="mt-2 flex flex-wrap justify-between gap-2 text-[11px] text-muted">
          <span>{market.source} · collected {shortTime(market.collected_at)}</span>
          <span>Bid / ask {market.best_bid && market.best_ask ? `${money(market.best_bid)} / ${money(market.best_ask)}` : "unavailable"}</span>
        </div>
      )}
    </section>
  );
}

function ApprovalTicket({
  intent,
  pipeline,
  approval,
  preparation,
  liveQuote,
  size,
  busy,
  onSizeChange,
  onDecide,
  executionNetwork,
}: {
  intent: Intent;
  pipeline: Pipeline;
  approval: Approval | null;
  preparation: RunPreparation | null;
  liveQuote: LiveMarketQuote | null;
  size: string;
  busy: boolean;
  onSizeChange: (value: string) => void;
  onDecide: (action: "APPROVE" | "REJECT", reason?: string) => void;
  executionNetwork: string;
}) {
  const [step, setStep] = useState<TicketStep>("idle");
  const [draft, setDraft] = useState(Number(size));
  const [reason, setReason] = useState("");
  const [gateOpen, setGateOpen] = useState(false);

  const isLong = intent.side === "BUY";
  const maxSize = Math.floor(Number(intent.notional));
  const notional = Number(size);
  const limit = Number(intent.limit_price);
  const liveMark = liveQuote?.symbol === intent.symbol ? Number(liveQuote.mark_price) : null;
  const entryDriftBps = liveMark === null ? null : Math.abs(liveMark - limit) / liveMark * 10_000;
  const downside = (notional * Math.abs(limit - Number(intent.stop_loss))) / limit;
  const upside = (notional * Math.abs(Number(intent.take_profit) - limit)) / limit;
  const quantity = notional / limit;
  const review = pipeline.portfolio_review;
  const crowding = preparation?.crowding;
  const done = Boolean(approval);
  const filled = approval?.status === "FILLED";

  return (
    <aside aria-label="Approval ticket" className="min-w-0">
      <section className="animate-slide-in flex h-full flex-col justify-between gap-2 rounded-2xl bg-accent p-4 text-canvas">
        <div className="flex items-center justify-between gap-2">
          <h2 className="m-0 text-[19px] font-bold">Approval ticket</h2>
          <span className="rounded-full border border-canvas px-2.5 py-0.5 text-xs font-bold">REV {intent.revision} · {shortId(intent.intent_id)}</span>
        </div>
        <div>
          <div className="font-bold">{isLong ? "↗ BUY / LONG" : "↘ SELL / SHORT"} {intent.symbol} · {executionNetwork} · rev {intent.revision}</div>
          <div className="flex flex-wrap items-baseline gap-x-2.5">
            <span className="text-[34px] leading-tight font-bold"><AnimatedNumber value={notional} format={money} /></span>
            <span>≈ {quantity.toFixed(5)} {intent.symbol} · {intent.leverage}×</span>
          </div>
        </div>
        <div className="flex gap-2">
          <div className="flex-1 rounded-xl bg-canvas p-2.5 text-ink">
            <div className="text-[11px] text-[#c9cad0]">Planned max downside</div>
            <div className="text-[21px] font-bold text-negative">−<AnimatedNumber value={downside} format={money} /></div>
            <div className="text-[11px] text-[#c9cad0]">Stop {money(intent.stop_loss)}</div>
          </div>
          <div className="flex-1 rounded-xl border-[1.5px] border-canvas p-2.5">
            <div className="text-[11px]">Planned upside, gross</div>
            <div className="text-[21px] font-bold">+<AnimatedNumber value={upside} format={money} /></div>
            <div className="text-[11px]">Take profit {money(intent.take_profit)}</div>
          </div>
        </div>
        <dl className="m-0 grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5">
          <dt>Order</dt><dd className="m-0 text-right font-bold">{title(intent.order_type)} {money(intent.limit_price)} · {intent.time_in_force}</dd>
          <dt>Live mark</dt><dd className="m-0 text-right font-bold">{liveMark === null ? "Waiting…" : money(liveMark)}</dd>
          <dt>Entry drift</dt><dd className={`m-0 text-right font-bold ${entryDriftBps !== null && entryDriftBps > 50 ? "text-negative" : ""}`}>{entryDriftBps === null ? "—" : `${entryDriftBps.toFixed(1)} bps · ${entryDriftBps > 50 ? "gate will reject" : "within gate"}`}</dd>
          <dt>Reduce-only</dt><dd className="m-0 text-right font-bold">{intent.reduce_only ? "Yes" : "No"}</dd>
          <dt>Reward / risk</dt><dd className="m-0 text-right font-bold">{downside > 0 ? `${(upside / downside).toFixed(2)}R` : "—"}</dd>
          <dt>Loss budget</dt><dd className="m-0 text-right font-bold">{pipeline.sizing ? money(pipeline.sizing.risk_budget) : "—"}</dd>
          <dt>ATR stop</dt><dd className="m-0 text-right font-bold">{pipeline.sizing ? `${money(pipeline.sizing.atr)} × 1.5` : "—"}</dd>
          <dt>Crowding</dt><dd className="m-0 text-right font-bold">{crowding ? `${crowding.score ?? "—"} · ${title(crowding.label ?? crowding.status)}` : "Not available"}</dd>
        </dl>
        <div className="space-y-0.5 border-t border-canvas/35 pt-2 text-xs">
          <div><b>Thesis:</b> {humaniseReportText(intent.thesis, pipeline.decision.evidence_ids)}</div>
          <div><b>Invalid if:</b> {humaniseReportText(intent.invalidation_condition, pipeline.decision.evidence_ids)}</div>
          {pipeline.risk_reviews.map((risk) => <div key={risk.role}><b>{title(risk.role)} · {risk.verdict.toLowerCase()}:</b> {humaniseReportText(risk.summary, risk.evidence_ids)}{risk.maximum_notional ? ` · cap ${money(risk.maximum_notional)}` : ""}</div>)}
          {review && <div><b>PM {review.action.toLowerCase()}:</b> {humaniseReportText(review.rationale)}</div>}
          {pipeline.decision.evidence_ids.length > 0 && <EvidenceReferences ids={pipeline.decision.evidence_ids} />}
        </div>
        <button
          className="flex min-h-12 items-center justify-between gap-2.5 rounded-xl border-[1.5px] border-canvas bg-transparent px-3.5 py-1 text-left font-bold disabled:opacity-60"
          onClick={() => setGateOpen(true)}
          disabled={!approval?.gate}
          aria-haspopup="dialog"
        >
          <span>{approval?.gate ? `Risk gate: ${approval.gate.checks.filter((check) => check.passed).length} of ${approval.gate.checks.length} checks pass` : "Risk gate runs when you approve"}</span>
          <span aria-hidden>{approval?.gate ? "View →" : "◐"}</span>
        </button>

        {!done && step === "idle" && (
          <div className="flex flex-col gap-2">
            <button className="animate-pulse-ring min-h-[46px] rounded-full border-0 bg-canvas font-bold text-ink transition active:scale-[0.98] disabled:opacity-50" onClick={() => setStep("confirm")} disabled={busy}>
              Approve revision {intent.revision}{notional < maxSize ? ` · ${money(notional)}` : ""}
            </button>
            <div className="flex gap-2">
              <button className="min-h-10 flex-1 rounded-full border-[1.5px] border-canvas bg-transparent font-bold disabled:opacity-50" onClick={() => { setDraft(Math.floor(notional * 0.75) || 1); setStep("resize"); }} disabled={busy}>Reduce size</button>
              <button className="min-h-10 flex-1 rounded-full border-[1.5px] border-canvas bg-transparent font-bold disabled:opacity-50" onClick={() => setStep("reject")} disabled={busy}>Reject</button>
            </div>
          </div>
        )}
        {!done && step === "confirm" && (
          <Panel>
            <b>Submit {isLong ? "BUY" : "SELL"} {money(notional)} {intent.symbol} to {executionNetwork}?</b>
            <span className="text-[13px]">The risk gate runs again first. Approval does not guarantee a fill.</span>
            <PanelButton primary onClick={() => { setStep("idle"); onDecide("APPROVE"); }} disabled={busy}>Confirm approval</PanelButton>
            <PanelButton onClick={() => setStep("idle")}>Back</PanelButton>
          </Panel>
        )}
        {!done && step === "resize" && (
          <Panel>
            <label className="font-bold" htmlFor="size">New size: {money(draft)}</label>
            <input id="size" className="accent-accent" type="range" min={1} max={maxSize} step={1} value={Math.min(draft, maxSize)} onChange={(event) => setDraft(Number(event.target.value))} />
            <span className="text-[13px]">You can only reduce. Approval sends the smaller size and creates a new revision before the gate runs.</span>
            <PanelButton primary onClick={() => { onSizeChange(String(Math.min(draft, maxSize))); setStep("idle"); }}>Use this size</PanelButton>
            <PanelButton onClick={() => setStep("idle")}>Back</PanelButton>
          </Panel>
        )}
        {!done && step === "reject" && (
          <Panel>
            <label className="font-bold" htmlFor="why">Reason (optional)</label>
            <input id="why" className="min-h-10 rounded-lg border border-line-strong bg-panel-soft px-3 text-ink outline-none focus:border-accent" type="text" maxLength={1000} value={reason} onChange={(event) => setReason(event.target.value)} />
            <PanelButton primary onClick={() => { setStep("idle"); onDecide("REJECT", reason.trim() || undefined); }} disabled={busy}>Reject proposal</PanelButton>
            <PanelButton onClick={() => setStep("idle")}>Back</PanelButton>
          </Panel>
        )}
        {done && (
          <div className="animate-scale-in rounded-2xl bg-canvas p-4 text-ink" role="status">
            <b>{filled ? `✓ Approved, filled on ${executionNetwork}` : approval?.status === "REJECTED" ? "Proposal rejected" : `✕ ${title(approval?.status ?? "stopped")}`}</b>
            <div className="mt-1 text-[13px]">{approval?.message}</div>
          </div>
        )}
      </section>

      {gateOpen && approval?.gate && <GateDialog approval={approval} onClose={() => setGateOpen(false)} />}
    </aside>
  );
}

function Panel({ children }: { children: React.ReactNode }) {
  return <div className="animate-fade-up flex flex-col gap-2 rounded-2xl bg-canvas p-3 text-ink">{children}</div>;
}

function PanelButton({ children, primary, ...props }: React.ButtonHTMLAttributes<HTMLButtonElement> & { primary?: boolean }) {
  return (
    <button className={`min-h-10 rounded-full font-bold disabled:opacity-50 ${primary ? "border-0 bg-accent text-canvas" : "border border-[#6b6e78] bg-transparent text-ink"}`} {...props}>
      {children}
    </button>
  );
}

function GateDialog({ approval, onClose }: { approval: Approval; onClose: () => void }) {
  const gate = approval.gate!;
  const failing = gate.checks.filter((check) => !check.passed).length;
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
      <button className="animate-fade-in absolute inset-0 h-full w-full cursor-default border-0 bg-black/70" aria-label="Close risk gate checks" onClick={onClose} />
      <section className="animate-scale-in relative max-h-full w-[min(660px,100%)] overflow-auto rounded-2xl border border-line-strong bg-panel px-6 py-5 text-ink shadow-2xl" role="dialog" aria-modal="true" aria-label="Risk gate checks">
        <div className="flex items-center justify-between gap-3">
          <h2 className="m-0 text-[19px] font-bold">Risk gate checks</h2>
          <button className="min-h-9 rounded-full border border-[#6b6e78] bg-transparent px-4" onClick={onClose}>Close</button>
        </div>
        <div className={`mt-0.5 mb-2 font-semibold ${failing ? "text-negative" : "text-positive"}`}>
          {failing ? `${failing} check${failing === 1 ? "" : "s"} failing` : `${gate.checks.length} of ${gate.checks.length} checks pass`} · {gate.limits_version}
        </div>
        <table className="w-full border-separate border-spacing-0 text-[13px]">
          <thead>
            <tr className="text-left text-muted">
              {["Check", "Observed", "Limit", "Result"].map((heading) => <th className="border-b border-line py-2 pr-2 font-medium" key={heading} scope="col">{heading}</th>)}
            </tr>
          </thead>
          <tbody>
            {gate.checks.map((check) => (
              <tr key={check.code}>
                <th className="border-b border-line py-[7px] pr-2 text-left font-normal" scope="row">{title(check.code)}</th>
                <td className="border-b border-line py-[7px] pr-2">{check.observed}</td>
                <td className="border-b border-line py-[7px] pr-2">{check.limit ?? "Policy"}</td>
                <td className={`border-b border-line py-[7px] pr-2 ${check.passed ? "text-positive" : "text-negative"}`}>{check.passed ? "✓ Pass" : "✕ Fail"}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <p className="mt-2 text-xs text-muted">{approval.message}</p>
      </section>
    </div>
  );
}

type EvidenceCard = { label: string; status: string; tone: "positive" | "negative" | "warning" | "neutral"; age?: string; source?: { short: string; full: string }; note?: string };

const toneStyles = {
  positive: { bar: "border-l-positive", text: "text-positive", chip: "bg-positive/10 text-positive" },
  negative: { bar: "border-l-negative", text: "text-negative", chip: "bg-negative/10 text-negative" },
  warning: { bar: "border-l-warning", text: "text-warning", chip: "bg-warning/10 text-warning" },
  neutral: { bar: "border-l-line-strong", text: "text-ink", chip: "bg-ink/10 text-ink" },
};

// "hyperliquid:mainnet:candle:BTC:15m:1797058800000" -> "Hyperliquid · mainnet · candle · BTC · 15m"
function sourceLabel(id: string) {
  const parts = id.split(":");
  const [venue, network, kind, symbol, ...rest] = parts;
  const interval = rest.find((part) => /^\d+[smhdw]$/.test(part));
  const short = [venue ? title(venue) : null, network, kind, symbol, interval].filter(Boolean).join(" · ");
  return { short: short || id, full: id };
}

function EvidenceTabPanel({ market, preparation }: { market: MarketCollection | null; preparation: RunPreparation | null }) {
  if (!market && !preparation) {
    return <p className="text-muted">No evidence yet. Starting a run collects market data, then freezes the run clock and checks readiness.</p>;
  }
  const cards: EvidenceCard[] = [];
  for (const check of preparation?.readiness.checks ?? []) {
    cards.push({
      label: title(check.name).replace(/ 24h$/, ", 24h") + (check.critical ? "" : " (optional)"),
      status: check.passed ? "✓ Ready" : check.critical ? "✕ Failed" : "! Warning",
      tone: check.passed ? "positive" : check.critical ? "negative" : "warning",
      age: check.age_seconds !== null ? formatAge(check.age_seconds) : undefined,
      source: check.source_id ? sourceLabel(check.source_id) : undefined,
      note: check.passed && check.reason.toUpperCase() === "AVAILABLE" ? undefined : title(check.reason),
    });
  }
  if (preparation?.crowding) {
    const crowding = preparation.crowding;
    const available = crowding.status === "AVAILABLE";
    cards.push({
      label: "Crowding score",
      status: available ? `${crowding.score ?? "—"} · ${title(crowding.label ?? "")}` : "Unavailable",
      tone: available ? "warning" : "neutral",
      note: `${available ? "" : `${title(crowding.status)} · `}${title(crowding.direction)} · ${crowding.version}`,
    });
  }
  if (preparation?.trend) {
    const trend = preparation.trend;
    const available = trend.status === "AVAILABLE";
    const direction = trend.direction ?? "Unavailable";
    cards.push({
      label: "Completed-candle trend",
      status: available ? `${direction} · ${trend.strength ?? 0}/100` : "Unavailable",
      tone: !available ? "neutral" : direction === "UP" ? "positive" : direction === "DOWN" ? "negative" : "neutral",
      note: available
        ? `1h ${Number(trend.return_1h_pct).toFixed(2)}% · 4h ${Number(trend.return_4h_pct).toFixed(2)}% · 24h ${Number(trend.return_24h_pct).toFixed(2)}%`
        : `${title(trend.status)} · ${trend.completed_bars} complete 1h bars`,
    });
  }
  if (preparation?.sentiment) {
    const sentiment = preparation.sentiment;
    cards.push(
      {
        label: "Fear & Greed",
        status: sentiment.fear_greed_value !== null
          ? `${sentiment.fear_greed_value} · ${title(sentiment.fear_greed_classification ?? "")}`
          : "Unavailable",
        tone: sentiment.fear_greed_value !== null ? "warning" : "neutral",
        note: sentiment.fear_greed_change_1d !== null
          ? `1d change ${sentiment.fear_greed_change_1d > 0 ? "+" : ""}${sentiment.fear_greed_change_1d}`
          : `${title(sentiment.status)} · ${sentiment.version}`,
      },
      {
        label: "BTC dominance",
        status: sentiment.btc_dominance !== null
          ? `${Number(sentiment.btc_dominance).toFixed(2)}%`
          : "Unavailable",
        tone: "neutral",
        note: sentiment.dominance_interpretation
          ? title(sentiment.dominance_interpretation)
          : `${title(sentiment.status)} · contextual only`,
      },
    );
  }
  if (market) {
    cards.push(
      { label: "Completed candles", status: market.completed_candles.toLocaleString("en-US"), tone: "positive", note: market.has_forming_candle ? "Forming candle labelled separately" : "No forming candle" },
      { label: "Funding observations", status: market.funding_observations.toLocaleString("en-US"), tone: "positive", note: `Current rate ${(Number(market.funding_rate) * 100).toFixed(4)}%` },
      { label: "Open interest", status: Number(market.open_interest).toLocaleString("en-US", { maximumFractionDigits: 2 }), tone: "neutral", note: `${market.symbol} contracts` },
    );
  }
  return (
    <div className="grid gap-3 [grid-template-columns:repeat(auto-fit,minmax(min(280px,100%),1fr))]">
      {cards.map((card, index) => {
        const styles = toneStyles[card.tone];
        return (
          <div
            className={`animate-fade-up min-w-0 rounded-xl border-l-[3px] bg-panel-soft px-4 py-3 transition hover:-translate-y-0.5 hover:bg-[#2b2c33] ${styles.bar}`}
            style={{ animationDelay: `${index * 45}ms` }}
            key={card.label}
          >
            <div className="flex items-start justify-between gap-3">
              <span className="min-w-0 text-ink-soft [overflow-wrap:anywhere]">{card.label}</span>
              <b className={`shrink-0 rounded-full px-2.5 py-0.5 text-xs ${styles.chip}`}>{card.status}</b>
            </div>
            {(card.age || card.source || card.note) && (
              <div className="mt-2 flex flex-wrap items-center gap-1.5 text-xs text-muted">
                {card.age && <span className="rounded-md bg-canvas/60 px-1.5 py-0.5 tabular-nums">⏱ {card.age}</span>}
                {card.source && <span className="max-w-full truncate rounded-md bg-canvas/60 px-1.5 py-0.5" title={card.source.full}>{card.source.short}</span>}
                {card.note && <span className="[overflow-wrap:anywhere]">{card.note}</span>}
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}

function formatAge(seconds: number) {
  if (seconds < 1) return "just now";
  if (seconds < 120) return `${Math.round(seconds)}s old`;
  if (seconds < 7200) return `${Math.round(seconds / 60)}m old`;
  return `${Math.round(seconds / 3600)}h old`;
}

function AgentsTab({ artifacts, noTradeComplete }: { artifacts: Map<string, Artifact>; noTradeComplete: boolean }) {
  if (artifacts.size === 0) return <p className="text-muted">Agent reports appear here once the pipeline completes.</p>;
  return (
    <div className="flex flex-col gap-2.5">
      <AgentGroup heading="Step 1 · three analysts in parallel (open for full report)" roles={analysts} artifacts={artifacts} noTradeComplete={noTradeComplete} expandable />
      <div className="flex flex-wrap gap-x-5 gap-y-2.5">
        <div className="flex-[2_1_300px]"><AgentGroup heading="Step 2 · debate in parallel" roles={debaters} artifacts={artifacts} noTradeComplete={noTradeComplete} /></div>
        <div className="flex-[2_1_300px]"><AgentGroup heading="Step 3 · decide and size in code" roles={proposers} artifacts={artifacts} noTradeComplete={noTradeComplete} /></div>
      </div>
      <div className="flex flex-wrap gap-x-5 gap-y-2.5">
        <div className="flex-[2_1_360px]"><AgentGroup heading="Step 4 · opposing risk reviews in parallel" roles={riskReviewers} artifacts={artifacts} noTradeComplete={noTradeComplete} /></div>
        <div className="flex-[1_1_220px]"><AgentGroup heading="Step 5 · portfolio verdict" roles={portfolio} artifacts={artifacts} noTradeComplete={noTradeComplete} /></div>
      </div>
    </div>
  );
}

function AgentGroup({ heading, roles, artifacts, noTradeComplete, expandable = false }: { heading: string; roles: string[]; artifacts: Map<string, Artifact>; noTradeComplete: boolean; expandable?: boolean }) {
  return (
    <div>
      <div className="mb-1 text-[12.5px] text-muted">{heading}</div>
      <div className="flex flex-wrap items-start gap-2">
        {roles.map((role) => {
          const artifact = artifacts.get(role);
          const skipped = !artifact && noTradeComplete && postDecisionRoles.has(role);
          const head = artifact ? `✓ ${title(role)}${headline(artifact)}` : `${skipped ? "⊘" : "○"} ${title(role)}`;
          const meta = artifact ? `${artifact.latency_ms / 1000}s · ${artifact.model} · ${money(artifact.cost_usd, 4)}` : skipped ? "Skipped · no trade proposed" : "Waiting";
          const summary = summarise(artifact);
          if (expandable && artifact) {
            const evidence = evidenceIds(artifact);
            return (
              <details className="animate-fade-up stagger min-w-[150px] flex-1 rounded-[10px] bg-panel-soft px-3 py-2 transition-colors open:bg-[#2b2c33]" style={{ "--i": roles.indexOf(role) } as React.CSSProperties} key={role}>
                <summary className="font-bold">{head}</summary>
                <p className="mt-1.5 mb-1 text-ink-soft">{summary}</p>
                <div className="text-xs text-muted">{meta}</div>
                {evidence.length > 0 && <EvidenceReferences ids={evidence} />}
              </details>
            );
          }
          return (
            <div className="animate-fade-up stagger min-w-[150px] flex-1 rounded-[10px] bg-panel-soft px-3 py-2" style={{ "--i": roles.indexOf(role) } as React.CSSProperties} key={role}>
              <b>{head}</b>
              <div className="text-xs text-muted">{summary ? `${truncate(summary, 70)} · ` : ""}{meta}</div>
            </div>
          );
        })}
      </div>
    </div>
  );
}

function DebateTab({ artifacts, pipeline }: { artifacts: Map<string, Artifact>; pipeline: Pipeline | null }) {
  const bull = artifacts.get("BULL_RESEARCHER");
  const bear = artifacts.get("BEAR_RESEARCHER");
  if (!bull && !bear) return <p className="text-muted">The Bull and Bear cases appear here after the debate step.</p>;
  return (
    <>
      <div className="flex flex-wrap items-start gap-2">
        <Case artifact={bull} side="BULL" />
        <Case artifact={bear} side="BEAR" />
      </div>
      {pipeline && (
        <div className="mt-2.5">
          <p><b>Judge:</b> {humaniseReportText(pipeline.decision.summary, pipeline.decision.evidence_ids)}</p>
          {pipeline.decision.evidence_ids.length > 0 && <EvidenceReferences ids={pipeline.decision.evidence_ids} />}
        </div>
      )}
    </>
  );
}

function Case({ artifact, side }: { artifact?: Artifact; side: "BULL" | "BEAR" }) {
  const bull = side === "BULL";
  const output = artifact?.output ?? {};
  const references = artifact ? evidenceIds(artifact) : [];
  return (
    <article className={`animate-fade-up min-w-[240px] flex-1 rounded-xl border px-3 py-2.5 ${bull ? "border-[#2f5a47]" : "border-[#5a3a38]"}`}>
      <div className={`font-bold ${bull ? "text-positive" : "text-negative"}`}>
        {bull ? "↗ Bull" : "↘ Bear"} · {typeof output.strength === "number" ? output.strength : "—"}
      </div>
      <p className="my-1">{typeof output.thesis === "string" ? humaniseReportText(output.thesis, references) : "Waiting"}</p>
      {typeof output.rebuttal === "string" && <div className="text-ink-soft"><b>Rebuttal:</b> {humaniseReportText(output.rebuttal, references)}</div>}
      {references.length > 0 && <EvidenceReferences ids={references} />}
    </article>
  );
}

function headline(artifact: Artifact) {
  const { stance, strength } = artifact.output;
  if (typeof stance === "number") return ` · ${stance > 20 ? "Bullish" : stance < -20 ? "Bearish" : "Neutral"} ${Math.abs(stance)}`;
  if (typeof strength === "number") return ` · ${strength}`;
  return "";
}

function summarise(artifact?: Artifact) {
  if (!artifact) return "";
  for (const key of ["summary", "thesis", "rationale"]) {
    const value = artifact.output[key];
    if (typeof value === "string") return humaniseReportText(value, evidenceIds(artifact));
  }
  return "";
}

function evidenceIds(artifact: Artifact) {
  const ids = artifact.output.evidence_ids;
  return Array.isArray(ids) ? ids.filter((id): id is string => typeof id === "string") : [];
}

function EvidenceReferences({ ids }: { ids: string[] }) {
  return (
    <div className="mt-2 flex flex-wrap gap-1 text-xs text-muted" aria-label="Evidence references">
      {ids.map((id, index) => <span className="rounded bg-canvas/60 px-1.5 py-0.5" title={id} key={id}>E{index + 1} · {shortId(id)}</span>)}
    </div>
  );
}

function humaniseReportText(value: string, evidence: string[] = []) {
  let rendered = value;
  evidence.forEach((id, index) => {
    rendered = rendered.replaceAll(id, `E${index + 1}`);
  });
  return rendered.replace(/-?\d+\.\d{7,}/g, (match) => formatReportNumber(match));
}

function formatReportNumber(value: string) {
  const number = Number(value);
  if (!Number.isFinite(number)) return value;
  const magnitude = Math.abs(number);
  const maximumFractionDigits = magnitude >= 1000 ? 2 : magnitude >= 1 ? 4 : 8;
  return number.toLocaleString("en-US", { maximumFractionDigits, useGrouping: magnitude >= 1000 });
}

function truncate(value: string, length: number) {
  return value.length > length ? `${value.slice(0, length - 1)}…` : value;
}

function outcomeLabel(outcome: string) {
  return outcome === "LONG" ? "↗ LONG" : outcome === "SHORT" ? "↘ SHORT" : outcome === "NO_DECISION" ? "⊘ NO_DECISION" : outcome === "NO_TRADE" ? "— NO_TRADE" : title(outcome);
}

function outcomeIcon(outcome: string | null) {
  return outcome === "LONG" ? "↗" : outcome === "SHORT" ? "↘" : outcome === "NO_DECISION" ? "⊘" : outcome === "NO_TRADE" ? "—" : "·";
}

function outcomeIconTone(outcome: string | null) {
  if (outcome === "LONG") return "bg-[#17352a] text-positive";
  if (outcome === "SHORT") return "bg-[#3b1d22] text-negative";
  if (outcome === "NO_TRADE" || outcome === "NO_DECISION") return "bg-[#3b2b18] text-warning";
  return "bg-panel-soft text-muted";
}
