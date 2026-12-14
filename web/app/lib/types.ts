export type Tab = "run" | "desk" | "history" | "copilot" | "states";

export type Json = Record<string, unknown>;

export type Run = {
  id: string;
  symbol: string;
  status: string;
  analysis_outcome: string | null;
  no_decision_reason: string | null;
  proposal_disposition: string;
  as_of: string;
  execution_network: string;
  analysis_network: string;
  trader_brief: Json;
  config_versions: Json;
  created_by: string;
  created_at: string;
};

export type RunEvent = {
  id: number;
  run_id: string;
  event_type: string;
  payload: Json;
  created_at: string;
};

export type Intent = {
  intent_id: string;
  revision: number;
  created_at: string;
  symbol: string;
  side: "BUY" | "SELL";
  notional: string;
  order_type: string;
  limit_price: string;
  leverage: number;
  stop_loss: string;
  take_profit: string;
  reduce_only: boolean;
  time_in_force: string;
  thesis: string;
  invalidation_condition: string;
};

export type Artifact = {
  role: string;
  model: string;
  latency_ms: number;
  input_tokens: number;
  output_tokens: number;
  cost_usd: string;
  attempts: number;
  output: Json;
};

export type Pipeline = {
  run_id: string;
  status: string;
  decision: {
    outcome: string;
    confidence: number;
    summary: string;
    evidence_ids: string[];
    no_trade_reason?: string | null;
  };
  intent: Intent | null;
  sizing: {
    version: string;
    equity: string;
    risk_budget: string;
    atr: string;
    stop_distance: string;
    cost_rate: string;
    risk_rate: string;
    notional: string;
    leverage: number;
    stop_loss: string;
    take_profit: string;
  } | null;
  risk_reviews: Array<{
    role: string;
    verdict: string;
    risk_score: number;
    maximum_notional?: string | null;
    summary: string;
    conditions: string[];
    evidence_ids: string[];
  }>;
  portfolio_review: {
    action: string;
    approved_notional?: string | null;
    rationale: string;
    conditions: string[];
  } | null;
  budget: {
    call_limit: number;
    calls_used: number;
    token_limit: number;
    tokens_used: number;
    cost_limit_usd: string;
    cost_used_usd: string;
  };
  artifacts: Artifact[];
};

export type GateCheck = {
  code: string;
  passed: boolean;
  observed: string;
  limit: string | null;
  message: string;
};

export type GateDecision = {
  limits_version: string;
  passed: boolean;
  checks: GateCheck[];
};

export type Approval = {
  run_id: string;
  status: string;
  intent: Intent;
  gate: GateDecision | null;
  order_id: string | null;
  fill_id: string | null;
  message: string;
};

export type DeskPosition = {
  symbol: string;
  side: string;
  quantity: string;
  entry_price: string;
  mark_price: string;
  liquidation_price: string;
  unrealized_pnl: string;
  funding_paid: string;
  leverage: number;
};

export type DeskFill = {
  id: string;
  run_id: string;
  symbol: string;
  side: string;
  price: string;
  quantity: string;
  fee: string;
  filled_at: string;
};

export type DeskOrder = {
  id: string;
  run_id: string;
  parent_order_id: string | null;
  client_order_id: string;
  venue_order_id: string | null;
  symbol: string;
  side: string;
  purpose: string;
  state: string;
  requested_quantity: string;
  filled_quantity: string;
  limit_price: string | null;
  trigger_price: string | null;
  reduce_only: boolean;
  created_at: string;
  updated_at: string;
};

export type Desk = {
  network: string;
  model_profile: string;
  account: {
    equity: string;
    available_margin: string;
    daily_pnl: string;
    kill_switch_active: boolean;
    updated_at: string;
  };
  positions: DeskPosition[];
  fills: DeskFill[];
  open_orders: DeskOrder[];
};

export type Reconciliation = {
  healthy: boolean;
  differences: string[];
  checked_positions: number;
  checked_open_orders: number;
};

export type Reduction = {
  status: string;
  order_id: string | null;
  fill_id: string | null;
  closed_quantity: string;
  remaining_quantity: string;
  realized_pnl: string;
  fee: string;
  gate: GateDecision;
  message: string;
};

