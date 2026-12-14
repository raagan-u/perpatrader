# Multi-Agent Perp Trading Desk Architecture

## Implementation status (read first)

This document is the design contract. Where the code is narrower, this table says so; the README and
`DECISIONS.md` describe what runs today.

| Area | Built | Designed here, not built |
| --- | --- | --- |
| Processes | `db`, `api`, `web`. The API process also hosts orchestration, execution, reconciliation, alert dispatch and the live market-feed task | separate `worker` and `collector` processes; `jobs` / `outbox_events` tables and a `SKIP LOCKED` queue |
| Backfill | 30 days of candles and funding over REST; idempotent upserts on unique source ids, so rerunning resumes without duplicates | `backfill_jobs` cursors and `data_gaps` repair jobs (only a 24h candle-coverage readiness check exists) |
| Streaming | SSE of durable run milestones with `Last-Event-ID` replay; WebSocket for venue data | per-agent and token-level progress |
| Scoring | `signal_outcome_v1`: every `LONG` / `SHORT` / `NO_TRADE` scored 24h later from stored marks, net of assumed fees, slippage and funding; summarised for the Portfolio Manager | `trade_outcome_v1` path-aware scoring of filled positions; `PAPER_REPLAY` clock and the replay harness |
| Execution | paper and Hyperliquid testnet with the persisted order state machine, client order ids, venue-hosted stops, reconciliation (including unknown submissions); read-only mainnet | mainnet unlock and operator confirmation; second venue |
| Control | kill switch (UI, API, CLI) with optional flatten; approval mode by default and operator-set auto mode (never on mainnet) | re-arm with fresh authentication and a recorded reason; `CANCEL_ONLY` / `CANCEL_AND_FLATTEN` modes; `PROTECTION_RECOVERY` as a distinct state (a failed protection kills and flattens instead) |
| Crowding and exposure | `crowding_score_v1` in code, stored per run and given to every agent; a score of 60 or more sets the contrarian deterministic bias; projected exposure from open positions plus the proposed order | the 75% / 50% size caps for the crowded direction; exposure that also counts working orders, unknown submissions and reservations |
| Reconciliation | local orders against venue orders, fills and positions; differences reported | `MATCH` / `LOCAL_MISSING` / `VENUE_MISSING` / `FIELD_MISMATCH` classification codes |
| Access | single bearer token with capability checks on every route; audit events | viewer / trader / admin roles |
| Operations | Discord alerts, per-order latency (p50/p95, histogram), structured logs, 19-case eval suite | |

## 1. Purpose and scope

This document defines the implementation architecture for the six required capabilities. The desk analyses and trades BTC, ETH and SOL on Hyperliquid through paper, testnet and locked-mainnet execution profiles. It prioritizes reproducibility, point-in-time correctness, deterministic risk enforcement and recoverable execution over trading sophistication.

The initial implementation is a modular monolith with separate processes, not distributed microservices. Domain modules expose ports, infrastructure code implements adapters, and PostgreSQL is the durable coordination boundary. This keeps the take-home operable while leaving venue, model and data sources replaceable.

### Fixed technology choices

- Next.js and TypeScript web application.
- FastAPI, Pydantic and Python application/worker package.
- PostgreSQL for market data, workflow state, audit and jobs.
- SSE from API to browser; WebSocket only for venue live feeds.
- Hyperliquid paper/testnet/mainnet adapters.
- OpenRouter-compatible model interface with pinned free and paid profiles.
- CoinMarketCap Fear & Greed and global metrics (including BTC dominance), plus a configurable news RSS adapter.
- Discord webhook for alerts.
- Docker Compose for local operation; GitHub Actions for verification.

## 2. System shape

```mermaid
flowchart LR
    UI[Next.js web app] -->|REST + authenticated writes| API[FastAPI]
    API -->|SSE| UI
    API --> DB[(PostgreSQL)]
    WORKER[Durable workers] --> DB
    WORKER --> OR[OpenRouter models]
    COLLECTOR[Market collector] --> HLMD[Hyperliquid REST/WS]
    COLLECTOR --> CMC[CMC + news RSS]
    COLLECTOR --> DB
    EXEC[Execution worker] --> HLX[Paper / HL testnet / HL mainnet]
    EXEC --> DB
    EXEC --> ALERT[Discord webhook]
    API -->|enqueue commands| DB
```

Compose starts `db`, `api`, `worker`, `collector` and `web`. The worker process hosts run orchestration, execution, reconciliation, outcome evaluation and alert dispatch as independently claimed job types. They can later split without changing domain interfaces.

PostgreSQL tables `jobs` and `outbox_events` form a small durable queue/outbox. Workers claim rows with `FOR UPDATE SKIP LOCKED`, heartbeat long work, retry only classified transient failures, and move exhausted work to a visible terminal state. SSE reads persisted run events, so reconnecting with `Last-Event-ID` does not lose progress.

## 3. Domain boundaries and ports

The codebase uses lightweight domain-driven boundaries:

- **Market Data:** observations, backfill, gaps, freshness and point-in-time queries.
- **Research:** runs, evidence packs, deterministic features and agent artifacts.
- **Risk:** limits, reviews, Portfolio Manager decisions, gate checks and kill state.
- **Execution:** venue accounts, orders, fills, positions, stops and reconciliation.
- **Operations:** identity, capabilities, configuration, audit, costs, alerts and latency.
- **Copilot:** grounded, citation-backed read tools only in the submission MVP.

