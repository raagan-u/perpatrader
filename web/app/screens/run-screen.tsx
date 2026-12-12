import { useMemo, useState } from "react";

import { ConfirmDialog } from "../components/confirm-dialog";
import { Badge, Button, EmptyState, InlineNotice, Metric, ScreenHeader, Surface } from "../components/ui";
import { money, shortId, shortTime, sumCost, title } from "../lib/format";
import type { Approval, Artifact, Intent, MarketCollection, Pipeline, Run, RunPreparation } from "../lib/types";

const stages = [
  "MARKET_ANALYST",
  "DERIVATIVES_ANALYST",
  "SENTIMENT_ANALYST",
  "BULL_RESEARCHER",
  "BEAR_RESEARCHER",
  "JUDGE",
  "TRADER",
  "PORTFOLIO_MANAGER",
];

const symbols = ["BTC", "ETH", "SOL"] as const;

export function RunScreen({
  activeRun,
  pipeline,
  approval,
  market,
  preparation,
  phase,
  busy,
  selectedSymbol,
  size,
  onSymbolChange,
  onSizeChange,
  onStart,
  onDecide,
}: {
  activeRun: Run | null;
  pipeline: Pipeline | null;
  approval: Approval | null;
  market: MarketCollection | null;
  preparation: RunPreparation | null;
  phase: string;
  busy: boolean;
  selectedSymbol: string;
  size: string;
  onSymbolChange: (symbol: string) => void;
  onSizeChange: (value: string) => void;
  onStart: () => void;
  onDecide: (action: "APPROVE" | "REJECT") => void;
}) {
  const artifacts = useMemo(
    () => new Map(pipeline?.artifacts.map((artifact) => [artifact.role, artifact])),
    [pipeline],
  );
  const outcome = pipeline?.decision.outcome ?? activeRun?.analysis_outcome;

  return (
    <div className="space-y-4">
      <ScreenHeader
        eyebrow="Decision run"
        title="Evidence to execution"
        description="Follow the market snapshot, independent research and every safety hand-off before an order reaches paper execution."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <div className="flex rounded-lg border border-line bg-panel p-1" aria-label="Select market">
              {symbols.map((symbol) => (
                <button
                  key={symbol}
                  className={`rounded-md px-3 py-2 text-[11px] font-bold transition ${selectedSymbol === symbol ? "bg-ink text-canvas" : "text-muted hover:text-ink"}`}
                  onClick={() => onSymbolChange(symbol)}
                  disabled={busy}
                  aria-pressed={selectedSymbol === symbol}
                >
                  {symbol}
                </button>
              ))}
            </div>
            <Button variant="primary" onClick={onStart} disabled={busy}>
              {busy ? "Running analysis…" : `Run ${selectedSymbol} analysis`}
              <span aria-hidden>↗</span>
            </Button>
          </div>
        }
      />

      <div className="grid grid-cols-2 gap-px overflow-hidden rounded-xl border border-line bg-line lg:grid-cols-4">
        <Metric label="Run status" value={activeRun?.status ? title(activeRun.status) : "Not started"} />
        <Metric label="As of" value={activeRun ? shortTime(activeRun.as_of) : "Live on start"} />
        <Metric label="Analysis" value={outcome ? title(outcome) : "Pending"} tone={outcomeTone(outcome)} />
        <Metric label="Confidence" value={pipeline ? `${pipeline.decision.confidence}/100` : "—"} detail={pipeline ? `${pipeline.decision.evidence_ids.length} cited inputs` : "Awaiting a completed judge decision"} />
      </div>

      {activeRun && (
        <div className="grid gap-px overflow-hidden rounded-xl border border-line bg-line sm:grid-cols-3">
          <LifecycleStep number="1" label="Analysis" value={outcome ? title(outcome) : title(activeRun.status)} complete={Boolean(outcome)} />
          <LifecycleStep number="2" label="Proposal" value={title(activeRun.proposal_disposition)} complete={activeRun.proposal_disposition !== "NOT_CREATED" && activeRun.proposal_disposition !== "PENDING"} />
          <LifecycleStep number="3" label="Execution" value={approval?.status ? title(approval.status) : pipeline?.intent ? "Awaiting trader" : "Not created"} complete={approval?.status === "FILLED"} />
        </div>
      )}

      {(market || preparation) && <EvidenceReadiness market={market} preparation={preparation} />}

      <Surface
        className="p-5"
        title={
          <div>
            <p className="mb-1 text-[10px] font-bold tracking-[0.12em] text-positive uppercase">Agent pipeline</p>
            <h2 className="text-base font-semibold text-ink">{phase}</h2>
          </div>
        }
        meta={busy ? <span className="text-warning">● In progress</span> : <span>Durable artifacts</span>}
      >
        <div className="mt-5 grid gap-2 sm:grid-cols-2 xl:grid-cols-4">
          {stages.map((stage, index) => {
            const artifact = artifacts.get(stage);
            const running = busy && !pipeline && index === 0;
            return <AgentStage key={stage} stage={stage} artifact={artifact} running={running} number={index + 1} />;
          })}
        </div>

        {!activeRun && !busy && (
          <EmptyState title="No analysis run selected" body="Choose BTC, ETH or SOL and start a run. The desk will collect evidence before any model is called." />
        )}

        {pipeline && <DecisionSummary pipeline={pipeline} />}
      </Surface>

      {pipeline && !pipeline.intent && (
        <InlineNotice
          title={pipeline.decision.outcome === "NO_DECISION" ? "No trustworthy decision" : "No trade is the decision"}
          tone={pipeline.decision.outcome === "NO_DECISION" ? "warning" : "success"}
        >
          {pipeline.decision.summary} No approval ticket or order was created.
        </InlineNotice>
      )}

      {pipeline?.intent && (
        <ApprovalTicket
          intent={pipeline.intent}
          pipeline={pipeline}
          approval={approval}
          size={size}
          busy={busy}
          onSizeChange={onSizeChange}
          onDecide={onDecide}
        />
      )}
    </div>
  );
}

