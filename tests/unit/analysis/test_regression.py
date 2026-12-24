from datetime import UTC, datetime, timedelta
from statistics import median

import pytest

from api_sentinel.analysis.regression import (
    compare,
    comparison_lines,
    corpus,
    mann_whitney,
    volatile_paths,
)
from api_sentinel.contracts.results import CheckResult, Comparison, DynamicKeys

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


# R-08


def step(index, sequence, position, **options):
    return case(index, **options).model_copy(
        update={"sequence_id": sequence, "step_index": position, "phase": "stateful"}
    )


def test_corpus_rebuilds_each_sequence_once_and_in_step_order():
    """Finish order interleaves workers, and the failing step is often the last."""
    cases = [
        step(1, "a", 1, failing=True),
        case(10),
        step(2, "b", 2),
        step(3, "a", 0),
        step(4, "b", 0),
        step(5, "a", 2),
        step(6, "b", 1, failing=True),
        step(7, "unused", 0),
    ]
    selected = corpus(cases, 42, corpus_per_op=0, include_sequences=True)
    assert [(c.sequence_id, c.step_index) for c in selected] == [
        ("a", 0), ("a", 1), ("a", 2), ("b", 0), ("b", 1), ("b", 2),
    ]  # fmt: skip


@pytest.mark.parametrize("failing", [False, True])
@pytest.mark.parametrize("sequence", ["a", None])
def test_ownership_reads_are_not_replayed(sequence, failing):
    read = step(9, sequence, None, failing=failing)
    cases = [read, step(1, "a", 0, failing=True), step(2, "a", 1)]
    selected = corpus(cases, 42, failing_ids=["9"], include_sequences=True)
    assert [c.id for c in selected] == ["1", "2"]


# R-15


def test_a_comparison_counts_what_it_could_not_compare():
    gone = case(3)
    gone.response = None
    limited = case(4, status=429)
    limited.response.headers["Retry-After"] = "5"
    baseline = [case(i) for i in range(5)] + [case(i) for i in range(50, 53)]
    result = compare(request(), baseline, [case(0), case(1), case(2), gone, limited, case(99)])
    assert (result.unmatched, result.no_response) == (3, 1)
    (change,) = result.status_changed
    assert (change.case_id, change.fields) == ("3", {"old": 200, "new": None})
    assert result.warnings == []  # Four of eight were compared.
    fewer = compare(request(), baseline, [case(0), case(1), case(2)])
    (warning,) = fewer.warnings
    assert "3 of 8" in warning and "seed" in warning
    assert warning in comparison_lines(fewer)
    assert not compare(request(), [], [case(0)]).warnings


def test_summary_lines_name_every_count():
    old, new = [case(0, body={"a": 1}), case(1)], [case(0, body={"a": "x"})]
    text = "\n".join(comparison_lines(compare(request(), old, new)))
    for part in ("0 newly failing", "1 behaviour change", "1 baseline request not sent again"):
        assert part in text
    assert "behaviour changes" not in text


# R-16


@pytest.mark.parametrize(
    "old,new",
    [
        ({"meta": {"n": 1}}, {"meta": {"n": 2}}),
        ({"meta": {"n": 1}}, {"meta": {"n": "x"}}),
        ({"meta": {"n": 1}}, {"meta": {}}),
        ({"meta": {}}, {"meta": {"n": 1}}),
        ({"meta": {"n": 1}}, {"meta": {"n": [{"deep": 1}]}}),
    ],
)
def test_a_configured_volatile_path_is_ignored_completely(old, new):
    before, after = case(0, body=old), case(0, body=new)
    assert compare(request(), [before], [after]).behaviour_changed
    assert not compare(request(), [before], [after], ignore_volatile=["$.meta.n"]).behaviour_changed
    other = compare(request(), [before], [after], ignore_volatile=["$.meta.other"])
    assert other.behaviour_changed


def test_a_configured_list_path_covers_every_entry():
    before = case(0, body={"items": [{"n": 1, "k": "a"}]})
    after = case(0, body={"items": [{"n": "x", "k": 1}]})
    (change,) = compare(
        request(), [before], [after], ignore_volatile=["$.items[*].n"]
    ).behaviour_changed
    assert change.fields.keys() == {"/body/items/0/k"}


