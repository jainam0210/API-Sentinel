"""Report files and policy evaluation for CLI execution."""

import json
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any, cast

from pydantic import BaseModel

from api_sentinel.analysis.perf_stats import cut_short, unevaluated_thresholds
from api_sentinel.analysis.regression import (
    attach_failures,
    compare,
    comparison_lines,
    corpus,
    options,
)
from api_sentinel.contracts.results import (
    CaseRecord,
    Comparison,
    RegressionReport,
    Report,
    ResponseRecord,
)
from api_sentinel.reports.render import (
    EXTENSIONS,
    MEDIA,
    Format,
    actionable,
    canonical,
    report_export,
)
from api_sentinel.reports.reproduction import ReplayCase
from api_sentinel.reports.spec_location import SpecLocation
from api_sentinel.security.redact import clean_text, redact_record
from api_sentinel.store.capture import run_scope

# Answers that say when to come back, not how the operation behaves.
THROTTLED = frozenset({429, 503})
_STATUS_TOTALS = ("documented_status_hits", "documented_status_total")


class Archive(BaseModel):
    run_id: str
    cases: list[CaseRecord]


def artifact_json(data: Any) -> str:
    """Serialize a contract record, or a list of them, masking its untrusted values."""
    return canonical(redact_record(data))


def formats(value: list[str]) -> list[Format]:
    if not value or any(item not in MEDIA for item in value):
        raise ValueError("Unknown report format")
    return [cast(Format, item) for item in dict.fromkeys(value)]


POLICIES = ("server-error", "contract", "regression", "perf", "stateful", "invariant")
DEFAULT_FAIL_ON = ",".join(POLICIES)
# Policies that fail a run on a failure category, whatever its classification.
CATEGORY_POLICIES = {
    "unexpected_server_error": "server-error",
    "performance_regression": "perf",
    "stateful_inconsistency": "stateful",
    "invariant_violation": "invariant",
}


def policy_tokens(tokens: list[str]) -> set[str]:
    policies = set(tokens)
    if policies - set(POLICIES):
        raise ValueError("Unknown run failure policy")
    return policies


def read_report(path: Path) -> Report:
    data = json.loads(path.read_bytes())
    if not isinstance(data, dict):
        raise TypeError("Expected a run report")
    for key in ("regression", "comparisons", "spec_diffs"):
        data.pop(key, None)
    # The rendered coverage totals are derived from these existing contract fields.
    coverage = data.get("coverage")
    if isinstance(coverage, dict):
        entries = coverage.get("operations")
        for entry in [coverage, *(entries if isinstance(entries, list) else [])]:
            if isinstance(entry, dict):
                for key in _STATUS_TOTALS:
                    entry.pop(key, None)
    return Report.model_validate(data)


def compare_archive(
    baseline: Path,
    current: Report,
    cases: list[CaseRecord],
) -> RegressionReport:
    old, baseline_cases = load_archive(baseline)
    result = compare(
        Comparison(
            project_id=current.run.config.project_id, run_a=old.run.id, run_b=current.run.id
        ),
        baseline_cases,
        cases,
        ignore_volatile=old.run.config.checks.ignore_volatile,
        relative_threshold=options(current.run.config).relative_latency_threshold,
    )
    return attach_failures(result, old.failures, current.failures)


def load_archive(path: Path) -> tuple[Report, list[CaseRecord]]:
    report = read_report(path)
    archive = Archive.model_validate_json(path.with_suffix(".corpus.json").read_bytes())
    if report.run.id != archive.run_id:
        raise ValueError("Replay corpus belongs to a different run")
    return report, archive.cases


def write_reports(
    destination: Path,
    report: Report,
    cases: list[CaseRecord],
    requested: list[Format],
    examples: list[ReplayCase],
    comparison: RegressionReport | None = None,
    spec: SpecLocation | None = None,
) -> dict[str, str]:
    files: dict[str, str] = {}
    destination.mkdir(parents=True, exist_ok=True)
    for fmt in requested:
        path = destination / f"run.{EXTENSIONS.get(fmt, fmt)}"
        export = report_export(
            report, fmt, cases=examples, comparisons=[comparison] if comparison else (), spec=spec
        )
        path.write_text(export.content, encoding="utf-8")
        files[fmt] = str(path.resolve())
    if "json" in requested:
        selected = corpus(
            cases,
            report.run.config.seed,
            corpus_per_op=options(report.run.config).corpus_per_op,
            include_sequences=True,
            failing_ids=(
                case_id
                for item in report.failures
                for case_id in (item.original_case_id, item.minimized_case_id)
                if case_id
            ),
        )
        archive = Archive(run_id=report.run.id, cases=selected)
        with run_scope(report.run.config.auth):
            (destination / "run.corpus.json").write_text(artifact_json(archive), encoding="utf-8")
    return files


def request_name(case: CaseRecord) -> str:
    """The operation and case ID only. Captured values stay in the reports."""
    return f"{case.request.method} {case.request.path_template} (case {case.id})"


