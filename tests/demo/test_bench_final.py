"""Step 7 benchmark reporting (R-28, R-31) and the final-run script. No benchmark runs here."""

import hashlib
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pytest

import bench.run_bench as harness
from bench import final_run
from bench.bench_io import DATASETS, Runner, read_json, read_jsonl, write_json
from bench.bench_metrics import recall_at_common_requests, recall_table

ROOT = Path(__file__).resolve().parents[2]
CLEAN = {"git_sha": "a" * 40, "tracked_worktree_dirty": False, "untracked_files": 0}
DIRTY = [CLEAN | {"tracked_worktree_dirty": True}, CLEAN | {"untracked_files": 1}]


def detections(run_id: str, requests: int, **first: int | None) -> dict:
    return {
        "run_id": run_id,
        "requests": requests,
        "eligible": ["D1", "D2", "D3", "D4"],
        "defects": {name: {"requests": position} for name, position in first.items()},
    }


def test_recall_at_the_common_count_matches_a_hand_calculation() -> None:
    """R-28. Three approaches sent 100, 40 and 250 requests, so the common count is 40.

    a: D1 at 10 and D2 at 40 are in, D3 at 41 is out: 2 of 4. Its full recall is 3 of 4.
    b: sent exactly 40, so its one detection stands: 1 of 4.
    c: D1 at 200 is out, and D9 is not an eligible defect: 0 of 4.
    """
    scores = recall_at_common_requests(
        [
            detections("a", 100, D1=10, D2=40, D3=41),
            detections("b", 40, D4=7),
            detections("c", 250, D1=200, D9=1),
        ]
    )
    assert {row["common_requests"] for row in scores.values()} == {40}
    assert {key: row["defects_at_common_requests"] for key, row in scores.items()} == {
        "a": 2,
        "b": 1,
        "c": 0,
    }
    assert {key: row["recall_at_common_requests"] for key, row in scores.items()} == {
        "a": 0.5,
        "b": 0.25,
        "c": 0.0,
    }


def test_a_detection_without_a_position_is_not_guessed() -> None:
    scores = recall_at_common_requests(
        [detections("all", 40, D1=None), detections("more", 90, D1=None)]
    )
    assert scores["all"]["recall_at_common_requests"] == 0.25
    assert scores["more"]["recall_at_common_requests"] is None


def test_every_recall_is_printed_beside_its_request_counts() -> None:
    def row(seed: int, approach: str, requests: int, recall: float, common: float) -> dict:
        return {
            "dataset": "dev",
            "seed": seed,
            "approach": approach,
            "status": "completed",
            "metrics": {
                "requests": requests,
                "recall": recall,
                "common_requests": 40,
                "recall_at_common_requests": common,
            },
        }

    table = recall_table([row(1, "stateful", 90, 0.5, 0.25), row(2, "stateful", 110, 0.5, 0.25)])
    assert "budget is a ceiling" in table
    assert "| stateful | 2 | 0.500 ± 0.000 | 100 ± 14 | 90–110 | 0.250 ± 0.000 | 40 ± 0 |" in table


def run_diff(tmp_path: Path, publish: bool) -> Path:
    return harness.run_suite(
        "diff", DATASETS["dev"], 1, 100, False, tmp_path, None, publish=publish
    )


@pytest.mark.parametrize("tree", DIRTY)
def test_publishable_results_are_refused_from_a_dirty_tree(tmp_path, monkeypatch, tree) -> None:
    """R-31. The refusal comes before any output exists."""
    monkeypatch.setattr(harness, "worktree", lambda: tree)
    monkeypatch.setattr(harness, "diff", lambda trial: None)
    with pytest.raises(RuntimeError, match="clean worktree"):
        run_diff(tmp_path, publish=True)
    assert list(tmp_path.iterdir()) == []
    assert read_json(run_diff(tmp_path, publish=False) / "summary.json")["publishable"] is False