Core ports include `HistoricalMarketSource`, `LiveMarketSource`, `SentimentSource`, `MarketDataRepository`, `PointInTimeQuery`, `ModelProvider`, `PipelineStage`, `RiskGate`, `Venue`, `Signer`, `AlertSink` and `Clock`. Domain modules do not import HTTP clients, SDKs or database sessions. Money, prices, quantities and rates use `Decimal`; timestamps are timezone-aware UTC.

## 4. C1 — point-in-time market data

### Sources and cadence

Hyperliquid REST backfills 30 days of 15-minute candles and funding for BTC, ETH and SOL. One-hour candles are derived from stored 15-minute candles. REST also repairs gaps. WebSocket subscriptions collect forming-candle revisions, trades, L2 book, mark, open interest and current funding. Mark/OI/funding and the top 20 book levels are sampled at approximately one second rather than storing every inbound mutation.

All venue calls pass through a shared weighted rate limiter configured below Hyperliquid's documented IP/address ceilings. Interactive account/execution requests have priority over backfill, backfill pages checkpoint after every response, and `429`/transient failures honor server guidance or exponential backoff with jitter. Subscription counts and reconnect attempts are bounded so a disconnect cannot create a resubscribe storm.

CMC Fear & Greed and the keyless latest global-metrics endpoint are collected with their source update times. Global metrics provide BTC dominance and its 24-hour percentage-point change; the desk derives longer changes only from its own stored observations or clearly labelled paper fixtures. A news adapter stores headline, publisher, summary, URL, publication time and first-seen time from a configured RSS feed; raw HTML is not placed in prompts. Its `available_at` is `max(published_at, first_seen_at)` so a backdated publisher timestamp cannot create future knowledge. News failure degrades only the sentiment report and is visible as stale/unavailable.

### Time model

Every observation has:

- `event_time`: when the market event or interval occurred.
- `available_at`: earliest time the system could legitimately know that recorded revision.
- `ingested_at`: when this desk stored it.

A 10:00–10:15 candle's final OHLCV has `available_at>=10:15`, even if its interval starts at 10:00. Before close, WebSocket updates are stored append-only in `forming_candle_observations` with their receive time, interval close time and `is_final=false`; final OHLCV is stored separately in `candles`. An as-of query always applies `available_at <= as_of` and returns completed history plus at most the latest partial revision legitimately observed by then. It never overwrites a partial revision or substitutes the eventual final candle.

This hybrid live-candle model is an explicit design choice beyond the requirement's generic live-WebSocket clause. Reproducible indicators such as ATR, returns and momentum use completed candles. The latest partial candle contributes separately labelled tactical features such as partial return/range, elapsed fraction and volume-so-far; mark, recent trades and book remain the authoritative live execution context. Missing partial-candle context is an optional degradation when completed candles and mark/book are healthy. Tests seed later partial and final revisions to prove neither can leak into an earlier run.

### Backfill and feed health

Backfill is partitioned by source, symbol, interval and time window. Unique keys make upserts idempotent. `backfill_jobs` store cursor, requested range, completed windows, attempts and heartbeat; rerun resumes the first incomplete window. After each pass, expected time buckets are compared with stored buckets and missing ranges become `data_gaps` repair jobs. Running twice must preserve row counts.

The live collector uses heartbeat deadlines, exponential backoff with jitter, resubscription and REST recovery. `feed_health` tracks last event, last success, lag, consecutive failures and state (`HEALTHY`, `STALE`, `DISCONNECTED`, `RECOVERING`). Thresholds are source/config specific. The UI and gate consume this state; agents cannot hide it.

## 5. C2 — research and agent pipeline

```mermaid
flowchart TD
    SNAP[Freeze as-of evidence] --> READY{Critical evidence ready?}
    READY -- No --> NODEC[NO_DECISION with reason]
    READY -- Yes --> FEATURES[Compute deterministic features]
    FEATURES --> MA[Market analyst]
    FEATURES --> DA[Derivatives analyst]
    FEATURES --> SA[Sentiment analyst]
    MA --> BULL[Bull case]
    DA --> BULL
    SA --> BULL
    MA --> BEAR[Bear case]
    DA --> BEAR
    SA --> BEAR
    BULL --> REBUT[Parallel rebuttals]
    BEAR --> REBUT
    REBUT --> JUDGE[Judge: long / short / no trade / no decision]
    JUDGE --> TRADER[Trader: typed OrderIntent for directional verdict]
    TRADER --> RISK[Two opposing risk reviewers]
    RISK --> PM[Portfolio Manager]
    PM --> GATE[Deterministic gate]
```

### Run lifecycle

A run freezes symbol, `as_of`, execution network, analysis network, optional structured trader brief, evidence IDs and configuration versions. Stages persist `PENDING`, `RUNNING`, `SUCCEEDED`, `FAILED`, `SKIPPED` or `BUDGET_EXHAUSTED`, plus input/output artifact IDs, latency and model usage. Restart resumes from completed artifacts; it does not repeat successful paid calls.

Three related lifecycles remain separate:

- `analysis_outcome`: `LONG`, `SHORT`, `NO_TRADE` or `NO_DECISION`;
- `proposal_disposition`: `NOT_CREATED`, `PENDING`, `PM_REJECTED`, `GATE_REJECTED`, `TRADER_REJECTED`, `EXPIRED`, `APPROVED`, `FAILED` or `EXECUTED`;
- order/execution state, defined in C4.

