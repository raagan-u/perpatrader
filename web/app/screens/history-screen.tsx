import { useMemo, useState } from "react";

import { Badge, Button, EmptyState, Metric, ScreenHeader, Surface } from "../components/ui";
import { shortId, shortTime, title } from "../lib/format";
import type { Run, RunEvent } from "../lib/types";

const outcomes = ["ALL", "LONG", "SHORT", "NO_TRADE", "NO_DECISION"] as const;

export function HistoryScreen({
  runs,
  selectedRun,
  events,
  loadingEvents,
  onSelect,
  onOpenRun,
}: {
  runs: Run[];
  selectedRun: Run | null;
  events: RunEvent[];
  loadingEvents: boolean;
  onSelect: (run: Run) => void;
  onOpenRun: (run: Run) => void;
}) {
  const [query, setQuery] = useState("");
  const [symbol, setSymbol] = useState("ALL");
  const [outcome, setOutcome] = useState<(typeof outcomes)[number]>("ALL");

  const filtered = useMemo(() => {
    const normalizedQuery = query.trim().toLowerCase();
    return runs.filter((run) => {
      const matchesQuery =
        !normalizedQuery ||
        run.id.toLowerCase().includes(normalizedQuery) ||
        run.status.toLowerCase().includes(normalizedQuery) ||
        run.proposal_disposition.toLowerCase().includes(normalizedQuery);
      const matchesSymbol = symbol === "ALL" || run.symbol === symbol;
      const matchesOutcome = outcome === "ALL" || run.analysis_outcome === outcome;
      return matchesQuery && matchesSymbol && matchesOutcome;
    });
  }, [outcome, query, runs, symbol]);

  return (
    <div className="space-y-4">
      <ScreenHeader
        eyebrow="Audit history"
        title="Runs and decisions"
        description="Find directional calls, safe abstentions, failed readiness and execution outcomes without collapsing them into one status."
      />

      <Surface className="p-4">
        <div className="grid gap-3 md:grid-cols-[minmax(220px,1fr)_auto_auto]">
          <label className="block">
            <span className="mb-1.5 block text-[9px] font-bold tracking-[0.1em] text-muted uppercase">Run, order or status</span>
            <input
              className="w-full rounded-lg border border-line-strong bg-canvas px-3 py-2.5 text-xs text-ink outline-none placeholder:text-muted focus:border-positive"
              placeholder="Search run ID or status"
              value={query}
              onChange={(event) => setQuery(event.target.value)}
            />
          </label>
          <FilterSelect label="Symbol" value={symbol} onChange={setSymbol} options={["ALL", "BTC", "ETH", "SOL"]} />
          <FilterSelect label="Outcome" value={outcome} onChange={(value) => setOutcome(value as (typeof outcomes)[number])} options={[...outcomes]} />
        </div>
      </Surface>

      <div className="grid gap-4 xl:grid-cols-[minmax(0,1.45fr)_minmax(340px,.75fr)]">
        <Surface title={<h2 className="text-sm font-semibold">Run ledger · {filtered.length}</h2>} meta={`${runs.length} total records`}>
          {filtered.length === 0 ? (
            <EmptyState title="No runs match these filters" body="Clear a filter or start a new analysis run." />
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full min-w-[900px] border-collapse text-left text-[10px]">
                <thead className="bg-canvas/50 text-[9px] tracking-[0.08em] text-muted uppercase">
                  <tr><th className="px-4 py-3">Time / run</th><th className="px-4 py-3">Symbol</th><th className="px-4 py-3">Analysis</th><th className="px-4 py-3">Proposal</th><th className="px-4 py-3">Run status</th><th className="px-4 py-3">Network</th><th className="px-4 py-3" /></tr>
                </thead>
                <tbody>
                  {filtered.map((run) => {
                    const selected = selectedRun?.id === run.id;
                    return (
                      <tr className={`cursor-pointer border-t border-line transition ${selected ? "bg-positive/5" : "hover:bg-panel-soft/40"}`} key={run.id} onClick={() => onSelect(run)}>
                        <td className="px-4 py-3"><span className="block text-ink">{shortTime(run.created_at)}</span><span className="mt-1 block font-mono text-[9px] text-muted">{shortId(run.id)}</span></td>
                        <td className="px-4 py-3 text-sm font-bold text-ink">{run.symbol}</td>
                        <td className="px-4 py-3"><OutcomeBadge outcome={run.analysis_outcome} /></td>
                        <td className="px-4 py-3 text-muted">{title(run.proposal_disposition)}</td>
                        <td className="px-4 py-3 text-ink">{title(run.status)}</td>
                        <td className="px-4 py-3"><Badge tone={run.execution_network === "MAINNET" ? "negative" : "neutral"}>{run.execution_network}</Badge></td>
                        <td className="px-4 py-3 text-right text-muted">{selected ? "●" : "→"}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </Surface>

        <RunAuditPanel run={selectedRun} events={events} loading={loadingEvents} onOpen={onOpenRun} />
      </div>
    </div>
  );
}

function RunAuditPanel({
  run,
  events,
  loading,
  onOpen,
}: {
  run: Run | null;
  events: RunEvent[];
  loading: boolean;
  onOpen: (run: Run) => void;
}) {
  if (!run) {
    return <Surface><EmptyState title="Select a run" body="Choose a row to inspect its point-in-time identity and durable audit events." /></Surface>;
  }

  return (
    <Surface className="self-start">
      <div className="border-b border-line p-5">
        <div className="flex items-start justify-between gap-3">
          <div>
            <p className="text-[9px] font-bold tracking-[0.1em] text-positive uppercase">Selected run</p>
            <div className="mt-1 flex items-center gap-2"><h2 className="text-lg font-semibold">{run.symbol}</h2><OutcomeBadge outcome={run.analysis_outcome} /></div>
          </div>
          <Button variant="secondary" onClick={() => onOpen(run)}>Open run</Button>
        </div>
        <div className="mt-4 grid grid-cols-2 gap-px overflow-hidden rounded-lg border border-line bg-line">
          <Metric label="Created" value={shortTime(run.created_at)} />
          <Metric label="As of" value={shortTime(run.as_of)} />
          <Metric label="Analysis source" value={title(run.analysis_network)} />
          <Metric label="Execution" value={title(run.execution_network)} />
        </div>
        {run.no_decision_reason && <p className="mt-4 rounded-lg border border-warning/30 bg-warning/10 p-3 text-[10px] leading-4 text-warning">{title(run.no_decision_reason)}</p>}
      </div>

      <div className="p-5">
        <div className="mb-4 flex items-center justify-between"><h3 className="text-xs font-semibold">Audit trail</h3><span className="text-[9px] text-muted">{events.length} events</span></div>
        {loading ? (
          <p className="text-xs text-muted">Loading durable events…</p>
        ) : events.length === 0 ? (
          <p className="text-xs leading-5 text-muted">Select this run to load its persisted preparation, pipeline and execution events.</p>
        ) : (
          <ol className="space-y-0">
            {events.map((event) => (
              <li className="grid grid-cols-[16px_minmax(0,1fr)] gap-3" key={event.id}>
                <div className="flex flex-col items-center"><span className="mt-1 size-2 rounded-full bg-positive" /><span className="min-h-8 w-px flex-1 bg-line last:hidden" /></div>
                <div className="pb-4"><strong className="block text-[10px] text-ink">{title(event.event_type)}</strong><span className="mt-1 block text-[9px] text-muted">{shortTime(event.created_at)}</span><EventSummary event={event} /></div>
              </li>
            ))}
          </ol>
        )}
      </div>
    </Surface>
  );
}

function EventSummary({ event }: { event: RunEvent }) {
  const status = event.payload.status;
  const reason = event.payload.reason ?? event.payload.no_decision_reason;
  if (typeof reason === "string") return <p className="mt-1 text-[10px] leading-4 text-negative">{title(reason)}</p>;
  if (typeof status === "string") return <p className="mt-1 text-[10px] leading-4 text-muted">Status: {title(status)}</p>;
  return null;
}

function OutcomeBadge({ outcome }: { outcome: string | null }) {
  const tone = outcome === "LONG" ? "positive" : outcome === "SHORT" ? "negative" : outcome === "NO_TRADE" || outcome === "NO_DECISION" ? "warning" : "neutral";
  return <Badge tone={tone}>{outcome ? title(outcome) : "Pending"}</Badge>;
}

function FilterSelect({
  label,
  value,
  options,
  onChange,
}: {
  label: string;
  value: string;
  options: string[];
  onChange: (value: string) => void;
}) {
  return (
    <label className="block">
      <span className="mb-1.5 block text-[9px] font-bold tracking-[0.1em] text-muted uppercase">{label}</span>
      <select className="min-w-36 rounded-lg border border-line-strong bg-canvas px-3 py-2.5 text-xs text-ink outline-none focus:border-positive" value={value} onChange={(event) => onChange(event.target.value)}>
        {options.map((option) => <option key={option} value={option}>{title(option)}</option>)}
      </select>
    </label>
  );
}