function EvidenceReadiness({
  market,
  preparation,
}: {
  market: MarketCollection | null;
  preparation: RunPreparation | null;
}) {
  const fundingPercent = market ? Number(market.funding_rate) * 100 : null;
  return (
    <Surface
      title={<h2 className="text-sm font-semibold">Point-in-time evidence</h2>}
      meta={market ? `${market.source} · collected ${shortTime(market.collected_at)}` : "Preparing evidence"}
    >
      {market && (
        <div className="grid grid-cols-2 gap-px bg-line lg:grid-cols-6">
          <Metric label="Mark" value={money(market.mark_price)} />
          <Metric label="Oracle" value={money(market.oracle_price)} />
          <Metric label="Funding" value={`${fundingPercent?.toFixed(4)}%`} tone={fundingPercent && fundingPercent > 0 ? "warning" : undefined} />
          <Metric label="Open interest" value={Number(market.open_interest).toLocaleString("en-US", { maximumFractionDigits: 2 })} detail={market.symbol} />
          <Metric label="Completed candles" value={String(market.completed_candles)} detail={market.has_forming_candle ? "Forming candle labelled separately" : "No forming candle"} />
          <Metric label="Top of book" value={market.best_bid && market.best_ask ? `${money(market.best_bid)} / ${money(market.best_ask)}` : "Unavailable"} detail="Bid / ask" />
        </div>
      )}
      {preparation && (
        <div className="border-t border-line p-4">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
            <div><strong className="text-xs text-ink">Decision readiness</strong><span className="ml-2 text-[9px] text-muted">{preparation.readiness.policy_version}</span></div>
            <div className="flex gap-2">
              <Badge tone={preparation.readiness.ready ? "positive" : "negative"}>{preparation.readiness.ready ? "✓ Ready" : `× ${title(preparation.readiness.no_decision_reason ?? "not ready")}`}</Badge>
              {preparation.crowding && <Badge tone={preparation.crowding.status === "AVAILABLE" ? "info" : "warning"}>Crowding {preparation.crowding.score ?? "—"} · {title(preparation.crowding.label ?? preparation.crowding.status)}</Badge>}
            </div>
          </div>
          <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-4">
            {preparation.readiness.checks.map((check) => (
              <div className={`rounded-lg border p-3 ${check.passed ? "border-positive/20 bg-positive/5" : check.critical ? "border-negative/30 bg-negative/5" : "border-warning/30 bg-warning/5"}`} key={check.name}>
                <div className="flex items-center justify-between gap-2"><strong className="text-[10px] text-ink">{title(check.name)}</strong><span className={check.passed ? "text-positive" : check.critical ? "text-negative" : "text-warning"}>{check.passed ? "✓" : "!"}</span></div>
                <p className="mt-1 text-[9px] text-muted">{title(check.reason)}{check.age_seconds !== null ? ` · ${check.age_seconds}s old` : ""} · {check.critical ? "critical" : "optional"}</p>
              </div>
            ))}
          </div>
        </div>
      )}
    </Surface>
  );
}

