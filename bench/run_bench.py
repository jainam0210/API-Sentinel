#!/usr/bin/env python3
"""Run fixed, local API reliability benchmarks using API Sentinel's public CLI."""

import argparse
import hashlib
import sys
import tempfile
import time
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from itertools import pairwise
from pathlib import Path
from random import Random
from statistics import mean
from typing import Any
from uuid import uuid4

# Running this script directly puts bench/ rather than the project root on sys.path.
if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx
import schemathesis
import yaml
from hypothesis import HealthCheck, Phase, given, settings
from hypothesis import seed as hypothesis_seed

from bench.bench_io import (
    DATASETS,
    ROOT,
    Dataset,
    Loopback,
    Runner,
    append_jsonl,
    config,
    environment,
    fixture,
    is_clean,
    read_json,
    read_jsonl,
    read_yaml,
    worktree,
    write_cases,
    write_json,
    write_jsonl,
)
from bench.bench_metrics import (
    SIZE_KEYS,
    aggregate,
    confusion,
    first_detection,
    marker,
    ordinal,
    ratio,
    raw_scalar_changes,
    recall_at_common_requests,
    recall_table,
    regression_signals,
    review_counts,
    review_run,
    size_reduction,
)
from bench.pytest_baseline import baseline_bundle, baseline_invocation

SUITES = ("discovery", "minimization", "stateful", "regression", "diff", "perf")
MIXED = ("examples", "positive", "negative", "boundary", "stateful")
DISCOVERY = {
    "random_schema_valid": (),
    "property_based": ("positive", "negative"),
    "boundary_negative": ("boundary", "negative"),
    "stateful": ("stateful",),
    "all_combined": MIXED,
}


@dataclass
class Trial:
    runner: Runner
    dataset: Dataset
    seed: int
    budget: int
    smoke: bool
    rows: list[dict[str, Any]]

    def work(self, name: str) -> Path:
        directory = self.runner.output / f"seed-{self.seed}" / name
        directory.mkdir(parents=True, exist_ok=True)
        return directory

    def record(self, approach: str, metrics: dict[str, Any], **details: Any) -> None:
        row = {
            "dataset": self.dataset.name,
            "seed": self.seed,
            "approach": approach,
            "request_budget": self.budget,
            "status": "completed",
            "metrics": metrics,
        } | details
        self.rows.append(row)
        append_jsonl(self.runner.output / "trials.jsonl", row)


@dataclass
class Run:
    directory: Path
    report: dict[str, Any]
    corpus: list[dict[str, Any]]
    target: Loopback
    command: dict[str, Any]
    config: Path
    started_monotonic: float
    finished_monotonic: float

    @property
    def elapsed_seconds(self) -> float:
        run = self.report["run"]
        return (
            datetime.fromisoformat(run["finished_at"]) - datetime.fromisoformat(run["started_at"])
        ).total_seconds()


def execute(
    trial: Trial,
    name: str,
    target: Loopback,
    phases: tuple[str, ...] = (),
    *,
    cases: list[dict[str, Any]] | None = None,
    spec: Path | None = None,
    selection: tuple[str, ...] = (),
    save: bool = False,
    examples: int | None = None,
    concurrency: int = 1,
    rate: int = 100,
    started_monotonic: float | None = None,
) -> Run:
    if started_monotonic is None:
        started_monotonic = time.monotonic()
    work = trial.work(name)
    cfg = work / "config.toml"
    config(
        cfg,
        trial.dataset,
        trial.seed,
        target.budget,
        phases,
        selected=selection,
        examples=examples,
        concurrency=concurrency,
        rate=rate,
    )
    args = [
        "test",
        str(spec or trial.dataset.spec),
        "--base-url",
        target.url,
        "--config",
        str(cfg),
        "--seed",
        str(trial.seed),
        "--format",
        "json",
        "--report-dir",
        str(work),
    ]
    if save:
        args.append("--save")
    if cases is not None:
        path = work / "cases.yaml"
        write_cases(path, cases)
        args.extend(("--user-yaml", str(path)))
    try:
        command = trial.runner.cli(work, "test", *args, allowed=(0, 1))
        finished_monotonic = time.monotonic()
    finally:
        write_jsonl(work / "requests.jsonl", target.requests)
    report = read_json(work / "run.json")
    corpus = read_json(work / "run.corpus.json")
    run = report["run"]
    if run["id"] != corpus["run_id"] or run["status"] != "completed":
        raise RuntimeError(f"{name}: inconsistent or incomplete report ({run['status']})")
    if run["config"]["seed"] != trial.seed:
        raise RuntimeError(f"{name}: CLI did not use the requested seed")
    if (
        run["config"]["limits"]["max_requests_total"] != target.budget
        or target.rejected_over_budget
    ):
        raise RuntimeError(f"{name}: CLI exceeded or ignored the request budget")
    if any(phase["stopped"] == "time" for phase in report["phases"]):
        raise RuntimeError(f"{name}: stopped by the time limit, so machine speed set its requests")
    return Run(
        work, report, corpus["cases"], target, command, cfg, started_monotonic, finished_monotonic
    )


