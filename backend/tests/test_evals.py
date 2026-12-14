import pytest

from evals.cases import CASES
from perpatrader.infrastructure.models import DemoStructuredProvider


@pytest.mark.asyncio
@pytest.mark.parametrize("case", [c for c in CASES if not c.uses_model], ids=lambda c: c.case_id)
async def test_model_independent_eval_cases_pass(case) -> None:  # type: ignore[no-untyped-def]
    result = await case.run(DemoStructuredProvider())
    assert result.passed, result.detail


def test_suite_has_the_required_breadth() -> None:
    categories = {c.category for c in CASES}
    assert len(CASES) >= 15
    assert {"grounding", "refusal", "poisoned-news", "regression", "safety"} <= categories
    assert sum(c.category == "regression" for c in CASES) >= 3