def outages(report: Report, cases: list[CaseRecord]) -> list[str]:
    """Where the target stopped answering, never answered or only throttled.

    Each makes the run incomplete (D-log-74).
    """
    sent = [case for case in cases if not cut_short(case, report.run.config)]
    if all(case.timestamp for case in sent):
        sent.sort(key=lambda case: cast(datetime, case.timestamp))
    found = []
    last = next((i for i in reversed(range(len(sent))) if sent[i].response), None)
    if last is not None and (lost := sent[last + 1 :]):
        reply = cast(ResponseRecord, sent[last].response)
        found.append(
            f"The target stopped answering: {len(lost)} final request(s) got no response. "
            f"Last request sent before the outage: {request_name(sent[last])}, "
            f"answered {reply.status}. First without an answer: {request_name(lost[0])}"
        )
    by_operation: dict[str, list[CaseRecord]] = {}
    for case in sent:
        by_operation.setdefault(case.operation_id, []).append(case)
    throttled = []
    for name, rows in sorted(by_operation.items()):
        request = rows[0].request
        statuses = [case.response.status for case in rows if case.response]
        if statuses and THROTTLED.issuperset(statuses):
            missing = len(rows) - len(statuses)
            throttled.append(
                f"{name} ({request.method} {request.path_template}, {len(rows)} request(s)"
                + (f", {missing} without a response)" if missing else ")")
            )
        if not statuses:
            found.append(
                f"No answer from {name} ({request.method} {request.path_template}): "
                f"{len(rows)} request(s) got no response"
            )
    if throttled:
        found.append(
            f"The target throttled every request (429 or 503) to {len(throttled)} of "
            f"{len(by_operation)} operation(s): {', '.join(throttled)}"
        )
    return found


def exit_code(
    report: Report,
    cases: list[CaseRecord],
    policies: set[str],
    compared: RegressionReport | None,
) -> int:
    if report.run.status in {"error", "interrupted"}:
        return 4
    if outages(report, cases):
        return 3
    if cases and not any(case.response for case in cases):
        return 3  # Also when the run's own time limit cut every request short.
    for failure in report.failures:
        if not actionable(failure):
            continue
        if CATEGORY_POLICIES.get(failure.category) in policies:
            return 1
        if failure.classification == "confirmed_contract_violation" and "contract" in policies:
            return 1
    if (
        compared is not None
        and "regression" in policies
        and (compared.newly_failing or compared.status_changed or compared.behaviour_changed)
    ):
        return 1
    if compared is not None and "perf" in policies and compared.latency_changed:
        return 1
    if "perf" in policies and unevaluated_thresholds(report.run.config, cases):
        return 3
    return 0


def incomplete(report: Report, cases: list[CaseRecord]) -> list[str]:
    """Every reason this run cannot vouch for the target, whatever its policies say."""
    return outages(report, cases) + unevaluated_thresholds(report.run.config, cases)


def run_json(report: Report, comparison: RegressionReport | None) -> str:
    data: dict[str, Any] = json.loads(report_export(report, "json").content)
    if comparison is not None:
        with run_scope(report.run.config.auth):
            data["regression"] = redact_record(comparison)
    return canonical(data)


def comparison_text(comparison: RegressionReport) -> str:
    """The short default result of a comparison. The JSON holds the detail."""
    lines = [
        f"Baseline {comparison.run_a}, current {comparison.run_b} ({comparison.kind})",
        *map(clean_text, comparison_lines(comparison)),
        "Every change and ignored path: add --json",
    ]
    return "\n".join(lines) + "\n"


def summary(
    report: Report,
    cases: list[CaseRecord],
    skipped: list[str],
    files: list[str],
    comparison: RegressionReport | None,
) -> str:
    """The short default result of a run. The reports hold the detail."""
    run = report.run
    failed = sum(any(check.result == "fail" for check in case.checks) for case in cases)
    lines = [
        f"Run {run.id}: {run.status}",
        *([f"Reason: {clean_text(run.reason)}"] if run.reason else []),
        f"Cases: {run.cases} sent, {failed} with a failed check",
        *map(clean_text, incomplete(report, cases)),
    ]
    if categories := Counter(failure.category for failure in report.failures):
        lines.append("Failures by category:")
        lines.extend(f"  {name}: {count}" for name, count in sorted(categories.items()))
    lines.append(f"{run.unique_groups} unique failure groups ({run.failures} observations)")
    lines.extend(
        f"Stopped early in {phase.phase}: {clean_text(phase.stopped)}"
        + (f". Not run: {clean_text(phase.skipped_reason)}" if phase.skipped_reason else "")
        for phase in report.phases
        if phase.stopped
    )
    lines.extend(
        f"  {clean_text(item.operation_id)}: {item.n} requests, "
        f"median {item.median_ms:.0f} ms, p95 {item.p95_ms:.0f} ms"
        for item in report.performance.operations
        if item.requests_per_second is not None
    )
    if skipped:
        lines.append("Not tested:")
        lines.extend(f"  {clean_text(line)}" for line in skipped)
    if comparison is not None:
        lines.extend(map(clean_text, comparison_lines(comparison)))
    if files:
        lines.append("Reports:")
        lines.extend(f"  {clean_text(path)}" for path in files)
    else:
        lines.append("Full report: add --json, or --report-dir DIR")
    return "\n".join(lines) + "\n"
