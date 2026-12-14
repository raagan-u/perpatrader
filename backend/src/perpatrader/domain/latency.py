"""Order latency statistics: pure functions over millisecond samples."""

from collections.abc import Sequence
from math import ceil

from pydantic import Field

from perpatrader.domain.common import DomainModel

# Upper edges in ms; the last bucket is open-ended. Fixed so charts are comparable over time.
BUCKET_EDGES_MS: tuple[int, ...] = (50, 100, 250, 500, 1_000, 2_500, 5_000)


class LatencyBucket(DomainModel):
    label: str
    lower_ms: int
    upper_ms: int | None
    count: int = Field(ge=0)


class LatencyReport(DomainModel):
    network: str
    count: int = Field(ge=0)
    p50_ms: int | None
    p95_ms: int | None
    max_ms: int | None
    buckets: tuple[LatencyBucket, ...]
    basis: str = (
        "milliseconds from the newest market-data observation the risk gate used "
        "to the venue acknowledgement"
    )


def percentile(sorted_values: Sequence[int], fraction: float) -> int:
    """Nearest-rank percentile: the smallest sample with at least `fraction` of samples <= it."""
    if not sorted_values:
        raise ValueError("percentile of an empty sample is undefined")
    if not 0 < fraction <= 1:
        raise ValueError("fraction must be in (0, 1]")
    rank = max(1, ceil(fraction * len(sorted_values)))
    return sorted_values[rank - 1]


def build_latency_report(network: str, samples_ms: Sequence[int]) -> LatencyReport:
    values = sorted(max(0, int(value)) for value in samples_ms)
    lowers = (0, *BUCKET_EDGES_MS)
    uppers: tuple[int | None, ...] = (*BUCKET_EDGES_MS, None)
    buckets = tuple(
        LatencyBucket(
            label=f"{lower}–{upper} ms" if upper is not None else f"≥{lower} ms",
            lower_ms=lower,
            upper_ms=upper,
            count=sum(1 for value in values if value >= lower and (upper is None or value < upper)),
        )
        for lower, upper in zip(lowers, uppers, strict=True)
    )
    return LatencyReport(
        network=network,
        count=len(values),
        p50_ms=percentile(values, 0.50) if values else None,
        p95_ms=percentile(values, 0.95) if values else None,
        max_ms=values[-1] if values else None,
        buckets=buckets,
    )
