"""Fixed-horizon scoring of past decisions (`signal_outcome_v1`): pure functions, no I/O."""

from collections.abc import Sequence
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from pydantic import Field

from perpatrader.domain.common import DomainModel

EVALUATOR_VERSION = "signal_outcome_v1"
HORIZON_HOURS = 24
BPS = Decimal(10_000)

WIN = "WIN"
LOSS = "LOSS"
ABSTAIN_CORRECT = "ABSTAIN_CORRECT"
MISSED_MOVE = "MISSED_MOVE"
UNSCORABLE = "UNSCORABLE"


class OutcomeAssumptions(DomainModel):
    """Per-side costs assumed for every scored decision; no fills are needed to score a signal."""

    taker_fee_bps: Decimal = Field(default=Decimal("4.5"), ge=0)
    slippage_bps: Decimal = Field(default=Decimal("1"), ge=0)

    @property
    def round_trip_bps(self) -> Decimal:
        return 2 * (self.taker_fee_bps + self.slippage_bps)


class OutcomeScore(DomainModel):
    gross_bps: Decimal
    fees_bps: Decimal
    funding_bps: Decimal
    net_bps: Decimal
    label: str


def _bps(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def score_signal(
    *,
    outcome: str,
    entry_mark: Decimal,
    exit_mark: Decimal,
    funding_rate_sum: Decimal,
    assumptions: OutcomeAssumptions | None = None,
) -> OutcomeScore:
    """Score one decision over the horizon, net of assumed fees, slippage and funding.

    LONG/SHORT: signed price return, minus round-trip costs, minus funding paid (a long pays a
    positive funding rate, a short receives it). NO_TRADE: the move a perfectly directional trade
    would have netted after costs; the abstention was right when that is not positive.
    """
    if entry_mark <= 0 or exit_mark <= 0:
        raise ValueError("marks must be positive")
    resolved = assumptions or OutcomeAssumptions()
    move_bps = (exit_mark / entry_mark - 1) * BPS
    fees_bps = resolved.round_trip_bps
    if outcome in {"LONG", "SHORT"}:
        direction = Decimal(1) if outcome == "LONG" else Decimal(-1)
        gross = direction * move_bps
        funding_bps = direction * funding_rate_sum * BPS
        net = gross - fees_bps - funding_bps
        return OutcomeScore(
            gross_bps=_bps(gross),
            fees_bps=_bps(fees_bps),
            funding_bps=_bps(funding_bps),
            net_bps=_bps(net),
            label=WIN if net > 0 else LOSS,
        )
    if outcome == "NO_TRADE":
        forgone = abs(move_bps) - fees_bps
        return OutcomeScore(
            gross_bps=_bps(move_bps),
            fees_bps=_bps(fees_bps),
            funding_bps=Decimal("0.00"),
            net_bps=_bps(forgone),
            label=MISSED_MOVE if forgone > 0 else ABSTAIN_CORRECT,
        )
    raise ValueError(f"outcome {outcome!r} is not scored")


def _directional_stats(rows: Sequence[dict[str, Any]]) -> dict[str, object]:
    scored = [
        row for row in rows if row["outcome"] in {"LONG", "SHORT"} and row["label"] in {WIN, LOSS}
    ]
    if not scored:
        return {"count": 0}
    wins = sum(1 for row in scored if row["label"] == WIN)
    average = sum((Decimal(str(row["net_bps"])) for row in scored), Decimal(0)) / len(scored)
    return {
        "count": len(scored),
        "wins": wins,
        "win_rate_pct": int(100 * wins / len(scored)),
        "avg_net_bps": str(_bps(average)),
    }


def _abstention_stats(rows: Sequence[dict[str, Any]]) -> dict[str, object]:
    scored = [row for row in rows if row["outcome"] == "NO_TRADE" and row["label"] != UNSCORABLE]
    return {
        "count": len(scored),
        "correct_abstentions": sum(1 for row in scored if row["label"] == ABSTAIN_CORRECT),
        "missed_moves": sum(1 for row in scored if row["label"] == MISSED_MOVE),
    }


def build_past_results(
    rows: Sequence[dict[str, Any]],
    *,
    symbol: str,
    assumptions: OutcomeAssumptions | None = None,
    recent: int = 5,
) -> dict[str, object]:
    """Compact, model-safe summary of scored history for the Portfolio Manager (newest first)."""
    resolved = assumptions or OutcomeAssumptions()
    usable = [row for row in rows if row["label"] != UNSCORABLE]
    base: dict[str, object] = {
        "evaluator": EVALUATOR_VERSION,
        "horizon_hours": HORIZON_HOURS,
        "assumed_round_trip_cost_bps": str(_bps(resolved.round_trip_bps)),
        "unscorable_decisions": len(rows) - len(usable),
    }
    if not usable:
        return {
            **base,
            "scored": 0,
            "note": "No past decision is old enough to score yet; do not infer a track record.",
        }
    same_symbol = [row for row in usable if row["symbol"] == symbol]
    return {
        **base,
        "scored": len(usable),
        "all_symbols": {
            "directional": _directional_stats(usable),
            "no_trade": _abstention_stats(usable),
        },
        symbol: {
            "directional": _directional_stats(same_symbol),
            "no_trade": _abstention_stats(same_symbol),
        },
        "recent": [
            {
                "run": str(row["run_id"])[:8],
                "symbol": row["symbol"],
                "outcome": row["outcome"],
                "net_bps": str(row["net_bps"]),
                "label": row["label"],
            }
            for row in usable[:recent]
        ],
        "note": (
            "Scored at a fixed 24h horizon from stored marks with assumed fees and funding. Small "
            "samples are noise: use this only to calibrate caution, never to enlarge a size."
        ),
    }