function LifecycleStep({
  number,
  label,
  value,
  complete,
}: {
  number: string;
  label: string;
  value: string;
  complete: boolean;
}) {
  return (
    <div className="flex items-center gap-3 bg-panel px-4 py-3">
      <span className={`grid size-6 place-items-center rounded-full border text-[10px] font-bold ${complete ? "border-positive text-positive" : "border-line-strong text-muted"}`}>
        {complete ? "✓" : number}
      </span>
      <div className="min-w-0">
        <span className="block text-[9px] font-semibold tracking-[0.1em] text-muted uppercase">{label}</span>
        <strong className="block truncate text-xs text-ink">{value}</strong>
      </div>
    </div>
  );
}

function AgentStage({
  stage,
  artifact,
  running,
  number,
}: {
  stage: string;
  artifact?: Artifact;
  running: boolean;
  number: number;
}) {
  const summary = artifactSummary(artifact);
  return (
    <article className={`min-w-0 rounded-lg border p-3 ${artifact ? "border-positive/30 bg-positive/5" : running ? "border-warning/40 bg-warning/5" : "border-line bg-canvas/50"}`}>
      <div className="flex items-start gap-2.5">
        <span className={`grid size-6 shrink-0 place-items-center rounded-full border text-[9px] font-bold ${artifact ? "border-positive text-positive" : running ? "border-warning text-warning" : "border-line-strong text-muted"}`}>
          {artifact ? "✓" : number}
        </span>
        <div className="min-w-0 flex-1">
          <strong className="block truncate text-[10px] tracking-[0.04em] text-ink uppercase">{title(stage)}</strong>
          <span className="mt-1 block truncate text-[9px] text-muted">
            {artifact ? `${artifact.model} · ${artifact.latency_ms}ms` : running ? "Working…" : "Waiting"}
          </span>
        </div>
      </div>
      {summary && <p className="mt-3 line-clamp-3 text-[10px] leading-4 text-ink-soft">{summary}</p>}
    </article>
  );
}

function DecisionSummary({ pipeline }: { pipeline: Pipeline }) {
  const decision = pipeline.decision;
  return (
    <div className="mt-5 grid gap-4 border-t border-line pt-5 lg:grid-cols-[auto_minmax(0,1fr)_auto] lg:items-start">
      <Badge tone={outcomeBadge(decision.outcome)}>{decision.outcome}</Badge>
      <div>
        <strong className="block text-sm leading-6 text-ink">{decision.summary}</strong>
        <p className="mt-1 text-[10px] text-muted">
          {decision.evidence_ids.length} evidence items cited · {sumCost(pipeline.artifacts)} model cost
        </p>
      </div>
      <span className="text-xs font-semibold tabular-nums text-ink-soft">Confidence {decision.confidence}/100</span>
    </div>
  );
}

