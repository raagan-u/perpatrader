import pytest

from perpatrader.domain.latency import build_latency_report, percentile


def test_nearest_rank_percentiles_are_exact_on_known_samples() -> None:
    samples = list(range(1, 101))  # 1..100 ms
    assert percentile(samples, 0.50) == 50
    assert percentile(samples, 0.95) == 95
    assert percentile([7], 0.95) == 7
    assert percentile([10, 20], 0.50) == 10


def test_tail_is_visible_where_the_average_hides_it() -> None:
    report = build_latency_report("TESTNET", [100] * 10 + [5_000])
    assert report.p50_ms == 100
    assert report.p95_ms == 5_000
    assert report.max_ms == 5_000
    assert report.count == 11


def test_buckets_partition_every_sample_once() -> None:
    report = build_latency_report("PAPER", [0, 49, 50, 99, 100, 700, 4_999, 5_000, 90_000])
    assert sum(bucket.count for bucket in report.buckets) == 9
    by_label = {bucket.label: bucket.count for bucket in report.buckets}
    assert by_label["0–50 ms"] == 2
    assert by_label["50–100 ms"] == 2
    assert by_label["≥5000 ms"] == 2


def test_empty_report_has_no_percentiles() -> None:
    report = build_latency_report("TESTNET", [])
    assert (report.count, report.p50_ms, report.p95_ms, report.max_ms) == (0, None, None, None)
    assert all(bucket.count == 0 for bucket in report.buckets)


def test_percentile_rejects_bad_input() -> None:
    with pytest.raises(ValueError):
        percentile([], 0.5)
    with pytest.raises(ValueError):
        percentile([1], 0)
