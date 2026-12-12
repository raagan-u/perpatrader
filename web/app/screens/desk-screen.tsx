import { Badge, Button, EmptyState, InlineNotice, Metric, ScreenHeader, Surface } from "../components/ui";
import { money, quantity, relativeTime, shortId, shortTime, signedMoney, title } from "../lib/format";
import type { Desk, DeskOrder, DeskPosition, Reconciliation } from "../lib/types";

export function DeskScreen({
  desk,
  reconciliation,
  busyAction,
  onRefresh,
  onReconcile,
  onReduce,
}: {
  desk: Desk | null;
  reconciliation: Reconciliation | null;
  busyAction: string | null;
  onRefresh: () => void;
  onReconcile?: () => void;
  onReduce?: (symbol: string, fraction: number) => void;
}) {
  if (!desk) {
    return <EmptyState title="Loading trading desk" body="Fetching the paper account, positions and execution ledger." />;
  }

  const exposure = desk.positions.reduce(
    (total, position) => total + Number(position.quantity) * Number(position.mark_price),
    0,
  );
  const unrealized = desk.positions.reduce(
    (total, position) => total + Number(position.unrealized_pnl),
    0,
  );
  const funding = desk.positions.reduce(
    (total, position) => total + Number(position.funding_paid),
    0,
  );

  return (
    <div className="space-y-4">
      <ScreenHeader
        eyebrow={`${desk.network} portfolio`}
        title="Trading desk"
        description={`Capital, exposure, protection and execution records from the ${desk.network.toLowerCase()} ledger. Updated ${relativeTime(desk.account.updated_at)}.`}
        actions={
          <div className="flex gap-2">
            <Button variant="secondary" onClick={onReconcile} disabled={!onReconcile || Boolean(busyAction)}>
              {busyAction === "reconcile" ? "Checking…" : "Reconcile"}
            </Button>
            <Button variant="primary" onClick={onRefresh} disabled={Boolean(busyAction)}>
              Refresh desk
            </Button>
          </div>
        }
      />

      {reconciliation && (
        <InlineNotice title={reconciliation.healthy ? "Paper ledger reconciled" : "Reconciliation needs attention"} tone={reconciliation.healthy ? "success" : "danger"}>
          {reconciliation.healthy
            ? `${reconciliation.checked_positions} positions and ${reconciliation.checked_open_orders} open orders agree with protection rules.`
            : reconciliation.differences.join(" · ")}
        </InlineNotice>
      )}

      <div className="grid grid-cols-2 gap-px overflow-hidden rounded-xl border border-line bg-line xl:grid-cols-6">
        <Metric label="Equity" value={money(desk.account.equity)} detail={`${signedMoney(desk.account.daily_pnl)} today`} tone={numberTone(desk.account.daily_pnl)} />
        <Metric label="Available margin" value={money(desk.account.available_margin)} />
        <Metric label="Unrealised PnL" value={signedMoney(unrealized)} tone={numberTone(unrealized)} />
        <Metric label="Total exposure" value={money(exposure)} detail={`${desk.positions.length} open position${desk.positions.length === 1 ? "" : "s"}`} />
        <Metric label="Funding paid" value={money(funding)} tone={funding > 0 ? "negative" : undefined} />
        <Metric
          label="Operating state"
          value={desk.account.kill_switch_active ? "Trading halted" : "Armed"}
          detail={desk.account.kill_switch_active ? "Kill switch active" : "Kill switch off"}
          tone={desk.account.kill_switch_active ? "negative" : "positive"}
        />
      </div>

      <PositionsTable
        positions={desk.positions}
        orders={desk.open_orders}
        busyAction={busyAction}
        onReduce={onReduce}
      />
      <OrdersTable orders={desk.open_orders} />
      <FillsTable desk={desk} />
    </div>
  );
}

