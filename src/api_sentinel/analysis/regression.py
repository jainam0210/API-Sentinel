"""Compare stored observations and matched replay results."""

import json
import math
import random
import re
from collections import Counter, defaultdict, deque
from collections.abc import Iterable, Sequence
from statistics import median
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, JsonValue

from api_sentinel.contracts.config import RunConfig
from api_sentinel.contracts.results import (
    CaseRecord,
    Change,
    Comparison,
    Evidence,
    Failure,
    RegressionReport,
)

from .classify import RULES, TRANSPORT, Finding, temporary_response
from .fingerprint import violation


class RegressionOptions(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True, allow_inf_nan=False)
    corpus_per_op: int = Field(default=25, ge=0)
    relative_latency_threshold: float = Field(default=0.25, ge=0)


def options(config: RunConfig) -> RegressionOptions:
    return RegressionOptions.model_validate(
        config.strategies.positive.options.get("regression", {})
    )


def failed(case: CaseRecord) -> bool:
    return any(check.result == "fail" for check in case.checks)


def corpus(
    cases: Iterable[CaseRecord],
    seed: int,
    *,
    corpus_per_op: int = 25,
    failing_ids: Iterable[str] = (),
    include_sequences: bool = False,
) -> list[CaseRecord]:
    protected = set(failing_ids)
    random_source = random.Random(seed)
    cases = list(cases)
    selected = []
    passing: dict[str, list[CaseRecord]] = defaultdict(list)

    # Repeats of one request are told apart by when they were sent. IDs are random, so
    # ordering by them would keep a different repeat, and reply, on every identical run.
    def order(item: CaseRecord) -> tuple[str, str, float, str]:
        sent = item.timestamp.timestamp() if item.timestamp else 0.0
        return item.operation_id, request_key(item), sent, item.id

    for case in sorted(cases, key=order):
        if failed(case) or case.id in protected:
            selected.append(case)
        else:
            passing[case.operation_id].append(case)
    for group in passing.values():
        selected.extend(random_source.sample(group, min(len(group), corpus_per_op)))
    if include_sequences:
        picked = {item.id for item in selected}
        sequences = {item.sequence_id for item in selected if item.sequence_id is not None}
        selected = [item for item in cases if item.id in picked or item.sequence_id in sequences]
    return selected


def request_key(case: CaseRecord) -> str:
    return json.dumps(
        [case.operation_id, case.step_index, case.request.model_dump(mode="json")],
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )


def pointer(parts: tuple[str, ...]) -> str:
    return "".join("/" + part.replace("~", "~0").replace("/", "~1") for part in parts)


_JSONPATH = re.compile(r"\.([A-Za-z_][\w-]*|\*)|\[(\d+|\*)\]|\[['\"]([^'\"]+)['\"]\]")


def path_parts(path: str) -> tuple[str, ...]:
    if path.startswith("/"):
        return tuple(part.replace("~1", "/").replace("~0", "~") for part in path[1:].split("/"))
    if not path.startswith("$"):
        raise ValueError("Expected a JSONPath or JSON pointer")
    parts = []
    end = 1
    for match in _JSONPATH.finditer(path, end):
        if match.start() != end:
            raise ValueError("Unsupported volatile JSONPath")
        parts.append(next(group for group in match.groups() if group is not None))
        end = match.end()
    if end != len(path):
        raise ValueError("Unsupported volatile JSONPath")
    return tuple(parts)


type Path = tuple[str, ...]
_HEURISTIC = re.compile(
    r"^(?:timestamp|created_?at|updated_?at|uuid|id|request[-_]?id|trace[-_]?id|(?:.*[-_])?token)$",
    re.IGNORECASE,
)
_UUID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", re.IGNORECASE)
_DATE_TIME = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})")


def leaves(value: JsonValue, path: Path = ()) -> dict[Path, str]:
    if isinstance(value, dict) and value:
        return {
            p: leaf
            for key, child in value.items()
            for p, leaf in leaves(child, (*path, key)).items()
        }
    if isinstance(value, list) and value:
        return {
            p: leaf
            for i, child in enumerate(value)
            for p, leaf in leaves(child, (*path, str(i))).items()
        }
    return {path: json.dumps(value, sort_keys=True)}


def body(case: CaseRecord) -> JsonValue:
    if case.response is None or case.response.body_truncated:
        return None
    value = case.response.body
    media = (case.response.content_type or "").split(";", 1)[0].strip().lower()
    if isinstance(value, str) and (media == "application/json" or media.endswith("+json")):
        try:
            decoded: JsonValue = json.loads(value)
        except (ValueError, RecursionError):
            return value
        return decoded
    return value


