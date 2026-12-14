import { useMemo, useState } from "react";

import { EmptyState } from "../components/ui";
import { money, shortId, shortTime, title } from "../lib/format";
import type { LatencyReport, PastResults, Run, RunEvent } from "../lib/types";

const outcomes = ["ANY", "LONG", "SHORT", "NO_TRADE", "NO_DECISION"] as const;
const dateRanges = [
  { id: "7d", label: "Last 7 days", days: 7 },
  { id: "today", label: "Today", days: 1 },
  { id: "30d", label: "Last 30 days", days: 30 },
  { id: "all", label: "All time", days: Infinity },
] as const;

const field = "min-h-9 rounded-[10px] border border-line-strong bg-panel-soft px-2.5 text-ink outline-none focus:border-accent";

export function HistoryScreen({
  latency,
  pastResults,
  runs,
  selectedRun,
  events,
  loadingEvents,
  onSelect,
  onOpenRun,
}: {
  latency: LatencyReport | null;
  pastResults: PastResults | null;
  runs: Run[];
  selectedRun: Run | null;
  events: RunEvent[];
  loadingEvents: boolean;
  onSelect: (run: Run) => void;
  onOpenRun: (run: Run) => void;
}) {
  const [range, setRange] = useState<(typeof dateRanges)[number]["id"]>("7d");
  const [symbol, setSymbol] = useState("ALL");
  const [network, setNetwork] = useState("ANY");
  const [outcome, setOutcome] = useState<(typeof outcomes)[number]>("ANY");
  const [proposal, setProposal] = useState("ANY");
  const [status, setStatus] = useState("ANY");
  const [query, setQuery] = useState("");
  const [now] = useState(() => Date.now());

  const proposals = useMemo(() => unique(runs.map((run) => run.proposal_disposition)), [runs]);
  const statuses = useMemo(() => unique(runs.map((run) => run.status)), [runs]);
  const networks = useMemo(() => unique(runs.map((run) => run.execution_network)), [runs]);

  const filtered = useMemo(() => {
    const days = dateRanges.find((candidate) => candidate.id === range)?.days ?? Infinity;
    const cutoff = days === 1 ? new Date(now).setHours(0, 0, 0, 0) : now - days * 86_400_000;
    const needle = query.trim().toLowerCase();
    return runs.filter(
      (run) =>
        new Date(run.created_at).getTime() >= cutoff &&
        (symbol === "ALL" || run.symbol === symbol) &&
        (network === "ANY" || run.execution_network === network) &&
        (outcome === "ANY" || run.analysis_outcome === outcome) &&
        (proposal === "ANY" || run.proposal_disposition === proposal) &&
        (status === "ANY" || run.status === status) &&
        (!needle || run.id.toLowerCase().includes(needle)),
    );
  }, [network, now, outcome, proposal, query, range, runs, status, symbol]);

  return (
    <main className="flex flex-col gap-2.5">
      <h1 className="m-0 text-[22px] font-bold">History</h1>

      <section aria-label="Filters" className="animate-fade-up flex flex-wrap items-end gap-x-3 gap-y-2 rounded-2xl bg-panel px-4 py-3">
        <Filter label="Date" id="d" value={range} onChange={(value) => setRange(value as typeof range)} options={dateRanges.map((item) => [item.id, item.label])} />
        <Filter label="Symbol" id="s" value={symbol} onChange={setSymbol} options={[["ALL", "All symbols"], ["BTC", "BTC"], ["ETH", "ETH"], ["SOL", "SOL"]]} />
        <Filter label="Network" id="n" value={network} onChange={setNetwork} options={[["ANY", "Any"], ...networks.map((value): [string, string] => [value, title(value)])]} />
        <Filter label="Analysis outcome" id="a" value={outcome} onChange={(value) => setOutcome(value as typeof outcome)} options={outcomes.map((value) => [value, value === "ANY" ? "Any" : value])} />
        <Filter label="Proposal" id="p" value={proposal} onChange={setProposal} options={[["ANY", "Any"], ...proposals.map((value): [string, string] => [value, title(value)])]} />
        <Filter label="Run status" id="x" value={status} onChange={setStatus} options={[["ANY", "Any"], ...statuses.map((value): [string, string] => [value, title(value)])]} />
        <div className="flex flex-col gap-1">
          <label className="text-xs text-muted" htmlFor="q">Run ID</label>
          <input id="q" className={`${field} w-44`} type="search" placeholder="Paste a run ID" value={query} onChange={(event) => setQuery(event.target.value)} />
        </div>
      </section>

      <LatencyPanel latency={latency} />

      <OutcomesPanel pastResults={pastResults} />

      <section aria-label="Runs" className="animate-fade-up overflow-x-auto rounded-2xl bg-panel px-4 py-3">
        {runs.length === 0 ? (
          <EmptyState title="No runs yet" body="Start an analysis from the Run screen. Every run, including abstentions and failures, is recorded here." />
        ) : filtered.length === 0 ? (
          <EmptyState title="No runs match these filters" body={`Nothing in ${dateRanges.find((item) => item.id === range)?.label.toLowerCase()} matches. Runs may have ended in NO_TRADE or been rejected.`} action={<button className="border-0 bg-transparent font-semibold text-accent hover:underline" onClick={() => setRange("all")}>Show all time</button>} />
        ) : (
          <table className="w-full min-w-[860px] border-separate border-spacing-0 text-[13px]">
            <thead>
              <tr>
                {["Time (UTC), run", "Symbol", "Outcome", "Proposal", "Run status", "Network", "Created by"].map((heading) => (
                  <th className="border-b border-line py-2 pr-2 text-left font-medium text-muted" key={heading} scope="col">{heading}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {filtered.map((run, runIndex) => {
                const selected = selectedRun?.id === run.id;
                return (
                  <tr key={run.id} style={{ "--i": Math.min(runIndex, 12) } as React.CSSProperties} className={`group animate-fade-up stagger cursor-pointer transition-colors ${selected ? "bg-accent/10" : "hover:bg-panel-soft/60"}`} onClick={() => onSelect(run)} aria-selected={selected}>
                    <th className="border-b border-line py-2 pr-2 text-left font-bold group-last:border-b-0" scope="row">
                      {shortTime(run.created_at)}
                      <div className="font-normal text-muted">#{shortId(run.id)}</div>
                    </th>
                    <Cell>{run.symbol}</Cell>
                    <Cell><span className={outcomeColor(run.analysis_outcome)}>{outcomeLabel(run.analysis_outcome)}</span></Cell>
                    <Cell>{title(run.proposal_disposition)}</Cell>
                    <Cell>{title(run.status)}</Cell>
                    <Cell>{title(run.execution_network)}</Cell>
                    <Cell>{run.created_by}</Cell>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </section>

      {selectedRun && (
        <div className="grid items-start gap-2.5 lg:grid-cols-[minmax(0,1.6fr)_minmax(280px,1fr)]">
          <Reconstruction run={selectedRun} events={events} loading={loadingEvents} onOpen={onOpenRun} />
          <RunMetrics events={events} />
        </div>
      )}
    </main>
  );
}

function OutcomesPanel({ pastResults }: { pastResults: PastResults | null }) {
  const directional = pastResults?.all_symbols?.directional;
  const abstained = pastResults?.all_symbols?.no_trade;
  return (
    <section aria-label="Decision track record" className="animate-fade-up rounded-2xl bg-panel px-4 py-3">
      <div className="mb-2 flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="m-0 text-sm font-bold">Decision track record</h2>
        <span className="text-xs text-muted">Scored {pastResults?.horizon_hours ?? 24}h after each decision · net of assumed fees and funding · given to the Portfolio Manager</span>
      </div>
      {!pastResults || pastResults.scored === 0 ? (
        <EmptyState title="Nothing scored yet" body="A decision is scored once 24 hours of market data exist after it. Until then the Portfolio Manager is told there is no track record." />
      ) : (
        <div className="grid items-start gap-4 md:grid-cols-[minmax(220px,0.8fr)_minmax(0,1.6fr)]">
          <dl className="m-0 grid grid-cols-2 gap-x-4 gap-y-2 text-[13px]">
            <div><dt className="text-xs text-muted">Decisions scored</dt><dd className="m-0 text-xl font-bold tabular-nums">{pastResults.scored}</dd></div>
            <div><dt className="text-xs text-muted">Directional win rate</dt><dd className="m-0 text-xl font-bold tabular-nums">{directional && directional.count > 0 ? `${directional.win_rate_pct}% of ${directional.count}` : "n/a"}</dd></div>
            <div><dt className="text-xs text-muted">Avg net result</dt><dd className="m-0 font-bold tabular-nums">{directional && directional.count > 0 ? `${directional.avg_net_bps} bps` : "n/a"}</dd></div>
            <div><dt className="text-xs text-muted">No-trade calls</dt><dd className="m-0 font-bold tabular-nums">{abstained ? `${abstained.correct_abstentions} right · ${abstained.missed_moves} missed` : "n/a"}</dd></div>
          </dl>
          <table className="w-full border-separate border-spacing-0 text-xs">
            <thead><tr>{["Run", "Symbol", "Call", "Net (bps)", "Result"].map((heading) => <th className="border-b border-line py-1 pr-2 text-left font-medium text-muted" key={heading} scope="col">{heading}</th>)}</tr></thead>
            <tbody>
              {(pastResults.recent ?? []).map((row) => (
                <tr key={row.run}>
                  <td className="py-1 pr-2 tabular-nums text-muted">#{row.run}</td>
                  <td className="py-1 pr-2">{row.symbol}</td>
                  <td className="py-1 pr-2">{row.outcome}</td>
                  <td className="py-1 pr-2 tabular-nums">{row.net_bps}</td>
                  <td className="py-1 pr-2 font-bold">{title(row.label)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

function LatencyPanel({ latency }: { latency: LatencyReport | null }) {
  const peak = Math.max(1, ...(latency?.buckets.map((bucket) => bucket.count) ?? [0]));
  return (
    <section aria-label="Order latency" className="animate-fade-up rounded-2xl bg-panel px-4 py-3">
      <div className="mb-2 flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="m-0 text-sm font-bold">Order latency{latency ? ` · ${latency.network}` : ""}</h2>
        <span className="text-xs text-muted">Market data the gate used → venue acknowledgement</span>
      </div>
      {!latency || latency.count === 0 ? (
        <EmptyState title="No orders measured yet" body="Latency is recorded for every order sent to the venue. Approve an order to see p50, p95 and the distribution here." />
      ) : (
        <div className="grid items-start gap-4 md:grid-cols-[minmax(220px,0.8fr)_minmax(0,1.6fr)]">
          <dl className="m-0 grid grid-cols-2 gap-x-4 gap-y-2 text-[13px]">
            <div><dt className="text-xs text-muted">p50 (typical)</dt><dd className="m-0 text-xl font-bold tabular-nums">{latency.p50_ms} ms</dd></div>
            <div><dt className="text-xs text-muted">p95 (slow tail)</dt><dd className="m-0 text-xl font-bold tabular-nums">{latency.p95_ms} ms</dd></div>
            <div><dt className="text-xs text-muted">Slowest</dt><dd className="m-0 font-bold tabular-nums">{latency.max_ms} ms</dd></div>
            <div><dt className="text-xs text-muted">Orders measured</dt><dd className="m-0 font-bold tabular-nums">{latency.count}</dd></div>
          </dl>
          <ul className="m-0 flex list-none flex-col gap-1 p-0 text-xs" aria-label="Latency histogram">
            {latency.buckets.map((bucket) => (
              <li className="grid grid-cols-[84px_minmax(0,1fr)_32px] items-center gap-2" key={bucket.label}>
                <span className="text-muted tabular-nums">{bucket.label}</span>
                <span className="h-3 rounded bg-panel-soft"><span className="block h-3 rounded bg-accent" style={{ width: `${(bucket.count / peak) * 100}%` }} /></span>
                <span className="text-right font-bold tabular-nums">{bucket.count}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}

function Cell({ children }: { children: React.ReactNode }) {
  return <td className="border-b border-line py-2 pr-2 align-top group-last:border-b-0">{children}</td>;
}

function Filter({ label, id, value, options, onChange }: { label: string; id: string; value: string; options: Array<readonly [string, string]> | string[][]; onChange: (value: string) => void }) {
  return (
    <div className="flex flex-col gap-1">
      <label className="text-xs text-muted" htmlFor={id}>{label}</label>
      <select id={id} className={field} value={value} onChange={(event) => onChange(event.target.value)}>
        {options.map(([optionValue, optionLabel]) => <option key={optionValue} value={optionValue}>{optionLabel}</option>)}
      </select>
    </div>
  );
}

function Reconstruction({ run, events, loading, onOpen }: { run: Run; events: RunEvent[]; loading: boolean; onOpen: (run: Run) => void }) {
  const outcome = run.analysis_outcome;
  const verb = outcome === "LONG" || outcome === "SHORT" ? "proposed a trade" : outcome === "NO_TRADE" ? "found no trade" : outcome === "NO_DECISION" ? "made no decision" : "is in progress";
  return (
    <section aria-label={`Run ${shortId(run.id)} reconstruction`} className="animate-fade-up rounded-2xl bg-panel px-5 py-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="m-0 text-[17px] font-bold">Why run #{shortId(run.id)} {verb}</h2>
          <div className="mt-0.5 text-muted">
            {run.symbol} · {outcomeLabel(outcome)} · {title(run.proposal_disposition)} · {title(run.status)} · {run.execution_network}
          </div>
        </div>
        <button className="min-h-9 rounded-full border-[1.5px] border-accent bg-transparent px-4 font-bold text-accent hover:bg-accent/10" onClick={() => onOpen(run)}>Open on Run screen</button>
      </div>
      {run.no_decision_reason && <p className="mt-3 text-warning">{title(run.no_decision_reason)}. No intent was created and this run is not counted as a win or a loss.</p>}
      {loading ? (
        <p className="mt-4 text-muted" role="status">Loading durable events…</p>
      ) : events.length === 0 ? (
        <p className="mt-4 text-muted">No persisted events for this run yet.</p>
      ) : (
        <ol className="m-0 mt-4 flex list-none flex-col p-0">
          {events.map((event, eventIndex) => (
            <li style={{ "--i": Math.min(eventIndex, 14) } as React.CSSProperties} className="animate-fade-up stagger grid grid-cols-[72px_minmax(120px,190px)_1fr] gap-x-3 border-b border-line py-2 last:border-b-0" key={event.id}>
              <span className="text-muted">{timeOnly(event.created_at)}</span>
              <b>{title(event.event_type)}</b>
              <span className="text-ink-soft">{eventSummary(event)}</span>
            </li>
          ))}
        </ol>
      )}
      <div className="mt-3 flex flex-wrap gap-2 text-muted">
        <span className="rounded-full bg-[#2c2e35] px-3 py-1">Audit trail ({events.length})</span>
        <span className="rounded-full bg-[#2c2e35] px-3 py-1">Agent reports ({agentArtifacts(events).length})</span>
      </div>
    </section>
  );
}

function RunMetrics({ events }: { events: RunEvent[] }) {
  const agents = agentArtifacts(events);
  const cost = agents.reduce((sum, agent) => sum + Number(agent.cost_usd ?? 0), 0);
  const latencies = agents.map((agent) => Number(agent.latency_ms ?? 0));
  const total = latencies.reduce((sum, value) => sum + value, 0);
  const slowest = Math.max(0, ...latencies);
  return (
    <div className="flex flex-col gap-2.5">
      <section aria-label="Cost" className="rounded-2xl bg-panel px-5 py-4">
        <h2 className="m-0 mb-1 text-[15px] font-bold">Model cost, this run</h2>
        <div className="text-[28px] font-bold">{agents.length ? money(cost, 4) : "—"}</div>
        <div className="text-muted">{agents.length ? `${agents.length} agent calls${agents[0]?.model ? ` · ${String(agents[0].model)}` : ""}` : "Appears after the pipeline completes"}</div>
      </section>
      <section aria-label="Latency" className="rounded-2xl bg-panel px-5 py-4">
        <h2 className="m-0 mb-2 text-[15px] font-bold">Pipeline latency</h2>
        {agents.length === 0 ? (
          <p className="m-0 text-muted">No agent timings recorded.</p>
        ) : (
          <>
            <div className="flex flex-col gap-1" role="img" aria-label="Per-agent latency">
              {agents.map((agent, index) => (
                <div className="flex items-center gap-2 text-xs" key={`${String(agent.role)}-${index}`}>
                  <span className="w-36 truncate text-muted">{title(String(agent.role ?? "agent"))}</span>
                  <span className="draw-line animate-draw h-2 rounded-full bg-accent" style={{ width: `${Math.max(4, (Number(agent.latency_ms ?? 0) / (slowest || 1)) * 100)}%`, maxWidth: "50%" }} />
                  <span>{(Number(agent.latency_ms ?? 0) / 1000).toFixed(1)}s</span>
                </div>
              ))}
            </div>
            <div className="mt-2 text-muted">Total agent time <b className="text-ink">{(total / 1000).toFixed(1)}s</b> · slowest <b className="text-ink">{(slowest / 1000).toFixed(1)}s</b></div>
          </>
        )}
      </section>
    </div>
  );
}

function agentArtifacts(events: RunEvent[]): Array<Record<string, unknown>> {
  const completed = [...events].reverse().find((event) => event.event_type === "PIPELINE_COMPLETED");
  const agents = completed?.payload.agents;
  return Array.isArray(agents) ? (agents.filter((agent) => typeof agent === "object" && agent !== null) as Array<Record<string, unknown>>) : [];
}

function eventSummary(event: RunEvent): string {
  const payload = event.payload;
  const decision = payload.decision as { outcome?: string; confidence?: number; summary?: string } | undefined;
  if (decision && typeof decision === "object") {
    return `${decision.outcome ?? "Decision"}${decision.confidence !== undefined ? `, confidence ${decision.confidence}` : ""}${decision.summary ? `. ${decision.summary}` : ""}`;
  }
  const intent = payload.intent as { side?: string; notional?: string; symbol?: string; stop_loss?: string; take_profit?: string } | undefined;
  if (intent && typeof intent === "object" && intent.side) {
    return `${intent.side} ${money(intent.notional ?? 0)} ${intent.symbol ?? ""}${intent.stop_loss ? `, stop ${intent.stop_loss}` : ""}${intent.take_profit ? `, target ${intent.take_profit}` : ""}`;
  }
  const reason = payload.reason ?? payload.no_decision_reason;
  if (typeof reason === "string") return title(reason);
  if (typeof payload.status === "string") return `Status ${title(payload.status)}`;
  return "Recorded";
}

function timeOnly(value: string) {
  return new Intl.DateTimeFormat("en", { hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false }).format(new Date(value));
}

function unique(values: string[]) {
  return [...new Set(values)].sort();
}

function outcomeLabel(outcome: string | null) {
  return outcome === "LONG" ? "↗ LONG" : outcome === "SHORT" ? "↘ SHORT" : outcome === "NO_DECISION" ? "⊘ NO_DECISION" : outcome === "NO_TRADE" ? "— NO_TRADE" : "Pending";
}

function outcomeColor(outcome: string | null) {
  return outcome === "LONG" ? "text-positive" : outcome === "SHORT" ? "text-negative" : outcome === "NO_TRADE" || outcome === "NO_DECISION" ? "text-warning" : "text-muted";
}
