from datetime import UTC, datetime

import httpx
import pytest

from bench.bench_io import DATASETS, fixture
from bench.bench_metrics import aggregate, first_detection, size_reduction
from bench.run_bench import random_cases


def test_budget_is_enforced_at_the_fixture_boundary() -> None:
    with (
        fixture(DATASETS["dev"], "correct", 2) as target,
        httpx.Client(base_url=target.url, trust_env=False) as client,
    ):
        responses = [client.get("/health") for _ in range(3)]
    assert [response.status_code for response in responses] == [200, 200, 429]
    assert [response.headers.get("X-Bench-Request") for response in responses] == ["1", "2", None]
    assert target.rejected_over_budget == 1
    assert len(target.requests) == 2


def test_ground_truth_uses_the_group_representative_and_counts_earliest_matching_failure() -> None:
    def record(request: int, marker: str | None = None) -> dict:
        headers = {"X-BENCH-REQUEST": str(request)}
        if marker:
            headers["x-DeMo-DeFeCt"] = marker
        return {"response": {"status": 500, "headers": headers}}

    primary = {
        "id": "f1",
        "group_id": "g1",
        "original_case_id": "c1",
        "operation_id": "getBook",
        "classification": "spec_ambiguity",
        "check_name": "check",
        "explanation": "message",
    }
    earlier = primary | {"id": "f2", "original_case_id": "c2"}
    unrelated = primary | {"id": "f3", "original_case_id": "c3", "group_id": "g2"}
    groups = {key: {"id": key, "fingerprint": key} for key in ("g1", "g2")}
    report = {
        "run": {"started_at": datetime.fromtimestamp(10, tz=UTC).isoformat()},
        "failures": [primary, earlier, unrelated],
    }
    cases = {"c1": record(3, "BKS-02"), "c2": record(1, "BKS-02"), "c3": record(2, "BKS-03")}
    with fixture(DATASETS["dev"], "defective", 3) as target:
        target.requests.extend({"response_at": instant} for instant in (11, 12, 13))
        found, candidates = first_detection(
            report,
            [(groups["g1"], primary, cases["c1"]), (groups["g2"], unrelated, record(2))],
            cases,
            target,
            {"BKS-02", "BKS-03"},
        )
    assert found == {"BKS-02": {"requests": 1, "seconds": 1.0}}
    assert [(candidate["group_id"], candidate["label"]) for candidate in candidates] == [
        ("g2", None)
    ]


def test_aggregate_keeps_datasets_separate_and_preserves_missing_measurements() -> None:
    def trial(dataset: str, seconds: float, **extra: object) -> dict:
        return {
            "dataset": dataset,
            "approach": "stateful",
            "status": "completed",
            "metrics": {"seconds": seconds, "unavailable": None},
        } | extra

    result = aggregate(
        [
            trial("dev", 1),
            trial("dev", 3),
            trial("held-out", 40),
            trial("dev", 0, status="unavailable"),
        ]
    )
    assert result == [
        {
            "dataset": "dev",
            "approach": "stateful",
            "trials": 2,
            "metrics": {"seconds": {"n": 2, "mean": 2, "std": pytest.approx(2**0.5)}},
        },
        {
            "dataset": "held-out",
            "approach": "stateful",
            "trials": 1,
            "metrics": {"seconds": {"n": 1, "mean": 40, "std": 0}},
        },
    ]
    assert size_reduction(
        {"json_bytes": 100, "nodes": 8, "string_length": 0},
        {"json_bytes": 25, "nodes": 4, "string_length": 0},
    ) == {"json_bytes": 75, "nodes": 50, "string_length": None}


def test_positive_control_is_seeded_and_respects_exact_schedule_budget() -> None:
    first, generated = random_cases(DATASETS["dev"], 12, 1)
    second, _ = random_cases(DATASETS["dev"], 12, 1)
    third, _ = random_cases(DATASETS["dev"], 12, 2)
    assert first == second
    assert first != third
    assert 0 < generated
    assert len(first) == 12
    assert all(case["operation"] != "reset" for case in first)


