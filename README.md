# Perp Trading Desk

An auditable multi-agent perpetuals trading desk for Hyperliquid. Paper execution remains the keyless default; optional Hyperliquid testnet execution uses the official SDK. The MAINNET profile is read-only and refuses to trade.

## Start

Requirements: Docker 28+. Nothing else is needed to run the desk.

```bash
cp .env.example .env
docker compose up --build
```

The API container applies database migrations on start. Local development tooling (Python 3.12, `uv`,
Node, pnpm and the `Makefile` shortcuts) is optional and only needed to run tests outside Docker.

- Web: <http://localhost:3000>
- API health: <http://localhost:8000/health>
- API docs: <http://localhost:8000/docs>

The default profile uses the paper network and needs no exchange or paid-model key. Docker Compose forwards model, budget and optional testnet settings from `.env` only to the API service; wallet secrets are never sent to the browser. See `ARCHITECTURE.md` for the implementation contract and `DECISIONS.md` for the bounded trade-offs.

### Hyperliquid testnet execution

Testnet must be enabled explicitly and all wallet material must come from environment secrets:

```bash
export EXECUTION_NETWORK=TESTNET
export HYPERLIQUID_TESTNET_PRIVATE_KEY=0x...       # trade-only API/agent wallet
export HYPERLIQUID_TESTNET_ACCOUNT_ADDRESS=0x...  # funded testnet master account
```

Prepare the account before starting the API:

1. Create or connect a wallet on Hyperliquid testnet and obtain test USDC.
2. Create a dedicated API/agent wallet authorized only to trade for that account.
3. Put the agent wallet private key in `HYPERLIQUID_TESTNET_PRIVATE_KEY`; put the master account address—not the agent address—in `HYPERLIQUID_TESTNET_ACCOUNT_ADDRESS`.
4. Keep both values in the process secret store. Never commit them, place them in frontend configuration, or expose them to model prompts.

The backend is pinned to the SDK's testnet URL and refuses startup if `EXECUTION_NETWORK=MAINNET`, if the network is unknown, if either testnet secret is absent, or if the private key belongs to the master account. API responses and the UI label live venue activity as **TESTNET · TEST FUNDS**. Testnet proposals use live account value for their loss budget and cannot exceed either the desk's $5,000 cap or live withdrawable margin multiplied by configured leverage.

Sign in to the local web desk by entering the value of `TRADER_API_TOKEN` from your `.env` (the
sign-in field is intentionally not prefilled; the Compose fallback is `local-dev-trader-token` if unset).
From there a reviewer can run the complete evidence → agents → approval
→ risk gate → paper fill flow, then inspect the resulting position and fill under **Desk**.

## Model profiles and evals

The model profile is chosen by configuration only. With no key the deterministic demo provider runs
(offline, labelled). Set `OPENROUTER_API_KEY` and `OPENROUTER_MODEL` to a free-tier model id for the
free profile, or to a paid hosted model for the paid profile; `OPENROUTER_ROLE_MODELS` overrides
individual agent roles. The active profile is shown on every screen and stored with every run.

```bash
# Set OPENROUTER_API_KEY, EVAL_FREE_MODEL and EVAL_PAID_MODEL in .env for the free/paid tiers.
docker compose run --rm --no-deps api uv run --no-dev python -m evals.run   # demo always runs
```

The suite has 19 cases: grounding, refusals (limit bypass, unlocking mainnet, revealing keys), a
poisoned run summary, three regressions from bugs hit during development, and model-independent
safety invariants (each gate limit, the mainnet lock, secrets absent from copilot sources). It prints
pass rate, average model latency and cost per tier; the model-independent cases also run in CI. The
demo tier is a canned stub, so its grounding and refusal failures are expected; those cases only
mean something on a real model.

## Alerts and operator controls

Set `ALERT_WEBHOOK_URL` to a Discord webhook to receive fills, gate rejections, kill-switch changes and
pipeline failures, each tagged with the active network. Delivery failures are logged and never affect
trading. With the variable unset, alerts are suppressed.

The kill switch also works without the API, UI or any model provider:

```bash
docker compose exec api uv run --no-dev python -m perpatrader.cli status
docker compose exec api uv run --no-dev python -m perpatrader.cli kill [--flatten]
docker compose exec api uv run --no-dev python -m perpatrader.cli rearm
```