def test_a_configured_list_entry_or_map_entry_is_ignored_completely():
    before, after = case(0, body={"items": [1, 2]}), case(0, body={"items": ["x", 2]})
    assert not compare(
        request(), [before], [after], ignore_volatile=["$.items[0]"]
    ).behaviour_changed
    shorter = case(0, body={"items": [1]})
    assert not compare(
        request(), [before], [shorter], ignore_volatile=["$.items[1]"]
    ).behaviour_changed
    before = mapped({"users": {"a": {"n": 1}, "b": {"n": 1}}}, USERS)
    after = mapped({"users": {"a": {"n": "x"}, "b": {"n": 1}}}, USERS)
    assert compare(request(), [before], [after]).behaviour_changed
    assert not compare(
        request(), [before], [after], ignore_volatile=["$.users.a.n"]
    ).behaviour_changed


def test_a_detected_volatile_path_still_reports_type_and_presence():
    first, second = case(0, body={"nonce": 1}), case(0, body={"nonce": 2})
    for body, expected in (({"nonce": 3}, None), ({"nonce": "3"}, "old"), ({}, "removed")):
        result = compare(
            request("replay"), [first], [case(0, body=body)],
            baseline_replays={first.id: (first, second)},
        )  # fmt: skip
        assert bool(result.behaviour_changed) is (expected is not None)
        if expected:
            assert expected in result.behaviour_changed[0].fields["/body/nonce"]


def mapped(body, *keys):
    result = case(0, body=body)
    result.checks[0].dynamic_keys = list(keys)
    return result


USERS = DynamicKeys(path="/users", declared=["total"])


def test_keys_that_are_data_are_compared_as_one():
    before = mapped({"users": {"total": 1, "k1": {"n": 1}, "k2": {"n": 2}}}, USERS)
    renamed = mapped({"users": {"total": 1, "k3": {"n": 9}}}, USERS)
    assert not compare(request(), [before], [renamed]).behaviour_changed
    # The empty reply of a map says nothing about its entries.
    assert not compare(request(), [before], [mapped({"users": {"total": 1}}, USERS)]
                       ).behaviour_changed  # fmt: skip
    broken = mapped({"users": {"total": 1, "k3": {"n": "x"}}}, USERS)
    (change,) = compare(request(), [before], [broken]).behaviour_changed
    assert change.fields == {"/body/users/*/n": {"old": "integer", "new": "string"}}
    missing = mapped({"users": {"k1": {"n": 1}}}, USERS)
    (change,) = compare(request(), [before], [missing]).behaviour_changed
    assert change.fields == {"/body/users/total": {"removed": "integer"}}


def test_entries_of_one_map_may_differ_without_a_change():
    before = mapped({"users": {"a": {"n": 1}, "b": {"n": "x", "tags": ["t"]}}}, USERS)
    after = mapped({"users": {"c": {"n": "y", "tags": ["t", "u"]}, "d": {"n": 4}}}, USERS)
    assert not compare(request(), [before], [after]).behaviour_changed


def test_values_under_a_kept_map_key_are_still_compared():
    before = mapped({"users": {"a": {"n": 1}}}, USERS)
    after = mapped({"users": {"a": {"n": 2}}}, USERS)
    (change,) = compare(request(), [before], [after]).behaviour_changed
    assert change.fields == {"/body/users/*/n": {"old": 1, "new": 2}}
    ignored = compare(request(), [before], [after], ignore_volatile=["$.users.a.n"])
    assert not ignored.behaviour_changed


# R-17


def test_latency_is_compared_over_matched_requests_only():
    shared = range(25)
    slow_extra = [case(i, time=900) for i in range(100, 200)]
    result = compare(
        request(),
        [case(i, time=10) for i in shared],
        [case(i, time=10) for i in shared] + slow_extra,
    )
    assert not result.latency_changed and not result.insufficient_samples
    unmatched = compare(
        request(),
        [case(i, time=10) for i in range(25)],
        [case(i, time=900) for i in range(100, 125)],
    )
    assert not unmatched.latency_changed
    assert unmatched.insufficient_samples == ["catalog"]