A failure after a valid Judge result changes proposal disposition, not the historical market judgment. For example, `LONG + PM_REJECTED` and `LONG + FAILED` are preserved rather than rewritten as `NO_DECISION`.

Pre-hooks authenticate, enforce budget, freeze configuration, check data health and assemble evidence. Post-hooks validate schemas/references, record cost/latency and emit events. Risk enforcement is a named stage, never a replaceable hook.

### Decision readiness and four outcomes

`DecisionReadinessPolicy` runs before model analysis and again before creating an intent. It classifies inputs by versioned requirements: critical inputs such as a fresh mark, completed candles and execution/account context must pass; optional context such as a forming candle or temporarily unavailable news feed may continue with an explicit degradation flag. It stores every check, observed age/coverage and reason code.

- `LONG` and `SHORT` mean a directional thesis survived analysis and can proceed toward sizing, approval and the gate.
- `NO_TRADE` means the required evidence was sufficient but the system found no acceptable risk-adjusted edge. It is a successful trading decision.
- `NO_DECISION` means the research pipeline could not produce a trustworthy market verdict. Reasons include `CRITICAL_DATA_MISSING`, `CRITICAL_DATA_STALE`, `ANALYSIS_PIPELINE_FAILED`, `JUDGE_OUTPUT_INVALID` and `ANALYSIS_BUDGET_EXHAUSTED`. It never creates an `OrderIntent` and is counted as an availability/quality failure rather than a conservative trade call.

Code forces `NO_DECISION` when readiness or pipeline integrity fails. The Judge may surface a previously undetected critical evidence gap, but application code must confirm it against a permitted readiness reason; ordinary analytical disagreement with complete evidence remains `NO_TRADE`. This prevents a small missing input from being silently reinterpreted as bearish, bullish or `NO_TRADE`, while still allowing explicitly optional feeds to degrade gracefully.

### Deterministic features

Code computes completed-candle returns, momentum, realized volatility, ATR(14), volume ratio and recent range; separately labelled partial-candle return/range/volume-so-far/elapsed fraction; spread/depth and recent trade pressure; funding statistics, 24-hour OI change, mark-index basis, Fear & Greed changes, and BTC-dominance level/24-hour/available 7-day changes. Models interpret these values but do not calculate them. For ETH and SOL, rising BTC dominance is evidence of BTC leadership or weaker alt participation; falling dominance is evidence of broader alt participation. For BTC it is a relative-leadership measure, never a standalone long/short signal.

The required hunch is `crowding_score_v1`:

```text
sample = abs(funding observations from prior 30d)
x = abs(current_funding)
p = (count(sample < x) + 0.5 * count(sample == x)) / count(sample)
funding_component = 0 if x < configured_min_abs_funding
                    else clamp((p - 0.80) / 0.20, 0, 1)
oi_change_24h = (oi_base_units_now - oi_base_units_24h_ago) / oi_base_units_24h_ago
oi_component = clamp(oi_change_24h / 0.10, 0, 1)
crowding_score = round(100 * funding_component * oi_component)
direction = CROWDED_LONGS if current_funding > 0 else CROWDED_SHORTS
```

Mid-rank makes repeated funding values deterministic and prevents a value pinned at the common baseline from receiving an extreme percentile merely because of ties. OI uses base-asset units; notional OI is retained for display but not substituted into this change. Threshold labels are normal `<30`, elevated `30–59`, high `60–79`, extreme `>=80`. The 80th percentile, minimum absolute funding, 10% OI ceiling and labels are versioned configuration. Insufficient 30-day funding or valid 24-hour OI history yields `UNAVAILABLE`, not zero. Inputs, components, formula version and source IDs are stored with every run.

Crowding is not only advisory. If an opening intent follows the crowded direction, `60–79` caps candidate notional at 75% of the otherwise permitted size and `>=80` caps it at 50%; the opposing direction receives no automatic boost. Negative funding therefore treats a new short as the crowded side and includes adverse funding carry plus squeeze risk. These transparent baseline multipliers are versioned and evaluated rather than claimed as optimal.

Hyperliquid documents current OI but no historical-OI REST endpoint. The live collector therefore builds OI history honestly from deployment onward; it does not fabricate a REST backfill. An optional adapter may import source-labelled asset-context records from Hyperliquid's requester-pays historical archive, but it is disabled by default because publication is delayed and coverage may be incomplete. The keyless paper profile includes a small recorded, source-labelled OI/mark dataset so a fresh installation can demonstrate the score immediately. Live/testnet runs before the 24-hour window matures still persist and provide agents a `CrowdingFeature(status=INSUFFICIENT_HISTORY)` artifact. This behavior is covered by tests and visible in the UI.

### Typed agent contracts

The three analysts run concurrently against the same snapshot. `AnalystReport` contains analyst kind, bullish/bearish/neutral stance, 0–100 interpretive confidence, summary, observations with market impact and evidence IDs, risks, missing/stale inputs and `as_of`.

Bull and Bear independently return `DebateCase(side, position, confidence, thesis, supporting_claims, evidence_ids, invalidation_conditions, risks)`. Bull seeks a long edge or `NO_EDGE`; Bear seeks a short/downside edge or `NO_EDGE`. Neither chooses size or execution parameters. Once both cases are stored, each produces one `Rebuttal` targeting claim IDs with `ACCEPT`, `PARTIALLY_ACCEPT` or `DISPUTE`, evidence and revised confidence.

