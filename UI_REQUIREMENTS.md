# UI Requirements

This document defines what the trading desk UI must communicate and enable. It intentionally does
not prescribe branding, colour palette, typography, illustration style or exact layout. Those are
design decisions as long as the product requirements below remain clear.

## 1. Product goal

A trader who has never seen the repository must be able to:

1. understand whether the system and its data are healthy;
2. start and follow an analysis run;
3. understand the agents' conclusion and supporting evidence;
4. approve, reject or reduce the size of a proposed order;
5. see why the deterministic risk gate passed or rejected it;
6. find positions, open orders and previous fills without help; and
7. stop new trading immediately with the kill switch.

The product is a decision cockpit, not a promise of profit. Evidence quality, downside and system
state must be at least as visible as potential upside.

## 2. Demo scope and roles

The take-home requires one authenticated trader account. The design should focus on that trader
experience.

Future roles may reuse the same shell, but they are not required as complete screens now:

- **Trader:** sees analysis and evidence; starts runs; approves, rejects or reduces proposals; can
  activate the kill switch.
- **Viewer:** read-only, delayed and consented performance information; no proprietary agent thesis.
- **Risk admin:** manages networks, limits, suspensions, health and recovery; cannot originate or
  modify a trader's discretionary trade.

No write action is available before authentication. Hiding a control is not authorization; the API
also enforces permissions.

## 3. Global application shell

The following must remain visible or reachable from every authenticated screen:

- product identity;
- active execution network: `PAPER`, `TESTNET` or `MAINNET`;
- active model profile;
- connection/stream status;
- market-data freshness or feed-health status;
- kill-switch state and access to its control;
- primary navigation; and
- authenticated user/session control.

`MAINNET` must be impossible to confuse with paper or testnet. Use persistent text and structural
treatment, not colour alone. Mainnet should also show whether it is locked or explicitly unlocked.

Recommended primary navigation:

- **Run** — start and follow the current analysis;
- **Desk** — account, positions, orders and fills;
- **History** — previous runs, decisions and executions;
- **Copilot** — chat panel or persistent side panel when implemented.

## 4. Primary workflow

The UI should make this sequence understandable without exposing backend terminology:

```text
Select market
  -> collect and validate evidence
  -> analysts review in parallel
  -> Bull and Bear debate
  -> Judge decides
  -> Trader creates a typed proposal
  -> Portfolio Manager reviews/resizes/rejects
  -> human approves/rejects/reduces size
  -> deterministic risk gate checks every limit
  -> paper/testnet venue submits and fills or rejects
  -> Desk and History update
```

The interface must keep these three concepts separate:

- **analysis outcome:** `LONG`, `SHORT`, `NO_TRADE` or `NO_DECISION`;
- **proposal disposition:** proposed, resized, PM-rejected, trader-rejected or expired; and
- **execution state:** checked, submitted, acknowledged, partially filled, filled, cancelled,
  rejected or expired.

A correct market analysis can still be rejected later. The UI must not rewrite that history.

## 5. Run screen

### 5.1 Start state

Provide a clear way to start analysis with:

- symbol: BTC, ETH and the selected third asset;
- analysis `as of` time, defaulting to now;
- visible analysis-data network and execution network; and
- one primary “Run analysis” action.

Prevent duplicate submissions while a request is pending. State whether the run uses live data or
a historical point-in-time replay.

### 5.2 Data-readiness section

Before agent opinions, show whether the evidence is trustworthy:

- completed-candle coverage;
- forming/live candle, explicitly labelled incomplete;
- mark and index/oracle price freshness;
- funding coverage;
- open-interest coverage;
- order-book freshness;
- sentiment availability when implemented; and
- deterministic crowding score or a precise unavailable reason.

Every item needs a status, timestamp/freshness and source. Missing critical evidence results in
`NO_DECISION`; optional missing evidence may continue with a visible warning.

### 5.3 Agent pipeline

Show the pipeline in execution order while allowing parallel work to read as parallel:

1. Market Analyst
2. Derivatives Analyst
3. Sentiment Analyst
4. Bull
5. Bear
6. Judge
7. Trader
8. Portfolio Manager

