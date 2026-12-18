"""Synthetic, deterministic responses for the contracts-v1 server."""

from datetime import UTC, datetime

from api_sentinel.contracts import api as a
from api_sentinel.contracts import config as c
from api_sentinel.contracts import results as r

now = datetime(2026, 1, 1, tzinfo=UTC)
project = a.Project(id="p", name="Bookstore", created_at=now)
spec = a.Specification(id="s", project_id="p", name="Catalog")
version = a.SpecVersion(
    id="v",
    spec_id="s",
    label="v1",
    sha256="a" * 64,
    source_kind="file",
    source_ref="catalog.yaml",
    openapi_version="3.1.0",
    imported_at=now,
)
operation = a.Operation(
    operation_id="books",
    method="GET",
    path="/books",
    tags=["Catalog"],
    summary="List books",
    parameters=[],
    request={},
    responses={"200": {"description": "Available books"}},
    security=[],
    links={},
    unsupported=[],
    coverage=1,
    failure_count=1,
)
target = a.SavedTarget(
    id="t",
    project_id="p",
    name="Local",
    base_url="http://127.0.0.1:8000",
    authorized_at=now,
    authorized_by="fixture",
    env_kind="local",
)
config = c.RunConfig(
    project_id="p",
    spec_version_id="v",
    target=c.Target.model_validate(target.model_dump(exclude={"id", "project_id"})),
    seed=42,
)
saved = a.SavedConfig(id="cfg", name="Quick check", config=config)
run = r.RunSummary(
    id="r",
    config=config,
    spec_sha256=version.sha256,
    environment={"python": "3.12"},
    status="completed",
    started_at=now,
    finished_at=now,
    cases=1,
    failures=1,
    unique_groups=1,
)
case = r.CaseRecord(
    id="c",
    run_id="r",
    operation_id="books",
    phase="positive",
    kind="positive",
    request=r.RequestRecord(method="GET", path_template="/books"),
    response=r.ResponseRecord(status=500, size=0),
    elapsed_ms=10,
    checks=[r.CheckResult(name="not_a_server_error", result="fail", message="HTTP 500")],
)
failure = r.Failure(
    id="f",
    run_id="r",
    group_id="g",
    category="unexpected_server_error",
    classification="potential_implementation_defect",
    explanation="A valid request returned HTTP 500.",
    check_name="not_a_server_error",
    operation_id="books",
    original_case_id="c",
    minimized_case_id=None,
    minimization="not_applicable",
    reproducibility="deterministic",
    seed=42,
    fingerprint="b" * 40,
)
group = r.FailureGroup(
    id="g",
    project_id="p",
    fingerprint=failure.fingerprint,
    first_seen_run="r",
    last_seen_run="r",
    occurrences=1,
    representative_failure_id="f",
    status="open",
)
coverage = r.CoverageReport(
    run_id="r",
    operations_tested=1,
    operations_total=1,
    operations=[
        r.OperationCoverage(
            operation_id="books",
            positive=1,
            negative=0,
            parameters_exercised=[],
            documented_statuses=["200"],
            observed_statuses=[500],
            links_exercised=[],
        )
    ],
)
perf = r.PerfSummary(
    run_id="r",
    operations=[
        r.OperationPerf(
            operation_id="books",
            n=1,
            min_ms=10,
            max_ms=10,
            mean_ms=10,
            median_ms=10,
            p95_ms=10,
            p99_ms=None,
            error_rate=1,
            timeout_rate=0,
            requests_per_second=1,
        )
    ],
)
comparison = r.RegressionReport(
    id="cmp",
    project_id="p",
    run_a="base",
    run_b="r",
    newly_failing=[r.Change(operation_id="books", case_id="c")],
    resolved=[],
    persistent=[],
    behaviour_changed=[],
    status_changed=[],
    latency_changed=[],
    insufficient_samples=["books"],
)
diff = r.SpecDiffReport(
    id="d",
    project_id="p",
    old_version_id="v",
    new_version_id="v2",
    oasdiff_version="1.46.0",
    changes=[
        r.SpecChange(
            operation_id="books",
            severity="breaking",
            direction="both",
            explanation="The operation was removed.",
            old="/books",
            new=None,
        )
    ],
)
settings = a.Settings()
events = [
    r.Event(run_id="r", seq=i, ts=now, type=t, payload={})
    for i, t in enumerate(("run_started", "progress", "failure", "run_done"), 1)
]
report = r.Report(
    run=run,
    failures=[failure],
    groups=[group],
    coverage=coverage,
    performance=perf,
    limitations=["Mock data"],
)
exports = {
    k: a.Export(format=k, media_type=m, content=b)
    for k, m, b in [
        ("json", "application/json", report.model_dump_json()),
        ("md", "text/markdown", "# Mock report"),
        ("html", "text/html", "<p>Mock report</p>"),
        ("junit", "application/xml", "<testsuite/>"),
        ("sarif", "application/sarif+json", '{"version":"2.1.0","runs":[]}'),
        ("csv", "text/csv", "operation,elapsed_ms\nbooks,10"),
        ("curl", "text/plain", "curl http://127.0.0.1:8000/books"),
        ("pytest", "text/x-python", "# Mock replay fixture"),
    ]
}
failure_exports = {
    **exports,
    "json": a.Export(format="json", media_type="application/json", content=case.model_dump_json()),
}
cancelled = run.model_copy(update={"status": "cancelled"})
