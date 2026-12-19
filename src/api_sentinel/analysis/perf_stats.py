"""Summarize request timings using linearly interpolated quantiles."""

from collections import defaultdict
from dataclasses import dataclass
from statistics import fmean, median

from api_sentinel.contracts.results import CaseRecord, OperationPerf, PerfSummary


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
        timeout=case.response is None and any(check.name == "timeout" for check in case.checks),
    )


def percentile(values: list[float], fraction: float) -> float:
    rank = (len(values) - 1) * fraction
    index = int(rank)
    return values[index] + (rank - index) * (
        values[min(index + 1, len(values) - 1)] - values[index]
    )


def summarize(run_id: str, samples: list[Sample], duration_s: float) -> PerfSummary:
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
                requests_per_second=n / duration_s if duration_s > 0 else 0,
            )
        )
    return PerfSummary(run_id=run_id, operations=operations)


def threshold_violations(summary: PerfSummary, p95_ms: dict[str, float]) -> list[OperationPerf]:
    return [
        operation
        for operation in summary.operations
        if operation.operation_id in p95_ms and operation.p95_ms > p95_ms[operation.operation_id]
    ]