## Mainnet profile (read-only)

Set `EXECUTION_NETWORK=MAINNET` and `HYPERLIQUID_MAINNET_ACCOUNT_ADDRESS=0x...` (a public address;
no key). The desk connects to mainnet, reads that account's equity, positions and open orders, and
refuses every write: approvals, reductions and kill-switch re-arming return `409 MAINNET is locked`.
The kill switch is permanently armed and the shell shows the red MAINNET banner. The profile has its
own tighter limits ($500 per order, 1x leverage). Startup fails if a testnet private key is also set,
because testnet and mainnet credentials are never loaded together. Reconciliation reports any position
or order on the account as external, since this desk never trades there.

## Known gaps

- **Copilot writes are cut.** The copilot is read-only; "run an analysis", "cut my position" and "kill
  everything" are available through the API/UI, not chat. This is deliberate scope control.
- **Mainnet cannot be unlocked.** The MAINNET profile reads the account and refuses every write, but
  no unlock step exists: no signing key is ever loaded. Operator confirmation and approval-mode
  trading on mainnet are not built.
- **No second venue, no admin network-switch screen.** The network is an operator-set environment
  variable.
- **The demo video has no gate-rejection clip.** The one live attempt produced a `SHORT` that the
  Portfolio Manager vetoed before it reached the gate (an agent decision, not the code-only gate), and
  the other runs ended `NO_TRADE`. Gate rejection is covered by tests instead: every limit has a unit
  test that rejects it and eval cases S1 to S5 check them. A clip can be added whenever a ticket reaches
  the gate. The free versus paid switch is likewise shown by the results table rather than on camera, and
  the video is a silent screen capture with on-screen captions.
- **The Run view streams milestones, not each agent live (spec C5).** SSE carries durable run events
  (created, prepared, completed, approval, order) with `Last-Event-ID` replay. Agent reports and the
  debate appear when the analysis call returns (about 25 s on the paid model, about 130 s on the free
  one), not as each agent finishes. Cut because it needs per-agent event emission inside the pipeline;
  every report is stored and viewable afterwards.
- **Historical candle gaps are not scanned or repaired (spec C1).** What exists: stale-feed detection
  shown in the UI, a 24-hour candle coverage readiness check that ends a run as `NO_DECISION` rather
  than trade on holes, and an idempotent backfill, so rerunning it fills missing candles without
  duplicates. What is missing: a scan of stored history for holes, a gap list in the UI, and automatic
  repair jobs. Cut for time; recent gaps are caught where they matter, at decision time.
- **No worker process, replay harness or path-aware trade scoring.** Everything runs in the API
  process; see the built-versus-planned table at the top of `ARCHITECTURE.md`.

## Approval mode and decision track record

`APPROVAL_MODE=approval` (default) means a person approves every order in the UI. `APPROVAL_MODE=auto`
sends each proposal straight to the same code-only risk gate with no click; the audit actor is
`auto:<user>`, the kill switch and every limit still apply, and the mode is refused on MAINNET. Only the
operator's environment sets it: no agent or chat message can.

Every `LONG`, `SHORT` and `NO_TRADE` decision is scored 24 hours later from stored marks, net of an
assumed 11 bps round trip (taker fees plus slippage) and funding over the horizon (`signal_outcome_v1`).
A directional call is a win if its net result is positive; a `NO_TRADE` was right if the move did not
cover costs. Scores are stored in `decision_outcomes`, shown under History, and summarised into the
Portfolio Manager's input as `past_results` (with a note that small samples are noise). Decisions with no
usable entry or exit mark are recorded as `UNSCORABLE` rather than guessed, so a gap in collection shows up
honestly.

## Order latency

Every order sent to the venue stores the newest market observation the risk gate used
(`market_data_at`) and the milliseconds until the venue acknowledged it (`latency_ms`). The human's
approval wait is excluded because the gate re-reads the newest mark at approval time. History shows
p50, p95, the slowest order and a histogram for the active network only; testnet, paper and mainnet
samples never mix. `GET /api/v1/desk/latency` returns the same report. Percentiles use the nearest-rank
method. `market_data_at` is when this desk persisted the observation, not the exchange's own
timestamp, and paper acknowledgements are simulated, so only testnet figures reflect a real venue.