def test_manual_adapter_optional_case_and_discovery_clock(tmp_path, monkeypatch) -> None:
    import sys
    import time

    import bench.run_bench as harness
    from bench.bench_io import Runner, read_jsonl

    adapter = tmp_path / "adapter"
    adapter.write_text(
        f"#!{sys.executable}\n"
        """import json
import os
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

time.sleep(0.30)
request = Request(
    os.environ["BENCH_BASE_URL"] + "/books?limit=50",
    headers={"X-API-Key": os.environ["BENCH_DEMO_KEY"]},
)
try:
    response = urlopen(request, timeout=4)
except HTTPError as error:
    response = error
bundle = {
    "groups": [
        {"id": "g", "fingerprint": "catalogue", "representative_failure_id": "f"}
    ],
    "failures": [
        {"id": "f", "group_id": "g", "original_case_id": "c", "operation_id": "listBooks",
         "classification": "confirmed_contract_violation", "check_name": "status",
         "explanation": "Expected a successful catalogue read"}
    ],
    "cases": [{"id": "c", "response": {"status": response.code, "headers": dict(response.headers)}}],
}
Path(os.environ["BENCH_RESULT"]).write_text(json.dumps(bundle))
"""
    )
    adapter.chmod(0o700)

    def delayed_cases(dataset, budget, seed):
        time.sleep(0.35)
        return [{"operation": "health"}], 1

    monkeypatch.setattr(harness, "DISCOVERY", {"random_schema_valid": ()})
    monkeypatch.setattr(harness, "random_cases", delayed_cases)
    trial = harness.Trial(
        Runner(tmp_path, tmp_path / "scratch", 20), DATASETS["dev"], 1, 4, True, []
    )
    harness.discovery(trial, adapter)

    manual, generated = read_jsonl(tmp_path / "trials.jsonl")
    assert [manual["status"], generated["status"]] == ["completed", "completed"]
    metrics = manual["metrics"]
    assert metrics["defects_detected"] == 1
    assert metrics["requests_to_BKS-01"] == 1
    assert 0.30 <= metrics["pre_request_seconds"] <= metrics["seconds_to_BKS-01"]
    assert metrics["seconds_to_BKS-01"] <= metrics["total_seconds"]
    assert generated["metrics"]["total_seconds"] - generated["metrics"]["command_seconds"] >= 0.35


def test_failed_cli_retains_request_trace(tmp_path, monkeypatch) -> None:
    from bench.bench_io import Runner, read_jsonl
    from bench.run_bench import Trial, execute

    def fail_with_traffic(*args, **kwargs):
        origin = args[args.index("--base-url") + 1]
        response = httpx.get(f"{origin}/health", trust_env=False)
        assert response.status_code == 200
        raise RuntimeError("test exited 4: Engine execution failed")

    runner = Runner(tmp_path, tmp_path / "scratch", 20)
    monkeypatch.setattr(runner, "cli", fail_with_traffic)
    trial = Trial(runner, DATASETS["dev"], 1, 2000, False, [])
    with (
        fixture(trial.dataset, "correct", trial.budget) as target,
        pytest.raises(RuntimeError, match="exited 4"),
    ):
        execute(trial, "stateful", target, ("stateful",))
    rows = read_jsonl(tmp_path / "seed-1/stateful/requests.jsonl")
    assert [(row["ordinal"], row["target"], row["status"]) for row in rows] == [(1, "/health", 200)]


def test_reviewed_candidates_are_scored_by_run_and_group(tmp_path) -> None:
    from bench.bench_io import read_json, read_jsonl, write_json, write_jsonl
    from bench.bench_metrics import review_run

    candidates = [
        {"run_id": "one", "group_id": "same", "label": None},
        {"run_id": "two", "group_id": "same", "label": None},
        {"run_id": "two", "group_id": "pending", "label": None},
    ]
    trials = [
        {
            "run_id": run,
            "dataset": "dev",
            "approach": "manual",
            "status": "completed",
            "metrics": {"false_positive_candidates": count},
        }
        for run, count in (("one", 1), ("two", 2))
    ]
    write_json(tmp_path / "env.json", {"dataset": "dev", "suite": "discovery"})
    write_json(tmp_path / "summary.json", {"complete": False})
    write_jsonl(tmp_path / "false_positive_candidates.jsonl", candidates)
    write_jsonl(tmp_path / "trials.jsonl", trials)
    labels = tmp_path / "labels.jsonl"
    write_jsonl(
        labels,
        [
            candidates[0] | {"label": "false_positive"},
            candidates[1] | {"label": "spec_ambiguity"},
            candidates[2],
        ],
    )
    review_run(tmp_path, labels)
    assert read_jsonl(tmp_path / "false_positive_candidates.jsonl") == candidates
    first, second = read_jsonl(tmp_path / "reviewed_trials.jsonl")
    assert first["metrics"]["reviewed_false_positives"] == 1
    assert second["metrics"]["reviewed_spec_ambiguities"] == 1
    assert second["metrics"]["pending_candidates"] == 1
    summary = read_json(tmp_path / "reviewed_summary.json")
    assert summary["complete"] is False
    metric = summary["results"][0]["metrics"]
    for key in ("reviewed_false_positives", "reviewed_spec_ambiguities", "pending_candidates"):
        assert metric[key] == {"mean": 0.5, "std": pytest.approx(2**-0.5), "n": 2}
    write_jsonl(labels, [{"run_id": "unknown", "group_id": "same", "label": "false_positive"}])
    with pytest.raises(ValueError, match="unknown"):
        review_run(tmp_path, labels)


