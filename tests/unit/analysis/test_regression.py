from datetime import UTC, datetime, timedelta
from statistics import median

import pytest

from api_sentinel.analysis.regression import compare, corpus, mann_whitney, volatile_paths
from api_sentinel.contracts.results import CheckResult, Comparison

from .test_classification_grouping import observation


def case(index, *, status=200, failing=False, body=None, time=5, operation="catalog"):
    return observation(
        status,
        case_id=str(index),
        body=body,
        elapsed=time,
        checks=[CheckResult(name="check", result="fail" if failing else "pass")],
    ).model_copy(
        update={
            "operation_id": operation,
            "request": observation().request.model_copy(
                update={"query": {"index": index}},
            ),
        }
    )


def request(kind="compare"):
    return Comparison(project_id="project", run_a="a", run_b="b", kind=kind)


def test_seeded_corpus_includes_every_failure_and_samples_per_operation():
    observations = [case(i, failing=i < 5) for i in range(80)] + [
        case(100 + i, operation="other") for i in range(80)
    ]
    selected = corpus(observations, 42)
    assert len(selected) == 55
    assert {str(i) for i in range(5)} <= {item.id for item in selected}
    assert selected == corpus(reversed(observations), 42)
    assert selected != corpus(observations, 43)


def test_corpus_keeps_the_same_repeats_whatever_their_ids_are():
    """F-12: identical runs must keep the same observations of a repeated request."""
    start = datetime(2026, 1, 1, tzinfo=UTC)

    def run(ids):
        repeated = case(0)
        return [
            repeated.model_copy(update={"id": new, "timestamp": start + timedelta(seconds=n)})
            for n, new in enumerate(ids)
        ]

    ids = [f"{n:02}" for n in range(40)]
    kept = [
        {c.timestamp for c in corpus(run(order), 42, corpus_per_op=5)} for order in (ids, ids[::-1])
    ]
    assert len(kept[0]) == 5 and kept[0] == kept[1]


def test_comparison_outputs_and_latency_injection():
    base = [
        case(0),
        case(1, failing=True),
        case(2, failing=True),
        case(3, body={"old": 1}),
        case(99, operation="quiet"),
    ] + [case(i, time=10 + i % 3) for i in range(4, 35)]
    current = [
        case(0, failing=True),
        case(1),
        case(2, failing=True),
        case(3, status=201, body={"new": "value"}),
        case(99, operation="quiet"),
    ] + [case(i, time=310 + i % 3) for i in range(4, 35)]
    result = compare(request(), base, current)
    assert [item.case_id for item in result.newly_failing] == ["0"]
    assert [item.case_id for item in result.resolved] == ["1"]
    assert [item.case_id for item in result.persistent] == ["2"]
    assert result.status_changed[0].fields == {"old": 200, "new": 201}
    changed = next(change for change in result.behaviour_changed if change.case_id == "3")
    assert changed.fields["/body/old"] == {"removed": "integer"}
    assert changed.fields["/body/new"] == {"added": "string"}
    assert result.insufficient_samples == ["quiet"]
    assert result.latency_changed[0].fields["new_median_ms"] >= 310
    assert result.latency_changed[0].fields["p_value"] < 0.01
    assert not compare(request(), base, current, relative_threshold=100).latency_changed
    assert mann_whitney([10] * 25, [10] * 25) == 1
    assert abs(mann_whitney(list(range(20)), list(range(5, 25))) - 0.022) < 0.01


def test_volatile_values_are_ignored_but_type_and_presence_changes_are_reported():
    first = case(
        0, body={"timestamp": "old", "nonce": 1, "id": 1, "listed": [{"value": 1}], "stable": "a"}
    )
    second = case(
        0, body={"timestamp": "new", "nonce": 2, "id": 2, "listed": [{"value": 2}], "stable": "a"}
    )
    configured = ["$.listed[*].value"]
    paths = volatile_paths(first, second, configured)
    assert paths["/timestamp"] == paths["/id"] == "heuristic"
    assert paths["/nonce"] == "detected"
    assert paths["/listed/*/value"] == "configured"
    value_only = compare(
        request("replay"),
        [first],
        [second],
        ignore_volatile=configured,
        baseline_replays={first.id: (first, second)},
    )
    assert not value_only.behaviour_changed
    present = case(
        0, body={"timestamp": None, "id": "new", "listed": [{"value": "three"}], "stable": "b"}
    )
    result = compare(
        request("replay"),
        [first],
        [present],
        ignore_volatile=configured,
        baseline_replays={first.id: (first, second)},
    )
    assert result.behaviour_changed[0].fields == {
        "/body/id": {"old": "integer", "new": "string"},
        "/body/listed/0/value": {"old": "integer", "new": "string"},
        "/body/nonce": {"removed": "integer"},
        "/body/stable": {"old": "a", "new": "b"},
        "/body/timestamp": {"old": "string", "new": "null"},
    }


@pytest.mark.parametrize("invalid", ["missing", "failed", "environment", "negative"])
def test_invalid_baseline_observation_does_not_supply_volatile_evidence(invalid):
    first = case(0, body={"stable": 1, "other": "initial"})
    second = case(0, body={"stable": 2, "other": "bad observation"})
    if invalid == "missing":
        second.response = None
    elif invalid == "failed":
        second.checks[0].result = "fail"
    elif invalid == "environment":
        second.response.status = 429
        second.response.headers["Retry-After"] = "5"
    else:
        second.kind = "negative"
    assert volatile_paths(first, second) == {}
    result = compare(
        request("replay"),
        [first],
        [case(0, body={"stable": "changed", "other": "now"})],
        baseline_replays={first.id: (first, second)},
    )
    assert result.behaviour_changed[0].fields == {
        "/body/stable": {"old": "integer", "new": "string"},
        "/body/other": {"old": "initial", "new": "now"},
    }


def test_latency_requires_at_least_twenty_samples_per_side():
    baseline = [case(i, time=10) for i in range(20)]
    current = [case(i, time=310) for i in range(20)]
    for old, new in ((baseline[:-1], current), (baseline, current[:-1])):
        result = compare(request(), old, new)
        assert result.insufficient_samples == ["catalog"]
        assert not result.latency_changed
    result = compare(request(), baseline, current)
    assert not result.insufficient_samples
    assert result.latency_changed[0].fields["new_median_ms"] == 310


def test_latency_effect_without_significance_is_not_reported():
    old, new = list(range(1, 21)), list(range(6, 26))
    assert median(new) > median(old) * 1.25
    assert 0.01 <= mann_whitney(old, new) < 0.05
    result = compare(
        request(),
        [case(i, time=t) for i, t in enumerate(old)],
        [case(i, time=t) for i, t in enumerate(new)],
    )
    assert not result.insufficient_samples
    assert not result.latency_changed


def test_corpus_retains_sequence_steps_when_requested():
    first = case(0, failing=True).model_copy(update={"sequence_id": "seq", "step_index": 0})
    second = case(1).model_copy(update={"sequence_id": "seq", "step_index": 1})
    isolated = case(2)
    assert corpus([first, second, isolated], 42, corpus_per_op=0, include_sequences=True) == [
        first,
        second,
    ]


def test_environment_responses_do_not_become_contract_regressions():
    previous = case(0)
    unavailable = case(0, status=503, failing=True)
    unavailable.response.headers["Retry-After"] = "5"
    result = compare(request(), [previous], [unavailable])
    assert not result.behaviour_changed
    assert not result.newly_failing
    assert not result.status_changed