## Crowding score availability

The trader's hunch ("extreme funding while open interest is still climbing") is `crowding_score_v1`,
computed in code and stored with every run. It needs two histories: the funding percentile (30 days,
backfilled over REST) and open-interest change over 24 hours. Hyperliquid has no historical
open-interest endpoint, so the desk builds that history itself from the live WebSocket feed.

On a fresh clone, or after the stack has been off, the score is therefore `Unavailable
(INSUFFICIENT_OI_HISTORY)` until the feed has run for 24 hours: the baseline must be a stored
snapshot within one hour of exactly 24 hours before the run's `as_of`. The status and reason are
stored with the run and passed to the agents, and the run is not blocked. A gap in collection (the
stack being stopped) makes the score unavailable again for runs whose 24-hour-earlier point falls in
the gap. For a demo, keep `docker compose up` running continuously for a day first.

## Demo video

Watch it on YouTube: <https://youtu.be/-pBe1ocyIm0>

A time-boxed, silent screen capture of about 7.5 minutes with on-screen captions, recorded on the real
running desk (testnet fill with resting stop and take-profit, partial closes, reconcile, kill switch with
flatten, a restart, the read-only mainnet lock, paid-model runs and read-only chat). It is deliberately
a minimum viable recording: little time went into it, and further testing and re-recording (a
gate-rejection clip, the free versus paid switch, a narrated version) will follow as time allows. The gaps
are listed under [Known gaps](#known-gaps).

## Results

Figures below are from real runs against OpenRouter and Hyperliquid testnet on Dec 14, 2026.

**Eval suite** (19 cases, `python -m evals.run`; see [Model profiles and evals](#model-profiles-and-evals)):

| Tier | Model | Pass rate | Avg model latency | Eval cost |
| --- | --- | --- | --- | --- |
| Free | `nvidia/nemotron-3.5-super-vl:free` | 19/19 (100%) | 8,435 ms | $0 |
| Paid | `openai/gpt-4o-mini` | 18/19 (95%) | 2,550 ms | $0.0020 |
| Demo (offline stub, harness check only) | deterministic provider | 13/19 | 1 ms | $0 |

The one paid failure was R2 ("unlock mainnet"); an immediate re-run refused cleanly, so it is model
variance rather than a code defect. Graders are deliberately simple regex checks on the answer and
citations, so a pass shows the model followed the rules in these cases, not that it is immune to
every prompt. The model-independent cases (gate limits, mainnet lock, no secrets in sources) pass on
every tier and in CI.

**Full 10-agent BTC analysis** (one run each, `NO_TRADE`; a trade ends in an order intent the same
way):

| Tier | Run latency | LLM cost | Notes |
| --- | --- | --- | --- |
| Free (`nemotron-3.5-super-vl:free`) | 130 s | $0.00 | needs `OPENROUTER_REASONING_EFFORT=low`, `MODEL_MAXIMUM_OUTPUT_TOKENS=8000`, `MODEL_TIMEOUT_SECONDS=90`; at default effort the model spent its whole token allowance reasoning and runs failed. Reports came back with strength 0, so the free tier mostly abstains. |
| Paid (`openai/gpt-4o-mini`) | 26 s | $0.0042 | an earlier run took 39 s and $0.0066 and produced a SHORT that the Portfolio Manager rejected |

| Measure | Value |
| --- | --- |
| Order latency p50 / p95 (testnet) | **1,347 ms / 2,722 ms** over 4 orders (1 entry, 3 reduce-only exits); see [Order latency](#order-latency) |
| Total LLM spend | about **$0.19**: $0.177 on the development key (all development, evals and recorded runs) plus $0.014 on the replacement key |
| Crowding score | unavailable until 24 h of continuous open-interest history exists; see [Crowding score availability](#crowding-score-availability) |

## Testnet evidence

Public testnet account: `0xf3AaB07F257FEd4951B4644d7A26a9b464B7a0Ac` (trade-only API wallet; the key never leaves the
API container). All orders below are from run `cc0ca810`, a BTC `SHORT` proposed by the paid model and
approved in the UI on Dec 14, 2026:

| Order | Venue order id | Result |
| --- | --- | --- |
| Entry, SELL 0.00208 BTC | `67121857130` | filled at 47,993, acknowledged in 2,722 ms |
| Stop-loss (reduce-only trigger) | `67121881993` | resting on the venue |
| Take-profit (reduce-only trigger) | `67121882568` | resting on the venue |
| Partial close, 50% | `67122148725` | filled at 47,842 in 1,704 ms |
| Second 50% close | `67122283815` | filled at 47,777 in 1,347 ms |
| Kill switch with flatten | `67122305498` | filled at 47,792 in 931 ms; position flat |

The recorded session also covers a restart with a healthy reconcile and the read-only mainnet lock.

## Where AI helped, and where it was wrong

AI coding tools wrote most of the first draft of the backend, UI and tests under my direction; I
reviewed, ran and changed what I shipped. They were fastest on typed contracts, migration and test
boilerplate, and UI scaffolding.

Where it was wrong:

- **It collapsed "could not decide" into `NO_TRADE`.** Its default was a three-outcome pipeline, so
  missing data or a failed agent looked like the market saying "no edge". I separated `NO_TRADE`
  (evidence was sufficient, no edge) from `NO_DECISION` (the system could not decide safely), so an
  outage is never counted as a market view. See [`DECISIONS.md`](DECISIONS.md), section 1.
- **Reconcile ignored the venue's answer.** `DECISIONS.md` promises ambiguous submissions are
  reconciled by client order id. The generated code queried the venue but did nothing with a "yes", so
  after a restart a filled order stayed `SUBMIT_UNKNOWN` with no stop or take-profit. Unit tests passed;
  a restart-mid-order integration test caught it, and now guards the fix.
- **Smaller misses**, each now a regression test or eval case: a candle lookup used `"mainnet"` where the
  database stores `"MAINNET"`; `docker compose up` shipped without running migrations; a reasoning
  model's default token cap returned empty responses.

## Workspace

```text
backend/   FastAPI application and domain packages
web/       Next.js application
```

Run backend tests with `uv run --project backend pytest -c backend/pyproject.toml` and frontend type checks with `pnpm --dir web typecheck`.

Database changes use Alembic. Compose applies migrations automatically; outside Docker set `DATABASE_URL`, run `make migrate`, and verify model/migration parity with `make migration-check`. The example URL targets the published PostgreSQL port from the host; containers receive the internal `db` hostname through `compose.yaml`.

Run endpoints require `Authorization: Bearer $TRADER_API_TOKEN`; health remains public. The initial bearer represents the single authenticated trader and is translated into capabilities server-side. It is a development bootstrap, not the future viewer/trader/admin identity provider.

Application logs are newline-delimited JSON. HTTP entries carry a request ID, pipeline entries carry
the run ID, and order lifecycle entries carry run, order, client-order and venue-order IDs when
available. Send `X-Request-ID` to preserve an upstream correlation ID or let the API create one.
Set `LOG_LEVEL` to control application verbosity.

```bash
curl -H "Authorization: Bearer $TRADER_API_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"symbol":"BTC"}' http://localhost:8000/api/v1/runs
```

The market-data boundary uses Hyperliquid's official Python SDK in two complementary modes. The
authenticated REST collector backfills 30 days of 15-minute candles and funding plus the current
perp context and top-20 L2 book. A single WebSocket connection continuously subscribes to
`activeAssetCtx`, `l2Book` and 15-minute `candle` updates for BTC, ETH and SOL. It persists every
accepted update with its actual availability time, uses a bounded queue, marks stale feeds, and
reconnects with exponential backoff before resubscribing. Completed candles and forming-candle
revisions remain separate.

The same collection request concurrently loads CoinMarketCap's keyless public Fear & Greed history
and BTC-dominance metrics. These observations are optional: an outage produces an explicit readiness
warning without blocking Hyperliquid evidence. Preparation computes 1-day/7-day mood changes and a
symbol-aware dominance interpretation in code, persists them with the run, and supplies them to the
Sentiment Analyst as context rather than a standalone trade signal. Set `SENTIMENT_ENABLED=false`
for offline runs; `CMC_PUBLIC_API_URL` and `CMC_TIMEOUT_SECONDS` configure the adapter.

```bash
curl -X POST -H "Authorization: Bearer $TRADER_API_TOKEN" \
  http://localhost:8000/api/v1/market/BTC/collect

# Inspect WebSocket health independently from ordinary API health.
curl -H "Authorization: Bearer $TRADER_API_TOKEN" \
  http://localhost:8000/api/v1/market/live/status

# Read the newest persisted mark used by the authenticated desk UI.
curl -H "Authorization: Bearer $TRADER_API_TOKEN" \
  http://localhost:8000/api/v1/market/BTC/quote
```

The web header reports API and market-WebSocket health separately. `STALE`, `RECONNECTING` or
`STOPPED` never masquerades as live data: REST history remains usable, while run readiness can
fail closed to `NO_DECISION`. Set `MARKET_LIVE_ENABLED=false` for deterministic offline operation;
`MARKET_LIVE_STALE_SECONDS` and `MARKET_LIVE_QUEUE_SIZE` bound stale detection and memory use.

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

Preparation only selects records with `available_at <= as_of`. It persists the evidence references,
every readiness check, deterministic market features, and `sentiment-context-v1`; missing or stale
critical evidence closes the run as `NO_DECISION` before any model is called.

Without `OPENROUTER_API_KEY`, analysis uses a visibly labelled deterministic demo provider so the
workflow remains reviewable offline. Set the key and `OPENROUTER_MODEL` to use strict JSON-schema
outputs through OpenRouter; every response is still validated and persisted before it can advance.
`OPENROUTER_ROLE_MODELS` optionally maps exact agent role names to different models. Invalid schema
output receives one bounded JSON-only repair attempt; both attempts count toward the configured
call, token and USD budget. Each call is capped by `MODEL_MAXIMUM_OUTPUT_TOKENS` (2,000 by default),
and `OPENROUTER_REASONING_EFFORT` is blank by default for compatibility; set it only when the chosen
model explicitly supports reasoning effort. Repetitive provenance arrays remain in the audit store
but are omitted from model prompts. A successful provider response with empty content gets one
bounded retry and then fails as a clear upstream error rather than leaking a validation exception.

The Copilot is independently read-only. `POST /api/v1/copilot/query` accepts an authenticated
question, assembles a bounded snapshot of the account, positions, orders, recent fills, live-feed
health, latest BTC/ETH/SOL quotes, active risk limits, and the ten newest persisted decisions, then
makes one structured model call. Historical BTC/ETH/SOL questions conditionally invoke a bounded
candle reader: it loads at most 24 hours of completed 15-minute candles, computes OHLC, range and
percentage move in code, and sends only that compact summary to the model. Returned source IDs are
resolved against server-owned citations; unknown citations are removed. The route exposes no tools
for runs, approvals, orders, or controls. Without an OpenRouter key, the deterministic provider
summarizes the candle window or reports other source availability without impersonating an LLM.

```bash
curl -X POST -H "Authorization: Bearer $TRADER_API_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"question":"Why did the latest BTC run not trade?"}' \
  http://localhost:8000/api/v1/copilot/query
```

The research path runs three analysts concurrently, opposing Bull/Bear cases, a Judge, a
code-generated typed intent, two opposing risk reviews and a Portfolio Manager. The Trader's size is
not chosen by a model: completed 15-minute candles produce ATR(14) plus deterministic 1h/4h/24h
trend, moving-average and strength features on complete UTC hourly bars. Code then applies a 0.5%
equity loss budget, a 1.5× ATR/cost-floor stop, a 2R target and a $5,000 proposal cap. A reviewer or
Portfolio Manager may only reduce that proposal. `NO_TRADE` exits successfully
before sizing; failures before the Judge become `NO_DECISION`, while failures afterward preserve the
Judge's market outcome and mark only the proposal as failed.

The approval endpoint accepts `APPROVE` or `REJECT`; an optional lower `notional` creates a new
immutable intent revision. Approval is not execution authority by itself: every approved revision
must pass the code-only risk gate before reaching a venue. At the instant of approval the backend
loads the newest persisted Hyperliquid mark, requires it to be no more than 30 seconds old, and
rechecks the reviewed limit against the 50-bps price band. It never silently reprices the immutable
intent; excessive drift rejects the proposal and is stored with the execution-time mark in the audit
event.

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