def representative_cases(
    trial: Trial, run: Run
) -> list[tuple[dict[str, Any], dict[str, Any], dict[str, Any]]]:
    indexed = {case["id"]: case for case in run.corpus}
    failures = {item["id"]: item for item in run.report["failures"]}
    groups = []
    for group in run.report["groups"]:
        failure = failures[group["representative_failure_id"]]
        case_id = failure.get("minimized_case_id") or failure["original_case_id"]
        case = indexed.get(case_id)
        if case is None:
            case = failure_export(trial, run, failure)["case"]
        if case["id"] != case_id:
            raise RuntimeError(f"Failure export selected the wrong case for {failure['id']}")
        groups.append((group, failure, case))
    return groups


def failure_export(trial: Trial, run: Run, failure: dict[str, Any]) -> dict[str, Any]:
    label = f"failure-{failure['id']}"
    path = run.directory / f"{label}.stdout"
    if not path.exists():
        trial.runner.cli(
            run.directory,
            label,
            "report",
            run.report["run"]["id"],
            "--failure-id",
            failure["id"],
            "--format",
            "json",
        )
    return read_json(path)


def generated_cases(operation: Any, count: int, seed: int) -> list[dict[str, Any]]:
    generated: list[dict[str, Any]] = []
    operation_id = operation.definition.raw["operationId"]

    @hypothesis_seed(seed)
    @settings(
        max_examples=count,
        phases=[Phase.generate],
        database=None,
        deadline=None,
        suppress_health_check=[HealthCheck.too_slow],
    )
    @given(operation.as_strategy(generation_mode=schemathesis.GenerationMode.POSITIVE))
    def collect(case: Any) -> None:
        row = {"operation": operation_id}
        for field in ("path_parameters", "query"):
            if values := getattr(case, field):
                row[field] = dict(values)
        if case.media_type:
            row["media_type"] = case.media_type
            row["body"] = case.body
        generated.append(row)

    collect()
    if not generated:
        raise RuntimeError(f"No positive cases for {operation_id}")
    return generated


def random_cases(dataset: Dataset, budget: int, seed: int) -> tuple[list[dict[str, Any]], int]:
    schema = schemathesis.openapi.from_dict(read_yaml(dataset.spec))
    operations = [result.ok() for result in schema.get_all_operations()]
    operations = [op for op in operations if op.definition.raw["operationId"] != "reset"]
    random = Random(seed)
    random.shuffle(operations)
    per_operation = (budget + len(operations) - 1) // len(operations)
    batches = [
        generated_cases(operation, per_operation, random.getrandbits(64))
        for operation in operations
    ]
    scheduled = [batch[index % len(batch)] for index in range(per_operation) for batch in batches]
    return scheduled[:budget], sum(map(len, batches))


def report_detection(
    trial: Trial, name: str, run: Run, eligible: set[str]
) -> tuple[dict[str, Any], list[tuple[dict[str, Any], dict[str, Any], dict[str, Any]]]]:
    reps = representative_cases(trial, run)
    run_id = run.report["run"]["id"]
    found, candidates = first_detection(
        run.report,
        reps,
        {row["id"]: row for row in run.corpus},
        run.target,
        trial.dataset.ids(),
        started_monotonic=run.started_monotonic,
    )
    for candidate in candidates:
        append_jsonl(
            trial.runner.output / "false_positive_candidates.jsonl",
            {
                "dataset": trial.dataset.name,
                "seed": trial.seed,
                "approach": name,
                "run_id": run_id,
                **candidate,
            },
        )
    append_jsonl(
        trial.runner.output / "detections.jsonl",
        {
            "dataset": trial.dataset.name,
            "seed": trial.seed,
            "approach": name,
            "run_id": run_id,
            "requests": len(run.target.requests),
            "defects": found,
            "eligible": sorted(eligible),
        },
    )
    metrics = {
        "defects_detected": len(set(found) & eligible),
        "recall": ratio(len(set(found) & eligible), len(eligible)),
        **review_counts(candidates),
        "requests": len(run.target.requests),
        "total_seconds": run.finished_monotonic - run.started_monotonic,
        "pre_request_seconds": (
            run.target.requests[0]["arrived_monotonic"] - run.started_monotonic
            if run.target.requests
            else None
        ),
        "command_seconds": run.command["seconds"],
    }
    for defect, evidence in found.items():
        metrics[f"requests_to_{defect}"] = evidence["requests"]
        metrics[f"seconds_to_{defect}"] = evidence["seconds"]
    return metrics, reps