function PositionsTable({
  positions,
  orders,
  busyAction,
  onReduce,
}: {
  positions: DeskPosition[];
  orders: DeskOrder[];
  busyAction: string | null;
  onReduce?: (symbol: string, fraction: number) => void;
}) {
  return (
    <Surface
      title={<h2 className="text-sm font-semibold">Positions · {positions.length}</h2>}
      meta="Mark-to-market paper ledger"
    >
      {positions.length === 0 ? (
        <EmptyState title="No open positions" body="A filled, approved paper order will appear here with its reduce-only protection." />
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[1080px] border-collapse text-left text-[11px]">
            <thead className="bg-canvas/50 text-[9px] tracking-[0.08em] text-muted uppercase">
              <tr>
                <th className="px-4 py-3">Symbol / side</th>
                <th className="px-4 py-3">Size</th>
                <th className="px-4 py-3">Entry → mark</th>
                <th className="px-4 py-3">Leverage / liq.</th>
                <th className="px-4 py-3">Unrealised</th>
                <th className="px-4 py-3">Funding</th>
                <th className="px-4 py-3">Protection</th>
                <th className="px-4 py-3 text-right">Reduce</th>
              </tr>
            </thead>
            <tbody>
              {positions.map((position) => {
                const protection = orders.find(
                  (order) => order.symbol === position.symbol && order.purpose === "STOP",
                );
                const reducing = busyAction?.startsWith(`reduce:${position.symbol}`) ?? false;
                return (
                  <tr className="border-t border-line hover:bg-panel-soft/40" key={position.symbol}>
                    <td className="px-4 py-4">
                      <strong className="mr-2 text-sm text-ink">{position.symbol}</strong>
                      <Badge tone={position.side === "LONG" ? "positive" : "negative"}>
                        {position.side === "LONG" ? "↗ Long" : "↘ Short"}
                      </Badge>
                    </td>
                    <td className="px-4 py-4 font-semibold text-ink tabular-nums">{quantity(position.quantity)} {position.symbol}</td>
                    <td className="px-4 py-4 tabular-nums"><span className="text-muted">{money(position.entry_price)}</span><span className="mx-2 text-line-strong">→</span><strong className="text-ink">{money(position.mark_price)}</strong></td>
                    <td className="px-4 py-4 tabular-nums"><strong className="text-ink">{position.leverage}×</strong><span className="mt-1 block text-[9px] text-muted">liq. {money(position.liquidation_price)}</span></td>
                    <td className={`px-4 py-4 font-bold tabular-nums ${Number(position.unrealized_pnl) >= 0 ? "text-positive" : "text-negative"}`}>{signedMoney(position.unrealized_pnl)}</td>
                    <td className="px-4 py-4 text-muted tabular-nums">{money(position.funding_paid)}</td>
                    <td className="px-4 py-4">
                      {protection ? (
                        <div><Badge tone="positive">✓ On paper venue</Badge><span className="mt-1 block text-[9px] text-muted">Stop {money(protection.trigger_price ?? protection.limit_price ?? "0")}</span></div>
                      ) : (
                        <Badge tone="negative">× Unprotected</Badge>
                      )}
                    </td>
                    <td className="px-4 py-4">
                      <div className="flex justify-end gap-1">
                        {[0.25, 0.5, 1].map((fraction) => (
                          <button
                            key={fraction}
                            className="rounded border border-line-strong bg-panel-soft px-2 py-1.5 text-[9px] font-bold text-ink hover:border-muted disabled:opacity-40"
                            onClick={() => onReduce?.(position.symbol, fraction)}
                            disabled={!onReduce || reducing || Boolean(busyAction && !reducing)}
                          >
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
        </div>
      )}
    </Surface>
  );
}

function OrdersTable({ orders }: { orders: DeskOrder[] }) {
  return (
    <Surface title={<h2 className="text-sm font-semibold">Open orders · {orders.length}</h2>} meta="Venue protection and working orders">
      {orders.length === 0 ? (
        <EmptyState title="No open orders" body="Protective stop orders appear after an entry fill and disappear when a position closes." />
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[900px] border-collapse text-left text-[10px]">
            <thead className="bg-canvas/50 text-[9px] tracking-[0.08em] text-muted uppercase"><tr><th className="px-4 py-3">Client / venue ID</th><th className="px-4 py-3">Purpose</th><th className="px-4 py-3">Side</th><th className="px-4 py-3">Price / trigger</th><th className="px-4 py-3">Quantity</th><th className="px-4 py-3">State</th><th className="px-4 py-3">Updated</th></tr></thead>
            <tbody>
              {orders.map((order) => (
                <tr className="border-t border-line" key={order.id}>
                  <td className="px-4 py-3 font-mono text-ink"><span className="block">{shortId(order.client_order_id)}</span><span className="mt-1 block text-[9px] text-muted">{order.venue_order_id ? shortId(order.venue_order_id) : "Awaiting venue ID"}</span></td>
                  <td className="px-4 py-3"><strong className="text-ink">{title(order.purpose)}</strong>{order.reduce_only && <span className="mt-1 block text-[9px] text-muted">Reduce-only</span>}</td>
                  <td className="px-4 py-3"><Badge tone={order.side === "BUY" ? "positive" : "negative"}>{order.side}</Badge></td>
                  <td className="px-4 py-3 text-ink tabular-nums">{money(order.trigger_price ?? order.limit_price ?? "0")}</td>
                  <td className="px-4 py-3 text-ink tabular-nums">{quantity(order.requested_quantity)}</td>
                  <td className="px-4 py-3"><Badge tone="warning">◐ {title(order.state)}</Badge></td>
                  <td className="px-4 py-3 text-muted">{relativeTime(order.updated_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Surface>
  );
}

function FillsTable({ desk }: { desk: Desk }) {
  return (
    <Surface title={<h2 className="text-sm font-semibold">Fills · recent</h2>} meta={`${desk.fills.length} recorded fills`}>
      {desk.fills.length === 0 ? (
        <EmptyState title="No fills yet" body="Approve a proposal through the deterministic gate to populate the paper execution ledger." />
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[820px] border-collapse text-left text-[10px]">
            <thead className="bg-canvas/50 text-[9px] tracking-[0.08em] text-muted uppercase"><tr><th className="px-4 py-3">Time</th><th className="px-4 py-3">Symbol</th><th className="px-4 py-3">Side</th><th className="px-4 py-3">Quantity</th><th className="px-4 py-3">Price</th><th className="px-4 py-3">Fee</th><th className="px-4 py-3">Network / run</th></tr></thead>
            <tbody>
              {desk.fills.map((fill) => (
                <tr className="border-t border-line hover:bg-panel-soft/40" key={fill.id}>
                  <td className="px-4 py-3 text-muted">{shortTime(fill.filled_at)}</td>
                  <td className="px-4 py-3 font-bold text-ink">{fill.symbol}</td>
                  <td className="px-4 py-3"><Badge tone={fill.side === "BUY" ? "positive" : "negative"}>{fill.side === "BUY" ? "↗ Buy" : "↘ Sell"}</Badge></td>
                  <td className="px-4 py-3 text-ink tabular-nums">{quantity(fill.quantity)}</td>
                  <td className="px-4 py-3 text-ink tabular-nums">{money(fill.price)}</td>
                  <td className="px-4 py-3 text-muted tabular-nums">{money(fill.fee)}</td>
                  <td className="px-4 py-3 text-muted"><span className="block">{desk.network}</span><span className="mt-1 block font-mono text-[9px]">{shortId(fill.run_id)}</span></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Surface>
  );
}

function numberTone(value: string | number): "positive" | "negative" | undefined {
  const numeric = Number(value);
  if (numeric > 0) return "positive";
  if (numeric < 0) return "negative";
  return undefined;
}