Each stage supports:

- waiting, running, completed and failed states;
- concise summary visible by default;
- expandable full report;
- cited evidence/source IDs;
- confidence where applicable; and
- duration, model and cost when available.

The Bull and Bear cases must appear as competing arguments, including rebuttals. The Judge's result
must explain why one case won or why neither was sufficient.

### 5.4 Outcome presentation

Use four distinct outcomes:

- **LONG:** sufficient evidence supports a long thesis;
- **SHORT:** sufficient evidence supports a short thesis;
- **NO_TRADE:** data was sufficient, but no acceptable risk-adjusted opportunity exists;
- **NO_DECISION:** data or pipeline quality was insufficient to make a trustworthy decision.

`NO_TRADE` should show the market rationale. `NO_DECISION` should show the broken dependency, failed
readiness checks and safe retry action. Neither outcome should create an approval ticket.

## 6. Approval ticket

An approval ticket appears only after a valid trade proposal and Portfolio Manager approval/resize.
It must be understandable without reading agent transcripts.

### 6.1 Order summary

Show:

- symbol and textual side (`BUY/LONG` or `SELL/SHORT`);
- notional size and estimated quantity;
- order type, limit price and time in force;
- leverage;
- stop-loss and take-profit;
- reduce-only status;
- execution network;
- intent revision and expiry; and
- thesis and invalidation condition.

### 6.2 Decision support

Show:

- key evidence and source links;
- confidence with a plain-language explanation;
- planned downside and upside;
- estimated fees, slippage and adverse funding where available;
- crowding/risk modifiers; and
- Portfolio Manager verdict and any resize reason.

### 6.3 Gate preview/verdict

Every deterministic check appears on its own line with text, observed value, configured limit and
pass/reject state:

- network;
- symbol allowlist;
- operating state/kill switch;
- maximum order notional;
- maximum position per symbol;
- maximum total exposure;
- maximum leverage;
- maximum daily loss;
- market-data freshness;
- account freshness;
- price band around mark;
- mandatory stop; and
- valid human approval.

The final gate runs after approval or size editing. Approval does not guarantee execution.

### 6.4 Actions

The trader can:

- approve the current revision;
- reject it, optionally with a reason; or
- reduce notional size, never increase it.

Actions must show pending, success and failure states. Prevent double submission. A size edit creates
a visibly new immutable revision. Destructive or money-moving actions should require deliberate
confirmation, but avoid confirmation fatigue for read-only actions.

## 7. Desk screen

### 7.1 Account summary

Prioritise:

- equity;
- available margin;
- realised and unrealised PnL;
- daily PnL/drawdown;
- total exposure;
- funding paid; and
- operating/kill-switch state.

Figures must identify currency/unit and use tabular numerals.

### 7.2 Positions

Each position shows:

- symbol and textual side;
- size/quantity and notional exposure;
- entry and current mark;
- leverage and liquidation price;
- unrealised PnL;
- funding paid;
- stop/protection status; and
- last update/freshness.

### 7.3 Orders and fills

Open orders show client order ID, venue ID when available, purpose, side, price, size, state, network
and timestamps. The lifecycle must be understandable from intent through terminal state.

Fills show symbol, side, quantity, price, fee, network, timestamp and links to their run/order.
Paper, testnet and mainnet records must never be visually mixed without an explicit filter and labels.

## 8. History screen

History should answer “what happened and why?” rather than display one undifferentiated event list.

Provide filters for:

- date/time;
- symbol;
- network;
- analysis outcome;
- proposal disposition; and
- execution state.

A run row should show time, symbol, outcome, confidence/readiness, proposal disposition, final order
state, model profile, latency and cost. Opening it reconstructs the evidence, agent reports, debate,
intent revisions, approvals, gate checks, order transitions, fills and audit trail.

Also provide:

- cost per run and aggregate model cost;
- pipeline and order latency, including p50/p95 or histogram;
- searchable order/fill IDs; and
- an explicit empty state for “last night's fills”.

## 9. Kill switch

The kill switch is a global safety control, not a decorative toggle.

Activation must:

