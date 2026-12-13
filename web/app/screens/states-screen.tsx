import type { ReactNode } from "react";

import { NetworkBanner } from "../components/network-banner";

export function StatesScreen() {
  return (
    <main className="flex flex-col gap-3">
      <div>
        <h1 className="m-0 text-[22px] font-bold">Outcomes, safety and states</h1>
        <p className="m-0 mt-1 text-muted">Reference for every outcome and failure the desk can show. Examples use sample values.</p>
      </div>

      <Group title="No trade is not the same as no decision">
        <Card tone="warning" heading="— NO_TRADE · SOL">
          <p className="m-0 text-positive">✓ Evidence was sufficient. This is a completed decision.</p>
          <p className="m-0">No acceptable risk-adjusted edge. Bull 52 and Bear 49 disagree inside a tight range; costs would take most of the planned move.</p>
          <p className="m-0 text-xs text-muted">Confidence 57 · Judge · no approval ticket · counted in decision quality</p>
        </Card>
        <Card tone="negative" heading="⊘ NO_DECISION · BTC">
          <p className="m-0">Data was not good enough to judge the market.</p>
          <p className="m-0 text-negative">✕ Order book, top 20: 48s old, limit 5s</p>
          <p className="m-0 text-negative">✕ Mark: 31s old, limit 5s</p>
          <p className="m-0 text-xs text-muted">CRITICAL_DATA_STALE · no intent created · not counted as a win or loss</p>
        </Card>
      </Group>

      <Group title="Kill switch results">
        <Card tone="positive" heading="■ Killed: success">New exposure blocked. Entry orders cancelled. Positions flattened. Stops cancelled after flat was confirmed.</Card>
        <Card tone="warning" heading="! Killed: partial failure">New exposure blocked. Flatten filled 0.3000 of 0.5000. 0.2000 remains, stop still on venue. Retrying reduce-only.</Card>
        <Card tone="negative" heading="✕ Kill not confirmed">The API did not respond. Assume trading is still allowed. Retry now, or cancel directly on the venue.</Card>
      </Group>

      <Group title="Network banners">
        <NetworkBanner network="PAPER" />
        <NetworkBanner network="TESTNET" />
        <NetworkBanner network="MAINNET" />
      </Group>

      <Group title="Every data region">
        <Card heading="First load"><span className="text-muted">Loading positions…</span></Card>
        <Card heading="In progress" tone="warning">Judge is deciding · 3s. Analysts and debate are complete.</Card>
        <Card heading="Empty">No open orders. Orders appear here after approval.</Card>
        <Card heading="Stale" tone="warning">! Mark is 48s old. Last value 98,420.0. Approval is paused.</Card>
        <Card heading="Partial data" tone="warning">◐ 8 of 9 inputs. News unavailable (optional). The run can continue.</Card>
        <Card heading="Recoverable error" tone="negative">Could not load fills. Request timed out. Retry.</Card>
        <Card heading="Disconnected" tone="negative">↻ Reconnecting, attempt 2. Results received so far are kept.</Card>
        <Card heading="Session expired" tone="warning">Sign in to continue. Nothing was submitted.</Card>
        <Card heading="Terminal failure" tone="negative">✕ Run failed at Portfolio Manager. The analysis is kept. The proposal FAILED and cannot execute.</Card>
      </Group>
    </main>
  );
}

function Group({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="rounded-2xl bg-panel px-5 py-4">
      <h2 className="m-0 mb-3 text-[15px] font-bold">{title}</h2>
      <div className="grid gap-2.5 [grid-template-columns:repeat(auto-fit,minmax(280px,1fr))]">{children}</div>
    </section>
  );
}

function Card({ heading, tone, children }: { heading: string; tone?: "positive" | "warning" | "negative"; children: ReactNode }) {
  const border = tone === "positive" ? "border-positive/40" : tone === "warning" ? "border-warning/40" : tone === "negative" ? "border-negative/40" : "border-line";
  const text = tone === "positive" ? "text-positive" : tone === "warning" ? "text-warning" : tone === "negative" ? "text-negative" : "text-ink";
  return (
    <div className={`flex flex-col gap-1.5 rounded-xl border bg-panel-soft px-4 py-3 ${border}`}>
      <b className={text}>{heading}</b>
      <div className="flex flex-col gap-1.5 text-ink-soft">{children}</div>
    </div>
  );
}