def add_common_recall(output: Path, seed: int, rows: list[dict[str, Any]]) -> None:
    """Add the common-count scores once every approach in the seed has finished."""
    path = output / "detections.jsonl"
    if not path.exists():
        return
    scores = recall_at_common_requests([row for row in read_jsonl(path) if row["seed"] == seed])
    for row in rows:
        row["metrics"].update(scores.get(row.get("run_id"), {}))
    write_jsonl(output / "trials.jsonl", rows)


def record_detection_trial(
    trial: Trial, name: str, run: Run, metrics: dict[str, Any], **details: Any
) -> None:
    trial.record(
        name,
        metrics,
        run_id=run.report["run"]["id"],
        started_monotonic=run.started_monotonic,
        finished_monotonic=run.finished_monotonic,
        **details,
    )


def discovery(trial: Trial, manual_command: Path | None, baseline_path: Path | None = None) -> None:
    eligible = trial.dataset.ids()
    failed = []
    if manual_command is None and baseline_path is None:
        trial.record(
            "manual",
            {},
            status="unavailable",
            reason="The separate-session baseline adapter was not supplied.",
        )
    else:
        try:
            run_manual(trial, manual_command, eligible, baseline_path=baseline_path)
        except (OSError, RuntimeError, KeyError, ValueError) as error:
            failed.append("manual")
            trial.record("manual", {}, status="error", reason=str(error))
    for approach, phases in DISCOVERY.items():
        with fixture(trial.dataset, "defective", trial.budget) as target:
            started = time.monotonic()
            cases = None
            if approach == "random_schema_valid":
                cases, _ = random_cases(trial.dataset, trial.budget, trial.seed)
            try:
                run = execute(
                    trial,
                    approach,
                    target,
                    phases,
                    cases=cases,
                    save=True,
                    started_monotonic=started,
                )
            except (OSError, RuntimeError) as error:
                failed.append(approach)
                trial.record(
                    approach,
                    {
                        "requests": len(target.requests),
                        "rejected_requests": target.rejected_over_budget,
                    },
                    status="error",
                    reason=str(error),
                )
                continue
        metrics, _ = report_detection(trial, approach, run, eligible)
        record_detection_trial(trial, approach, run, metrics)
    if failed:
        raise RuntimeError(f"Discovery approaches failed: {', '.join(failed)}")


def run_manual(
    trial: Trial, command: Path | None, eligible: set[str], *, baseline_path: Path | None = None
) -> None:
    work = trial.work("manual")
    with fixture(
        trial.dataset, "defective", trial.budget, capture_manual_responses=baseline_path is not None
    ) as target:
        started = time.monotonic()
        env = {
            "BENCH_DATASET": trial.dataset.name,
            "BENCH_SPEC": str(trial.dataset.spec),
            "BENCH_BASE_URL": target.url,
            "BENCH_SEED": str(trial.seed),
            "BENCH_REQUEST_BUDGET": str(trial.budget),
            "BENCH_RESULT": str(work / "manual.json"),
        }
        argv, cwd = [str(command)], ROOT
        if baseline_path is not None:
            argv, cwd, pytest_env = baseline_invocation(
                baseline_path, work, target.url, trial.runner.scratch
            )
            env.update(pytest_env)
        try:
            command_metrics = trial.runner.command(
                work,
                "manual",
                argv,
                allowed=(0, 1),
                extra_env=env,
                cwd=cwd,
            )
            finished = time.monotonic()
        finally:
            write_jsonl(work / "requests.jsonl", target.requests)
    if target.rejected_over_budget:
        raise RuntimeError("manual: baseline exceeded the shared request budget")
    if baseline_path is not None:
        bundle = baseline_bundle(work, target.requests, command_metrics["exit_code"])
        write_json(work / "manual.json", bundle)
        if not target.requests:
            raise RuntimeError("manual: pytest sent no requests to the benchmark fixture")
    else:
        bundle = read_json(work / "manual.json")
    report = {
        "run": {"id": uuid4().hex},
        "failures": bundle["failures"],
        "groups": bundle["groups"],
    }
    run = Run(work, report, bundle["cases"], target, command_metrics, work, started, finished)
    metrics, _ = report_detection(trial, "manual", run, eligible)
    record_detection_trial(trial, "manual", run, metrics)


