import type { ReactNode } from "react";

import { relativeTime } from "../lib/format";
import type { Desk, Tab } from "../lib/types";

export const navigation: Array<{ id: Tab; label: string }> = [
  { id: "run", label: "Run" },
  { id: "desk", label: "Desk" },
  { id: "history", label: "History" },
  { id: "copilot", label: "Copilot" },
];

export function AppShell({
  activeTab,
  desk,
  busy,
  connected,
  children,
  onNavigate,
  onKill,
}: {
  activeTab: Tab;
  desk: Desk | null;
  busy: boolean;
  connected: boolean;
  children: ReactNode;
  onNavigate: (tab: Tab) => void;
  onKill: () => void;
}) {
  const halted = desk?.account.kill_switch_active ?? false;
  const network = desk?.network ?? "PAPER";
  const age = desk ? relativeTime(desk.account.updated_at) : null;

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
              className={`rounded-full border-0 px-4 py-1.5 text-sm transition ${activeTab === item.id ? "bg-accent font-bold text-canvas" : "bg-transparent text-[#c9cad0] hover:text-ink"}`}
              onClick={() => onNavigate(item.id)}
              aria-current={activeTab === item.id ? "page" : undefined}
            >
              {item.label}
            </button>
          ))}
        </nav>
        <div className="ml-auto flex flex-wrap items-center gap-2 text-[13px]">
          <span className={`rounded-lg border px-2.5 py-1 font-bold tracking-[0.08em] ${network === "MAINNET" ? "border-negative text-negative" : network === "TESTNET" ? "border-info text-info" : "border-[#6b6e78] text-ink"}`}>{network}</span>
          <span className="hidden px-2 text-[#c9cad0] md:inline">Model: {desk?.model_profile ?? "—"}</span>
          <span className={`hidden px-2 sm:inline ${connected ? "text-positive" : "text-negative"}`}>{connected ? "● Stream live" : "○ Disconnected"}</span>
          {age && <span className="hidden px-2 text-positive md:inline">✓ Data fresh {age.replace(" ago", "")}</span>}
          <button
            className={`min-h-10 rounded-full border-[1.5px] border-negative px-4 font-bold transition disabled:opacity-50 ${halted ? "bg-negative text-[#1a0b0a]" : "bg-transparent text-negative hover:bg-negative/10"}`}
            onClick={onKill}
            disabled={busy}
          >
            {halted ? "■ KILLED: trading stopped" : "⏻ Kill switch"}
          </button>
          <span className="grid size-9 place-items-center rounded-full bg-[#2c2e35] text-xs font-bold" role="img" aria-label="Signed in as trader">TR</span>
        </div>
      </header>
      <main className="min-w-0 flex-1 px-4 pt-4 pb-10">
        <div className="mx-auto w-full max-w-[1600px]">{children}</div>
      </main>
    </div>
  );
}
