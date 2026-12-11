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

## Workspace

```text
backend/   FastAPI application and domain packages
web/       Next.js application
```

Run backend tests with `uv run --project backend pytest` and frontend type checks with `pnpm --dir web typecheck`.

Database changes use Alembic. Set `DATABASE_URL`, run `make migrate`, and verify model/migration parity with `make migration-check`. The default URL targets the Compose PostgreSQL service from the host; containers receive the internal `db` hostname through `compose.yaml`.

Run endpoints require `Authorization: Bearer $TRADER_API_TOKEN`; health remains public. The initial bearer represents the single authenticated trader and is translated into capabilities server-side. It is a development bootstrap, not the future viewer/trader/admin identity provider.

```bash
curl -H "Authorization: Bearer $TRADER_API_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"symbol":"BTC"}' http://localhost:8000/api/v1/runs
```
