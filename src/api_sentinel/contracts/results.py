from typing import Annotated, Any, Literal, Self

from pydantic import AwareDatetime, Field, JsonValue, field_validator, model_validator

from api_sentinel.security.redact import SPECIFICATION

from .config import Contract, RunConfig, full_url

Data = dict[str, JsonValue]


class SizeMetrics(Contract):
    json_bytes: int
    nodes: int
    string_length: int


class RequestSize(Contract):
    """Size of what a request carried, by part. Secret values and cookies are not counted."""

    path: SizeMetrics
    query: SizeMetrics
    headers: SizeMetrics
    body: SizeMetrics | Literal["unavailable"]
    total: SizeMetrics | Literal["unavailable"]


class RequestRecord(Contract):
    body_size: SizeMetrics | Literal["unavailable"] | None = None
    size: RequestSize | None = None
    method: str
    path_template: str
    path: Data = Field(default_factory=dict)
    query: Data = Field(default_factory=dict)
    headers: dict[str, str] = Field(default_factory=dict)
    cookies: dict[str, str] = Field(default_factory=dict)
    body: JsonValue = None
    body_encoding: Literal["text", "base64"] | None = Field(
        default=None,
        description="How to read a body that is not the JSON value or plain text sent. text: the "
        "exact characters, which are not valid JSON. base64: the exact bytes, which are not "
        "UTF-8 or include a NUL.",
    )
    body_truncated: bool = False
    content_type: str | None = None


class ResponseRecord(Contract):
    status: int
    headers: dict[str, str] = Field(default_factory=dict)
    body: JsonValue = None
    body_truncated: bool = False
    size: int
    content_type: str | None = None


class DynamicKeys(Contract):
    """An object in the response body that the schema describes as a map."""

    path: str = Field(description="JSON pointer to the object. * stands for an index or a key.")
    declared: list[str] = Field(
        default_factory=list, description="The keys that are property names. Others are data."
    )


class CheckResult(Contract):
    """One check outcome. A schema check that found several violations has one result for each."""

    name: str
    result: Literal["pass", "fail", "skip"]
    message: str = ""
    dynamic_keys: list[DynamicKeys] = Field(
        default_factory=list, description="Set by the response schema check only."
    )


class CaseRecord(Contract):
    id: str
    run_id: str
    operation_id: str
    phase: Literal[
        "examples", "positive", "negative", "boundary", "stateful", "performance", "user", "replay"
    ]
    kind: Literal["positive", "negative", "boundary", "stateful", "user", "performance", "replay"]
    request: RequestRecord
    response: ResponseRecord | None
    elapsed_ms: float = Field(ge=0)
    checks: list[CheckResult]
    sequence_id: str | None = None
    step_index: int | None = None
    timestamp: AwareDatetime | None = Field(default=None, description="When the request was sent.")


Category = Literal[
    "unexpected_server_error",
    "response_schema_violation",
    "undocumented_status",
    "undocumented_content_type",
    "invalid_input_accepted",
    "valid_input_rejected",
    "auth_enforcement",
    "stateful_inconsistency",
    "invariant_violation",
    "timeout",
    "connection_error",
    "performance_regression",
    "spec_error",
    "environment_error",
]
Classification = Literal[
    "confirmed_contract_violation",
    "potential_implementation_defect",
    "spec_ambiguity",
    "unsupported_validation",
    "environment",
]


class Failure(Contract):
    id: str
    run_id: str
    group_id: str
    category: Category
    classification: Classification
    explanation: str
    check_name: str
    operation_id: str
    original_case_id: str
    minimized_case_id: str | None
    minimization: Literal["succeeded", "not_applicable", "failed", "not_attempted"]
    reproducibility: Literal["deterministic", "flaky", "not_reproduced", "not_attempted"]
    seed: int
    fingerprint: str
    timestamp: AwareDatetime | None = Field(
        default=None, description="When the original failing request was sent."
    )
    minimization_reason: str | None = Field(
        default=None, description="Why the case was or was not minimised."
    )