def test_a_tree_that_changes_during_the_run_is_not_publishable(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(harness, "worktree", lambda: CLEAN)
    monkeypatch.setattr(harness, "diff", lambda trial: None)
    assert read_json(run_diff(tmp_path / "a", publish=True) / "summary.json")["publishable"] is True

    states = iter([CLEAN, CLEAN | {"git_sha": "b" * 40}])
    monkeypatch.setattr(harness, "worktree", lambda: next(states))
    with pytest.raises(RuntimeError, match="changed during the run"):
        run_diff(tmp_path / "b", publish=True)
    [summary] = (tmp_path / "b").glob("*/summary.json")
    assert read_json(summary)["publishable"] is False


def test_common_recall_reaches_the_trials_and_the_summary(tmp_path, monkeypatch) -> None:
    def suite(trial: harness.Trial, *_: object) -> None:
        for approach, requests, first in (("one", 40, 7), ("two", 100, 41)):
            run_id = f"{trial.seed}-{approach}"
            row = detections(run_id, requests, D1=first) | {"seed": trial.seed}
            harness.append_jsonl(trial.runner.output / "detections.jsonl", row)
            trial.record(approach, {"requests": requests, "recall": 0.25}, run_id=run_id)

    monkeypatch.setattr(harness, "discovery", suite)
    output = harness.run_suite("discovery", DATASETS["dev"], 2, 100, False, tmp_path, None)
    assert [
        (row["seed"], row["approach"], row["metrics"]["recall_at_common_requests"])
        for row in read_jsonl(output / "trials.jsonl")
    ] == [(1, "one", 0.25), (1, "two", 0.0), (2, "one", 0.25), (2, "two", 0.0)]
    results = {row["approach"]: row for row in read_json(output / "summary.json")["results"]}
    assert results["two"]["metrics"]["recall_at_common_requests"] == {"n": 2, "mean": 0, "std": 0}
    assert "| two | 2 | 0.250 ± 0.000 | 100 ± 0 |" in (output / "recall.md").read_text()


def test_a_run_cut_short_by_time_is_an_error(tmp_path, monkeypatch) -> None:
    """Machine speed would set the request count, and with it the recall."""
    runner = Runner(tmp_path, tmp_path / "scratch", 20)

    def finish(work: Path, *_: object, **__: object) -> dict:
        settings = {"seed": 1, "limits": {"max_requests_total": 5}}
        write_json(
            work / "run.json",
            {
                "run": {"id": "r", "status": "completed", "config": settings},
                "phases": [{"stopped": "time"}],
            },
        )
        write_json(work / "run.corpus.json", {"run_id": "r", "cases": []})
        return {}

    monkeypatch.setattr(runner, "cli", finish)
    trial = harness.Trial(runner, DATASETS["dev"], 1, 5, False, [])
    with (
        harness.fixture(trial.dataset, "correct", 5) as target,
        pytest.raises(RuntimeError, match="time limit"),
    ):
        harness.execute(trial, "stateful", target, ("stateful",))


@pytest.mark.parametrize(
    ("argv", "code"),
    [
        (["--suite", "discovery", "--dataset", "held-out", "--automated-only", "--publish"], 0),
        (["--suite", "discovery", "--dataset", "held-out", "--publish"], 2),
        (["--suite", "discovery", "--automated-only", "--publish"], 2),
        (["--suite", "all", "--seeds", "1", "--budget", "48", "--smoke", "--publish"], 2),
    ],
)
def test_publish_arguments(monkeypatch, argv, code) -> None:
    calls = []
    monkeypatch.setattr(harness, "run_suite", lambda *args: calls.append(args))
    monkeypatch.setattr(sys, "argv", ["run_bench.py", *argv])
    if code:
        with pytest.raises(SystemExit) as stopped:
            harness.main()
        assert stopped.value.code == code
        assert calls == []
    else:
        assert harness.main() == 0
        assert calls[0][1].name == "held-out"
        assert calls[0][-2:] == (True, None)


@pytest.mark.parametrize(("busiest", "code"), [(50.0, 0), (50.1, 1)])
def test_a_busy_process_stops_the_final_run(monkeypatch, capsys, busiest, code) -> None:
    users = [(busiest, 7, "compiler"), *((1.0, pid, f"idle-{pid}") for pid in range(5))]
    monkeypatch.setattr(final_run, "cpu_users", lambda: users)
    assert final_run.check_cpu() == code
    printed = capsys.readouterr().out
    assert "compiler" in printed
    assert "idle-3" in printed
    assert "idle-4" not in printed


STUB_PYTHON = """#!/usr/bin/env bash
echo "python $*" >>"$CALLS"
case "$*" in
  "-m bench.final_run cpu") exit "${CPU_EXIT:-0}" ;;
  bench/run_bench.py*)
    while [[ $1 != --output-root ]]; do shift; done
    mkdir -p "$2/run" && echo '{}' >"$2/run/summary.json"
    [[ -z ${FAIL:-} || $2 != *"$FAIL"* ]]
    ;;
  *) exec "$REAL_PYTHON" "$@" ;;
esac
"""
STUB_TOOL = """#!/usr/bin/env bash
echo "${0##*/} $*" >>"$CALLS"
echo "${API_SENTINEL_TOKEN:-} ${BENCH_BASELINE_API_KEY_ENV:-}"
[[ ${0##*/} != api-sentinel ]] || exit 1
"""


@pytest.fixture
def final(tmp_path):
    """The real script and index in a scratch repository. Every tool that does work is a stub."""
    repo = tmp_path / "repo"
    for name in ("bench", "scripts", ".venv/bin"):
        (repo / name).mkdir(parents=True)
    for name in (".gitignore", "scripts/bench_final.sh", "bench/final_run.py", "bench/bench_io.py"):
        shutil.copy(ROOT / name, repo / name)
    for name in ("python", "api-sentinel", "pytest", "uv", "oasdiff", "docker", "curl"):
        stub = repo / ".venv/bin" / name
        stub.write_text(STUB_PYTHON if name == "python" else STUB_TOOL)
        stub.chmod(0o755)
    identity = ("-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "core.hooksPath=")
    for command in (["init", "-q"], ["add", "."], [*identity, "commit", "-qm", "fixture"]):
        subprocess.run(["git", *command], cwd=repo, check=True)
    calls = tmp_path / "calls"

    def run(*args: str, **extra: str) -> tuple[subprocess.CompletedProcess[str], list[str]]:
        calls.write_text("")
        env = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith(("API_SENTINEL_", "BENCH_", "PYTHON"))
        }
        env |= {"CALLS": str(calls), "REAL_PYTHON": sys.executable, **extra}
        result = subprocess.run(
            ["scripts/bench_final.sh", *args],
            cwd=repo,
            env=env,
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )
        return result, calls.read_text().splitlines()

    return repo, run


def suites(calls: list[str]) -> list[str]:
    words = [call.split() for call in calls if "bench/run_bench.py" in call]
    return [f"{row[row.index('--dataset') + 1]}-{row[row.index('--suite') + 1]}" for row in words]


DEV = [f"dev-{s}" for s in ("discovery", "minimization", "stateful", "regression", "diff", "perf")]
HELD_OUT = [
    f"held-out-{s}" for s in ("discovery", "minimization", "stateful", "regression", "diff")
]


def test_the_final_script_runs_every_step_once_and_indexes_it(final) -> None:
    repo, run = final
    result, calls = run(
        API_SENTINEL_TOKEN="canary-secret", BENCH_BASELINE_API_KEY_ENV="canary-secret"
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert suites(calls) == DEV + HELD_OUT
    benches = [call for call in calls if "bench/run_bench.py" in call]
    assert all("--publish" in call and "--budget" not in call for call in benches)
    assert ["--seeds 3" in call for call in benches] == [
        name == "dev-perf" for name in DEV + HELD_OUT
    ]
    assert sum(call.startswith("pytest ") for call in calls) == 3
    work = [call for call in calls if call.startswith(("docker ", "curl ", "api-sentinel "))]
    assert [call.split()[0] for call in work] == [
        "docker",
        "docker",
        "curl",
        "api-sentinel",
        "docker",
    ]
    assert work[0].endswith("pull --quiet petstore")
    assert work[-1].endswith(" down")
    assert "--base-url http://127.0.0.1:" in work[3]

    [output] = (repo / "bench/results/raw").glob("final-*")
    index = read_json(output / "index.json")
    assert index["publishable"] is True
    assert index["tracked_worktree_dirty"] is False
    assert index["git_sha"] in result.stdout
    assert [step["exit_code"] for step in index["steps"]] == [0] * 15
    assert {row["path"]: row["sha256"] for row in index["files"]} == {
        path.relative_to(output).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in output.rglob("*")
        if path.is_file() and path.name != "index.json"
    }
    written = result.stdout + result.stderr
    written += "".join(path.read_text() for path in output.rglob("*") if path.is_file())
    assert "canary-secret" not in written

    assert index["second_held_out"] is None

    again, calls = run()
    assert again.returncode == 2
    assert "Refusing a second run" in again.stdout
    assert suites(calls) == []


def test_a_failed_dev_suite_keeps_the_held_out_set_unspent(final) -> None:
    repo, run = final
    result, calls = run(FAIL="/dev")
    assert result.returncode == 1
    assert suites(calls) == DEV
    assert not [call for call in calls if " up " in call]
    [index] = (repo / "bench/results/raw").glob("final-*/index.json")
    assert json.loads(index.read_text())["publishable"] is False


def test_the_final_script_stops_before_any_run(final) -> None:
    repo, run = final
    busy, calls = run(CPU_EXIT="1")
    assert (busy.returncode, suites(calls)) == (1, [])
    invalid, calls = run(BENCH_FINAL_DRY_RUN="yes")
    assert (invalid.returncode, calls) == (2, [])
    (repo / "untracked.txt").write_text("")
    dirty, calls = run()
    assert (dirty.returncode, suites(calls)) == (1, [])
    assert "DIRTY" in dirty.stdout
    assert not (repo / "bench/results").exists()


def test_a_dry_run_is_small_dev_only_and_never_publishable(final) -> None:
    repo, run = final
    (repo / "untracked.txt").write_text("")
    result, calls = run(BENCH_FINAL_DRY_RUN="1")
    assert result.returncode == 0, result.stdout + result.stderr
    assert suites(calls) == DEV
    assert all(
        "--seeds 1 " in call and "--budget 150" in call and "--publish" not in call
        for call in calls
        if "bench/run_bench.py" in call
    )
    assert sum(call.startswith("pytest ") for call in calls) == 1
    assert not [call for call in calls if call.startswith("docker ")]
    [index] = (repo / "bench/results/raw").glob("final-dry-run-*/index.json")
    assert read_json(index)["publishable"] is False


EVIDENCE = [
    "bench/results/raw/final-20270101T000000Z.evidence.tar.zst",
    "bench/results/release/final-20270101T000000Z.tar.zst",
    "bench/results/raw/final-20270101T000000Z/held-out",
]


def leave_evidence(repo: Path, name: str) -> None:
    """Fake, empty evidence of an earlier run, committed where the ignore rules allow it."""
    path = repo / name
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.suffix:
        path.touch()
    else:
        path.mkdir()
    identity = ("-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "core.hooksPath=")
    for command in (["add", "."], [*identity, "commit", "-qm", "evidence", "--allow-empty"]):
        subprocess.run(["git", *command], cwd=repo, check=True)


@pytest.mark.parametrize("name", EVIDENCE)
@pytest.mark.parametrize("args", [(), ("--check",)])
def test_earlier_held_out_evidence_refuses_a_second_run(final, name, args) -> None:
    """R-36. A fresh clone has only the committed archive."""
    repo, run = final
    leave_evidence(repo, name)
    result, calls = run(*args)
    assert result.returncode == 2, result.stdout + result.stderr
    assert name in result.stdout
    assert "The held-out set runs once" in result.stdout
    assert calls == []


def test_the_guard_check_sends_nothing(final) -> None:
    repo, run = final
    result, calls = run("--check")
    assert (result.returncode, calls) == (0, []), result.stdout + result.stderr
    assert "no earlier results found" in result.stdout
    assert not (repo / "bench/results").exists()


def test_a_second_held_out_run_is_recorded_with_its_reason(final) -> None:
    """R-36. The suites are stubs, so no benchmark runs."""
    repo, run = final
    leave_evidence(repo, EVIDENCE[0])
    reason = 'replay fix "R-33", approved'
    allowed, calls = run("--check", "--allow-second-held-out", reason)
    assert (allowed.returncode, calls) == (0, [])
    assert "WARNING: SECOND HELD-OUT RUN ALLOWED" in allowed.stdout
    result, calls = run("--allow-second-held-out", reason)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "WARNING: SECOND HELD-OUT RUN ALLOWED" in result.stdout
    assert suites(calls) == DEV + HELD_OUT
    for call in (call for call in calls if "bench/run_bench.py" in call):
        assert (f"--second-held-out-reason {reason}" in call) is ("--dataset held-out" in call)
    [output] = (path for path in (repo / "bench/results/raw").glob("final-*") if path.is_dir())
    index = read_json(output / "index.json")
    record = index["second_held_out"]
    assert record == read_json(output / "second-held-out.json")
    assert record["reason"] == reason
    assert record["git_sha"] == index["git_sha"]
    assert record["earlier_evidence"] == [EVIDENCE[0]]
    assert datetime.fromisoformat(record["allowed_at"]).tzinfo is not None
    assert "WARNING" in (output / "logs/preflight.log").read_text()


@pytest.mark.parametrize(
    "args",
    [
        ("--allow-second-held-out",),
        ("--allow-second-held-out", ""),
        ("--allow-second-held-out", " \t"),
        ("--allow-second-held-out", "--check"),
        ("--unknown",),
    ],
)
def test_a_second_held_out_run_needs_a_reason(final, args) -> None:
    repo, run = final
    leave_evidence(repo, EVIDENCE[0])
    result, calls = run(*args)
    assert (result.returncode, calls) == (2, [])


def test_a_dry_run_is_not_blocked_by_held_out_evidence(final) -> None:
    repo, run = final
    leave_evidence(repo, EVIDENCE[0])
    result, calls = run(BENCH_FINAL_DRY_RUN="1")
    assert result.returncode == 0, result.stdout + result.stderr
    assert suites(calls) == DEV
    refused, calls = run("--allow-second-held-out", "why", BENCH_FINAL_DRY_RUN="1")
    assert (refused.returncode, calls) == (2, [])


def test_a_suite_summary_shows_that_the_held_out_set_ran_before(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(harness, "worktree", lambda: CLEAN)
    monkeypatch.setattr(harness, "diff", lambda trial: None)
    for reason in (None, "second look"):
        output = harness.run_suite(
            "diff", DATASETS["dev"], 1, 100, False, tmp_path / str(reason), None,
            second_held_out_reason=reason,
        )  # fmt: skip
        assert read_json(output / "summary.json").get("second_held_out_reason") == reason