def replay(trial: Trial, run: Run, export: dict[str, Any], name: str) -> bool:
    work = trial.work(name)
    path = work / "replay.json"
    write_json(path, export)
    seq_len = len(export.get("sequence", []))
    with fixture(trial.dataset, "defective", min(trial.budget, max(1, seq_len))) as target:
        result = trial.runner.cli(
            work,
            "replay",
            "replay",
            str(path),
            "--base-url",
            target.url,
            "--config",
            str(run.config),
            allowed=(0, 1),
        )
    if target.rejected_over_budget or not target.requests:
        raise RuntimeError(f"{name}: replay made no requests or exceeded its fixture budget")
    assert result["exit_code"] in (0, 1)
    payload = read_json(work / "replay.stdout")
    rows = payload.get("steps") or payload.get("cases") or [payload]
    defect = marker(export["case"])
    expected = export["failure"]["check_name"]
    return any(
        any(check["name"] == expected and check["result"] == "fail" for check in case["checks"])
        and (defect is None or marker(case) == defect)
        for case in rows
    )


def minimization(trial: Trial) -> None:
    phases = ("positive", "negative")
    with fixture(trial.dataset, "defective", trial.budget) as target:
        run = execute(
            trial,
            "minimize",
            target,
            phases,
            selection=(trial.dataset.minimization_operation,),
            examples=min(10000, trial.budget),
            save=True,
        )
    metrics, reps = report_detection(trial, "minimize", run, trial.dataset.ids())
    measured = []
    replay_outcomes = []
    indexed_cases = {case["id"]: case for case in run.corpus}
    for _, failure, case in reps:
        original_case = indexed_cases.get(failure["original_case_id"], {})
        original = original_case.get("request", {}).get("body_size")
        minimized_id = failure["minimized_case_id"]
        minimized = case.get("request", {}).get("body_size") if minimized_id else None
        if minimized_id and original is None:
            export = failure_export(trial, run, failure)
            original, minimized = export.get("original_size"), export.get("minimized_size")
        before = ordinal(original_case)
        after = ordinal(case)
        elapsed = None
        if minimized_id and before and after and before <= after:
            elapsed = (
                run.target.requests[after - 1]["response_at"]
                - run.target.requests[before - 1]["response_at"]
            )
        reductions = size_reduction(original, minimized)
        sample = {
            "seed": trial.seed,
            "dataset": trial.dataset.name,
            "failure_id": failure["id"],
            "defect": marker(case),
            "operation_id": failure["operation_id"],
            "status": failure["minimization"],
            "original": original,
            "minimized": minimized,
            "reduction_percent": reductions,
            "shrink_attempts": None,
            "minimization_seconds": None,
            "original_to_minimized_response_seconds": elapsed,
            "engine_reproducibility": failure["reproducibility"],
            "replays": [],
        }
        if minimized_id and (not trial.smoke or not replay_outcomes):
            export = failure_export(trial, run, failure)
            sample["replays"] = [
                replay(trial, run, export, f"replay-{failure['id']}-{attempt}")
                for attempt in range(1 if trial.smoke else 3)
            ]
            replay_outcomes.extend(sample["replays"])
        measured.append(sample)
        append_jsonl(trial.runner.output / "minimization.jsonl", sample)
    metrics.update(
        minimized_groups=sum(item["status"] == "succeeded" for item in measured),
        replay_attempts=len(replay_outcomes),
        replay_success_rate=ratio(sum(replay_outcomes), len(replay_outcomes)),
        shrink_attempts=None,
        minimization_seconds=None,
    )
    elapsed_samples = [
        sample["original_to_minimized_response_seconds"]
        for sample in measured
        if sample["original_to_minimized_response_seconds"] is not None
    ]
    metrics["original_to_minimized_response_seconds"] = (
        mean(elapsed_samples) if elapsed_samples else None
    )
    for key in SIZE_KEYS:
        reductions = [
            sample["reduction_percent"][key]
            for sample in measured
            if sample["reduction_percent"][key] is not None
        ]
        metrics[f"{key}_mean_reduction_percent"] = mean(reductions) if reductions else None
    record_detection_trial(trial, "minimize", run, metrics)


def declared_links(dataset: Dataset) -> set[tuple[str, str]]:
    paths = read_yaml(dataset.spec)["paths"]
    links = set()
    for methods in paths.values():
        for operation in methods.values():
            if isinstance(operation, dict) and "operationId" in operation:
                for status, response in operation["responses"].items():
                    links.update(
                        (operation["operationId"], f"[{status}] {name}")
                        for name in response.get("links", {})
                    )
    return links


