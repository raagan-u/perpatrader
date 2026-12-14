# Architecture Decisions

This file records the non-obvious choices and trade-offs. Implementation detail lives in `ARCHITECTURE.md`.

## Decision priorities

- **Decision integrity:** distinguish `NO_TRADE` from `NO_DECISION`; unavailable data must not masquerade as market judgment.
- **Product perspective:** design around trader, viewer and risk-admin incentives rather than exposing backend features directly (one trader account is built; viewer and admin are the design target).
- **Validate before building:** table-test normal, adverse and failure cases through the full architecture. A replay harness over past timestamps is designed in `ARCHITECTURE.md` but not built.
- **Reproducible history, live awareness:** calculate stable indicators from completed candles while preserving the forming candle and live market state as point-in-time tactical context.
- **Safety principle:** agent reasoning may propose; typed contracts, deterministic code and human authority control money.

## System shape

```mermaid
flowchart LR
    SRC[Hyperliquid + CMC + news] --> DB[(PostgreSQL)]
    DB --> PIPE[Analysts -> Bull/Bear -> Judge -> Trader]
    PIPE --> PM[Risk reviewers + Portfolio Manager]
    PM --> GATE[Deterministic gate + approval]
    GATE --> VENUE[Paper / testnet / locked mainnet]
    DB --> API[FastAPI]
    API --> WEB[Next.js desk + SSE]
    VENUE --> DB
```

The implementation is a modular monolith: Next.js/TypeScript, FastAPI/Python and PostgreSQL. PostgreSQL is the only datastore (no Redis); run events are rows replayed to the browser over SSE. OpenRouter profiles pin free and paid models. Paper, testnet and mainnet share one venue interface; paper plus the labelled deterministic demo provider is the keyless default; the free-model profile needs only a free OpenRouter key, never a paid one.

## 1. Four analysis outcomes

Analysis returns `LONG`, `SHORT`, `NO_TRADE` or `NO_DECISION`. `NO_TRADE` means evidence was sufficient but no acceptable risk-adjusted edge existed. `NO_DECISION` means critical data or the research pipeline could not support a trustworthy verdict. It carries a typed reason, produces no intent and is measured as an availability failure rather than a trading loss.

Analysis outcome, proposal disposition and execution state remain separate. A valid `LONG` may later be `PM_REJECTED`, `GATE_REJECTED`, `TRADER_REJECTED`, `EXPIRED` or `FAILED` without rewriting the market judgment. This distinction is a deliberate departure from a simple three-outcome agent pipeline.

## 2. Product perspective and authority

The UI is a decision cockpit, not a profit promise. Traders see net opportunity, risk, evidence and execution; viewers see only consented, delayed and non-proprietary results; risk admins manage limits, networks, suspensions, halts and recovery. Admin capability alone cannot originate discretionary trades, withdraw funds, increase positions, bypass the gate or rewrite history.

One authenticated account is enough for the submission, but every write requires a server-side capability check and is audited. Auth is a bearer token in the `Authorization` header rather than a cookie, so there is no ambient credential for cross-site requests to ride on. Future viewer/trader/admin roles reuse those capabilities. `NO_DECISION` shows the broken dependency and retry path; `NO_TRADE` shows the market rationale. Network, model profile, feed health and kill state remain visible everywhere.

## 3. Architecture validation and simulation

Before implementation, representative cases trace evidence, agents, sizing, approval, gate, execution and recovery. Cases include clean trends, crowded funding/OI, conflicting agents, stale data, concurrent exposure, ambiguous submission, missing protection and kill-switch races. Simulation is always labelled and is not evidence of profitability.

## 4. Hybrid live-candle model

Stable indicators and live awareness serve different jobs. Completed candles drive reproducible ATR, momentum and returns; append-only forming-candle snapshots, trades, mark and book show what is happening now. Every partial revision obeys `available_at <= as_of`, is visibly labelled incomplete and can never be replaced by the eventual final high, low or close in a historical run. This adds intrabar awareness without sacrificing replay integrity. The assignment asks for live WebSocket data, but using it this way is a deliberate design choice.

## Remaining data and agent departures

Every observation stores `event_time`, `available_at` and `ingested_at`; as-of tools never return later revisions. Missing optional context degrades visibly, while missing critical evidence produces `NO_DECISION`.

