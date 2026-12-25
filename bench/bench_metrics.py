"""Metrics derived from canonical CLI reports and fixture request observations."""

from collections import defaultdict
from datetime import datetime
from pathlib import Path
from statistics import mean, stdev
from typing import Any

from bench.bench_io import Loopback, read_json, read_jsonl, write_json, write_jsonl

SIZE_KEYS = ("json_bytes", "nodes", "string_length")
REGRESSION_KINDS = ("newly_failing", "behaviour_changed", "status_changed", "latency_changed")
REVIEW_LABELS = {"false_positive", "spec_ambiguity"}


def ratio(numerator: float, denominator: float) -> float | None:
    return numerator / denominator if denominator else None


def marker(case: dict[str, Any]) -> str | None:
    response = case.get("response") or {}
    return next(
        (
            value
            for key, value in response.get("headers", {}).items()
            if key.lower() == "x-demo-defect"
        ),
        None,
    )


def ordinal(case: dict[str, Any]) -> int | None:
    response = case.get("response") or {}
    for key, value in response.get("headers", {}).items():
        if key.lower() == "x-bench-request":
            return int(value)
    return None


def first_detection(
    report: dict[str, Any],
    representatives: list[tuple[dict[str, Any], dict[str, Any], dict[str, Any]]],
    cases: dict[str, dict[str, Any]],
    target: Loopback,
    known: set[str],
    *,
    started_monotonic: float | None = None,
) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]]]:
    found: dict[str, dict[str, Any]] = {}
    candidates = []
    response_clock = "response_monotonic"
    start = started_monotonic
    if start is None:
        started = report["run"].get("started_at")
        start = datetime.fromisoformat(started).timestamp() if started else None
        response_clock = "response_at"
    failures_by_group: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for failure in report["failures"]:
        failures_by_group[failure["group_id"]].append(failure)
    for group, failure, case in representatives:
        defect = marker(case)
        if defect is None or defect not in known:
            candidates.append(
                {
                    "group_id": group["id"],
                    "failure_id": failure["id"],
                    "fingerprint": group["fingerprint"],
                    "operation_id": failure["operation_id"],
                    "classification": failure["classification"],
                    "check": failure["check_name"],
                    "explanation": failure["explanation"],
                    "status": (case.get("response") or {}).get("status"),
                    "unknown_marker": defect,
                    "label": None,
                }
            )
            continue
        observations = [case]
        for occurrence in failures_by_group[group["id"]]:
            original = cases.get(occurrence["original_case_id"], {})
            if marker(original) == defect:
                observations.append(original)
        positions = [position for observation in observations if (position := ordinal(observation))]
        position = min(positions) if positions else None
        observed = target.requests[position - 1].get(response_clock) if position else None
        previous = found.get(defect)
        if previous is None or (
            position is not None
            and (previous["requests"] is None or position < previous["requests"])
        ):
            found[defect] = {
                "requests": position,
                "seconds": observed - start if observed is not None and start is not None else None,
            }
    return found, candidates


