import { useEffect, useRef, useState } from "react";

import type { CopilotAnswer, Tab } from "../lib/types";

type Message = {
  id: number;
  from: "user" | "copilot";
  body: string;
  result?: CopilotAnswer;
  failed?: boolean;
};

const suggestions = [
  "Summarize my current exposure and funding",
  "Show my open orders and recent fills",
  "Why did the latest run not trade?",
  "Is the market data fresh?",
  "What risk limits protect this desk?",
];

export function CopilotScreen({
  onNavigate,
  onAsk,
}: {
  onNavigate: (tab: Tab) => void;
  onAsk: (question: string) => Promise<CopilotAnswer>;
}) {
  const [messages, setMessages] = useState<Message[]>([]);
  const [draft, setDraft] = useState("");
  const [typing, setTyping] = useState(false);
  const nextId = useRef(1);
  const bottom = useRef<HTMLDivElement>(null);

  useEffect(() => {
    bottom.current?.scrollIntoView({ block: "end", behavior: "smooth" });
  }, [messages, typing]);

  async function ask(text: string) {
    const question = text.trim();
    if (!question || typing) return;
    setMessages((current) => [...current, { id: nextId.current++, from: "user", body: question }]);
    setDraft("");
    setTyping(true);
    try {
      const result = await onAsk(question);
      setMessages((current) => [...current, { id: nextId.current++, from: "copilot", body: result.answer, result }]);
    } catch (cause) {
      const body = cause instanceof Error ? cause.message : "The copilot could not answer from desk data.";
      setMessages((current) => [...current, { id: nextId.current++, from: "copilot", body, failed: true }]);
    } finally {
      setTyping(false);
    }
  }

  return (
    <main className="grid min-h-[calc(100vh-6.5rem)] gap-3 lg:grid-cols-[280px_minmax(0,1fr)]">
      <aside aria-label="Suggestions" className="flex flex-col gap-2.5 rounded-2xl bg-panel p-4">
        <h1 className="m-0 text-[26px] font-bold">Copilot</h1>
        <p className="m-0 text-muted">Grounded in authenticated desk, market, risk, and run data.</p>
        <div className="rounded-xl border border-positive/30 bg-positive/10 p-3 text-xs leading-5 text-positive">
          <strong className="block text-ink">Read-only by design</strong>
          Cannot start runs, place or cancel orders, approve trades, or change controls.
        </div>
        {suggestions.map((suggestion) => (
          <button key={suggestion} className="min-h-11 rounded-xl border border-line-strong bg-transparent px-4 text-left text-ink transition hover:translate-x-1 hover:border-accent active:scale-[0.98] disabled:opacity-50" onClick={() => void ask(suggestion)} disabled={typing}>
            {suggestion}
          </button>
        ))}
      </aside>

      <section aria-label="Conversation" className="flex min-h-0 min-w-0 flex-col gap-2.5 rounded-2xl bg-panel p-4">
        <div className="flex min-h-[320px] flex-1 flex-col gap-2.5 overflow-auto" role="log" aria-live="polite">
          {messages.length === 0 && (
            <div className="m-auto max-w-md text-center text-muted">
              <b className="block text-ink">Ask what the desk knows</b>
              Inspect positions, orders, fills, market freshness, limits, and persisted run decisions—with sources attached.
            </div>
          )}
          {messages.map((message) => (
            <div className="animate-fade-up flex flex-col gap-2" key={message.id}>
              {message.from === "user" ? (
                <div className="max-w-[80%] self-end rounded-[18px_18px_4px_18px] bg-ink px-3.5 py-2 text-canvas">{message.body}</div>
              ) : (
                <div className={`max-w-[90%] self-start rounded-[18px_18px_18px_4px] px-3.5 py-2 ${message.failed ? "border border-negative/40 bg-negative/10" : "bg-panel-soft"}`}>
                  <p className="m-0 whitespace-pre-wrap leading-6">{message.body}</p>
                  {message.result?.citations.length ? (
                    <div className="mt-2 flex flex-wrap gap-1.5" aria-label="Sources">
                      {message.result.citations.map((citation) => (
                        <button key={citation.source_id} className="rounded-full border border-[#4a4d56] bg-transparent px-2.5 py-1 text-xs text-accent hover:underline" onClick={() => onNavigate(citation.tab)}>
                          {citation.label}
                        </button>
                      ))}
                    </div>
                  ) : null}
                  {message.result?.limitations.map((limitation) => (
                    <p className="mt-2 mb-0 text-xs text-muted" key={limitation}>Limitation: {limitation}</p>
                  ))}
                  {message.result && (
                    <p className="mt-2 mb-0 text-[11px] text-muted">{message.result.model} · {message.result.latency_ms}ms · ${Number(message.result.cost_usd).toFixed(4)}</p>
                  )}
                </div>
              )}
            </div>
          ))}
          {typing && (
            <div className="animate-fade-in flex w-fit gap-1 self-start rounded-[18px_18px_18px_4px] bg-panel-soft px-4 py-3" role="status" aria-label="Copilot is answering">
              {[0, 1, 2].map((dot) => <span className="animate-bounce-dot size-1.5 rounded-full bg-muted" style={{ animationDelay: `${dot * 150}ms` }} key={dot} />)}
            </div>
          )}
          <div ref={bottom} />
        </div>
        <form className="flex items-end gap-2.5" onSubmit={(event) => { event.preventDefault(); void ask(draft); }}>
          <div className="flex flex-1 flex-col gap-1">
            <label className="text-xs text-muted" htmlFor="copilot-message">Message</label>
            <input id="copilot-message" className="min-h-12 rounded-full border border-[#4a4d56] bg-canvas px-[18px] text-ink outline-none focus:border-accent" type="text" maxLength={500} value={draft} onChange={(event) => setDraft(event.target.value)} autoComplete="off" disabled={typing} />
          </div>
          <button className="min-h-12 rounded-full border-0 bg-accent px-[26px] font-bold text-canvas disabled:opacity-50" type="submit" disabled={!draft.trim() || typing}>Send</button>
        </form>
      </section>
    </main>
  );
}
