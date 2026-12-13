import { useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";

import { money, quantity, relativeTime, shortId, title } from "../lib/format";
import type { Desk, Run, Tab } from "../lib/types";

type Cite = { label: string; tab: Tab };
type Proposal = { id: number; symbol: string; side: string; fraction: number; quantity: number; notional: number; exposureBefore: number; expiresAt: number; state: "open" | "confirmed" | "dismissed" };
type Message = { id: number; from: "user" | "copilot"; body: ReactNode; cites?: Cite[]; proposal?: Proposal };

const suggestions = ["Show open orders", "What are my risk limits?", "Is market data fresh?", "Start a SOL analysis", "Activate the kill switch"];
const PROPOSAL_TTL_MS = 120_000;

export function CopilotScreen({
  desk,
  runs,
  busy,
  onNavigate,
  onStartAnalysis,
  onKill,
  onConfirmReduce,
}: {
  desk: Desk | null;
  runs: Run[];
  busy: boolean;
  onNavigate: (tab: Tab) => void;
  onStartAnalysis: (symbol: string) => void;
  onKill: () => void;
  onConfirmReduce: (symbol: string, fraction: number) => void;
}) {
  const [messages, setMessages] = useState<Message[]>([]);
  const [draft, setDraft] = useState("");
  const [now, setNow] = useState(() => Date.now());
  const [typing, setTyping] = useState(false);
  const nextId = useRef(1);
  const bottom = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 1_000);
    return () => window.clearInterval(timer);
  }, []);
  useEffect(() => bottom.current?.scrollIntoView({ block: "end", behavior: "smooth" }), [messages, typing]);

  function ask(text: string) {
    const question = text.trim();
    if (!question) return;
    const reply = answer(question, desk, runs);
    const proposal = reply.reduce ? makeProposal(reply.reduce, desk, nextId.current + 1) : undefined;
    setMessages((current) => [...current, { id: nextId.current++, from: "user", body: question }]);
    setDraft("");
    setTyping(true);
    window.setTimeout(() => {
      setTyping(false);
      setMessages((current) => [...current, { id: nextId.current++, from: "copilot", body: reply.body, cites: reply.cites, proposal }]);
      if (reply.action?.type === "analysis") onStartAnalysis(reply.action.symbol);
      if (reply.action?.type === "kill") onKill();
    }, 550);
  }

  function settle(id: number, state: Proposal["state"]) {
    setMessages((current) => current.map((message) => (message.proposal?.id === id ? { ...message, proposal: { ...message.proposal, state } } : message)));
  }

  return (
    <main className="grid min-h-[calc(100vh-6.5rem)] gap-3 lg:grid-cols-[280px_minmax(0,1fr)]">
      <aside aria-label="Suggestions" className="flex flex-col gap-2.5 rounded-2xl bg-panel p-4">
        <h1 className="m-0 text-[26px] font-bold">Copilot</h1>
        <p className="m-0 text-muted">Answers from system data only. Cannot change limits, unlock mainnet or show keys.</p>
        {suggestions.map((suggestion) => (
          <button key={suggestion} className="min-h-11 rounded-xl border border-line-strong bg-transparent px-4 text-left text-ink transition hover:translate-x-1 hover:border-accent active:scale-[0.98]" onClick={() => ask(suggestion)}>
            {suggestion}
          </button>
        ))}
      </aside>

      <section aria-label="Conversation" className="flex min-h-0 min-w-0 flex-col gap-2.5 rounded-2xl bg-panel p-4">
        <div className="flex min-h-[320px] flex-1 flex-col gap-2.5 overflow-auto" role="log" aria-live="polite">
          {messages.length === 0 && (
            <div className="m-auto max-w-sm text-center text-muted">
              <b className="block text-ink">Ask about your desk</b>
              Exposure, funding, open orders, why a run did or did not trade. Actions are prepared as cards and never run until you confirm.
            </div>
          )}
          {messages.map((message) => (
            <div className="animate-fade-up flex flex-col gap-2" key={message.id}>
              {message.from === "user" ? (
                <div className="max-w-[80%] self-end rounded-[18px_18px_4px_18px] bg-ink px-3.5 py-2 text-canvas">{message.body}</div>
              ) : (
                <div className="max-w-[90%] self-start rounded-[18px_18px_18px_4px] bg-panel-soft px-3.5 py-2">
                  {message.body}
                  {message.cites?.map((cite) => (
                    <button key={cite.label} className="mr-1 ml-1.5 inline-block rounded-full border border-[#4a4d56] bg-transparent px-2.5 py-px text-xs text-accent hover:underline" onClick={() => onNavigate(cite.tab)}>
                      {cite.label}
                    </button>
                  ))}
                </div>
              )}
              {message.proposal && <ProposalCard proposal={message.proposal} now={now} busy={busy} onConfirm={() => { settle(message.proposal!.id, "confirmed"); onConfirmReduce(message.proposal!.symbol, message.proposal!.fraction); }} onDismiss={() => settle(message.proposal!.id, "dismissed")} />}
            </div>
          ))}
          {typing && (
            <div className="animate-fade-in flex w-fit gap-1 self-start rounded-[18px_18px_18px_4px] bg-panel-soft px-4 py-3" role="status" aria-label="Copilot is typing">
              {[0, 1, 2].map((dot) => <span className="animate-bounce-dot size-1.5 rounded-full bg-muted" style={{ animationDelay: `${dot * 150}ms` }} key={dot} />)}
            </div>
          )}
          <div ref={bottom} />
        </div>
        <form className="flex items-end gap-2.5" onSubmit={(event) => { event.preventDefault(); ask(draft); }}>
          <div className="flex flex-1 flex-col gap-1">
            <label className="text-xs text-muted" htmlFor="m">Message</label>
            <input id="m" className="min-h-12 rounded-full border border-[#4a4d56] bg-canvas px-[18px] text-ink outline-none focus:border-accent" type="text" value={draft} onChange={(event) => setDraft(event.target.value)} autoComplete="off" />
          </div>
          <button className="min-h-12 rounded-full border-0 bg-accent px-[26px] font-bold text-canvas disabled:opacity-50" type="submit" disabled={!draft.trim()}>Send</button>
        </form>
      </section>
    </main>
  );
}