def stateful(trial: Trial) -> None:
    eligible = trial.dataset.ids("stateful")
    declared = declared_links(trial.dataset)
    independent_seconds = None
    for name, phases in {
        "independent": ("examples", "positive", "negative"),
        "stateful": ("stateful",),
    }.items():
        with fixture(trial.dataset, "defective", trial.budget) as target:
            run = execute(trial, name, target, phases, save=True)
        metrics, reps = report_detection(trial, name, run, eligible)
        sequences: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for case in run.corpus:
            if case.get("sequence_id"):
                sequences[case["sequence_id"]].append(case)
        ordered_sequences = [
            sorted(sequence, key=lambda case: case["step_index"]) for sequence in sequences.values()
        ]
        covered = {
            (before["operation_id"], after["operation_id"])
            for sequence in ordered_sequences
            for before, after in pairwise(sequence)
            if after["step_index"] == before["step_index"] + 1
        }
        links = {
            (operation["operation_id"], link)
            for operation in run.report["coverage"]["operations"]
            for link in operation["links_exercised"]
        }
        declared_exercised = {
            (operation, label.split(" -> ")[1])
            for operation, label in links
            if label.startswith("explicit ") and label.count(" -> ") == 2
        } & declared
        findings = [failure for _, failure, case in reps if marker(case) in eligible]
        time_per_request = ratio(run.elapsed_seconds, len(target.requests))
        if name == "independent":
            independent_seconds = time_per_request
        metrics.update(
            sequences=len(sequences),
            sequence_steps=sum(map(len, sequences.values())),
            unique_transitions=len(covered),
            report_links_exercised=len(links),
            declared_links_total=len(declared),
            declared_links_exercised=len(declared_exercised),
            declared_link_coverage=ratio(len(declared_exercised), len(declared)),
            deterministic_reproduction_rate=ratio(
                sum(failure["reproducibility"] == "deterministic" for failure in findings),
                len(findings),
            ),
            engine_seconds_per_request=time_per_request,
            extra_seconds_per_request=(
                time_per_request - independent_seconds
                if name == "stateful"
                and time_per_request is not None
                and independent_seconds is not None
                else None
            ),
        )
        record_detection_trial(
            trial, name, run, metrics, transitions=sorted(covered), report_links=sorted(links)
        )


def regression(trial: Trial) -> None:
    labels = read_yaml(ROOT / "bench/ground_truth/regression.yaml")[trial.dataset.name]
    witnesses = labels["defective"]["cases"]
    if trial.budget <= len(witnesses):
        raise ValueError("Regression budget must leave room for /health samples")
    count = min(60, trial.budget - len(witnesses))
    cases = [
        {"operation": "health", "query": {"sample": index}} for index in range(count)
    ] + witnesses
    schema = read_yaml(trial.dataset.spec)
    health = schema["paths"]["/health"]["get"]["responses"]["200"]["content"]["application/json"][
        "schema"
    ]
    schema["paths"]["/health"]["get"]["parameters"] = [
        {"name": "sample", "in": "query", "required": True, "schema": {"type": "integer"}}
    ]
    health["properties"]["observation_id"] = {"type": "string", "format": "uuid"}
    health["required"].append("observation_id")
    spec = trial.work("regression-fixture") / "openapi.yaml"
    spec.write_text(yaml.safe_dump(schema, sort_keys=False), encoding="utf-8")
    selection = tuple(dict.fromkeys(case["operation"] for case in cases))
    with fixture(trial.dataset, "correct", trial.budget, volatile_health=True) as target:
        baseline = execute(
            trial,
            "baseline",
            target,
            cases=cases,
            spec=spec,
            selection=selection,
            examples=count,
        )
    for name in ("defective", "latency_injected"):
        variant = "defective" if name == "defective" else "correct"
        delay = labels["latency_injected"]["seconds"] if name == "latency_injected" else 0
        with fixture(
            trial.dataset,
            variant,
            trial.budget,
            volatile_health=True,
            health_delay=delay,
        ) as target:
            current = execute(
                trial,
                name,
                target,
                cases=cases,
                spec=spec,
                selection=selection,
                examples=count,
            )
        trial.runner.cli(
            current.directory,
            "compare",
            "compare",
            str(baseline.directory / "run.json"),
            str(current.directory / "run.json"),
            "--json",
        )
        report = read_json(current.directory / "compare.stdout")
        signals = regression_signals(report)
        observed = {operation for _, operation in signals}
        expected = set(labels[name]["expected_operations"])
        raw = raw_scalar_changes(baseline.corpus, current.corpus, "health")
        normalized = sum(
            change["operation_id"] == "health" for change in report["behaviour_changed"]
        )
        trial.record(
            name,
            confusion(expected, observed)
            | {
                "volatile_false_alarms_literal": raw,
                "volatile_false_alarms_normalized": normalized,
                "requests_per_variant": len(current.target.requests),
                "baseline_requests": len(baseline.target.requests),
                "latency_insufficient_samples": len(report["insufficient_samples"]),
                "health_samples": sum(case["operation_id"] == "health" for case in current.corpus),
            },
            expected_operations=sorted(expected),
            observed_signals=sorted(signals),
            volatility_control="Literal comparison of paired health response bodies",
        )


