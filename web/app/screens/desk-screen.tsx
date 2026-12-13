import type { ReactNode } from "react";

import { AnimatedNumber } from "../components/animated-number";
import { EmptyState, InlineNotice } from "../components/ui";
import { money, quantity, relativeTime, shortId, shortTime, signedMoney, title } from "../lib/format";
import type { Desk, DeskOrder, DeskPosition, Reconciliation } from "../lib/types";

const pillButton =
  "min-h-8 rounded-full border border-[#6b6e78] bg-transparent px-3.5 text-xs font-bold text-ink transition hover:border-ink disabled:cursor-not-allowed disabled:opacity-40";

export function DeskScreen({
  desk,
  reconciliation,
  busyAction,
  onRefresh,
  onReconcile,
  onReduce,
  onOpenHistory,
}: {
  desk: Desk | null;
  reconciliation: Reconciliation | null;
  busyAction: string | null;
  onRefresh: () => void;
  onReconcile?: () => void;
  onReduce?: (symbol: string, fraction: number) => void;
  onOpenHistory?: () => void;
}) {
  if (!desk) {
    return (
      <div className="flex flex-col gap-2.5" role="status" aria-label="Loading positions">
        <div className="skeleton h-32" />
        <div className="grid grid-cols-2 gap-2.5 md:grid-cols-6">{Array.from({ length: 6 }, (_, index) => <div className="skeleton h-20" key={index} />)}</div>
        <div className="skeleton h-40" />
        <div className="skeleton h-28" />
      </div>
    );
  }

  const exposure = desk.positions.reduce((total, position) => total + Number(position.quantity) * Number(position.mark_price), 0);
  const unrealized = desk.positions.reduce((total, position) => total + Number(position.unrealized_pnl), 0);
  const funding = desk.positions.reduce((total, position) => total + Number(position.funding_paid), 0);
  const equity = Number(desk.account.equity);
  const dailyPnl = Number(desk.account.daily_pnl);
  const dailyPercent = equity - dailyPnl !== 0 ? (dailyPnl / (equity - dailyPnl)) * 100 : 0;
  const halted = desk.account.kill_switch_active;

  return (
    <div className="flex flex-col gap-2.5">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <h1 className="m-0 text-[22px] font-bold">Desk</h1>
        <div className="flex flex-wrap items-center gap-3 text-muted">
          <span>
            Showing <b className="text-ink">{desk.network}</b> only · updated {relativeTime(desk.account.updated_at)} · {halted ? "trading halted" : "trading allowed"}
          </span>
          <button className={pillButton} onClick={onReconcile} disabled={!onReconcile || Boolean(busyAction)}>
            {busyAction === "reconcile" ? "Checking…" : "Reconcile"}
          </button>
          <button className={pillButton} onClick={onRefresh} disabled={Boolean(busyAction)}>Refresh</button>
        </div>
      </div>

      {reconciliation && (
        <InlineNotice title={reconciliation.healthy ? `${desk.network} ledger reconciled` : `${desk.network} reconciliation needs attention`} tone={reconciliation.healthy ? "success" : "danger"}>
          {reconciliation.healthy
            ? `${reconciliation.checked_positions} positions and ${reconciliation.checked_open_orders} open orders agree with protection rules.`
            : reconciliation.differences.join(" · ")}
        </InlineNotice>
      )}

      <section aria-label="Account" className="flex flex-wrap gap-2.5">
        <div className="animate-fade-up flex-[1_1_320px] rounded-2xl bg-accent px-[18px] py-3.5 text-canvas">
          <div className="font-semibold">Equity, USD</div>
          <div className="text-[32px] leading-tight font-bold"><AnimatedNumber value={equity} format={money} /></div>
          <div className="font-semibold">
            {dailyPnl < 0 ? "↘" : "↗"} <AnimatedNumber value={dailyPnl} format={signedMoney} /> today ({dailyPercent.toFixed(2)}%)
          </div>
        </div>
        <div className="grid flex-[3_1_760px] gap-2.5 [grid-template-columns:repeat(auto-fit,minmax(120px,1fr))]">
          <Stat index={0} label="Available margin" value={Number(desk.account.available_margin)} format={money} />
          <Stat index={1} label="Daily PnL" value={dailyPnl} format={signedMoney} tone={tone(dailyPnl)} />
          <Stat index={2} label="Unrealised PnL" value={unrealized} format={signedMoney} tone={tone(unrealized)} />
          <Stat index={3} label="Total exposure" value={exposure} format={money} detail={`${desk.positions.length} open position${desk.positions.length === 1 ? "" : "s"}`} />
          <Stat index={4} label="Funding paid" value={funding} format={money} />
          <Stat index={5} label="Operating state" value={halted ? "■ Killed" : "✓ Armed"} detail={halted ? "Kill switch active" : "Kill switch off"} tone={halted ? "negative" : "positive"} />
        </div>
      </section>

      <PositionsTable positions={desk.positions} orders={desk.open_orders} busyAction={busyAction} onReduce={onReduce} />
      <OrdersTable orders={desk.open_orders} />
      <FillsTable desk={desk} onOpenHistory={onOpenHistory} />
    </div>
  );
}