def volatile_paths(
    first: CaseRecord,
    second: CaseRecord,
    configured: Iterable[str] = (),
) -> dict[str, str]:
    result = {pointer(path_parts(path)): "configured" for path in configured}
    if any(
        case.response is None
        or case.response.body_truncated
        or case.response.status >= 500
        or case.kind == "negative"
        or failed(case)
        or environment_case(case)
        for case in (first, second)
    ):
        return result
    left, right = leaves(body(first)), leaves(body(second))
    for path in sorted(left.keys() | right.keys()):
        location = pointer(path)
        if location in result:
            continue
        sample = (left.get(path) or right.get(path) or "").strip('"')
        if (
            (path and _HEURISTIC.fullmatch(path[-1]))
            or _UUID.fullmatch(sample)
            or _DATE_TIME.fullmatch(sample)
        ):
            result[location] = "heuristic"
        elif left.get(path) != right.get(path):
            result[location] = "detected"
    return result


def skeleton(value: JsonValue) -> JsonValue:
    if isinstance(value, dict):
        return {key: skeleton(child) for key, child in sorted(value.items())}
    if isinstance(value, list):
        return [skeleton(child) for child in value]
    return {type(None): "null", bool: "boolean", int: "integer", float: "number", str: "string"}[
        type(value)
    ]


def signature(case: CaseRecord) -> dict[str, JsonValue]:
    response = case.response
    return {
        "status": response.status if response else None,
        "content_type": (response.content_type or "").partition(";")[0].strip().lower()
        if response
        else None,
        "body": skeleton(body(case)),
        "body_truncated": response.body_truncated if response else None,
        "checks": {check.name: check.result for check in case.checks},
    }


def field_diff(old: JsonValue, new: JsonValue, path: Path = ()) -> dict[str, JsonValue]:
    if isinstance(old, dict) and isinstance(new, dict):
        result: dict[str, JsonValue] = {}
        for key in sorted(old.keys() | new.keys()):
            child = (*path, key)
            if key not in old:
                result[pointer(child)] = {"added": new[key]}
            elif key not in new:
                result[pointer(child)] = {"removed": old[key]}
            else:
                result.update(field_diff(old[key], new[key], child))
        return result
    if isinstance(old, list) and isinstance(new, list):
        return field_diff(
            {str(i): value for i, value in enumerate(old)},
            {str(i): value for i, value in enumerate(new)},
            path,
        )
    return {pointer(path): {"old": old, "new": new}} if old != new else {}


def environment_case(case: CaseRecord) -> bool:
    return temporary_response(case) or any(
        check.name in TRANSPORT and check.result == "fail" for check in case.checks
    )


def scalar_changes(old: JsonValue, new: JsonValue, ignored: set[Path]) -> dict[str, JsonValue]:
    left, right = leaves(old), leaves(new)
    changes: dict[str, JsonValue] = {}
    for path in sorted(left.keys() & right.keys()):
        if left[path] == right[path] or any(
            len(pattern) <= len(path)
            and all(part == "*" or part == actual for part, actual in zip(pattern, path))
            for pattern in ignored
        ):
            continue
        before, after = json.loads(left[path]), json.loads(right[path])
        if type(before) is type(after) and not isinstance(before, (dict, list)):
            changes[pointer(("body", *path))] = {"old": before, "new": after}
    return changes


def mann_whitney(left: Sequence[float], right: Sequence[float]) -> float:
    """Two-sided normal approximation for n >= 20 with tie and continuity corrections."""
    n, m = len(left), len(right)
    counts = Counter([*left, *right])
    left_counts = Counter(left)
    rank_start, rank_sum, tie_sum = 1, 0.0, 0
    for value, count in sorted(counts.items()):
        rank_sum += left_counts[value] * (rank_start + (count - 1) / 2)
        rank_start += count
        tie_sum += count**3 - count
    total = n + m
    variance = n * m / 12 * (total + 1 - tie_sum / (total * (total - 1)))
    if variance <= 0:
        return 1.0
    u = rank_sum - n * (n + 1) / 2
    z = max(0.0, abs(u - n * m / 2) - 0.5) / math.sqrt(variance)
    return math.erfc(z / math.sqrt(2))


def evidence(case: CaseRecord) -> Evidence:
    response = case.response
    paths = (
        violation(check.name, check.message)[0] for check in case.checks if check.result == "fail"
    )
    return Evidence(
        case_id=case.id,
        status=response.status if response else None,
        content_type=response.content_type if response else None,
        schema_path=next((path for path in paths if path), None),
        elapsed_ms=case.elapsed_ms,
    )


def finding_for(old: CaseRecord, new: CaseRecord) -> Finding | None:
    """What the failing side failed, the current one first. Passing pairs have none."""
    for case in (new, old):
        for check in case.checks:
            if check.result == "fail":
                name = {"auth_enforcement": "ignored_auth"}.get(check.name, check.name)
                return RULES.get(
                    name,
                    Finding(
                        "invariant_violation",
                        "potential_implementation_defect",
                        "The response violated a configured invariant.",
                    ),
                )
    return None