class FailureGroup(Contract):
    id: str
    project_id: str
    fingerprint: str
    first_seen_run: str
    last_seen_run: str
    occurrences: int
    representative_failure_id: str
    status: Literal["open", "resolved"]
    # Read from the representative failure, so a list needs no further requests.
    operation_id: str | None = None
    method: str | None = None
    path: str | None = None
    category: Category | None = None
    classification: Classification | None = None
    summary: str | None = Field(default=None, description="One line about the failure.")
    first_seen: AwareDatetime | None = Field(
        default=None, description="When the first run that saw this group started."
    )
    occurrences_in_run: int | None = Field(
        default=None, description="Observations in the run asked about, null without one."
    )


EVENT_SCHEMA: dict[str, Any] = {
    "properties": {
        **{
            key: {"type": "integer", "minimum": 0}
            for key in (
                "cases",
                "passed",
                "failures",
                "unique_groups",
                "requests",
                "total_cases",
            )
        },
        **{
            key: {"type": "string"}
            for key in (
                "operation_id",
                "phase",
                "failure_id",
                "message",
                "case_id",
                "status",
                "warning",
                "reason",
            )
        },
        "elapsed_seconds": {"type": "number", "minimum": 0},
        "allow_unsafe_production": {"type": "boolean"},
    }
}


class Event(Contract):
    run_id: str
    seq: int
    ts: AwareDatetime
    type: Literal[
        "run_started",
        "phase_started",
        "case_done",
        "failure",
        "progress",
        "phase_done",
        "run_done",
        "run_cancelled",
        "run_error",
    ]
    payload: Data = Field(json_schema_extra=EVENT_SCHEMA)

    @field_validator("payload")
    @classmethod
    def check_payload(cls, payload: Data) -> Data:
        for name, value in payload.items():
            spec = EVENT_SCHEMA["properties"].get(name)
            if not spec:
                continue
            kind = spec["type"]
            if (
                (kind == "string" and not isinstance(value, str))
                or (kind == "boolean" and not isinstance(value, bool))
                or (kind == "integer" and (type(value) is not int or value < 0))
                or (
                    kind == "number"
                    and (
                        isinstance(value, bool) or not isinstance(value, (float, int)) or value < 0
                    )
                )
            ):
                raise ValueError("Invalid event payload field")
        return payload


class RunWarning(Contract):
    """Something known before a run that limits what it can show."""

    code: Literal["method_not_allowed", "auth_not_configured", "budget_exceeds_duration"]
    message: str
    operation_ids: list[str] = Field(default_factory=list)


class RunSummary(Contract):
    id: str
    config: RunConfig
    spec_sha256: str
    environment: dict[str, str]
    status: Literal["queued", "running", "completed", "cancelled", "interrupted", "error"]
    started_at: AwareDatetime | None = None
    finished_at: AwareDatetime | None = None
    cases: int
    failures: int
    unique_groups: int
    passed: int | None = Field(
        default=None,
        description="Cases with no failed check, kept when retention prunes progress events.",
    )
    warnings: list[RunWarning] = Field(default_factory=list)
    target_name: str | None = None
    base_url: str | None = Field(default=None, description="The target URL with its port.")
    strategies: list[str] = Field(default_factory=list)
    spec_label: str | None = Field(default=None, description="Label of the stored spec version.")
    reason: str | None = Field(
        default=None, description="Why the run ended early, such as an interruption or an error."
    )
    label: str | None = None

    @model_validator(mode="after")
    def describe(self) -> Self:
        """Repeat what a run list shows, always from the stored configuration."""
        self.target_name = self.config.target.name
        self.base_url = full_url(self.config.target.base_url)
        self.strategies = [
            name
            for name in type(self.config.strategies).model_fields
            if getattr(self.config.strategies, name).enabled
        ]
        self.label = self.config.label
        return self


class OperationCoverage(Contract):
    operation_id: str
    positive: int
    negative: int
    parameters_exercised: list[str]
    documented_statuses: list[str]
    observed_statuses: list[int]
    documented_statuses_observed: int = 0
    links_exercised: list[str]


class CoverageReport(Contract):
    run_id: str
    label: Literal["API specification coverage — not source code coverage"] = (
        "API specification coverage — not source code coverage"
    )
    operations_tested: int
    operations_total: int
    operations: list[OperationCoverage]