Three analysts run in parallel, followed by independent Bull/Bear cases, one rebuttal each, a Judge, typed Trader, two opposing risk reviewers and a Portfolio Manager. Outputs use schemas and evidence IDs; models never submit orders or calculate enforceable financial values. The longer pipeline improves visible disagreement and auditability at the cost of latency and model calls, bounded by concurrency, early exits and per-run budgets.

The trader hunch becomes `crowding_score_v1` in code:

```text
p = (count(|funding_history| < |current|) + 0.5 * count(equal)) / count(history)
funding_component = 0 below minimum absolute funding,
                    otherwise clamp((p - 0.80) / 0.20, 0, 1)
oi_component = clamp(base_asset_oi_change_24h / 0.10, 0, 1)
score = round(100 * funding_component * oi_component)
```

Mid-rank handles funding ties; base-asset OI prevents price moves from appearing as participation. The score is stored with every run and given to every agent, and at `>=60` it sets the deterministic bias to the contrarian direction. The designed 75% / 50% size caps for trading the crowded side are not implemented. These are transparent, versioned baselines to evaluate, not claims of an optimal strategy.

Sizing uses a 24-hour thesis, ATR(14) on completed one-hour candles, a configurable 1.5× ATR stop with spread/cost floors, a 2R target and a 0.5% equity loss budget including fees, slippage and adverse funding. Fixed-horizon signal quality (`signal_outcome_v1`: 24h from stored marks, net of assumed fees, slippage and funding) is stored per decision and summarised for the Portfolio Manager; path-aware trade outcomes are not built.

## Execution and security trade-offs

Projected exposure is open positions plus the proposed order; working orders and unknown submissions are not yet reserved against the limits (the designed transactional reservations are not built). Orders persist `SUBMITTING`, `SUBMIT_UNKNOWN` and `CANCEL_REQUESTED`; ambiguous submissions reconcile client ID, fills, orders and position delta before reuse. Stops are venue-hosted reduce-only triggers recalculated from actual fills. Failed protection blocks exposure and triggers bounded reduce-only flattening.

The kill switch blocks exposure and cancels increase orders immediately. Reduce-only protection remains during flattening and residual orders are cancelled after flat; this intentionally favors continuous protection over blindly cancelling the last stop. The gate rejects new exposure while the day's realized loss is at or beyond the limit (paper ledger, or venue fills on testnet); there is no admin-review step.

The submission uses one desk-owned testnet account with a trade-only Hyperliquid agent wallet; no deposit, withdrawal or transfer API exists. Main and agent secrets never enter browser, database, logs or prompts. Per-user wallets, Nitro Enclaves, threshold signing and crypto agility are future hardening, not take-home implementation.

## Cuts and mainnet unlock

Cut from the core: X/Twitter ingestion, a second venue, profitable-strategy claims, pyramiding, automatic position flips, production break-glass key custody and full MPC/TEE infrastructure. The implementation prioritizes one auditable vertical slice over breadth.

Before real-size mainnet unlock: pass paper/testnet failure drills; prove restart reconciliation and client-ID idempotency; verify stop/flatten and kill-switch behavior; review limits, rounding, margin and daily loss; validate feed freshness and alerts; run security/secret scans; compare free/paid evals and costs; use isolated low size, explicit operator confirmation and two-person authorization for material limit changes.

## Known gaps

Cut deliberately, each listed with its reason in `README.md`: Copilot writes, a mainnet unlock path, a
second venue and an admin network-switch screen. Two spec items are only partly met:

- **Run streaming (C5)** is milestone-level over SSE; per-agent progress is not emitted, so agent reports
  appear when the analysis call returns.
- **Candle gap detection (C1)** is a decision-time coverage check that fails closed to `NO_DECISION`
  plus an idempotent, rerunnable backfill; there is no historical gap scan, UI list or repair job.

Also not built: a separate worker/queue process, a replay harness and path-aware trade outcomes.
`ARCHITECTURE.md` opens with a built-versus-planned table. Untrusted text is defended structurally
(models return schema-valid fields only; sizing, the gate and execution are code) plus a shared prompt
rule, and covered by an eval case.

The MAINNET profile reads an account by public address and loads no signing key, so trading there is
structurally impossible rather than flag-guarded; unlock needs a deliberate key-loading design that is
out of scope.