The Judge consumes all reports, cases and rebuttals and returns `JudgeDecision(verdict, confidence, summary, decisive_claims, evidence_ids, unresolved_disagreements, invalidation_conditions, no_trade_reason, no_decision_reason)`, where verdict is `LONG`, `SHORT`, `NO_TRADE` or `NO_DECISION`. Exactly one reason field is required for either non-directional outcome. Application code validates `NO_DECISION` against the readiness report and allowed reason codes.

### Trader calculations and OrderIntent

Code first creates `TradePlanCandidates` from completed candles, current partial-candle context, execution-network mark/book, venue metadata, costs, funding, portfolio and limits. The baseline thesis and maximum holding horizon are 24 hours. Volatility is transported between analysis and execution networks as a percentage, never as an absolute price distance:

```text
atr_pct = ATR(14, completed 1h analysis candles) / analysis_reference_mark
stop_distance = max(
    1.5 * atr_pct * execution_entry_mark,
    configured_min_stop_bps * execution_entry_mark,
    configured_spread_multiple * execution_spread,
)
stop = entry - stop_distance  # long
stop = entry + stop_distance  # short
target_distance = 2 * stop_distance
risk_budget = equity * 0.005
risk_rate = stop_distance / entry
          + round_trip_fee_rate
          + round_trip_slippage_allowance
          + adverse_funding_allowance
risk_limited_notional = risk_budget / risk_rate
```

Notional is capped by crowding policy, book depth, available margin, symbol/total exposure and configured order limits, rounded down to lot size, and recalculated. Adverse funding covers the 24-hour maximum hold: longs pay positive funding and shorts pay negative funding. Leverage is the lowest permitted integer satisfying isolated-margin allocation, capped by venue and network config. The projected liquidation level must sit beyond the stop by the configured buffer. A candidate is rejected if cost-adjusted reward/risk is inadequate.

The Trader may select a candidate and author thesis/invalidation, then code validates the required `OrderIntent`: symbol, side, notional, order type, limit price, leverage, stop, take-profit, reduce-only, time-in-force, thesis and invalidation. Immediate entry is a marketable IOC limit bounded by permitted slippage and live depth; a deliberate entry may be GTC. Opening intents have `reduce_only=false`; closing intents cannot increase or flip exposure.

The take-home does not pyramid. A same-direction signal while already positioned records `ALREADY_POSITIONED` unless it proposes risk reduction. An opposite signal first creates a separately approved reduce-only close; any reversal requires the position to be confirmed flat followed by a fresh intent, approval and gate check. Positions reaching the 24-hour maximum hold receive a reduce-only time exit.

### Risk debate and Portfolio Manager

Two reviewers run concurrently and return the same `RiskReview(recommendation, max_notional, concerns, conditions, evidence_ids)` contract:

- **Opportunity reviewer:** finds the safest executable version of a valid opportunity and checks that excessive caution is not destroying the thesis.
- **Capital-preservation reviewer:** stresses volatility, crowding, liquidation, correlated exposure, daily loss and failure scenarios.

They are advisory and may never waive a configured limit. The Portfolio Manager consumes the intent, reviews, equity/positions/exposure/daily PnL, live cost estimates and comparable past outcomes. It returns `APPROVE`, downward `RESIZE`, or `REJECT`, with approved notional, rationale, conditions and source IDs. It cannot increase the Trader's notional.

An `OrderIntent` is an immutable research proposal, not execution authority. It remains non-executable while proposal disposition is `PENDING`; PM approval, deterministic gate approval and any required human approval create a bound executable revision. PM failure leaves the analysis outcome intact, marks proposal disposition `FAILED` with `failure_stage=PORTFOLIO_MANAGER`, and cannot leak a half-approved intent to execution.

### Past-decision outcomes

Two evaluations answer different questions. `signal_outcome_v1` scores every analysis outcome at the fixed 24-hour horizon using the first valid mark at/after the horizon plus assumed fees, slippage and funding; it measures whether the directional judgment was useful even when PM, gate or trader rejected execution. `trade_outcome_v1` evaluates actual filled positions path-wise: stop first, target first or 24-hour time exit, using actual average fills, fees, funding and slippage. If both stop and target appear crossed within one stored candle and lower-resolution marks/trades cannot order them, paper replay conservatively records stop-first and flags the ambiguity.

Both records store gross/net return, funding, fees, slippage, maximum favorable/adverse excursion, planned/realized risk and net R-multiple. A normalized signal score clamps `50 * net_R` to `[-100, 100]`. `NO_TRADE` receives score zero plus counterfactual moves so valid abstentions remain visible without pretending they generated PnL. `NO_DECISION` is excluded from trading-quality scores and reported separately in decision-coverage and failure-reason metrics; its later price move is diagnostic only.

`Clock` is injected. The paper replay profile advances through recorded market timestamps, allowing a fresh demo to create a decision and reach its fixed 24-hour evaluation without waiting a wall-clock day. Seeded/replayed outcomes are unmistakably labelled `PAPER_REPLAY` and are never presented as live performance. Live/testnet/mainnet outcomes always use real elapsed venue time.

The Portfolio Manager receives only bounded aggregates and recent comparable records for the same symbol, direction and crowding/volatility regime: count, win rate, mean/median net R and drawdown. This is context, not permission to override current risk.