class OperationPerf(Contract):
    operation_id: str
    n: int
    min_ms: float
    max_ms: float
    mean_ms: float
    median_ms: float
    p95_ms: float
    p99_ms: float | None
    error_rate: float
    timeout_rate: float
    requests_per_second: float | None = Field(
        description="Performance phase cases over that phase's duration, null without the phase."
    )


class PerfSummary(Contract):
    run_id: str
    operations: list[OperationPerf]


class Comparison(Contract):
    project_id: str
    run_a: str
    run_b: str
    kind: Literal["compare", "replay"] = "compare"


class Evidence(Contract):
    """What one side of a comparison observed for a finding."""

    case_id: str | None = Field(
        default=None, description="The stored case. A replayed response is not stored."
    )
    failure_id: str | None = None
    status: int | None = None
    content_type: str | None = None
    schema_path: str | None = None
    elapsed_ms: float | None = None


class Change(Contract):
    operation_id: str
    case_id: str
    fields: Data = Field(default_factory=dict)
    method: str | None = None
    path: str | None = None
    category: Category | None = None
    explanation: str | None = None
    baseline: Evidence | None = None
    current: Evidence | None = None


class VolatilePath(Contract):
    """A response path the comparison ignored, and the changes it kept out of the result."""

    path: str = Field(
        description="JSON pointer into the body. * stands for an index or a key, and an empty "
        "pointer for the whole body."
    )
    source: Literal["configured", "detected", "heuristic"]
    value_changes: int = Field(default=0, ge=0)
    type_changes: int = Field(default=0, ge=0, description="Hidden by configured paths only.")
    presence_changes: int = Field(default=0, ge=0, description="Hidden by configured paths only.")


class RegressionReport(Comparison):
    id: str
    newly_failing: list[Change]
    resolved: list[Change]
    persistent: list[Change]
    behaviour_changed: list[Change]
    status_changed: list[Change]
    latency_changed: list[Change]
    insufficient_samples: list[str]
    replay_omitted: int = Field(default=0, ge=0)
    unmatched: int = Field(
        default=0, ge=0, description="Baseline cases whose request the current run did not send."
    )
    no_response: int = Field(
        default=0, ge=0, description="Matched cases with no usable answer to compare."
    )
    warnings: list[str] = Field(
        default_factory=list, description="What limits the conclusions of this comparison."
    )
    volatile_paths: list[VolatilePath] | None = Field(
        default=None,
        description="Every path ignored as volatile. Null means unknown: the comparison was "
        "stored before the paths were recorded.",
    )


class DiffRequest(Contract):
    project_id: str
    old_version_id: str
    new_version_id: str


class SpecChange(Contract):
    operation_id: str
    severity: Literal["breaking", "potentially_breaking", "non_breaking"]
    direction: Literal["request", "response", "both"]
    explanation: str
    old: Annotated[JsonValue, SPECIFICATION]
    new: Annotated[JsonValue, SPECIFICATION]


class SpecDiffReport(DiffRequest):
    id: str
    oasdiff_version: str
    changes: list[SpecChange]


class PhaseSummary(Contract):
    """What one engine phase reported when it ended."""

    phase: str
    skipped: int = 0
    stopped: str | None = None
    skipped_reason: str | None = None
    lifecycle: str | None = None
    label: str | None = None
    requests: int | None = None
    duration_seconds: float | None = None
    requests_per_second: float | None = None
    concurrency: int | None = None
    rate_limit_rps: float | None = None
    restarts: int | None = None
    reproduction: dict[str, int] = Field(default_factory=dict)
    cleanup: dict[str, int] = Field(default_factory=dict)
    stateful_minimization: Literal["supported", "not achieved"] | None = None

    @model_validator(mode="before")
    @classmethod
    def accept_older_exports(cls, data: Any) -> Any:
        """Contracts 5.0.0 wrote a count of withheld deletes. Nothing is withheld now."""
        if isinstance(data, dict):
            data = {key: value for key, value in data.items() if key != "withheld_deletes"}
        return data


class Report(Contract):
    run: RunSummary
    failures: list[Failure]
    groups: list[FailureGroup]
    coverage: CoverageReport
    performance: PerfSummary
    limitations: list[str]
    phases: list[PhaseSummary] = Field(default_factory=list)