def diff_pairs(trial: Trial) -> list[tuple[str, Path, Path, dict[str, Any]]]:
    if trial.dataset.name == "dev":
        pairs = []
        for directory in sorted((ROOT / "demo/spec_pairs").iterdir()):
            if directory.is_dir():
                pairs.append(
                    (
                        directory.name,
                        directory / "old.yaml",
                        directory / "new.yaml",
                        read_yaml(directory / "label.yaml"),
                    )
                )
        if trial.smoke:
            return [pairs[0], pairs[1]]
        bookstore = read_yaml(ROOT / "bench/ground_truth/bookstore-v1-v2.yaml")
        pairs.append(
            ("bookstore-v1-v2", ROOT / bookstore["old"], ROOT / bookstore["new"], bookstore)
        )
        return pairs

    pairs = []
    labels = read_yaml(ROOT / "bench/ground_truth/library-diff.yaml")
    for name, label in labels.items():
        work = trial.work(f"diff-{name}")
        schema = read_yaml(trial.dataset.spec)
        if label.get("remove_path"):
            del schema["paths"][label["remove_path"]]
        else:
            schema["info"]["description"] = label["description"]
        new = work / "new.yaml"
        new.write_text(yaml.safe_dump(schema, sort_keys=False), encoding="utf-8")
        pairs.append((name, trial.dataset.spec, new, label))
    return pairs


def diff(trial: Trial) -> None:
    expected = set()
    observed = set()
    ambiguous = set()
    directions = []
    pairs = diff_pairs(trial)
    for name, old, new, label in pairs:
        work = trial.work(f"diff-{name}")
        trial.runner.cli(work, "diff", "diff", str(old), str(new), "--format", "json")
        report = read_json(work / "diff.stdout")
        breaks = [change for change in report["changes"] if change["severity"] == "breaking"]
        if label["breaking"]:
            expected.add(name)
        if breaks:
            observed.add(name)
        if label.get("ambiguous"):
            ambiguous.add(name)
        direction = label.get("direction")
        direction_correct = None
        if label.get("direction_sensitive") and label["breaking"] and direction:
            direction_correct = any(change["direction"] == direction for change in breaks)
            directions.append(direction_correct)
        append_jsonl(
            trial.runner.output / "diff.jsonl",
            {
                "dataset": trial.dataset.name,
                "seed": trial.seed,
                "pair": name,
                "label": label,
                "observed_breaking": bool(breaks),
                "direction_correct": direction_correct,
                "report": report,
            },
        )
    scores = confusion(expected, observed)
    trials = len(pairs)
    correct = trials - scores["fn"] - scores["fp"]
    trial.record(
        "oasdiff + our mapping",
        scores
        | {
            "pairs": trials,
            "precision": ratio(scores["tp"], scores["tp"] + scores["fp"]),
            "recall": ratio(scores["tp"], scores["tp"] + scores["fn"]),
            "accuracy": ratio(correct, trials),
            "ambiguous_pairs": len(ambiguous),
            "direction_accuracy_where_scored": ratio(sum(directions), len(directions)),
        },
    )


def raw_httpx(url: str, requests: list[dict[str, Any]]) -> tuple[float, list[int]]:
    with httpx.Client(
        base_url=url, trust_env=False, timeout=4, limits=httpx.Limits(max_keepalive_connections=0)
    ) as client:
        started = time.monotonic()
        statuses = [client.request(row["method"], row["target"]).status_code for row in requests]
        return time.monotonic() - started, statuses