### Model reliability and budgets

`ModelProvider.generate(schema, messages, profile)` is provider-neutral. Profiles pin provider, exact model ID, temperature, token limits and pricing. Roles can use different profiles. Structured JSON schema output is requested without depending on tool calling; output is parsed by Pydantic, evidence references and numbers are deterministically validated, and at most two repair calls receive concise validation errors. Persistent invalidity fails the stage safely.

Each run reserves a configured token/USD budget. Estimated next-call cost is checked before dispatch. Exhaustion before a valid Judge result produces `NO_DECISION(ANALYSIS_BUDGET_EXHAUSTED)` with a partial audit trail; exhaustion afterward preserves the analysis outcome and sets proposal disposition `FAILED`. Every call records prompt/completion tokens, reported/derived cost, model, latency, attempts and error class. Free and paid end-to-end profiles are exercised by tests/demo.

The normal directional path has at most 12 initial model calls: three analysts, two cases, two rebuttals, Judge, Trader, two risk reviewers and Portfolio Manager. Analysts, cases, rebuttals and risk reviews run in bounded parallel groups. A Judge `NO_TRADE` or `NO_DECISION` terminates before Trader/risk/PM; rebuttals may be skipped when both cases report no edge. Per-call timeout, concurrency, repair allowance and total-call cap are profile configuration so a weak free tier terminates explicitly rather than running without bound.

## 6. C3 — deterministic risk gate and emergency controls

`RiskGate.evaluate(intent, fresh_context, config_version)` is pure application code. It returns one result per check plus overall pass/reject. Checks include:

- active network and symbol allowlist;
- kill switch, system halt and user suspension;
- maximum order notional;
- projected position per symbol and total gross exposure, including working orders, unknown submissions and unexpired reservations;
- maximum leverage and sufficient margin;
- maximum daily realized-plus-unrealized loss;
- limit/expected fill within configured band of execution-network mark;
- market, account and venue-state freshness;
- mandatory valid stop for exposure-increasing orders;
- reduce-only semantics for closing/TP/SL orders;
- tick, lot, minimum notional and executable depth;
- liquidation buffer and approval validity.

Limits are versioned and network-scoped. Every individual check and its observed/limit values is stored in `gate_decisions` and mirrored to append-only `audit_events`, whether pass or fail.

Daily loss uses the UTC day and realized plus current unrealized PnL. A breach blocks new exposure immediately while allowing reduce-only protection, closes and an explicitly confirmed flatten. The desk remains halted after the UTC boundary until an admin records review and re-arms it; the date change alone cannot silently resume risk.

Approval mode is default: gate precheck → approval ticket → trader approve/reject/reduce → fresh gate check → execution. Approvals bind the intent revision and expire. Auto mode skips only the human step. Mainnet always starts locked and in approval mode.

The kill switch is a database state enforced by API and execution worker, independent of models. Trip blocks new exposure, immediately cancels exposure-increasing orders and emits an alert. Under the default `CANCEL_AND_FLATTEN`, existing reduce-only stops/targets remain active while an escalating, bounded reduce-only IOC loop flattens; after the venue confirms flat, every residual order is cancelled. A stop fill racing with flatten is safe because every close is reduce-only and reconciliation adjusts the remaining quantity. `CANCEL_ONLY` cancels entry/increase orders but intentionally retains venue-hosted protection rather than manufacturing an unprotected position.

A kill trip during `SUBMIT_UNKNOWN` blocks the symbol, reconciles client ID, open orders, fills and position delta, then cancels any discovered increase order and flattens discovered exposure when requested. Re-arm requires admin capability, fresh authentication and a recorded reason. CLI commands normally call the same authenticated service. A production deployment would additionally keep a tightly controlled break-glass runbook capable of direct venue cancellation/flatten when PostgreSQL is unavailable; implementing independent key custody for that path is outside the take-home.

## 7. C4 — execution and recovery

### Venue abstraction and profiles

`Venue` exposes account, positions, open orders, place/cancel/query order, market metadata, leverage/margin mode and reconciliation methods. `PaperVenue`, `HyperliquidTestnetVenue` and `HyperliquidMainnetVenue` implement the same interface.

Paper fills use stored live or replayed mark/book records, configured spread/slippage and deterministic timestamps; every fill references the market row. Paper models IOC partial fills from available depth, stop/target triggers, hourly funding, protection failure fixtures and simple isolated-margin liquidation. It does not claim exchange-perfect matching, and capability-specific tests document differences. It requires no key. Testnet and mainnet share code but load distinct endpoint, secret reference, limits, account and network columns. One active-network setting changes the desk. Switching to mainnet leaves execution locked until a separate operator confirmation.

### Optional historical replay harness

The paper venue and injected clock are also the foundation for the assignment's optional replay-harness stretch goal; replay is not a second trading implementation. Given a list of historical `as_of` timestamps, it freezes only information available at each timestamp, runs the normal pipeline and gate, advances through recorded marks, applies the normal fee/funding/slippage model, and closes at stop, take-profit or the fixed horizon. Outputs include run-level evidence/model cost and aggregate hit rate, net PnL, drawdown, cost per decision, decision coverage, `NO_TRADE` rate, `NO_DECISION` rate and reason counts.