function Stat({ label, value, format, detail, index, tone: textTone }: { label: string; value: string | number; format?: (value: number) => string; detail?: string; index: number; tone?: "positive" | "negative" }) {
  return (
    <div className="animate-fade-up stagger rounded-[14px] bg-panel p-3 transition hover:-translate-y-0.5 hover:bg-panel-soft" style={{ "--i": index + 2 } as React.CSSProperties}>
      <div className="text-muted">{label}</div>
      <div className={`text-xl font-bold ${textTone === "positive" ? "text-positive" : textTone === "negative" ? "text-negative" : ""}`}>{typeof value === "number" && format ? <AnimatedNumber value={value} format={format} /> : value}</div>
      {detail && <div className="text-xs text-muted">{detail}</div>}
    </div>
  );
}

function Card({ label, heading, aside, children }: { label: string; heading: string; aside?: ReactNode; children: ReactNode }) {
  return (
    <section aria-label={label} className="animate-fade-up overflow-x-auto rounded-2xl bg-panel px-4 py-3">
      <div className="flex flex-wrap justify-between gap-3">
        <h2 className="m-0 mb-1.5 text-[15px] font-bold">{heading}</h2>
        {aside}
      </div>
      {children}
    </section>
  );
}

const th = "border-b border-line py-2 pr-2 text-left font-medium text-muted";
const td = "border-b border-line py-2 pr-2 align-top group-last:border-b-0";