def perf(trial: Trial) -> None:
    selected = ("health",)
    generated_started = time.monotonic()
    generated, generated_count = random_cases(trial.dataset, trial.budget, trial.seed)
    generated_seconds = time.monotonic() - generated_started
    trial.record(
        "schemathesis_positive_case_generation",
        {
            "generated_cases": generated_count,
            "scheduled_cases": len(generated),
            "seconds": generated_seconds,
            "cases_per_second": ratio(generated_count, generated_seconds),
        },
    )

    memory_run = None
    for concurrency in (1, 4, 16):
        name = f"perf_c{concurrency}"
        with fixture(trial.dataset, "correct", trial.budget) as target:
            run = execute(
                trial,
                name,
                target,
                ("performance",),
                selection=selected,
                concurrency=concurrency,
                rate=200,
            )
        operations = run.report["performance"]["operations"]
        if run.report["run"]["config"]["limits"]["concurrency"] != concurrency or not operations:
            raise RuntimeError(
                f"{name}: performance phase did not produce samples at the requested configuration"
            )
        trial.record(
            name,
            {
                "requests": len(target.requests),
                "sample_count": sum(item["n"] for item in operations),
                "requests_per_second": ratio(len(target.requests), run.elapsed_seconds),
                "engine_seconds": run.elapsed_seconds,
                "cli_wall_seconds": run.command["seconds"],
                "cli_peak_rss_bytes": run.command["peak_rss_bytes"],
                "worker_peak_rss_bytes": None,
                "health_p95_ms": operations[0]["p95_ms"],
                "health_error_rate": operations[0]["error_rate"],
            },
        )
        if concurrency == 1:
            memory_run = run

    assert memory_run is not None
    with fixture(trial.dataset, "correct", trial.budget) as raw_target:
        raw_seconds, statuses = raw_httpx(raw_target.url, memory_run.target.requests)
    raw_work = trial.work("raw_httpx")
    for record in raw_target.requests:
        append_jsonl(raw_work / "requests.jsonl", record)
    engine_statuses = [record.get("status") for record in memory_run.target.requests]
    if engine_statuses != statuses:
        raise RuntimeError("Engine and raw httpx observed different statuses for the same workload")
    trial.record(
        "engine_vs_raw_httpx_c1",
        {
            "requests": len(statuses),
            "raw_httpx_seconds": raw_seconds,
            "raw_httpx_requests_per_second": ratio(len(statuses), raw_seconds),
            "engine_seconds": memory_run.elapsed_seconds,
            "orchestration_and_pacing_difference_seconds": memory_run.elapsed_seconds - raw_seconds,
        },
    )

    with fixture(trial.dataset, "correct", trial.budget) as target:
        saved = execute(
            trial,
            "perf_c1_saved",
            target,
            ("performance",),
            selection=selected,
            rate=200,
            save=True,
        )
    report_command = trial.runner.cli(
        saved.directory,
        "report",
        "report",
        saved.report["run"]["id"],
        "--format",
        "json",
    )
    if read_json(saved.directory / "report.stdout")["run"]["id"] != saved.report["run"]["id"]:
        raise RuntimeError("The saved report export returned a different run")
    if [record["target"] for record in target.requests] != [
        record["target"] for record in memory_run.target.requests
    ]:
        raise RuntimeError("Persistence comparison used different request workloads")
    trial.record(
        "persist_and_export_c1",
        {
            "requests_saved": len(target.requests),
            "requests_in_memory": len(memory_run.target.requests),
            "saved_cli_peak_rss_bytes": saved.command["peak_rss_bytes"],
            "saved_engine_seconds": saved.elapsed_seconds,
            "persistence_engine_difference_seconds": saved.elapsed_seconds
            - memory_run.elapsed_seconds,
            "persistence_cli_difference_seconds": saved.command["seconds"]
            - memory_run.command["seconds"],
            "saved_report_cli_seconds": report_command["seconds"],
        },
    )


