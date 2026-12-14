from decimal import Decimal

import pytest

from perpatrader.domain.outcomes import (
    ABSTAIN_CORRECT,
    LOSS,
    MISSED_MOVE,
    UNSCORABLE,
    WIN,
    OutcomeAssumptions,
    build_past_results,
    score_signal,
)

D = Decimal


def test_long_wins_after_costs_and_funding_are_charged() -> None:
    score = score_signal(
        outcome="LONG", entry_mark=D("100"), exit_mark=D("101"), funding_rate_sum=D("0.0003")
    )
    # +100 bps price, -11 bps round-trip costs, -3 bps funding paid by a long
    assert (score.gross_bps, score.fees_bps, score.funding_bps) == (
        D("100.00"),
        D("11.00"),
        D("3.00"),
    )
    assert score.net_bps == D("86.00") and score.label == WIN


def test_short_receives_positive_funding_but_loses_when_price_rises() -> None:
    score = score_signal(
        outcome="SHORT", entry_mark=D("100"), exit_mark=D("100.05"), funding_rate_sum=D("0.0004")
    )
    # gross -5 bps, costs -11, funding +4 received (funding_bps = -4 paid)
    assert score.funding_bps == D("-4.00")
    assert score.net_bps == D("-12.00") and score.label == LOSS


def test_a_small_winning_move_can_still_lose_after_costs() -> None:
    score = score_signal(
        outcome="LONG", entry_mark=D("100"), exit_mark=D("100.05"), funding_rate_sum=D("0")
    )
    assert score.gross_bps == D("5.00") and score.label == LOSS


def test_no_trade_is_right_when_the_move_did_not_cover_costs() -> None:
    quiet = score_signal(
        outcome="NO_TRADE", entry_mark=D("100"), exit_mark=D("100.05"), funding_rate_sum=D("0")
    )
    big = score_signal(
        outcome="NO_TRADE", entry_mark=D("100"), exit_mark=D("97"), funding_rate_sum=D("0")
    )
    assert quiet.label == ABSTAIN_CORRECT and quiet.net_bps < 0
    assert big.label == MISSED_MOVE and big.net_bps == D("289.00")


def test_assumptions_are_configurable_and_inputs_validated() -> None:
    free = OutcomeAssumptions(taker_fee_bps=D("0"), slippage_bps=D("0"))
    score = score_signal(
        outcome="LONG",
        entry_mark=D("100"),
        exit_mark=D("100.05"),
        funding_rate_sum=D("0"),
        assumptions=free,
    )
    assert score.label == WIN
    with pytest.raises(ValueError):
        score_signal(outcome="LONG", entry_mark=D("0"), exit_mark=D("1"), funding_rate_sum=D("0"))
    with pytest.raises(ValueError):
        score_signal(
            outcome="NO_DECISION", entry_mark=D("1"), exit_mark=D("1"), funding_rate_sum=D("0")
        )


def _row(run: str, symbol: str, outcome: str, net: str, label: str) -> dict[str, object]:
    return {"run_id": run, "symbol": symbol, "outcome": outcome, "net_bps": net, "label": label}


def test_summary_separates_symbols_and_never_invents_a_record() -> None:
    empty = build_past_results([], symbol="BTC")
    assert empty["scored"] == 0 and "track record" in str(empty["note"])

    rows = [
        _row("aaaaaaaa11", "BTC", "LONG", "50.00", WIN),
        _row("bbbbbbbb22", "ETH", "SHORT", "-20.00", LOSS),
        _row("cccccccc33", "BTC", "NO_TRADE", "-5.00", ABSTAIN_CORRECT),
        _row("dddddddd44", "BTC", "LONG", "0", UNSCORABLE),
    ]
    summary = build_past_results(rows, symbol="BTC")
    assert summary["scored"] == 3 and summary["unscorable_decisions"] == 1
    everything = summary["all_symbols"]
    assert isinstance(everything, dict)
    assert everything["directional"] == {
        "count": 2,
        "wins": 1,
        "win_rate_pct": 50,
        "avg_net_bps": "15.00",
    }
    btc = summary["BTC"]
    assert isinstance(btc, dict)
    assert btc["directional"] == {
        "count": 1,
        "wins": 1,
        "win_rate_pct": 100,
        "avg_net_bps": "50.00",
    }
    assert btc["no_trade"] == {"count": 1, "correct_abstentions": 1, "missed_moves": 0}
    recent = summary["recent"]
    assert isinstance(recent, list) and recent[0]["run"] == "aaaaaaaa"