function ApprovalTicket({
  intent,
  pipeline,
  approval,
  size,
  busy,
  onSizeChange,
  onDecide,
}: {
  intent: Intent;
  pipeline: Pipeline;
  approval: Approval | null;
  size: string;
  busy: boolean;
  onSizeChange: (value: string) => void;
  onDecide: (action: "APPROVE" | "REJECT") => void;
}) {
  const [confirmApproval, setConfirmApproval] = useState(false);
  const isLong = intent.side === "BUY";
  const risk = Math.abs(Number(intent.limit_price) - Number(intent.stop_loss));
  const reward = Math.abs(Number(intent.take_profit) - Number(intent.limit_price));
  const quantity = Number(intent.notional) / Number(intent.limit_price);

  return (
    <>
    <Surface className="p-5">
      <div className="flex flex-wrap items-start justify-between gap-4 border-b border-line pb-5">
        <div>
          <p className="mb-1 text-[10px] font-bold tracking-[0.12em] text-positive uppercase">Approval ticket</p>
          <div className="flex items-center gap-2">
            <h2 className="text-xl font-semibold">{intent.symbol}</h2>
            <Badge tone={isLong ? "positive" : "negative"}>{isLong ? "↗ BUY / LONG" : "↘ SELL / SHORT"}</Badge>
          </div>
          <p className="mt-2 text-xs text-muted">
            {money(intent.notional)} ≈ {quantity.toFixed(5)} {intent.symbol} · {intent.leverage}× · PAPER
          </p>
        </div>
        <div className="text-right text-[10px] text-muted">
          <span className="block rounded border border-line-strong px-2 py-1 font-bold text-ink">REV {intent.revision}</span>
          <span className="mt-2 block">{shortId(intent.intent_id)}</span>
        </div>
      </div>

      <div className="mt-5 grid gap-6 xl:grid-cols-[minmax(0,1.6fr)_minmax(280px,.7fr)]">
        <div className="min-w-0 space-y-5">
          <div className="grid grid-cols-2 gap-px overflow-hidden rounded-lg border border-line bg-line md:grid-cols-4">
            <Metric label="Limit · TIF" value={money(intent.limit_price)} detail={`${title(intent.order_type)} · ${intent.time_in_force}`} />
            <Metric label="Stop loss" value={money(intent.stop_loss)} tone="negative" detail={`${risk.toFixed(2)} points risk`} />
            <Metric label="Take profit" value={money(intent.take_profit)} tone="positive" detail={`${reward.toFixed(2)} points upside`} />
            <Metric label="Reward / risk" value={risk > 0 ? `${(reward / risk).toFixed(2)}R` : "—"} detail={intent.reduce_only ? "Reduce-only" : "Opening order"} />
          </div>

          <div className="grid gap-5 md:grid-cols-2">
            <div>
              <h3 className="mb-2 text-[10px] font-bold tracking-[0.1em] text-muted uppercase">Thesis</h3>
              <p className="text-xs leading-5 text-ink-soft">{intent.thesis}</p>
            </div>
            <div>
              <h3 className="mb-2 text-[10px] font-bold tracking-[0.1em] text-muted uppercase">Invalidation</h3>
              <p className="text-xs leading-5 text-ink-soft">{intent.invalidation_condition}</p>
            </div>
          </div>

          <div className="flex flex-wrap gap-2">
            <Badge tone="info">{pipeline.decision.confidence}% confidence</Badge>
            <Badge>{pipeline.decision.evidence_ids.length} cited inputs</Badge>
            <Badge tone={pipeline.portfolio_review?.action === "REJECT" ? "negative" : "positive"}>
              PM {pipeline.portfolio_review?.action ?? "pending"}
            </Badge>
          </div>
          {pipeline.portfolio_review?.rationale && <p className="text-xs leading-5 text-muted">Portfolio Manager: {pipeline.portfolio_review.rationale}</p>}
        </div>

        <div className="rounded-xl border border-line bg-canvas/60 p-4">
          <label className="flex justify-between gap-3 text-[11px] font-bold text-ink" htmlFor="approved-notional">
            Approved notional
            <span className="font-normal text-muted">max {money(intent.notional)}</span>
          </label>
          <div className="mt-2 flex items-center rounded-lg border border-line-strong bg-panel-soft focus-within:border-positive">
            <span className="pl-3 text-sm text-muted">$</span>
            <input
              id="approved-notional"
              className="min-w-0 flex-1 bg-transparent px-2 py-3 text-sm font-bold text-ink tabular-nums outline-none"
              type="number"
              min="1"
              max={intent.notional}
              value={size}
              onChange={(event) => onSizeChange(event.target.value)}
              disabled={Boolean(approval) || busy}
            />
          </div>
          <p className="mt-2 text-[10px] leading-4 text-muted">You may only reduce size. A reduction creates an immutable intent revision before the gate runs.</p>

          {!approval ? (
            <div className="mt-4 grid grid-cols-[.8fr_1.2fr] gap-2">
              <Button variant="danger" onClick={() => onDecide("REJECT")} disabled={busy}>Reject</Button>
              <Button variant="primary" onClick={() => setConfirmApproval(true)} disabled={busy}>Approve & gate</Button>
            </div>
          ) : (
            <div className={`mt-4 rounded-lg border p-3 ${approval.status === "FILLED" ? "border-positive/40 bg-positive/10" : "border-negative/40 bg-negative/10"}`}>
              <strong className="block text-xs text-ink">{title(approval.status)}</strong>
              <span className="mt-1 block text-[10px] leading-4 text-muted">{approval.message}</span>
            </div>
          )}
        </div>
      </div>

      {approval?.gate && (
        <div className="mt-6 border-t border-line pt-5">
          <div className="mb-3 flex items-center justify-between gap-4">
            <div>
              <h3 className="text-sm font-semibold">Deterministic risk gate</h3>
              <p className="mt-1 text-[10px] text-muted">{approval.gate.limits_version}</p>
            </div>
            <Badge tone={approval.gate.passed ? "positive" : "negative"}>{approval.gate.passed ? "✓ All checks passed" : "× Blocked"}</Badge>
          </div>
          <div className="overflow-x-auto rounded-lg border border-line">
            <table className="w-full border-collapse text-left text-[10px]">
              <thead className="bg-canvas/60 text-muted uppercase">
                <tr><th className="px-3 py-2">Result</th><th className="px-3 py-2">Check</th><th className="px-3 py-2">Observed</th><th className="px-3 py-2">Limit / policy</th></tr>
              </thead>
              <tbody>
                {approval.gate.checks.map((check) => (
                  <tr className="border-t border-line" key={check.code}>
                    <td className={`px-3 py-2 font-bold ${check.passed ? "text-positive" : "text-negative"}`}>{check.passed ? "✓ Pass" : "× Fail"}</td>
                    <td className="px-3 py-2 font-semibold text-ink">{title(check.code)}</td>
                    <td className="px-3 py-2 text-muted tabular-nums">{check.observed}</td>
                    <td className="px-3 py-2 text-muted tabular-nums">{check.limit ?? "Policy"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </Surface>
    <ConfirmDialog
      open={confirmApproval}
      eyebrow="Execution confirmation"
      title={`Submit ${intent.side} ${money(size)} ${intent.symbol} to PAPER?`}
      description="The deterministic risk gate runs again first. Approval does not guarantee a fill, and the resulting revision is immutable."
      details={<div className="grid grid-cols-2 gap-3"><span><small className="block text-[9px] text-muted">Limit</small>{money(intent.limit_price)}</span><span><small className="block text-[9px] text-muted">Protection</small>{money(intent.stop_loss)} stop</span></div>}
      confirmLabel={`Confirm ${intent.side}`}
      busy={busy}
      onClose={() => setConfirmApproval(false)}
      onConfirm={() => { setConfirmApproval(false); onDecide("APPROVE"); }}
    />
    </>
  );
}

function artifactSummary(artifact?: Artifact) {
  if (!artifact) return null;
  const output = artifact.output;
  for (const key of ["summary", "thesis", "rationale", "invalidation_condition"]) {
    const value = output[key];
    if (typeof value === "string") return value;
  }
  return null;
}

function outcomeTone(outcome?: string | null): "positive" | "negative" | "warning" | undefined {
  if (outcome === "LONG") return "positive";
  if (outcome === "SHORT") return "negative";
  if (outcome === "NO_TRADE" || outcome === "NO_DECISION") return "warning";
  return undefined;
}

function outcomeBadge(outcome: string): "positive" | "negative" | "warning" | "neutral" {
  if (outcome === "LONG") return "positive";
  if (outcome === "SHORT") return "negative";
  if (outcome === "NO_TRADE" || outcome === "NO_DECISION") return "warning";
  return "neutral";
}