- clearly state that new exposure will be blocked;
- cancel open increase orders;
- offer flattening separately when supported;
- work even if the model provider is unavailable; and
- show success, partial failure or failure with affected orders/positions.

Re-arming is a separate deliberate action. The active state persists across navigation and should be
impossible to overlook. Reduce-only protective actions may remain available while killed.

## 10. Copilot requirements

The required chat copilot can be designed as a persistent panel or dedicated screen. It must:

- stream responses;
- answer from system tools rather than model memory;
- link every number to a run, order, fill or market-data source;
- say when data is missing or stale;
- support reading runs, positions, exposure, funding, orders, market data and limits; and
- propose starting analysis, reducing a position or activating the kill switch.

Writes return a typed confirmation card containing the exact action, network, quantity/impact and
expiry. Clicking the authenticated card confirms it; typing “yes” never does. Chat cannot change
limits, switch/unlock mainnet, reveal keys or bypass the risk gate.

## 11. Required interface states

Every data region—not only the whole page—must have intentional presentations for:

- first load;
- action in progress;
- empty/no records;
- stale data;
- partial data;
- recoverable error with retry;
- disconnected stream with reconnecting status;
- authorization/session expiry; and
- terminal failure.

Do not use a blank card, endless spinner or silent disabled button as an error state. Preserve already
received run information if streaming disconnects.

## 12. Accessibility and responsive behaviour

- Primary workflows must be usable at common laptop widths without horizontal page scrolling.
- Dense tables may scroll inside their own region or adapt to stacked rows at small widths.
- All interactive controls are keyboard reachable with visible focus.
- Side, PnL, health and pass/fail states use text/icons in addition to colour.
- Text and interactive states meet accessible contrast targets.
- Controls have clear labels; do not rely on placeholder text alone.
- Streaming updates should not steal focus or unexpectedly move the page.
- Respect reduced-motion preferences.
- Numbers align consistently and retain meaningful precision without noisy decimal tails.

## 13. Visual priority

On first glance, the trader should understand in this order:

1. Which network am I on, and is trading currently allowed?
2. Is market/account data live and trustworthy?
3. Do I have exposure or urgent risk?
4. Is an analysis running or waiting for my approval?
5. What is the proposed action and maximum downside?
6. Why did the agents and gate reach their conclusions?

Agent internals are progressive disclosure. The primary decision and risk should not be buried under
eight equally prominent report cards.

## 14. Design freedom

The redesign may freely change:

- product name and brand identity;
- colour, typography, iconography and motion;
- navigation form;
- card/table/timeline treatment;
- information density and progressive disclosure; and
- desktop layout of Run, Desk, History and Copilot.

It must preserve:

- four analysis outcomes;
- separation of analysis, proposal and execution state;
- persistent network/model/health/kill information;
- evidence provenance and freshness;
- every approval and gate field;
- explicit paper/testnet/mainnet labelling;
- non-colour status cues; and
- the complete trader workflow.

## 15. Design-review checklist

- [ ] A new trader can identify the active network and kill state immediately.
- [ ] Run progress reads correctly when analyst stages execute in parallel.
- [ ] Evidence readiness appears before model opinions.
- [ ] `NO_TRADE` and `NO_DECISION` cannot be confused.
- [ ] The approval ticket communicates action, downside, protection and provenance at a glance.
- [ ] Every risk-gate check has its own readable line.
- [ ] Approve, reject and reduce-size flows include pending/error/success states.
- [ ] Desk clearly separates positions, open orders and fills.
- [ ] History reconstructs why a trade did or did not happen.
- [ ] Loading, empty, stale, partial, error and disconnected states are designed.
- [ ] Mainnet cannot be mistaken for paper/testnet.
- [ ] The core workflow works at laptop width and by keyboard.
- [ ] Chat write actions use confirmation cards, never conversational confirmation.

## 16. Implementation note

The current application already has a working paper-mode vertical slice for login, Run, approval,
gate verdict, Desk, fills, History and kill switch. The redesign should target the complete requirements
above; some detailed lifecycle, metrics, Copilot and testnet states will be wired as their backend
features are completed.