def attach_failures(
    report: RegressionReport, baseline: Sequence[Failure], current: Sequence[Failure]
) -> RegressionReport:
    """Link each finding to the failures recorded for its two requests, where there are any."""
    before, after = [
        {
            case_id: failure
            for failure in reversed(failures)
            for case_id in (failure.original_case_id, failure.minimized_case_id)
            if case_id
        }
        for failures in (baseline, current)
    ]
    for changes in (
        report.newly_failing,
        report.resolved,
        report.persistent,
        report.behaviour_changed,
        report.status_changed,
    ):
        for index, change in enumerate(changes):
            if change.baseline is None or change.current is None:
                continue
            old = before.get(change.baseline.case_id or "")
            new = after.get(change.current.case_id or "")
            update: dict[str, object] = {
                "baseline": change.baseline.model_copy(
                    update={"failure_id": old.id if old else None}
                ),
                "current": change.current.model_copy(
                    update={"failure_id": new.id if new else None}
                ),
            }
            if shown := new or old:
                update.update(category=shown.category, explanation=shown.explanation)
            changes[index] = change.model_copy(update=update)
    return report


def compare(
    request: Comparison,
    baseline: Sequence[CaseRecord],
    current: Sequence[CaseRecord],
    *,
    ignore_volatile: Iterable[str] = (),
    baseline_replays: dict[str, tuple[CaseRecord, CaseRecord]] | None = None,
    relative_threshold: float = 0.25,
) -> RegressionReport:
    report = RegressionReport(
        **request.model_dump(),
        id=uuid4().hex,
        newly_failing=[],
        resolved=[],
        persistent=[],
        behaviour_changed=[],
        status_changed=[],
        latency_changed=[],
        insufficient_samples=[],
    )
    configured = tuple(ignore_volatile)
    baseline_replays = baseline_replays or {}
    matched: dict[str, deque[CaseRecord]] = defaultdict(deque)
    for case in current:
        matched[request_key(case)].append(case)
    for old in baseline:
        candidates = matched.get(request_key(old))
        if not candidates:
            continue
        new = candidates.popleft()
        finding = finding_for(old, new)
        change = Change(
            operation_id=old.operation_id,
            case_id=old.id,
            method=old.request.method,
            path=old.request.path_template,
            category=finding.category if finding else None,
            explanation=finding.explanation if finding else None,
            baseline=evidence(old),
            current=evidence(new),
        )
        if (
            old.response is None
            or new.response is None
            or environment_case(old)
            or environment_case(new)
        ):
            continue
        if failed(new):
            (report.persistent if failed(old) else report.newly_failing).append(change)
        elif failed(old):
            report.resolved.append(change)
        first, second = baseline_replays.get(old.id, (old, old))
        volatile = volatile_paths(first, second, configured)
        ignored = {path_parts(path) if path else () for path in volatile}
        old_sig, new_sig = signature(old), signature(new)
        if old_sig["status"] != new_sig["status"]:
            report.status_changed.append(
                change.model_copy(
                    update={
                        "fields": {"old": old_sig["status"], "new": new_sig["status"]},
                    }
                )
            )
        fields = field_diff(old_sig, new_sig)
        if not old.response.body_truncated and not new.response.body_truncated:
            fields.update(scalar_changes(body(old), body(new), ignored))
        if fields:
            report.behaviour_changed.append(change.model_copy(update={"fields": fields}))

    elapsed: list[dict[str, list[float]]] = [defaultdict(list), defaultdict(list)]
    for cases, side in zip((baseline, current), elapsed, strict=True):
        for case in cases:
            if case.response is not None and not environment_case(case):
                side[case.operation_id].append(case.elapsed_ms)
            else:
                side.setdefault(case.operation_id, [])
    for operation_id in sorted(elapsed[0].keys() | elapsed[1].keys()):
        left, right = [side.get(operation_id, []) for side in elapsed]
        if min(len(left), len(right)) < 20:
            report.insufficient_samples.append(operation_id)
            continue
        old_ms, new_ms = median(left), median(right)
        if new_ms > old_ms and new_ms >= old_ms * (1 + relative_threshold):
            p_value = mann_whitney(left, right)
            if p_value < 0.01:
                measured = next(c for c in current if c.operation_id == operation_id)
                report.latency_changed.append(
                    Change(
                        operation_id=operation_id,
                        case_id="",
                        method=measured.request.method,
                        path=measured.request.path_template,
                        fields={
                            "old_median_ms": old_ms,
                            "new_median_ms": new_ms,
                            "p_value": p_value,
                        },
                    )
                )
    return report