def test_pytest_baseline_path_and_configurable_environment(tmp_path, monkeypatch) -> None:
    from bench.bench_io import Runner, read_json, read_jsonl
    from bench.pytest_baseline import baseline_invocation
    from bench.run_bench import Trial, run_manual

    project = tmp_path / "separate-checkout"
    baseline = project / "bench/manual_baseline"
    baseline.mkdir(parents=True)
    (project / "pyproject.toml").write_text(
        '[project]\nname = "synthetic-baseline"\nversion = "0.1.0"\nrequires-python = ">=3.12"\n'
    )
    test = baseline / "test_bookstore.py"
    test.write_text(
        """import os
import urllib.request

import pytest

def test_catalogue():
    assert os.environ["SYNTHETIC_BEARER"] == "bookstore-demo-bearer"
    request = urllib.request.Request(
        os.environ["SYNTHETIC_URL"] + "/books?limit=50",
        headers={"X-API-Key": os.environ["SYNTHETIC_KEY"]},
    )
    try:
        with urllib.request.urlopen(request, timeout=4) as response:
            assert response.status == 200
    except urllib.error.HTTPError as error:
        pytest.fail(f"Expected a successful list, received {error.code}")
"""
    )

    output = tmp_path / "output"
    scratch = tmp_path / "scratch"
    argv, cwd, env = baseline_invocation(test, output, "http://127.0.0.1:9", scratch)
    assert cwd == project
    assert env["BOOKSTORE_BASE_URL"] == "http://127.0.0.1:9"
    assert env["BOOKSTORE_API_KEY"] == "bookstore-demo-key"
    assert env["BOOKSTORE_BEARER_TOKEN"] == "bookstore-demo-bearer"
    assert "--confcutdir=./bench/manual_baseline" in argv
    assert "./bench/manual_baseline/test_bookstore.py" in argv
    monkeypatch.setenv("BENCH_BASELINE_BASE_URL_ENV", "SYNTHETIC_URL")
    monkeypatch.setenv("BENCH_BASELINE_API_KEY_ENV", "SYNTHETIC_KEY")
    monkeypatch.setenv("BENCH_BASELINE_BEARER_TOKEN_ENV", "SYNTHETIC_BEARER")
    trial = Trial(Runner(output, scratch, 20), DATASETS["dev"], 1, 2, True, [])
    run_manual(trial, None, trial.dataset.ids(), baseline_path=baseline)

    command = read_jsonl(output / "commands.jsonl")[0]
    assert command["exit_code"] == 1
    assert command["cwd"] == str(project)
    assert trial.rows[0]["metrics"]["defects_detected"] == 1
    assert trial.rows[0]["metrics"]["requests_to_BKS-01"] == 1
    assert (
        read_json(output / "seed-1/manual/manual.json")["failures"][0]["operation_id"]
        == "GET /books"
    )
    assert not (project / ".venv").exists()
    assert not (project / "uv.lock").exists()
    assert not (project / ".pytest_cache").exists()


def test_pytest_failure_is_scored_from_the_last_completed_response(tmp_path) -> None:
    from bench.bench_io import write_jsonl
    from bench.pytest_baseline import baseline_bundle

    def response(arrived: float, completed: float, defect: str) -> dict:
        return {
            "method": "GET",
            "target": f"/{defect}",
            "arrived_monotonic": arrived,
            "response_monotonic": completed,
            "status": 500,
            "response_headers": {"x-demo-defect": defect},
        }

    write_jsonl(
        tmp_path / "pytest_outcomes.jsonl",
        [{"node_id": "test_a", "phase": "call", "times": [10, 20]}],
    )
    requests = [response(11, 15, "slow"), response(12, 13, "fast"), response(21, 22, "later")]
    bundle = baseline_bundle(tmp_path, requests, 1)
    assert bundle["cases"][0]["response"]["headers"] == {"x-demo-defect": "slow"}
    assert bundle["failures"][0]["operation_id"] == "GET /slow"


def test_failed_manual_baseline_does_not_skip_other_approaches(tmp_path, monkeypatch) -> None:
    import bench.run_bench as harness
    from bench.bench_io import Runner, read_jsonl

    def fail(*args, **kwargs):
        raise RuntimeError("synthetic approach failure")

    monkeypatch.setattr(harness, "DISCOVERY", {"stateful": ("stateful",)})
    monkeypatch.setattr(harness, "execute", fail)
    trial = harness.Trial(
        Runner(tmp_path, tmp_path / "scratch", 20), DATASETS["dev"], 1, 4, True, []
    )
    with pytest.raises(RuntimeError, match="manual, stateful"):
        harness.discovery(trial, None, tmp_path / "missing")
    rows = read_jsonl(tmp_path / "trials.jsonl")
    assert [(row["approach"], row["status"]) for row in rows] == [
        ("manual", "error"),
        ("stateful", "error"),
    ]