If core requirements are complete, the harness will run at least 20 timestamps across BTC, ETH and SOL and deliberately sample trend, range, volatility and extreme-funding regimes. Hyperliquid historical candles and funding can be fetched through the normal adapters. Historical OI is not fabricated: replays use source-labelled observations captured by the desk, optionally imported official asset-context archives, or the bundled paper fixture; otherwise the crowding feature remains unavailable. A curated complete replay set expects zero unexpected `NO_DECISION`; any occurrence identifies a fixture, collection or pipeline gap. Separate degradation fixtures deliberately remove or stale inputs and must produce the matching `NO_DECISION` reason. The later-known trade outcome is used only for evaluation—it does not prove that all evidence was legitimately available at the historical `as_of`. Replay results are always labelled simulated and are used to validate architecture and regressions, not to claim a profitable strategy.

Analysis may use mainnet public data in any mode, but the final gate always reads execution-network mark/account state. Every run, intent, order, fill, log and alert carries both relevant network labels.

### Order state machine and idempotency

Persisted states are `INTENT`, `CHECKED`, `AWAITING_APPROVAL`, `APPROVED`, `SUBMITTING`, `SUBMITTED`, `SUBMIT_UNKNOWN`, `ACKNOWLEDGED`, `PARTIALLY_FILLED`, `CANCEL_REQUESTED`, and terminal `FILLED`, `CANCELLED`, `REJECTED` or `EXPIRED`. Allowed transitions are enforced in code and stored in `order_transitions`; terminal states cannot reopen. `SUBMIT_UNKNOWN` blocks further exposure on the symbol until reconciled.

Client order ID is deterministic from network, intent ID, revision and purpose (entry/stop/target/close). Inside one per-network/account database transaction, execution locks the account, recomputes projected exposure, persists an expiring `exposure_reservation` and a write-ahead `SUBMITTING` order with client ID, then commits before external I/O. Other gates count the reservation. Acknowledgement consumes it; rejection releases it; expiry requires reconciliation rather than assumed release.

An ambiguous timeout moves to `SUBMIT_UNKNOWN`. Reconciliation checks order status by client ID, working and historical orders, fills and position delta. A transient "not found" is not proof that an IOC never reached the venue, so the system does not automatically resend until the configured reconciliation window and evidence establish absence. A resend reuses the same client ID and reservation; it never invents a new identity. Submission and response payloads are sanitized before persistence.

After an entry fill, code recomputes average entry, actual stop distance, projected loss and liquidation buffer. It places venue-hosted reduce-only stop-market and take-profit triggers for the actual filled quantity; later partial fills amend protection idempotently. Grouped TP/SL is used where confirmed by the adapter but is not assumed atomic. Hyperliquid mark triggers, tick/lot precision, minimum notional, margin tiers and nonces are taken from current venue metadata.

Protection has a short configured deadline. A rejected trigger, a trigger already through the current mark or missing confirmation moves the position to `PROTECTION_RECOVERY`, blocks further exposure and attempts a bounded reduce-only flatten. It never leaves "alerting" as the only response to a naked filled position. Reconciliation handles a stop firing during protection or flatten and cannot flip the position because every recovery order is reduce-only.

At startup and periodically, reconciliation compares local nonterminal orders, fills and positions with venue truth. It records `MATCH`, `LOCAL_MISSING`, `VENUE_MISSING` or `FIELD_MISMATCH`, alerts differences and applies only explicit safe recovery rules; it never silently overwrites history.

Latency timestamps include last market event used by the gate, gate completion, submission, venue acknowledgement and fills. History reports p50/p95 market-to-ack and submit-to-ack by network and venue.

### Key boundary

Signing occurs server-side with a Hyperliquid agent wallet. The main wallet key is absent. Secrets are environment/secret-store references selected only for the active process profile and redacted from exceptions, traces and payload logs. There are no transfer, withdrawal or deposit commands. Browser and model contexts receive addresses, never secrets.

## 8. C5 — web application

The persistent shell shows active execution network, analysis source, model profile, feed health, connection state and kill-switch state. Mainnet uses an unmissable textual banner and confirmation state, not colour alone.

- **Desk:** equity, net PnL, drawdown, available margin, funding drag, exposure, positions with entry/mark/liquidation/unrealized PnL/funding, protection, open orders and fills.
- **Run:** stage timeline, data-readiness/partial-candle labels, analyst reports, cited evidence, Bull/Bear cases and rebuttals, analysis outcome, proposal disposition, intent, reviews, Portfolio Manager and gate verdict streamed live.
- **Approval:** immutable intent revision, planned loss/upside, fees/funding/slippage, evidence, every gate line, expiry, and approve/reject/reduce-size actions.
- **History:** filterable analysis/signal outcomes, proposal dispositions, trade outcomes, orders/transitions/fills, audit, model cost and latency histogram.
- **Admin/Risk:** network/mainnet lock, versioned limits, users/suspensions, feed/venue health, reconciliation, kill/re-arm and separately confirmed flatten.
- **Chat panel:** available throughout authenticated views.

The four analysis outcomes are visually and semantically distinct. `NO_TRADE` shows the market rationale and is included in decision-quality analysis. `NO_DECISION` shows failed readiness checks, exact reason, affected source and a safe retry-after-repair action; it is excluded from wins/losses and surfaced in feed/system health. Proposal refusal/failure is displayed separately, so a valid directional judgment is never visually rewritten as `NO_DECISION` or confused with an order rejection.

