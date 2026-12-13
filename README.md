# Perp Trading Desk

An auditable multi-agent perpetuals trading desk for Hyperliquid. The first implementation target is a keyless paper-trading vertical slice; testnet and locked-mainnet adapters follow the same contracts.

## Bootstrap

Requirements: Docker 28+, Python 3.12.16, `uv` 0.13.14, Node.js 24.24 LTS and pnpm 12.29.

```bash
cp .env.example .env
make bootstrap
make migrate
make check
make dev
```

- Web: <http://localhost:3000>
- API health: <http://localhost:8000/health>
- API docs: <http://localhost:8000/docs>

The default profile uses the paper network and needs no exchange or paid-model key. See `ARCHITECTURE.md` for the implementation contract and `DECISIONS.md` for the bounded trade-offs.

Sign in to the local web desk with the value of `TRADER_API_TOKEN` (the Compose default is
`local-dev-trader-token`). From there a reviewer can run the complete evidence → agents → approval
→ risk gate → paper fill flow, then inspect the resulting position and fill under **Desk**.

## Workspace

```text
backend/   FastAPI application and domain packages
web/       Next.js application
```

Run backend tests with `uv run --project backend pytest -c backend/pyproject.toml` and frontend type checks with `pnpm --dir web typecheck`.

Database changes use Alembic. Set `DATABASE_URL`, run `make migrate`, and verify model/migration parity with `make migration-check`. The default URL targets the Compose PostgreSQL service from the host; containers receive the internal `db` hostname through `compose.yaml`.

Run endpoints require `Authorization: Bearer $TRADER_API_TOKEN`; health remains public. The initial bearer represents the single authenticated trader and is translated into capabilities server-side. It is a development bootstrap, not the future viewer/trader/admin identity provider.

```bash
curl -H "Authorization: Bearer $TRADER_API_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"symbol":"BTC"}' http://localhost:8000/api/v1/runs
```

The authenticated market collector uses Hyperliquid's official Python SDK. A collection stores 30 days of 15-minute candles and funding plus the current perp context and top-20 L2 book. Completed candles and forming-candle revisions are intentionally stored separately.

```bash
curl -X POST -H "Authorization: Bearer $TRADER_API_TOKEN" \
  http://localhost:8000/api/v1/market/BTC/collect
```

For the current vertical slice, collect first so the run's later `as_of` can legitimately reference the observations. Then create and prepare the run:

```bash
RUN_ID=$(curl -s -H "Authorization: Bearer $TRADER_API_TOKEN" \
  -H "Content-Type: application/json" -d '{"symbol":"BTC"}' \
  http://localhost:8000/api/v1/runs | jq -r .id)

curl -X POST -H "Authorization: Bearer $TRADER_API_TOKEN" \
  "http://localhost:8000/api/v1/runs/$RUN_ID/prepare"

curl -X POST -H "Authorization: Bearer $TRADER_API_TOKEN" \
  "http://localhost:8000/api/v1/runs/$RUN_ID/analyze"
```

Preparation only selects records with `available_at <= as_of`. It persists the evidence references, every readiness check and `crowding_score_v1`; missing or stale critical evidence closes the run as `NO_DECISION` before any model is called.

Without `OPENROUTER_API_KEY`, analysis uses a visibly labelled deterministic demo provider so the
workflow remains reviewable offline. Set the key and `OPENROUTER_MODEL` to use strict JSON-schema
outputs through OpenRouter; every response is still validated and persisted before it can advance.
`OPENROUTER_ROLE_MODELS` optionally maps exact agent role names to different models. Invalid schema
output receives one bounded JSON-only repair attempt; both attempts count toward the configured
call, token and USD budget.

The research path runs three analysts concurrently, opposing Bull/Bear cases, a Judge, a
code-generated typed intent, two opposing risk reviews and a Portfolio Manager. The Trader's size is
not chosen by a model: completed 15-minute candles produce ATR(14) on complete UTC hourly bars, then
code applies a 0.5% equity loss budget, a 1.5× ATR/cost-floor stop, a 2R target and a $5,000 proposal
cap. A reviewer or Portfolio Manager may only reduce that proposal. `NO_TRADE` exits successfully
before sizing; failures before the Judge become `NO_DECISION`, while failures afterward preserve the
Judge's market outcome and mark only the proposal as failed.

The approval endpoint accepts `APPROVE` or `REJECT`; an optional lower `notional` creates a new
immutable intent revision. Approval is not execution authority by itself: every approved revision
must pass the code-only risk gate before the paper venue creates a fill.

Paper orders persist the complete lifecycle from intent through acknowledgement and terminal state.
An entry is deliberately split into partial and final fills, and a reduce-only protective stop rests
as a child order. Desk reads mark positions from the latest stored Hyperliquid context, accrue the
paper funding estimate and trigger crossed stops.

```bash
# Close half of the current BTC paper position through the same deterministic gate.
curl -X POST -H "Authorization: Bearer $TRADER_API_TOKEN" \
  -H "Content-Type: application/json" -d '{"fraction":"0.5"}' \
  http://localhost:8000/api/v1/desk/positions/BTC/reduce

# Report orphan stops or positions without protection; reconciliation never silently overwrites them.
curl -H "Authorization: Bearer $TRADER_API_TOKEN" \
  http://localhost:8000/api/v1/desk/reconciliation

# Activate the kill switch and deliberately flatten protected paper positions.
curl -X PUT -H "Authorization: Bearer $TRADER_API_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"active":true,"flatten_positions":true}' \
  http://localhost:8000/api/v1/desk/kill-switch
```
