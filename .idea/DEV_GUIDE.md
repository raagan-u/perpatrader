# Developer Guide

This is the repo-side map for reviewing and changing the trading desk. Keep it current in every feature or substantial refactor commit. IDE-generated files in `.idea/` remain ignored; this guide is the only tracked file there.

## Start here

The product contract lives in `ARCHITECTURE.md`; bounded choices and deliberate cuts live in `DECISIONS.md`. This file answers the implementation question: **where do I change a specific behavior?**

```text
web/                         Next.js trader interface
backend/src/perpatrader/
  domain/                    Pure types and deterministic policies; no I/O
  application/               Use cases and ports
  infrastructure/            PostgreSQL, providers and venue adapters
  api/                       HTTP/SSE boundary and authentication
```

Dependencies must point inward: API and infrastructure may import application/domain; the domain must not import FastAPI, SQLAlchemy, provider SDKs or environment configuration.

## Current implementation

- `domain/decisions.py` owns the four analysis outcomes, point-in-time readiness policy and Judge contract. Change evidence criticality in the application configuration that constructs `DataRequirement`; do not teach an LLM to bypass readiness.
- `domain/orders.py` owns immutable `OrderIntent` validation. Change supported order semantics here before updating venue adapters.
- `domain/risk.py` owns the pure fail-closed gate. Add a `GateCode`, emit one `GateCheck`, and add pass/fail tests whenever a limit is introduced.
- `infrastructure/db/models.py` owns the PostgreSQL mapping. `migrations/versions/` is the deployable history; both must change together.
- `infrastructure/db/session.py` owns async engine/session lifecycle. Repositories receive sessions rather than constructing engines.
- `main.py` currently exposes only the public health endpoint. Authenticated run APIs are the next vertical-slice boundary.

## Common change paths

| Desired change | Primary location | Also update |
| --- | --- | --- |
| Add an analysis outcome/reason | `domain/decisions.py` | persistence constraint, API schema, UI state, evaluation metrics |
| Change stale-data behavior | `DecisionReadinessPolicy` | fixture tests and Run-view explanation |
| Add or change a risk limit | `domain/risk.py` | DB gate records, approval ticket and unit tests |
| Add an `OrderIntent` field | `domain/orders.py` | migration, agent schema, API and venue adapter |
| Add a pipeline stage | application orchestrator | run-event type, persisted artifact and SSE/UI renderer |
| Add a market source | application port + infrastructure adapter | evidence provenance, feed health and as-of tests |
| Change a table | SQLAlchemy model | Alembic migration and repository tests |
| Add a write endpoint | `api/` router | capability dependency, audit event and API test |

## Local workflow

Requirements and exact tool versions are listed in `README.md`.

```bash
make bootstrap
make check
docker compose up --build
make migrate
make migration-check
```

Backend checks:

```bash
uv run --project backend ruff format --check backend
uv run --project backend ruff check backend
uv run --project backend mypy backend/src
uv run --project backend pytest backend
```

Frontend checks:

```bash
pnpm --dir web lint
pnpm --dir web typecheck
pnpm --dir web build
```

## Commit-sized implementation log

- `752c0ff` — Architecture and decisions establish the implementation contract.
- `42873a8` — FastAPI/Next/PostgreSQL workspace scaffold and health smoke test.
- `f2b4c08` — Security-pinned toolchain, audited locks and production Docker builds.
- `bd57a39` — Typed decisions, readiness, immutable order intent and deterministic risk gate.
- Database foundation (this commit) — Async SQLAlchemy models and reversible Alembic schema for the auditable run lifecycle.
- Then — authenticated persisted run API and durable SSE events.

## Guide maintenance rule

For every feature or substantial change:

1. Update **Current implementation** when ownership or behavior changes.
2. Update **Common change paths** when a new extension point appears.
3. Add or replace the relevant entry in **Commit-sized implementation log**.
4. Keep commands runnable; remove stale paths immediately.