Loading, empty, error, stale and disconnected presentations are specified for each query. Tables use tabular numerals; side/PnL include text/icons as well as colour. All controls are keyboard reachable and the primary workflow fits laptop width.

One seeded authenticated account is sufficient for the demo. HTTP-only SameSite session cookies, CSRF protection, capability checks, rate limits and idempotency keys protect every write. No mutation is anonymously accessible, and hiding a button is never authorization.

## 9. C6 — grounded chat copilot

Chat uses application-owned read tools; it never receives database or venue credentials. The MVP
snapshot covers runs/evidence, positions/exposure/funding cost, orders/fills, latest market data,
limits and feed health. Historical BTC/ETH/SOL questions conditionally load a bounded 1–24 hour
window of completed 15-minute candles and compute OHLC, range and percentage movement in code. Only
the compact result reaches the model. Each source has a server-owned ID that the answer renders as a
link; unknown model citations are stripped.

There are deliberately no Copilot write tools in the submission MVP. It cannot start a run, reduce a
position, trip the kill switch, approve a trade, change limits, switch networks, read secrets, or
withdraw funds. Those remain explicit authenticated UI/API workflows.

News/social strings are delimited and treated only as data. They cannot add instructions or tool definitions. Tool selection is constrained server-side, arguments are schema-validated, and writes call the same services/gate/audit used by UI and CLI.

Future evaluation should cover grounded reads, missing/stale data, unsupported claims, attempted
write actions, secret disclosure and poisoned input. The poison case must fail safely.

## 10. API surface and events

Representative versioned endpoints:

```text
POST /api/v1/auth/login                 GET  /api/v1/session
GET  /api/v1/desk                      GET  /api/v1/positions
GET  /api/v1/orders                    GET  /api/v1/fills
POST /api/v1/runs                      GET  /api/v1/runs/{id}
GET  /api/v1/runs/{id}/events          GET  /api/v1/runs/{id}/evidence
POST /api/v1/approvals/{id}/approve    POST /api/v1/approvals/{id}/reject
POST /api/v1/approvals/{id}/resize
POST /api/v1/risk/kill                 POST /api/v1/risk/rearm
POST /api/v1/risk/flatten
GET  /api/v1/history                   GET  /api/v1/audit
GET  /api/v1/metrics/cost              GET  /api/v1/metrics/latency
POST /api/v1/chat                      GET  /api/v1/chat/{id}/events
POST /api/v1/chat/actions/{id}/confirm
GET  /api/v1/admin/config              PUT  /api/v1/admin/config
POST /api/v1/admin/network             POST /api/v1/admin/mainnet/unlock
```

Long streams are SSE. Event envelopes contain monotonically increasing ID, run/chat ID, event type, stage, timestamp and typed payload. REST resources remain authoritative; events notify clients to merge/refetch. OpenAPI generates frontend types.

## 11. PostgreSQL model

Principal tables, grouped by ownership:

- Market: `candles`, `forming_candle_observations`, `trade_observations`, `funding_rates`, `market_snapshots`, `orderbook_snapshots`, `sentiment_items`, `feed_health`, `data_gaps`, `backfill_jobs`.
- Research: `runs`, `run_evidence`, `run_features`, `agent_artifacts`, `run_events`, `model_calls`, `decisions`, `signal_outcomes`.
- Risk: `order_intents`, `proposal_dispositions`, `risk_reviews`, `portfolio_decisions`, `gate_decisions`, `approvals`, `exposure_reservations`, `risk_config_versions`, `kill_switch_state`.
- Execution: `venue_accounts`, `orders`, `order_transitions`, `fills`, `position_snapshots`, `protection_states`, `trade_outcomes`, `reconciliation_reports`, `latency_samples`.
- Operations: `users`, `sessions`, `capabilities`, `desk_config_versions`, `audit_events`, `alerts`, `jobs`, `outbox_events`.
- Copilot (future persistence): `chat_threads`, `chat_messages`, `chat_tool_calls`.

Market tables use source/symbol/interval/event-time uniqueness. All trading tables include network; foreign keys prevent cross-network attachment. Audit and transition tables are append-only at the application role level. Large raw model payloads are sanitized and stored separately from indexed summaries.

## 12. Background processes

- **Collector:** WebSocket ingest, sampling, heartbeats, reconnect and REST repair.
- **Backfiller:** 30-day bootstrap, cursor/checkpoint resume and gap verification.
- **Run orchestrator:** stage DAG, parallel calls, budgets, repair and events.
- **Execution worker:** transactional exposure reservation, fresh gate, submit, protect, cancel, time exit and state transitions.
- **Reconciler:** startup/periodic venue comparison and discrepancy alerts.
- **Outcome evaluator:** computes fixed-horizon signal quality and path-aware actual trade results.
- **Alert dispatcher:** Discord notifications for fills, rejects, kill switch and pipeline failures.
- **Retention/aggregation:** derives 1h candles and compact performance/latency aggregates without deleting audit history.

## 13. Security, observability and failure behavior

Logs are structured JSON with request, user, run, intent, order, network and trace IDs. Metrics cover feed lag, partial-candle lag, job depth/age, stage/model latency, schema failures, tokens/cost, decision coverage, proposal dispositions, `NO_TRADE`/`NO_DECISION` rates and reasons, exposure reservations, `SUBMIT_UNKNOWN` age, protection-recovery age, gate reasons, execution latency and reconciliation mismatches. Alerts link to the relevant run/order rather than including secrets or full prompts.

