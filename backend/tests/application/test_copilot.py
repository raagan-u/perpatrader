from datetime import UTC, datetime
from decimal import Decimal

import pytest

from perpatrader.application.copilot import (
    CopilotCandle,
    CopilotModelAnswer,
    CopilotRunContext,
    ReadOnlyCopilotService,
)
from perpatrader.application.execution import DeskAccount, DeskSnapshot
from perpatrader.application.model_provider import ModelCall
from perpatrader.domain.market import LiveMarketQuote
from perpatrader.domain.risk import Network, RiskLimits


class FakeReader:
    def __init__(self, candles: tuple[CopilotCandle, ...] = ()) -> None:
        self.candles = candles
        self.candle_requests: list[tuple[str, str, str, int]] = []

    async def recent_runs(self, *, limit: int) -> tuple[CopilotRunContext, ...]:
        assert limit == 10
        return (
            CopilotRunContext(
                run_id="run-12345678",
                symbol="BTC",
                status="COMPLETED",
                analysis_outcome="NO_TRADE",
                proposal_disposition="NOT_CREATED",
                as_of="2026-12-14T00:00:00+00:00",
                decision_summary="No cost-adjusted edge.",
                confidence=70,
                no_trade_reason="Expected move did not cover risk and costs.",
                no_decision_reason=None,
            ),
        )

    async def recent_candles(
        self, *, symbol: str, network: str, interval: str, hours: int
    ) -> tuple[CopilotCandle, ...]:
        self.candle_requests.append((symbol, network, interval, hours))
        return self.candles


class FakeProvider:
    def __init__(self) -> None:
        self.payload: dict[str, object] = {}

    async def generate(
        self,
        output_type: type[CopilotModelAnswer],
        *,
        stage: str,
        system_prompt: str,
        input_payload: dict[str, object],
    ) -> ModelCall[CopilotModelAnswer]:
        assert output_type is CopilotModelAnswer
        assert stage == "COPILOT"
        assert "read-only" in system_prompt
        self.payload = input_payload
        return ModelCall(
            output=CopilotModelAnswer(
                answer="The latest BTC run ended in NO_TRADE because no edge covered costs.",
                citation_ids=("run:run-12345678", "invented:source"),
                limitations=(),
            ),
            model="test/copilot",
            latency_ms=12,
            input_tokens=100,
            output_tokens=20,
            cost_usd="0.001",
        )


@pytest.mark.asyncio
async def test_copilot_grounds_context_and_removes_unknown_citations() -> None:
    now = datetime(2026, 12, 14, tzinfo=UTC)
    desk = DeskSnapshot(
        network=Network.PAPER,
        model_profile="test",
        account=DeskAccount(
            equity=Decimal("10000"),
            available_margin=Decimal("10000"),
            daily_pnl=Decimal("0"),
            kill_switch_active=False,
            updated_at=now,
        ),
        positions=(),
        fills=(),
        open_orders=(),
    )
    quote = LiveMarketQuote(
        source="HYPERLIQUID",
        network="mainnet",
        symbol="BTC",
        observed_at=now,
        available_at=now,
        mark_price=Decimal("90000"),
        oracle_price=Decimal("90010"),
        mid_price=Decimal("90000.5"),
        funding_rate=Decimal("0.00001"),
        open_interest=Decimal("1000"),
    )
    limits = RiskLimits(
        network=Network.PAPER,
        allowed_symbols=frozenset({"BTC", "ETH", "SOL"}),
        max_order_notional=Decimal("5000"),
        max_position_notional=Decimal("10000"),
        max_total_exposure=Decimal("25000"),
        max_leverage=3,
        max_daily_loss=Decimal("2000"),
        max_price_deviation_bps=Decimal("50"),
        market_max_age_seconds=30,
        account_max_age_seconds=300,
    )
    provider = FakeProvider()
    service = ReadOnlyCopilotService(FakeReader(), provider)

    answer = await service.ask(
        "Why did the latest BTC run not trade?",
        desk=desk,
        quotes=(quote,),
        feed_status={"state": "LIVE"},
        limits=limits,
    )

    sources = provider.payload["sources"]
    assert isinstance(sources, dict)
    assert "desk:positions" in sources
    assert "market:BTC" in sources
    assert "risk:limits" in sources
    assert "run:run-12345678" in sources
    assert [citation.source_id for citation in answer.citations] == ["run:run-12345678"]
    assert answer.limitations == ("One or more unsupported model citations were removed.",)
    assert answer.model == "test/copilot"


@pytest.mark.asyncio
async def test_copilot_loads_candles_only_for_a_bounded_historical_question() -> None:
    now = datetime(2026, 12, 14, 2, tzinfo=UTC)
    candles = tuple(
        CopilotCandle(
            open_time=f"2026-12-14T0{index}:00:00+00:00",
            close_time=f"2026-12-14T0{index}:15:00+00:00",
            open=Decimal(100 + index),
            high=Decimal(102 + index),
            low=Decimal(99 + index),
            close=Decimal(101 + index),
            volume=Decimal("10"),
        )
        for index in range(2)
    )
    reader = FakeReader(candles)
    provider = FakeProvider()
    service = ReadOnlyCopilotService(reader, provider)
    desk = DeskSnapshot(
        network=Network.PAPER,
        model_profile="test",
        account=DeskAccount(
            equity=Decimal("10000"),
            available_margin=Decimal("10000"),
            daily_pnl=Decimal("0"),
            kill_switch_active=False,
            updated_at=now,
        ),
        positions=(),
        fills=(),
        open_orders=(),
    )
    limits = RiskLimits(
        network=Network.PAPER,
        allowed_symbols=frozenset({"BTC", "ETH", "SOL"}),
        max_order_notional=Decimal("5000"),
        max_position_notional=Decimal("10000"),
        max_total_exposure=Decimal("25000"),
        max_leverage=3,
        max_daily_loss=Decimal("2000"),
        max_price_deviation_bps=Decimal("50"),
        market_max_age_seconds=30,
        account_max_age_seconds=300,
    )

    await service.ask(
        "How has BTC moved over the last 2 hours?",
        desk=desk,
        quotes=(),
        feed_status={"state": "LIVE"},
        limits=limits,
    )

    assert reader.candle_requests == [("BTC", "MAINNET", "15m", 2)]
    sources = provider.payload["sources"]
    assert isinstance(sources, dict)
    candle_source = sources["candles:BTC:2h:15m"]
    assert isinstance(candle_source, dict)
    data = candle_source["data"]
    assert isinstance(data, dict)
    assert data["candle_count"] == 2
    assert data["direction"] == "UP"
    assert data["change_percent"] == "2.00"