export type MarketCollection = {
  source: string;
  network: string;
  symbol: string;
  collected_at: string;
  completed_candles: number;
  has_forming_candle: boolean;
  funding_observations: number;
  mark_price: string;
  oracle_price: string;
  funding_rate: string;
  open_interest: string;
  best_bid: string | null;
  best_ask: string | null;
  sentiment_available: boolean;
  fear_greed_value: number | null;
  btc_dominance: string | null;
};

export type LiveFeedStatus = {
  state: "DISABLED" | "CONNECTING" | "LIVE" | "RECONNECTING" | "STALE" | "STOPPED";
  symbols: string[];
  channels: string[];
  started_at: string;
  last_message_at: string | null;
  last_message_by_symbol: Record<string, string | null>;
  reconnect_count: number;
  dropped_messages: number;
  stale_after_seconds: string;
  last_error: string | null;
};

export type LiveMarketQuote = {
  source: string;
  network: string;
  symbol: string;
  observed_at: string;
  available_at: string;
  mark_price: string;
  oracle_price: string;
  mid_price: string | null;
  funding_rate: string;
  open_interest: string;
};

export type CopilotAnswer = {
  answer: string;
  citations: Array<{
    source_id: string;
    label: string;
    tab: Tab;
  }>;
  limitations: string[];
  model: string;
  latency_ms: number;
  input_tokens: number;
  output_tokens: number;
  cost_usd: string;
};

export type ReadinessCheck = {
  name: string;
  critical: boolean;
  passed: boolean;
  reason: string;
  age_seconds: number | null;
  source_id: string | null;
};

export type CrowdingFeature = {
  version: string;
  status: string;
  direction: string;
  score: number | null;
  label: string | null;
  funding_percentile: string | null;
  funding_component: string | null;
  oi_change_24h: string | null;
  oi_component: string | null;
  current_funding: string;
  current_open_interest: string;
  baseline_open_interest: string | null;
};

export type CandleTrendFeature = {
  version: string;
  status: string;
  interval: string;
  direction: "UP" | "DOWN" | "FLAT" | null;
  strength: number | null;
  completed_bars: number;
  latest_close: string | null;
  return_1h_pct: string | null;
  return_4h_pct: string | null;
  return_24h_pct: string | null;
  sma_fast: string | null;
  sma_slow: string | null;
  price_vs_sma_slow_pct: string | null;
};

export type SentimentFeature = {
  version: string;
  status: "AVAILABLE" | "PARTIAL" | "UNAVAILABLE";
  symbol: string;
  fear_greed_value: number | null;
  fear_greed_classification: string | null;
  fear_greed_change_1d: number | null;
  fear_greed_change_7d: number | null;
  btc_dominance: string | null;
  btc_dominance_change_24h: string | null;
  dominance_interpretation: string | null;
};

export type RunPreparation = {
  run_id: string;
  as_of: string;
  status: string;
  readiness: {
    policy_version: string;
    as_of: string;
    ready: boolean;
    checks: ReadinessCheck[];
    degradations: string[];
    no_decision_reason: string | null;
  };
  crowding: CrowdingFeature | null;
  trend: CandleTrendFeature;
  sentiment: SentimentFeature;
  evidence_ids: string[];
};

export type LatencyBucket = {
  label: string;
  lower_ms: number;
  upper_ms: number | null;
  count: number;
};

export type LatencyReport = {
  network: string;
  count: number;
  p50_ms: number | null;
  p95_ms: number | null;
  max_ms: number | null;
  buckets: LatencyBucket[];
  basis: string;
};

export type OutcomeStats = {
  directional: { count: number; wins?: number; win_rate_pct?: number; avg_net_bps?: string };
  no_trade: { count: number; correct_abstentions: number; missed_moves: number };
};

export type PastResults = {
  evaluator: string;
  horizon_hours: number;
  assumed_round_trip_cost_bps: string;
  unscorable_decisions: number;
  scored: number;
  all_symbols?: OutcomeStats;
  recent?: Array<{ run: string; symbol: string; outcome: string; net_bps: string; label: string }>;
  note: string;
};
