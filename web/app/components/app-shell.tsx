import type { ReactNode } from "react";

import type { Desk, Tab } from "../lib/types";
import { Button } from "./ui";

const navigation: Array<{ id: Tab; label: string; icon: string }> = [
  { id: "run", label: "Run", icon: "⌁" },
  { id: "desk", label: "Desk", icon: "▦" },
  { id: "history", label: "History", icon: "◴" },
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

  return (
    <div className="min-h-screen bg-canvas text-ink lg:grid lg:grid-cols-[224px_minmax(0,1fr)] lg:grid-rows-[68px_minmax(0,1fr)]">
      <header className="sticky top-0 z-20 flex min-h-17 items-center justify-between gap-5 border-b border-line bg-canvas/95 px-4 backdrop-blur-xl lg:col-span-2 lg:px-6">
        <button className="flex items-center gap-3 border-0 bg-transparent text-left" onClick={() => onNavigate("run")} aria-label="Open run screen">
          <span className="grid size-9 place-items-center rounded-lg bg-positive text-sm font-black text-canvas" aria-hidden>
            P
          </span>
          <span className="hidden flex-col sm:flex">
            <strong className="text-sm leading-4">Perpatrader</strong>
            <small className="text-[10px] text-muted">Decision intelligence</small>
          </span>
        </button>
        <div className="flex items-center gap-2 sm:gap-4" aria-label="Active desk configuration">
          <span className={`rounded-md border px-2.5 py-1.5 text-[10px] font-extrabold tracking-[0.1em] ${network === "MAINNET" ? "border-negative bg-negative/10 text-negative" : network === "TESTNET" ? "border-info bg-info/10 text-info" : "border-positive/50 bg-positive/10 text-positive"}`}>● {network}</span>
          <span className="hidden text-[11px] text-muted md:inline">
            Model <b>{desk?.model_profile ?? "demo"}</b>
          </span>
          <span className={`hidden text-[11px] sm:inline ${connected ? "text-positive" : "text-negative"}`}>
            {connected ? "● API live" : "○ Disconnected"}
          </span>
          <Button variant={halted ? "danger" : "secondary"} onClick={onKill} disabled={busy}>
            {halted ? "■ Trading halted" : "⏻ Kill switch"}
          </Button>
          <span className="hidden size-8 place-items-center rounded-full border border-line-strong bg-panel-soft text-[10px] font-bold sm:grid" aria-label="Signed in as trader">
            TR
          </span>
        </div>
      </header>

      <aside className="fixed inset-x-0 bottom-0 z-20 border-t border-line bg-canvas p-2 lg:static lg:row-start-2 lg:flex lg:flex-col lg:justify-between lg:border-t-0 lg:border-r lg:p-4">
        <nav className="grid grid-cols-3 gap-1 lg:grid-cols-1" aria-label="Trading desk sections">
          {navigation.map((item) => (
            <button
              key={item.id}
              className={`flex min-h-11 items-center justify-center gap-3 rounded-lg border-0 px-3 text-xs font-medium transition lg:justify-start ${activeTab === item.id ? "bg-panel-soft text-ink shadow-[inset_2px_0_0_#8fdcb0]" : "bg-transparent text-muted hover:bg-panel hover:text-ink"}`}
              onClick={() => onNavigate(item.id)}
              aria-current={activeTab === item.id ? "page" : undefined}
            >
              <span aria-hidden>{item.icon}</span>
              {item.label}
            </button>
          ))}
        </nav>
        <div className="hidden px-3 py-2 text-[10px] text-muted lg:block">
          <span className={`mr-2 inline-block size-1.5 rounded-full ${connected ? "bg-positive shadow-[0_0_8px_#8fdcb0]" : "bg-negative"}`} />
          {connected ? "System connected" : "Connection lost"}
        </div>
      </aside>

      <main className="min-w-0 px-4 pt-7 pb-24 sm:px-6 lg:col-start-2 lg:row-start-2 lg:px-10 lg:pt-10 lg:pb-16 xl:px-14">
        <div className="mx-auto w-full max-w-[1440px]">{children}</div>
      </main>
    </div>
  );
}
