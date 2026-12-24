"""Summarize request timings using linearly interpolated quantiles."""

from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from statistics import fmean, median

from pydantic import BaseModel, ConfigDict, NonNegativeFloat

from api_sentinel.contracts import Operation
from api_sentinel.contracts.config import RunConfig
from api_sentinel.contracts.results import (
    CaseRecord,
    Failure,
    OperationPerf,
    PerfSummary,
    PhaseSummary,
)
from api_sentinel.security.targets import selected

from .classify import RULES, Finding
from .grouping import failure_record


class PerformanceThresholds(BaseModel):
    model_config = ConfigDict(hide_input_in_errors=True, allow_inf_nan=False)
    p95_ms: dict[str, NonNegativeFloat] = {}


def thresholds(config: RunConfig) -> PerformanceThresholds:
    return PerformanceThresholds.model_validate(config.strategies.performance.options)


def validate_keys(config: RunConfig, operations: list[Operation]) -> None:
    limits = thresholds(config).p95_ms
    seen = set()
    for key in limits:
        matches = [
            op.operation_id
            for op in operations
            if op.method in {"GET", "HEAD", "OPTIONS"}
            and key in (op.operation_id, f"{op.method} {op.path}")
            and selected(config, op.operation_id, op.method, op.path, op.tags)
        ]
        if len(matches) != 1 or matches[0] in seen:
            raise ValueError("Unknown, excluded or duplicate performance threshold")
        seen.add(matches[0])


@dataclass(frozen=True)
class Sample:
    operation_id: str
    elapsed_ms: float
    ok: bool
    timeout: bool


def sample(case: CaseRecord) -> Sample:
    return Sample(
        operation_id=case.operation_id,
        elapsed_ms=case.elapsed_ms,
        ok=case.response is not None
        and case.response.status < 500
        and all(check.result != "fail" for check in case.checks),
        timeout=timed_out(case),
    )


def timed_out(case: CaseRecord) -> bool:
    """The transport records a timeout as the message of an environment check."""
    return case.response is None and any(
        check.name == "timeout" or (check.name == "environment" and check.message == "timeout")
        for check in case.checks
    )


def cut_short(case: CaseRecord, config: RunConfig) -> bool:
    """Whether the run's own time limit ended this request before its timeout."""
    return timed_out(case) and case.elapsed_ms < 950 * config.limits.request_timeout_s


def usable(case: CaseRecord) -> bool:
    """Whether the latency belongs to the API and not to a timeout, a lost link or throttling."""
    return case.response is not None and not any(
        check.name == "environment" and check.result == "fail" for check in case.checks
    )


def percentile(values: list[float], fraction: float) -> float:
    rank = (len(values) - 1) * fraction
    index = int(rank)
    return values[index] + (rank - index) * (
        values[min(index + 1, len(values) - 1)] - values[index]
    )


def phase_summary(payload: Mapping[str, object]) -> PhaseSummary:
    """Read a phase_done event. Unknown payload keys stay in the event only."""
    return PhaseSummary.model_validate(
        {key: value for key, value in payload.items() if key in PhaseSummary.model_fields}
    )


def performance_seconds(phases: Iterable[PhaseSummary]) -> float | None:
    return next((p.duration_seconds for p in phases if p.phase == "performance"), None)


def measured_counts(cases: Iterable[CaseRecord]) -> dict[str, int]:
    return Counter(case.operation_id for case in cases if case.phase == "performance")


def summarize(
    run_id: str,
    samples: list[Sample],
    duration_s: float | None = None,
    measured: Mapping[str, int] | None = None,
) -> PerfSummary:
    """Latency covers every sample. Throughput covers only the performance phase."""
    by_operation: dict[str, list[Sample]] = defaultdict(list)
    for item in samples:
        by_operation[item.operation_id].append(item)
    operations = []
    for operation_id, group in sorted(by_operation.items()):
        values = sorted(item.elapsed_ms for item in group)
        n = len(values)
        operations.append(
            OperationPerf(
                operation_id=operation_id,
                n=n,
                min_ms=values[0],
                max_ms=values[-1],
                mean_ms=fmean(values),
                median_ms=median(values),
                p95_ms=percentile(values, 0.95),
                p99_ms=percentile(values, 0.99) if n >= 100 else None,
                error_rate=sum(not item.ok for item in group) / n,
                timeout_rate=sum(item.timeout for item in group) / n,
                requests_per_second=measured[operation_id] / duration_s
                if duration_s and measured and measured.get(operation_id)
                else None,
            )
        )
    return PerfSummary(run_id=run_id, operations=operations)


def threshold_violations(summary: PerfSummary, p95_ms: dict[str, float]) -> list[OperationPerf]:
    return [
        operation
        for operation in summary.operations
        if operation.operation_id in p95_ms and operation.p95_ms > p95_ms[operation.operation_id]
    ]


def threshold_failures(run_id: str, config: RunConfig, cases: list[CaseRecord]) -> list[Failure]:
    limits = thresholds(config).p95_ms
    if not config.strategies.performance.enabled or not limits:
        return []
    samples = [case for case in cases if case.phase == "performance" and usable(case)]
    for case in samples:
        alias = f"{case.request.method} {case.request.path_template}"
        if alias in limits:
            limits[case.operation_id] = limits[alias]
    measured = summarize(run_id, [sample(case) for case in samples])
    failures = []
    name = "performance_regression"
    rule = RULES[name]
    for violation in threshold_violations(measured, limits):
        operation = violation.operation_id
        threshold = limits[operation]
        representative = max(
            (case for case in samples if case.operation_id == operation),
            key=lambda case: (case.elapsed_ms, case.id),
        )
        finding = Finding(
            rule.category,
            rule.classification,
            f"p95 latency {violation.p95_ms:.2f} ms exceeded the {threshold:.2f} ms threshold "
            f"across {violation.n} performance samples.",
        )
        failure = failure_record(representative, finding, name, config.seed)
        failures.append(
            failure.model_copy(
                update={
                    "minimization": "not_applicable",
                    "minimization_reason": "a latency threshold over many requests, not one request",
                }
            )
        )
    return failures


# With more than this share of samples missing, the 95th percentile could be one of them.
LOST_SHARE = 0.05


def unevaluated_thresholds(config: RunConfig, cases: list[CaseRecord]) -> list[str]:
    """Why each requested threshold that was not exceeded cannot count as met."""
    if not config.strategies.performance.enabled:
        return []
    gaps = []
    for key, limit in thresholds(config).p95_ms.items():
        samples = [
            case
            for case in cases
            if case.phase == "performance"
            and key in (case.operation_id, f"{case.request.method} {case.request.path_template}")
            and not cut_short(case, config)
        ]
        measured = sorted(case.elapsed_ms for case in samples if usable(case))
        lost = len(samples) - len(measured)
        if not measured:
            reason = "no usable samples"
        elif lost / len(samples) > LOST_SHARE and percentile(measured, 0.95) <= limit:
            reason = f"{lost} of {len(samples)} samples were lost to environment errors"
        else:
            continue
        gaps.append(f"Performance threshold not evaluated for {key}: {reason}")
    return gaps
