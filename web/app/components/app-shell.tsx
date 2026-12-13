import type { ReactNode } from "react";

import { NetworkBanner } from "./network-banner";
import { relativeTime } from "../lib/format";
import type { Desk, LiveFeedStatus, Tab } from "../lib/types";

export const navigation: Array<{ id: Tab; label: string }> = [
  { id: "run", label: "Run" },
  { id: "desk", label: "Desk" },
  { id: "history", label: "History" },
  { id: "copilot", label: "Copilot" },
];

export function AppShell({
  activeTab,
  desk,
  liveFeed,
  busy,
  connected,
  children,
  onNavigate,
  onKill,
}: {
  activeTab: Tab;
  desk: Desk | null;
  liveFeed: LiveFeedStatus | null;
  busy: boolean;
  connected: boolean;
  children: ReactNode;
  onNavigate: (tab: Tab) => void;
  onKill: () => void;
}) {
  const halted = desk?.account.kill_switch_active ?? false;
  const network = desk?.network ?? "PAPER";
  const age = desk ? relativeTime(desk.account.updated_at) : null;
  const marketFeedHealthy = liveFeed?.state === "LIVE";
  const marketFeedDegraded = liveFeed?.state === "STALE" || liveFeed?.state === "RECONNECTING" || liveFeed?.state === "STOPPED";
  const marketFeedLabel = liveFeed ? `Market WS ${liveFeed.state.toLowerCase()}` : "Market WS unknown";
  const modelProfile = desk?.model_profile ?? "—";
  const modelLabel = modelProfile.startsWith("openrouter:")
    ? modelProfile.slice("openrouter:".length).split("/").at(-1)
    : modelProfile;

  return (
    <div className="flex min-h-screen flex-col bg-canvas text-ink">
      <header className="sticky top-0 z-20 flex min-h-14 flex-wrap items-center gap-x-3 gap-y-2 border-b border-line bg-canvas px-4 py-2">
        <button className="flex items-center gap-2.5 border-0 bg-transparent text-lg font-bold" onClick={() => onNavigate("run")} aria-label="Open run screen">
          <svg width="28" height="28" viewBox="0 0 28 28" aria-hidden>
            <rect width="28" height="28" rx="8" className="fill-accent" />
            <path d="M7 19l5-6 4 3 5-7" fill="none" stroke="#131417" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" />
          </svg>
          Perpatrader
        </button>
        <nav className="ml-3 flex flex-wrap gap-1" aria-label="Primary">
          {navigation.map((item) => (
            <button
              key={item.id}
              className={`rounded-full border-0 px-4 py-1.5 text-sm transition active:scale-95 ${activeTab === item.id ? "animate-scale-in bg-accent font-bold text-canvas" : "bg-transparent text-[#c9cad0] hover:text-ink"}`}
              onClick={() => onNavigate(item.id)}
              aria-current={activeTab === item.id ? "page" : undefined}
            >
              {item.label}
            </button>
          ))}
        </nav>
        <div className="ml-auto flex flex-wrap items-center gap-2 text-[13px]">
          <span className={`rounded-lg border px-2.5 py-1 font-bold tracking-[0.08em] ${network === "MAINNET" ? "border-negative text-negative" : network === "TESTNET" ? "border-info text-info" : "border-[#6b6e78] text-ink"}`}>{network}</span>
          <span className="hidden px-2 text-[#c9cad0] md:inline" title={modelProfile}>Model: {modelLabel}</span>
          <span className={`hidden items-center gap-1.5 px-2 sm:inline-flex ${connected ? "text-positive" : "text-negative"}`}><span className={`relative inline-block size-2 rounded-full bg-current ${connected ? "animate-pulse-ring" : ""}`} aria-hidden />{connected ? "API connected" : "API disconnected"}</span>
          <span className={`hidden items-center gap-1.5 px-2 lg:inline-flex ${marketFeedHealthy ? "text-positive" : marketFeedDegraded ? "text-negative" : "text-muted"}`} title={liveFeed ? `${liveFeed.reconnect_count} reconnects; ${liveFeed.dropped_messages} dropped messages` : undefined}><span className={`relative inline-block size-2 rounded-full bg-current ${marketFeedHealthy ? "animate-pulse-ring" : ""}`} aria-hidden />{marketFeedLabel}</span>
          {age && <span className="hidden px-2 text-positive md:inline">✓ Data fresh {age.replace(" ago", "")}</span>}
          <button
            className={`min-h-10 rounded-full border-[1.5px] border-negative px-4 font-bold transition disabled:opacity-50 ${halted ? "animate-pulse-ring bg-negative text-[#1a0b0a]" : "bg-transparent text-negative hover:bg-negative/10 active:scale-95"}`}
            onClick={onKill}
            disabled={busy}
          >
            {halted ? "■ KILLED: trading stopped" : "⏻ Kill switch"}
          </button>
          <span className="grid size-9 place-items-center rounded-full bg-[#2c2e35] transition hover:scale-110 text-xs font-bold" role="img" aria-label="Signed in as trader">TR</span>
        </div>
      </header>
      {!connected && (
        <div className="animate-slide-down mx-4 mt-3 flex flex-wrap items-center gap-2 rounded-xl border border-negative/50 bg-negative/10 px-4 py-2 text-[13px] text-negative" role="alert">
          <b>↻ Disconnected</b>
          <span>Reconnecting every 15 seconds. Results received so far are kept. Do not assume orders were sent.</span>
        </div>
      )}
      {connected && marketFeedDegraded && (
        <div className="animate-slide-down mx-4 mt-3 flex flex-wrap items-center gap-2 rounded-xl border border-negative/50 bg-negative/10 px-4 py-2 text-[13px] text-negative" role="alert">
          <b>Market WebSocket {liveFeed?.state.toLowerCase()}</b>
          <span>REST history remains available, but new live evidence may be stale. New runs retain readiness checks and can resolve to NO_DECISION.</span>
        </div>
      )}
      {network !== "PAPER" && <div className="mx-4 mt-3"><NetworkBanner network={network} /></div>}
      <main className="min-w-0 flex-1 px-4 pt-4 pb-6">
        <div className="mx-auto w-full max-w-[1600px] animate-fade-up" key={activeTab}>{children}</div>
      </main>
      <footer className="px-4 pb-4 text-center text-xs text-muted">
        <button className="border-0 bg-transparent text-muted underline-offset-2 hover:text-ink hover:underline" onClick={() => onNavigate("states")}>Outcomes, safety and states</button>
      </footer>
    </div>
  );
}