function PositionsTable({ positions, orders, busyAction, onReduce }: { positions: DeskPosition[]; orders: DeskOrder[]; busyAction: string | null; onReduce?: (symbol: string, fraction: number) => void }) {
  return (
    <Card label="Positions" heading={`Positions · ${positions.length}`}>
      {positions.length === 0 ? (
        <EmptyState title="No open positions" body="A filled, approved order will appear here with its reduce-only venue protection." />
      ) : (
        <table className="w-full min-w-[980px] border-separate border-spacing-0 text-[13px]">
          <thead>
            <tr>
              {["Symbol, side", "Size", "Entry → mark", "Lev. / liq.", "Unrealised", "Funding", "Protection", "Reduce"].map((heading) => (
                <th className={th} key={heading} scope="col">{heading}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {positions.map((position, positionIndex) => {
              const stop = orders.find((order) => order.symbol === position.symbol && order.purpose === "STOP");
              const target = orders.find((order) => order.symbol === position.symbol && order.purpose === "TAKE_PROFIT");
              const reducing = busyAction?.startsWith(`reduce:${position.symbol}`) ?? false;
              const long = position.side === "LONG";
              const notional = Number(position.quantity) * Number(position.mark_price);
              return (
                <tr className="group animate-fade-up stagger transition-colors hover:bg-panel-soft/60" style={{ "--i": positionIndex } as React.CSSProperties} key={position.symbol}>
                  <th className={`${td} text-left`} scope="row">
                    {position.symbol}
                    <div className={long ? "text-positive" : "text-negative"}>{long ? "↗ Long" : "↘ Short"}</div>
                  </th>
                  <td className={td}>{quantity(position.quantity)} {position.symbol}<div className="text-muted">{money(notional)}</div></td>
                  <td className={td}>{money(position.entry_price)}<div className="text-muted">{money(position.mark_price)}</div></td>
                  <td className={td}>{position.leverage}×<div className="text-muted">liq {money(position.liquidation_price)}</div></td>
                  <td className={`${td} ${Number(position.unrealized_pnl) >= 0 ? "text-positive" : "text-negative"}`}>{signedMoney(position.unrealized_pnl)}</td>
                  <td className={td}>{money(position.funding_paid)}</td>
                  <td className={td}>
                    {stop ? (
                      <>
                        <span className="text-positive">✓ On venue</span>
                        <div className="text-[#c9cad0]">
                          SL {money(stop.trigger_price ?? stop.limit_price ?? "0")}
                          {target && ` · TP ${money(target.trigger_price ?? target.limit_price ?? "0")}`}
                        </div>
                      </>
                    ) : (
                      <span className="text-negative">✕ Unprotected</span>
                    )}
                  </td>
                  <td className={td}>
                    <div className="flex gap-1">
                      {[0.25, 0.5, 1].map((fraction) => (
                        <button key={fraction} className={pillButton} onClick={() => onReduce?.(position.symbol, fraction)} disabled={!onReduce || reducing || Boolean(busyAction && !reducing)}>
                          {fraction === 1 ? "Close" : `${fraction * 100}%`}
                        </button>
                      ))}
                    </div>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
    </Card>
  );
}

function OrdersTable({ orders }: { orders: DeskOrder[] }) {
  return (
    <Card label="Open orders" heading={`Open orders · ${orders.length}`}>
      {orders.length === 0 ? (
        <EmptyState title="No open orders" body="Orders appear here after approval." />
      ) : (
        <table className="w-full min-w-[820px] border-separate border-spacing-0 text-[13px]">
          <thead>
            <tr>
              {["Client / venue ID", "Purpose", "Side", "Trigger", "Size", "State", "Created"].map((heading) => (
                <th className={th} key={heading} scope="col">{heading}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {orders.map((order, orderIndex) => (
              <tr className="group animate-fade-up stagger transition-colors hover:bg-panel-soft/60" style={{ "--i": orderIndex } as React.CSSProperties} key={order.id}>
                <th className={`${td} text-left`} scope="row">
                  {shortId(order.client_order_id)}
                  <div className="font-normal text-muted">{order.venue_order_id ? shortId(order.venue_order_id) : "Awaiting venue ID"}</div>
                </th>
                <td className={td}>{title(order.purpose)}{order.reduce_only ? ", reduce-only" : ""}</td>
                <td className={td}>{title(order.side)}</td>
                <td className={td}>{money(order.trigger_price ?? order.limit_price ?? "0")}</td>
                <td className={td}>{quantity(order.requested_quantity)}</td>
                <td className={td}>◐ {title(order.state)}</td>
                <td className={td}>{shortTime(order.created_at)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </Card>
  );
}

function FillsTable({ desk, onOpenHistory }: { desk: Desk; onOpenHistory?: () => void }) {
  return (
    <Card
      label="Fills"
      heading={`Fills · ${desk.fills.length} recent`}
      aside={onOpenHistory && <button className="border-0 bg-transparent font-semibold text-accent hover:underline" onClick={onOpenHistory}>All history →</button>}
    >
      {desk.fills.length === 0 ? (
        <EmptyState title="No fills yet" body={`Approve a proposal through the deterministic gate to populate the ${desk.network} execution ledger.`} />
      ) : (
        <table className="w-full min-w-[760px] border-separate border-spacing-0 text-[13px]">
          <thead>
            <tr>
              {["Time (UTC)", "Symbol", "Side", "Quantity", "Price", "Fee", "Network", "Links"].map((heading) => (
                <th className={th} key={heading} scope="col">{heading}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {desk.fills.map((fill, fillIndex) => (
              <tr className="group animate-fade-up stagger transition-colors hover:bg-panel-soft/60" style={{ "--i": fillIndex } as React.CSSProperties} key={fill.id}>
                <th className={`${td} text-left font-normal`} scope="row">{shortTime(fill.filled_at)}</th>
                <td className={td}>{fill.symbol}</td>
                <td className={`${td} ${fill.side === "BUY" ? "text-positive" : "text-negative"}`}>{fill.side === "BUY" ? "↗ Buy" : "↘ Sell"}</td>
                <td className={td}>{quantity(fill.quantity)}</td>
                <td className={td}>{money(fill.price)}</td>
                <td className={td}>{money(fill.fee)}</td>
                <td className={td}>{desk.network}</td>
                <td className={`${td} text-accent`}>Run {shortId(fill.run_id)} · order</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </Card>
  );
}

function tone(value: number): "positive" | "negative" | undefined {
  return value > 0 ? "positive" : value < 0 ? "negative" : undefined;
}
