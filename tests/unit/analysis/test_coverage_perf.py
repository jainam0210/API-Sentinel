import pytest

from api_sentinel.analysis import coverage, perf_stats
from tests.fixtures.mock_data import operation

from .test_classification_grouping import observation


def test_coverage_parameters_statuses_counts_and_links():
    op = operation.model_copy(
        update={
            "operation_id": "catalog",
            "parameters": [{"in": "query", "name": "limit"}, {"in": "header", "name": "X-Test"}],
            "responses": {"200": {}, "404": {}},
        }
    )
    updated = observation().request.model_copy(
        update={"query": {"limit": 0}, "headers": {"x-test": "example"}}
    )
    cases = [
        observation(200).model_copy(update={"operation_id": "catalog", "request": updated}),
        observation(400, kind="negative").model_copy(update={"operation_id": "catalog"}),
    ]
    result = coverage.summarize(
        "r",
        [op, op.model_copy(update={"operation_id": "other"})],
        cases,
        link_hits=[("catalog", "explicit:next"), ("catalog", "explicit:next")],
    )
    assert result.label == "API specification coverage — not source code coverage"
    assert (result.operations_tested, result.operations_total) == (1, 2)
    stats = result.operations[0]
    assert (stats.positive, stats.negative) == (1, 1)
    assert stats.parameters_exercised == ["header.X-Test", "query.limit"]
    assert stats.documented_statuses == ["200", "404"]
    assert stats.observed_statuses == [200, 400]
    assert stats.documented_statuses_observed == 1
    ranged = op.model_copy(update={"responses": {"2XX": {}, "default": {}}})
    assert (
        coverage.summarize("r", [ranged], cases + cases).operations[0].documented_statuses_observed
        == 2
    )
    assert stats.links_exercised == ["explicit:next"]


def test_perf_percentiles_threshold_sample_size_rates():
    samples = [perf_stats.Sample("op", float(i), i != 99, i == 99) for i in range(100)]
    item = perf_stats.summarize("r", samples, 2, {"op": 100}).operations[0]
    assert (item.n, item.min_ms, item.max_ms, item.mean_ms, item.median_ms) == (
        100,
        0,
        99,
        49.5,
        49.5,
    )
    assert item.p95_ms == pytest.approx(94.05)
    assert item.p99_ms == pytest.approx(98.01)
    assert item.error_rate == item.timeout_rate == 0.01
    assert item.requests_per_second == 50
    assert perf_stats.summarize("r", samples, 2, {"op": 10}).operations[0].requests_per_second == 5
    assert perf_stats.summarize("r", samples, 2).operations[0].requests_per_second is None
    short = perf_stats.summarize("r", samples[:-1], 1)
    assert short.operations[0].p99_ms is None
    assert perf_stats.threshold_violations(short, {"op": 90}) == short.operations
    assert perf_stats.threshold_violations(short, {"op": 100}) == []
