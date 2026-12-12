export function NetworkBanner({ network }: { network: string }) {
  const config =
    network === "MAINNET"
      ? { badge: "MAINNET", flag: "LOCKED", text: "Real account, read-only. Orders are refused.", tone: "border-negative/50 bg-negative/10 text-negative" }
      : network === "TESTNET"
        ? { badge: "TESTNET", flag: "TEST FUNDS", text: "Real venue, test funds only.", tone: "border-info/50 bg-info/10 text-info" }
        : { badge: "PAPER", flag: "SIMULATED", text: "Simulated fills. No keys, no money.", tone: "border-line-strong bg-panel-soft text-ink-soft" };
  return (
    <div className={`flex flex-wrap items-center gap-x-3 gap-y-1 rounded-xl border px-4 py-2 text-[13px] ${config.tone}`} role="status">
      <b className="tracking-[0.08em]">{config.badge}</b>
      <b className="text-xs tracking-[0.08em]">{config.flag}</b>
      <span>{config.text}</span>
    </div>
  );
}
