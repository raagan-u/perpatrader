# Perpatrader backend

FastAPI service that runs the desk: point-in-time market evidence, a bounded multi-agent analysis,
a code-only risk gate, and paper / Hyperliquid testnet execution. Setup, model profiles and the
demo flow live in the [root README](../README.md); design choices are in
[`DECISIONS.md`](../DECISIONS.md) and the full contract in [`ARCHITECTURE.md`](../ARCHITECTURE.md).

## Invariants worth knowing before you change anything

- **Models propose; code decides.** Agents return schema-valid reports. Sizing, the order intent, the
  risk gate and execution are plain code. No model output can place an order.
- **Point-in-time.** Every read honours `available_at <= run.as_of`; a run never sees later data.
- **`NO_TRADE` is not `NO_DECISION`.** No edge versus could not decide safely; failures never masquerade
  as a market view.
- **Approval is not authority.** The gate re-runs on the newest mark after a human approves.
- **One order, one client id.** Retries after a timeout reconcile by client order id and never resubmit.
- **Networks never mix.** Orders, fills, limits and latency are stored and reported per network.
  MAINNET is read-only: no signing key is ever loaded.

## Layout

```text
src/perpatrader/
  domain/          pure rules and models: orders + state machine, risk gate, features, latency
  application/     use cases behind protocols: pipeline, execution, copilot, alerts
  infrastructure/  adapters: Hyperliquid (REST, WebSocket, testnet, read-only mainnet),
                   CoinMarketCap, OpenRouter, Discord, SQLAlchemy stores
  api/             routers and capability checks (no business logic)
  cli.py           operator kill switch that works without the API or a model
  main.py          composition root: settings -> adapters -> routers
migrations/        Alembic revisions, applied automatically when the container starts
evals/             19-case model-tier eval suite
tests/             unit tests; tests/integration needs PostgreSQL
```

Dependencies point inward: `domain` imports nothing from the other layers, and `application` reaches
adapters only through protocols, so the gate and state machine are testable without I/O.

## API surface (`/api/v1`, bearer token, capability-checked)

| Area | Routes |
| --- | --- |
| Market | `GET /market/live/status`, `GET /market/{symbol}/quote`, `POST /market/{symbol}/collect` |
| Runs | `POST /runs`, `GET /runs`, `GET /runs/{id}`, `POST /runs/{id}/prepare`, `/analyze`, `/approval`, `GET /runs/{id}/events` (SSE) |
| Desk | `GET /desk`, `POST /desk/positions/{symbol}/reduce`, `GET /desk/reconciliation`, `PUT /desk/kill-switch`, `GET /desk/latency` |
| Copilot | `POST /copilot/query` (read-only) |

`GET /health` is public. Interactive docs are at `/docs` when the API is running.

## Working on it

```bash
cd backend
uv run ruff check .
uv run mypy src
uv run pytest                                              # unit tests + model-independent evals
TEST_DATABASE_URL=$DATABASE_URL uv run pytest -m integration
uv run python -m evals.run --tier demo                     # free/paid tiers need OPENROUTER_API_KEY
```

Integration tests insert `test:`-prefixed rows and clean up after themselves, so point them at a
development database. Format only the files you touch: `ruff format .` rewrites unrelated files.

- **Schema change:** edit `infrastructure/db/models.py`, run
  `alembic -c alembic.ini revision --autogenerate -m "..."`, review it, then `alembic check`.
- **New agent prompt:** route it through `AgentPipelineService._generate` so the untrusted-content rule is
  appended; never call a provider directly.
- **New alert:** add an `AlertKind` and call `notify()`; it swallows channel errors by design.
- **Bug fixed:** add a regression case to `evals/cases.py` or a test next to the code.
