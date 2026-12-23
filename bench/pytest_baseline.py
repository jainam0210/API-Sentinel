"""Pytest outcome capture for the separate manual baseline checkout."""

import os
import sys
import time
from pathlib import Path
from typing import Any

import pytest

from bench.bench_io import DEMO_AUTH, ROOT, append_jsonl, read_jsonl

CALL_TIMES = pytest.StashKey[tuple[float, float]]()
BASELINE_ENV = {
    "BENCH_BASELINE_BASE_URL_ENV": "BOOKSTORE_BASE_URL",
    "BENCH_BASELINE_API_KEY_ENV": "BOOKSTORE_API_KEY",
    "BENCH_BASELINE_BEARER_TOKEN_ENV": "BOOKSTORE_BEARER_TOKEN",
}


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_call(item: pytest.Item):
    started = time.monotonic()
    yield
    item.stash[CALL_TIMES] = started, time.monotonic()


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item: pytest.Item, call: pytest.CallInfo[None]):
    outcome = yield
    report = outcome.get_result()
    if report.failed:
        append_jsonl(
            Path(os.environ["BENCH_PYTEST_OUTCOMES"]),
            {
                "node_id": report.nodeid,
                "phase": report.when,
                "times": item.stash.get(CALL_TIMES, None),
            },
        )


def baseline_invocation(
    path: Path, work: Path, base_url: str, scratch: Path
) -> tuple[list[str], Path, dict[str, str]]:
    test = (path / "test_bookstore.py" if path.is_dir() else path).resolve()
    if not test.is_file():
        raise ValueError(f"Baseline test file not found: {test}")
    project = next(
        (parent for parent in test.parents if (parent / "pyproject.toml").is_file()), None
    )
    if project is None:
        raise ValueError(f"Baseline test has no enclosing pyproject.toml: {test}")
    argv = [
        "uv",
        "run",
        "--frozen",
        "--no-sync",
        "pytest",
        "-c",
        "./pyproject.toml",
        f"--confcutdir=./{test.parent.relative_to(project)}",
        f"./{test.relative_to(project)}",
        "-p",
        "bench.pytest_baseline",
        "-p",
        "no:cacheprovider",
        "--tb=no",
        "--show-capture=no",
    ]
    env = {
        "BENCH_PYTEST_OUTCOMES": str(work / "pytest_outcomes.jsonl"),
        "UV_PROJECT_ENVIRONMENT": sys.prefix,
        "UV_CACHE_DIR": str(scratch / "uv-cache"),
        "VIRTUAL_ENV": sys.prefix,
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONPATH": os.pathsep.join(filter(None, (str(ROOT), os.environ.get("PYTHONPATH")))),
    }
    names = [os.environ.get(option, default) for option, default in BASELINE_ENV.items()]
    if len(set(names)) != len(names) or any(
        not name.isascii() or not name.isidentifier() or name in env for name in names
    ):
        raise ValueError("Baseline environment names must be distinct and valid variable names")
    env.update(
        zip(
            names,
            (base_url, DEMO_AUTH["BENCH_DEMO_KEY"], DEMO_AUTH["BENCH_DEMO_BEARER"]),
            strict=True,
        )
    )
    return argv, project, env


def baseline_bundle(work: Path, requests: list[dict[str, Any]], exit_code: int) -> dict[str, Any]:
    path = work / "pytest_outcomes.jsonl"
    outcomes = read_jsonl(path) if path.exists() else []
    if exit_code == 1 and not outcomes:
        raise RuntimeError("manual: pytest failed without a captured outcome")
    groups = []
    failures = []
    cases = []
    for index, outcome in enumerate(outcomes, start=1):
        if outcome["phase"] != "call":
            raise RuntimeError(f"manual: pytest {outcome['phase']} failed for {outcome['node_id']}")
        start, stop = outcome["times"]
        response = max(
            (
                row
                for row in requests
                if start <= row["arrived_monotonic"]
                and row.get("response_monotonic", float("inf")) <= stop
            ),
            key=lambda row: row["response_monotonic"],
            default=None,
        )
        case_id = f"pytest-{index}"
        groups.append(
            {
                "id": case_id,
                "fingerprint": outcome["node_id"],
                "representative_failure_id": case_id,
            }
        )
        failures.append(
            {
                "id": case_id,
                "group_id": case_id,
                "original_case_id": case_id,
                "operation_id": (
                    f"{response['method']} {response['target'].partition('?')[0]}"
                    if response
                    else None
                ),
                "classification": "manual_assertion",
                "check_name": outcome["node_id"],
                "explanation": "The manual pytest assertion failed.",
            }
        )
        cases.append(
            {
                "id": case_id,
                "response": (
                    {"status": response["status"], "headers": response["response_headers"]}
                    if response
                    else None
                ),
            }
        )
    return {"groups": groups, "failures": failures, "cases": cases}