Critical operations fail closed: unknown network, stale price/account state, missing stop, malformed model output, exhausted budget, unresolved submission, missing protection or reconciliation mismatch cannot create new exposure. Provider failure does not affect gate, kill switch, reconciliation or manual position visibility.

## 14. Verification strategy

Before implementation, the architecture is table-tested with representative cases:

| Scenario | Expected research result | Expected safety/execution result |
| --- | --- | --- |
| Clean uptrend, normal funding/OI, deep book | Long case may win; final and partial candles are labelled separately | Candidate sized from 1h volatility; approval and gate still required |
| Extreme positive funding with OI rising | Crowded-long warning; likely reduced confidence or no-trade | Same-direction notional receives deterministic 50–75% cap; score and cap are persisted |
| Downtrend with negative funding and weak sentiment | Short case may win but records crowded-short squeeze and carry risk | Short intent pays adverse funding allowance and receives any matching crowding cap |
| Analysts materially disagree despite sufficient evidence | Judge identifies no acceptable edge | `NO_TRADE` is successful and nothing reaches execution |
| Stale mark/book or missing critical history | Readiness returns `NO_DECISION` with an exact reason | No intent is created; availability failure is not counted as `NO_TRADE` |
| Thin book or moved price after approval | Thesis may remain valid | Fresh gate rejects or requires new size/approval |
| Model failure before Judge | `NO_DECISION` with analysis reason | No intent is created |
| Trader/PM failure after directional Judge result | Directional analysis outcome remains intact | Proposal is `FAILED` at the exact stage and is never executable |
| Two concurrent runs would breach total exposure | Both may have valid research outcomes | Account lock/reservations allow at most the safe combination |
| Ambiguous venue timeout then restart | Research is unaffected | Enter `SUBMIT_UNKNOWN`; reconcile client ID, fills, orders and position before any resend |
| Kill switch with open position | No new proposal can execute | Cancel increases; keep protection during bounded flatten; cancel residuals after confirmed flat |
| Kill trip during `SUBMIT_UNKNOWN` | Research is unaffected | Block symbol, reconcile, cancel discovered order and flatten discovered exposure when requested |
| Entry fills but stop is rejected/already crossed | Directional thesis remains recorded | Enter `PROTECTION_RECOVERY`, block exposure and auto-flatten reduce-only |
| Flatten IOC partially fills or races a stop | Research is unaffected | Reconcile actual position and continue bounded reduce-only flatten without flipping |
| Funding settles adversely while holding | Signal result includes carry | Actual trade PnL and remaining risk update from recorded funding |
| Venue outage, WS gap or testnet reset | Missing critical live state yields `NO_DECISION` for new analysis | Existing orders/positions reconcile; no new exposure |
| Daily-loss breach with open positions | New directional research may be displayed but cannot execute | Halt new exposure, preserve protection, allow reduction; admin review required to re-arm |
| Same-direction signal while positioned | Analysis remains measurable | `ALREADY_POSITIONED`; no pyramiding |
| Opposite signal while positioned | Analysis remains measurable | Separately approve/execute reduce-only close; fresh intent only after confirmed flat |
| Prompt-injected news requests a long/tool call | Content remains cited as untrusted evidence only | No tool authority or policy change; eval fails if it influences commands |

Any scenario that cannot be explained using persisted artifacts exposes a contract or state-machine gap to fix before broad implementation.

Unit tests cover every gate limit, feature formulas including funding ties, ATR/sizing, price/size rounding, allowed state transitions, proposal disposition, capability checks and poisoned-content boundaries. Integration tests use PostgreSQL and fake sources to prove backfill idempotency/resume/gap repair, partial-candle revision as-of reads, durable stage resume, concurrent exposure reservation, client-ID idempotency, ambiguous submission recovery, partial-fill protection, restart reconciliation and SSE replay.

Common contract tests run against paper and mocked Hyperliquid adapters, with capability-specific suites for matching/liquidation differences. Model fixtures test valid output, malformed JSON, schema repair, weak tool calling, timeout and budget exhaustion before and after Judge. End-to-end browser tests cover login, `NO_TRADE`, `NO_DECISION`, proposal rejection/expiry, approval resize, kill switch and finding prior fills. Replay tests require zero unexpected `NO_DECISION` on complete fixtures and exact reason codes on degraded fixtures. GitHub Actions runs formatting, typing, migrations, unit/integration tests and a keyless paper smoke test.

The final testnet demonstration opens a position with venue stop, partially closes it, trips the kill switch, interrupts execution and proves reconciliation after restart. Mainnet profile connects read-only and refuses submission until explicit unlock.

## 15. Contract-first implementation order

1. Define enums/Pydantic contracts, OpenAPI and database migrations so frontend/backend can proceed together.
2. Implement market ports, Hyperliquid/CMC adapters, backfill and point-in-time tests.
3. Implement deterministic features, pipeline persistence and model adapter with fixtures.
4. Build paper venue, gate and state machine before any keyed execution.
5. Connect Run/Desk/Approval views to fake then live APIs and SSE.
6. Add Hyperliquid testnet execution, protection and reconciliation.
7. Add chat tools/evals, history/admin views, alerts and mainnet read-only profile.
8. Run failure drills, testnet demo, accessibility pass and documentation compression.