function ProposalCard({ proposal, now, busy, onConfirm, onDismiss }: { proposal: Proposal; now: number; busy: boolean; onConfirm: () => void; onDismiss: () => void }) {
  const remaining = Math.max(0, Math.round((proposal.expiresAt - now) / 1000));
  const expired = proposal.state === "open" && remaining === 0;
  const clock = `${String(Math.floor(remaining / 60)).padStart(2, "0")}:${String(remaining % 60).padStart(2, "0")}`;
  const after = proposal.exposureBefore - proposal.notional;
  return (
    <div className="flex w-full max-w-[460px] flex-col gap-1.5 rounded-2xl bg-accent p-3.5 text-canvas">
      <b className="text-[17px]">Confirm: reduce {proposal.symbol} position</b>
      <div>{proposal.side} <b>{quantity(proposal.quantity, 4)} {proposal.symbol}</b>, reduce-only, on <b>PAPER</b></div>
      <div>About {money(proposal.notional)} · exposure {money(proposal.exposureBefore)} → {money(after)}</div>
      {proposal.state === "open" && !expired && <div>Expires in {clock} · risk gate runs on confirm</div>}
      {proposal.state === "open" && !expired ? (
        <div className="flex gap-2">
          <button className="min-h-11 flex-1 rounded-full border-0 bg-canvas font-bold text-ink disabled:opacity-50" onClick={onConfirm} disabled={busy}>Confirm reduce</button>
          <button className="min-h-11 flex-1 rounded-full border-[1.5px] border-canvas bg-transparent font-bold" onClick={onDismiss}>Dismiss</button>
        </div>
      ) : (
        <div className="font-bold" role="status">
          {proposal.state === "confirmed" ? "✓ Sent to the risk gate. Watch the result on Desk." : proposal.state === "dismissed" ? "Dismissed. Nothing was sent." : "Expired. Ask again to prepare a fresh card."}
        </div>
      )}
    </div>
  );
}

type Reply = {
  body: ReactNode;
  cites?: Cite[];
  action?: { type: "analysis"; symbol: string } | { type: "kill" };
  reduce?: { symbol: string; fraction: number };
};

