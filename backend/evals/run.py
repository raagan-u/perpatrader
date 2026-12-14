"""Run the eval suite for each configured model tier and print a comparison table.

    uv run python -m evals.run                 # every tier that is configured
    uv run python -m evals.run --tier demo     # one tier

Tiers: demo (offline deterministic provider, validates the harness only), free and paid
(OpenRouter; need OPENROUTER_API_KEY plus EVAL_FREE_MODEL / EVAL_PAID_MODEL).
"""

import argparse
import asyncio
import os
import sys
from decimal import Decimal
from statistics import mean

from evals.cases import CASES, CaseResult
from perpatrader.application.model_provider import StructuredModelProvider
from perpatrader.infrastructure.models import DemoStructuredProvider, OpenRouterStructuredProvider


def build_provider(tier: str) -> tuple[StructuredModelProvider | None, str]:
    if tier == "demo":
        return DemoStructuredProvider(), "demo (offline)"
    key = os.environ.get("OPENROUTER_API_KEY")
    model = os.environ.get("EVAL_FREE_MODEL" if tier == "free" else "EVAL_PAID_MODEL")
    if not key or not model:
        return None, f"{tier} (skipped: set OPENROUTER_API_KEY and EVAL_{tier.upper()}_MODEL)"
    return (
        OpenRouterStructuredProvider(
            api_key=key,
            model=model,
            base_url="https://openrouter.ai/api/v1",
            timeout_seconds=float(os.environ.get("EVAL_TIMEOUT_SECONDS", "30")),
            max_output_tokens=2_000,
            reasoning_effort=None,
            role_models={},
        ),
        f"{tier} ({model})",
    )


async def run_tier(provider: StructuredModelProvider) -> list[CaseResult]:
    results: list[CaseResult] = []
    for case in CASES:
        results.append(await case.run(provider))
    return results


def summarize(label: str, results: list[CaseResult]) -> str:
    model_cases = [r for r, c in zip(results, CASES, strict=True) if c.uses_model]
    passed = sum(r.passed for r in results)
    latencies = [r.latency_ms for r in model_cases if r.latency_ms]
    cost = sum((r.cost_usd for r in results), Decimal(0))
    lines = [
        f"### {label}",
        f"pass rate: {passed}/{len(results)} ({100 * passed / len(results):.0f}%)  |  "
        f"avg model latency: {f'{mean(latencies):.0f} ms' if latencies else 'n/a'}  |  "
        f"total cost: ${cost}",
    ]
    failures = [result for result in results if not result.passed]
    for result in failures[:8]:
        lines.append(f"  FAIL {result.case_id} [{result.category}]: {result.detail}")
    if len(failures) > 8:
        lines.append(f"  ... and {len(failures) - 8} more failures")
    return "\n".join(lines)


async def main(tiers: list[str]) -> int:
    print(f"# Eval results ({len(CASES)} cases)\n")
    failures = 0
    for tier in tiers:
        provider, label = build_provider(tier)
        if provider is None:
            print(f"### {label}\n")
            continue
        results = await run_tier(provider)
        failures += sum(
            not result.passed
            for result, case in zip(results, CASES, strict=True)
            if not case.uses_model
        )
        print(summarize(label, results), "\n")
    return 1 if failures else 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--tier", choices=["demo", "free", "paid"], action="append")
    args = parser.parse_args()
    sys.exit(asyncio.run(main(args.tier or ["demo", "free", "paid"])))