def run_suite(
    suite: str,
    dataset: Dataset,
    seeds: int,
    budget: int,
    smoke: bool,
    output_root: Path,
    manual_command: Path | None,
    baseline_path: Path | None = None,
    publish: bool = False,
    second_held_out_reason: str | None = None,
) -> Path:
    tree = worktree()
    if publish and not is_clean(tree):
        raise RuntimeError(
            "Publishable results need a clean worktree. Commit or remove changed and untracked "
            "files, or run without --publish."
        )
    timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S.%fZ")
    output = output_root / f"{suite}-{timestamp}"
    output.mkdir(parents=True)
    metadata = environment() | {
        "suite": suite,
        "dataset": dataset.name,
        "seeds": list(range(1, seeds + 1)),
        "request_budget": budget,
        "smoke": smoke,
        "spec": str(dataset.spec.relative_to(ROOT)),
        "spec_sha256": hashlib.sha256(dataset.spec.read_bytes()).hexdigest(),
        "argv": sys.argv,
    }
    write_json(output / "env.json", metadata)
    rows: list[dict[str, Any]] = []
    suites = {
        "discovery": lambda trial: discovery(trial, manual_command, baseline_path),
        "minimization": minimization,
        "stateful": stateful,
        "regression": regression,
        "diff": diff,
        "perf": perf,
    }
    failures = []
    with tempfile.TemporaryDirectory(prefix="sentinel-bench-") as scratch:
        runner = Runner(output, Path(scratch), 25 if smoke else max(90, budget // 40 + 45))
        for seed in range(1, seeds + 1):
            try:
                suites[suite](Trial(runner, dataset, seed, budget, smoke, rows))
                add_common_recall(output, seed, rows)
            except (OSError, RuntimeError, KeyError, ValueError) as error:
                append_jsonl(output / "errors.jsonl", {"seed": seed, "error": str(error)})
                failures.append(f"seed {seed}: {error}")
    if publish and worktree() != tree:
        failures.append("the worktree or commit changed during the run")
    write_json(
        output / "summary.json",
        {
            "dataset": dataset.name,
            "suite": suite,
            "complete": not failures,
            "publishable": publish and not failures,
            **(
                {"second_held_out_reason": second_held_out_reason} if second_held_out_reason else {}
            ),
            "results": aggregate(rows),
        },
    )
    if (output / "detections.jsonl").exists():
        table = recall_table(rows)
        (output / "recall.md").write_text(table, encoding="utf-8")
        print(table, flush=True)
    if failures:
        raise RuntimeError(f"{suite} failed; evidence in {output}: {', '.join(failures)}")
    print(
        f"{suite} | {dataset.name} | {output.relative_to(ROOT) if output.is_relative_to(ROOT) else output}",
        flush=True,
    )
    return output


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--suite", choices=(*SUITES, "all"))
    mode.add_argument("--review-run", type=Path, help="existing run directory to score offline")
    parser.add_argument("--labels", type=Path, help="JSONL candidate labels for --review-run")
    parser.add_argument(
        "--seeds",
        type=int,
        choices=range(1, 6),
        default=5,
        help="number of fixed seeds beginning at 1",
    )
    parser.add_argument("--budget", type=int, default=2000, help="maximum requests per approach")
    parser.add_argument("--dataset", choices=DATASETS, default="dev")
    parser.add_argument(
        "--smoke",
        action="store_true",
        help="use dev only, two diff pairs and at most one replay per trial",
    )
    parser.add_argument("--output-root", type=Path, default=ROOT / "bench/results/raw")
    baseline = parser.add_mutually_exclusive_group()
    baseline.add_argument(
        "--manual-command",
        type=Path,
        help="executable prepared in a separate session using the public adapter contract",
    )
    baseline.add_argument(
        "--baseline-path",
        type=Path,
        help="manual pytest file or directory (default for dev discovery: bench/manual_baseline/)",
    )
    parser.add_argument(
        "--automated-only",
        action="store_true",
        help="run discovery without a manual baseline (diagnostic on dev)",
    )
    parser.add_argument(
        "--publish",
        action="store_true",
        help="mark results publishable; refused unless the worktree is clean",
    )
    parser.add_argument(
        "--second-held-out-reason",
        help="record in the summary that the held-out set ran before (set by bench_final.sh)",
    )
    options = parser.parse_args()
    if options.review_run is not None:
        if options.labels is None:
            parser.error("--review-run requires --labels")
        try:
            review_run(options.review_run, options.labels)
        except (OSError, ValueError) as error:
            print(error, file=sys.stderr)
            return 1
        return 0
    if options.labels is not None:
        parser.error("--labels requires --review-run")
    if not 1 <= options.budget <= 10000:
        parser.error("--budget must be between 1 and 10000")
    if options.smoke and (options.dataset != "dev" or options.seeds != 1 or options.budget > 48):
        parser.error("--smoke requires the dev dataset, one seed and a budget of 48 or less")
    if options.automated_only and (
        options.suite != "discovery" or options.manual_command or options.baseline_path
    ):
        parser.error("--automated-only requires discovery without a manual baseline")
    if options.publish and (options.smoke or (options.automated_only and options.dataset == "dev")):
        parser.error("--publish excludes --smoke and dev discovery without the manual baseline")
    if options.second_held_out_reason and options.dataset != "held-out":
        parser.error("--second-held-out-reason requires the held-out dataset")
    if options.baseline_path is not None and (
        options.suite not in {"all", "discovery"} or options.dataset != "dev"
    ):
        parser.error("--baseline-path requires dev discovery")
    baseline_path = options.baseline_path
    if options.suite in {"all", "discovery"} and not (
        options.smoke or options.manual_command or options.automated_only or baseline_path
    ):
        if options.dataset != "dev":
            parser.error("held-out discovery requires --automated-only or its own --manual-command")
        baseline_path = ROOT / "bench/manual_baseline"
    manual = options.manual_command.absolute() if options.manual_command else None
    for suite in SUITES if options.suite == "all" else (options.suite,):
        try:
            run_suite(
                suite,
                DATASETS[options.dataset],
                options.seeds,
                options.budget,
                options.smoke,
                options.output_root.resolve(),
                manual,
                baseline_path,
                options.publish,
                options.second_held_out_reason,
            )
        except (OSError, RuntimeError, ValueError) as error:
            print(error, file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