function answer(question: string, desk: Desk | null, runs: Run[]): Reply {
  const q = question.toLowerCase();
  if (!desk) return { body: "The desk data has not loaded yet, so I cannot answer from it. Check the connection and try again." };

  const symbol = ["btc", "eth", "sol"].find((value) => q.includes(value))?.toUpperCase();

  const reduce = q.match(/\b(close|reduce|cut|flatten)\b/);
  if (reduce) {
    const position = desk.positions.find((candidate) => !symbol || candidate.symbol === symbol) ?? null;
    if (!position) return { body: symbol ? `You have no open ${symbol} position to reduce.` : "You have no open positions to reduce." };
    const fraction = /\bhalf\b|50\s?%/.test(q) ? 0.5 : /quarter|25\s?%/.test(q) ? 0.25 : /75\s?%/.test(q) ? 0.75 : /\b(all|everything|flatten)\b|\bclose\b/.test(q) ? 1 : 0.5;
    return { body: "I prepared this. Nothing happens until you press Confirm on the card.", reduce: { symbol: position.symbol, fraction } };
  }

  if (/kill/.test(q)) return { body: desk.account.kill_switch_active ? "The kill switch is already active. Use the header button to re-arm trading." : "Opening the kill switch confirmation. Nothing changes until you confirm it there.", action: desk.account.kill_switch_active ? undefined : { type: "kill" } };

  const analysis = q.match(/\b(start|run|analy[sz]e)\b/) && symbol;
  if (analysis) return { body: `Opened the Run screen with ${symbol} selected. Press Run analysis to start it. I do not start runs on my own.`, action: { type: "analysis", symbol: symbol! } };

  if (/open order|orders/.test(q)) {
    if (desk.open_orders.length === 0) return { body: "You have no open orders.", cites: [{ label: "orders", tab: "desk" }] };
    return {
      body: (
        <>
          You have <b>{desk.open_orders.length}</b> open order{desk.open_orders.length === 1 ? "" : "s"}:
          <ul className="m-0 mt-1 list-disc pl-5">
            {desk.open_orders.map((order) => (
              <li key={order.id}>{order.symbol} {title(order.purpose)} ({order.side.toLowerCase()}) at {money(order.trigger_price ?? order.limit_price ?? "0")}, {title(order.state)}, {shortId(order.client_order_id)}</li>
            ))}
          </ul>
        </>
      ),
      cites: [{ label: "orders", tab: "desk" }],
    };
  }

  if (/limit|risk/.test(q)) return { body: "Risk limits are enforced by the deterministic gate and are not exposed to me directly. You can see every check, observed value and limit on the approval ticket after a proposal runs through the gate.", cites: [{ label: "runs", tab: "run" }] };

  if (/fresh|stale|data/.test(q)) return { body: <>Desk data was last updated <b>{relativeTime(desk.account.updated_at)}</b>. Per-input freshness for a run is on the Run screen under Evidence.</>, cites: [{ label: "desk", tab: "desk" }] };

  if (/exposure|funding|position/.test(q)) {
    if (desk.positions.length === 0) return { body: "You hold no open positions, so exposure and funding cost are zero.", cites: [{ label: "positions", tab: "desk" }] };
    const exposure = desk.positions.reduce((sum, position) => sum + Number(position.quantity) * Number(position.mark_price), 0);
    const funding = desk.positions.reduce((sum, position) => sum + Number(position.funding_paid), 0);
    return {
      body: (
        <>
          You hold {desk.positions.length} position{desk.positions.length === 1 ? "" : "s"} ({desk.positions.map((position) => `${position.symbol} ${position.side.toLowerCase()} ${quantity(position.quantity, 4)}`).join(", ")}), exposure <b>{money(exposure)}</b>. Funding paid so far is <b>{money(funding)}</b>.
        </>
      ),
      cites: [{ label: "positions", tab: "desk" }],
    };
  }

  if (/why|last|run|trade|execut/.test(q)) {
    const run = runs.find((candidate) => !symbol || candidate.symbol === symbol);
    if (!run) return { body: symbol ? `There is no ${symbol} run on record.` : "There are no runs on record yet.", cites: [{ label: "history", tab: "history" }] };
    return {
      body: (
        <>
          Run <b>{shortId(run.id)}</b> ({run.symbol}) {run.analysis_outcome ? <>ended in <b>{run.analysis_outcome}</b></> : "is still in progress"}
          {run.no_decision_reason ? <> because {title(run.no_decision_reason).toLowerCase()}</> : null}. Proposal: {title(run.proposal_disposition)}.
          {run.proposal_disposition === "NOT_CREATED" ? " No order was created." : ""}
        </>
      ),
      cites: [{ label: `run ${shortId(run.id)}`, tab: "history" }],
    };
  }

  return { body: "I can answer from desk data: exposure and funding, open orders, data freshness and why a run did or did not trade. I can also prepare a reduce card or open the kill switch confirmation." };
}

function makeProposal(reduce: { symbol: string; fraction: number }, desk: Desk | null, id: number): Proposal | undefined {
  const position = desk?.positions.find((candidate) => candidate.symbol === reduce.symbol);
  if (!desk || !position) return undefined;
  const closing = Number(position.quantity) * reduce.fraction;
  const mark = Number(position.mark_price);
  const exposure = desk.positions.reduce((sum, candidate) => sum + Number(candidate.quantity) * Number(candidate.mark_price), 0);
  return {
    id,
    symbol: position.symbol,
    side: position.side === "LONG" ? "Sell" : "Buy",
    fraction: reduce.fraction,
    quantity: closing,
    notional: closing * mark,
    exposureBefore: exposure,
    expiresAt: Date.now() + PROPOSAL_TTL_MS,
    state: "open",
  };
}