def recall_at_common_requests(detections: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Score one seed's approaches after the same number of requests, keyed by run ID.

    The request budget is a ceiling, so approaches send different numbers of requests. The
    common count is the smallest number that any of them sent. A defect counts when its first
    detection came at or before that request.
    """
    common = min(row["requests"] for row in detections)
    scores = {}
    for row in detections:
        eligible = row["eligible"]
        first = [row["defects"][name]["requests"] for name in eligible if name in row["defects"]]
        if row["requests"] == common:
            found: int | None = len(first)
        elif None in first:
            found = None  # An unplaced detection could fall on either side of the count.
        else:
            found = sum(position <= common for position in first)
        scores[row["run_id"]] = {
            "common_requests": common,
            "defects_at_common_requests": found,
            "recall_at_common_requests": None if found is None else ratio(found, len(eligible)),
        }
    return scores


def recall_table(rows: list[dict[str, Any]]) -> str:
    """Markdown in which no recall figure appears without its request count."""

    def cell(metric: dict[str, float] | None, digits: int) -> str:
        if metric is None:
            return "unavailable"
        return f"{metric['mean']:.{digits}f} ± {metric['std']:.{digits}f}"

    lines = [
        "Mean ± sample standard deviation over seeds. The request budget is a ceiling, not the",
        "number sent. The common count is the smallest number of requests that any completed",
        "approach in the table sent in the same seed.",
        "",
        "| Approach | Seeds | Recall | Requests used | Range | Recall at common count | Common count |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for result in aggregate(rows):
        metrics = result["metrics"]
        used = [
            row["metrics"]["requests"]
            for row in rows
            if row["status"] == "completed" and row["approach"] == result["approach"]
        ]
        lines.append(
            f"| {result['approach']} | {result['trials']} | {cell(metrics.get('recall'), 3)} "
            f"| {cell(metrics['requests'], 0)} | {min(used)}–{max(used)} "
            f"| {cell(metrics.get('recall_at_common_requests'), 3)} "
            f"| {cell(metrics.get('common_requests'), 0)} |"
        )
    return "\n".join(lines) + "\n"


def review_counts(candidates: list[dict[str, Any]]) -> dict[str, int]:
    return {
        "false_positive_candidates": len(candidates),
        "reviewed_false_positives": sum(row["label"] == "false_positive" for row in candidates),
        "reviewed_spec_ambiguities": sum(row["label"] == "spec_ambiguity" for row in candidates),
        "pending_candidates": sum(row["label"] is None for row in candidates),
    }


def review_run(directory: Path, labels_path: Path) -> None:
    metadata = read_json(directory / "env.json")
    original_summary = read_json(directory / "summary.json")
    trials = read_jsonl(directory / "trials.jsonl")
    candidates_path = directory / "false_positive_candidates.jsonl"
    candidates = read_jsonl(candidates_path) if candidates_path.exists() else []
    candidate_keys = {(row["run_id"], row["group_id"]) for row in candidates}
    labels = {}
    for row in read_jsonl(labels_path):
        key = row.get("run_id"), row.get("group_id")
        label = row.get("label")
        if (
            not all(isinstance(value, str) for value in key)
            or key not in candidate_keys
            or key in labels
            or (label is not None and (not isinstance(label, str) or label not in REVIEW_LABELS))
        ):
            raise ValueError(f"Invalid, unknown or duplicate candidate label: {row!r}")
        labels[key] = label

    by_run = defaultdict(list)
    for candidate in candidates:
        candidate["label"] = labels.get((candidate["run_id"], candidate["group_id"]))
        by_run[candidate["run_id"]].append(candidate)
    for trial in trials:
        if "false_positive_candidates" in trial["metrics"]:
            trial["metrics"].update(review_counts(by_run[trial["run_id"]]))
    write_jsonl(directory / "reviewed_candidates.jsonl", candidates)
    write_jsonl(directory / "reviewed_trials.jsonl", trials)
    write_json(
        directory / "reviewed_summary.json",
        {
            "dataset": metadata["dataset"],
            "suite": metadata["suite"],
            "complete": original_summary["complete"],
            "publishable": original_summary.get("publishable", False),
            "results": aggregate(trials),
        },
    )


def size_reduction(original: Any, minimized: Any) -> dict[str, float | None]:
    if not isinstance(original, dict) or not isinstance(minimized, dict):
        return dict.fromkeys(SIZE_KEYS)
    return {
        key: 100 * (original[key] - minimized[key]) / original[key] if original[key] else None
        for key in SIZE_KEYS
    }


def regression_signals(report: dict[str, Any]) -> set[tuple[str, str]]:
    return {(kind, change["operation_id"]) for kind in REGRESSION_KINDS for change in report[kind]}


def confusion(expected: set[Any], observed: set[Any]) -> dict[str, int]:
    return {
        "tp": len(expected & observed),
        "fn": len(expected - observed),
        "fp": len(observed - expected),
    }


def raw_scalar_changes(
    baseline: list[dict[str, Any]], current: list[dict[str, Any]], operation: str
) -> int:
    def bodies(cases: list[dict[str, Any]]) -> list[Any]:
        return [
            case["response"]["body"]
            for case in cases
            if case["operation_id"] == operation and case.get("response")
        ]

    return sum(
        before != after for before, after in zip(bodies(baseline), bodies(current), strict=True)
    )


def aggregate(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    groups: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        if row["status"] == "completed":
            groups[row["dataset"], row["approach"]].append(row)
    output = []
    for (dataset, approach), trials in sorted(groups.items()):
        scalars = defaultdict(list)
        for trial in trials:
            for key, value in trial["metrics"].items():
                if type(value) in (int, float):
                    scalars[key].append(value)
        output.append(
            {
                "dataset": dataset,
                "approach": approach,
                "trials": len(trials),
                "metrics": {
                    key: {
                        "n": len(values),
                        "mean": mean(values),
                        "std": stdev(values) if len(values) > 1 else 0.0,
                    }
                    for key, values in sorted(scalars.items())
                },
            }
        )
    return output
