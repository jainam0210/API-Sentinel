"""The shared engine boundary for CLI runs and API replay."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from importlib.metadata import version
from typing import Any, Protocol, cast
from uuid import uuid4

from api_sentinel.analysis import classify as classification
from api_sentinel.analysis import coverage, grouping, perf_stats, preflight
from api_sentinel.analysis.classify import classify
from api_sentinel.analysis.fingerprint import violation
from api_sentinel.analysis.grouping import failure_record
from api_sentinel.contracts import config as c
from api_sentinel.contracts import results as r
from api_sentinel.engine import orchestrator
from api_sentinel.engine.budget import InvalidRun
from api_sentinel.engine.capture import is_step
from api_sentinel.engine.phases.generate import identity
from api_sentinel.engine.phases.stateful import LIFECYCLE_MISMATCH
from api_sentinel.engine.plugins import Plugin
from api_sentinel.security.credentials import WeakCredential
from api_sentinel.security.redact import redact, redact_fields, redact_record
from api_sentinel.spec.registry import security_schemes
from api_sentinel.store.capture import run_scope, safe_case
from api_sentinel.store.repo import Conflict, Repository, environment, now, serializable

from .configuration import ConfigError


class ExecutionFailed(RuntimeError):
    pass


class TargetUnavailable(RuntimeError):
    pass


class Engine(Protocol):
    def run(self, config: c.RunConfig, sink: "Sink") -> None: ...

    def replay_cases(
        self,
        config: c.RunConfig,
        cases: Sequence[r.CaseRecord],
        document: dict[str, Any] | None,
    ) -> Sequence[r.CaseRecord]: ...

    def replay_sequence(
        self,
        config: c.RunConfig,
        cases: Sequence[r.CaseRecord],
        document: dict[str, Any] | None,
        sequence_id: str,
    ) -> Sequence[r.CaseRecord]: ...


REPLAY_UNREACHABLE = "Replay could not reach the target"
REPLAY_REFUSED = "Replay requires a compatible operation, active credentials and remaining budget"


@dataclass
class SharedEngine:
    sessions: dict[str, str] = field(default_factory=dict)

    def run(self, config: c.RunConfig, sink: "Sink") -> None:
        bridge = Capture(sink)
        row = orchestrator.run(config, bridge, plugins=sink.plugins, user_yaml=sink.user_yaml)
        if row.status == "error":
            if bridge.message:
                raise TargetUnavailable(bridge.message)
            if bridge.reason == "environment":
                raise ConnectionError
            if bridge.reason == "configuration":
                raise InvalidRun(bridge.detail)
            raise ExecutionFailed(f"Engine execution failed: {bridge.detail}")

    def replay_cases(
        self, config: c.RunConfig, cases: Sequence[r.CaseRecord], document: dict[str, Any] | None
    ) -> Sequence[r.CaseRecord]:
        if not document:
            raise ValueError("A specification is required for replay")
        try:
            return orchestrator.replay_cases(config, cases, document, session=self.sessions)
        except (orchestrator.ReplayLimit, WeakCredential):
            raise
        except OSError as exc:
            raise Conflict(REPLAY_UNREACHABLE) from exc
        except (ValueError, KeyError) as exc:
            raise Conflict(REPLAY_REFUSED) from exc

    def replay_sequence(
        self,
        config: c.RunConfig,
        cases: Sequence[r.CaseRecord],
        document: dict[str, Any] | None,
        sequence_id: str,
    ) -> Sequence[r.CaseRecord]:
        if not document:
            raise ValueError("A specification is required for replay")
        try:
            return orchestrator.replay_sequence(
                config, cases, document, sequence_id, session=self.sessions
            )
        except (orchestrator.ReplayLimit, WeakCredential):
            raise
        except OSError as exc:
            raise Conflict(REPLAY_UNREACHABLE) from exc
        except (ValueError, KeyError) as exc:
            raise Conflict(REPLAY_REFUSED) from exc


def unreachable(exc: Conflict) -> bool:
    """Whether a refused replay failed on the way to the target, not because of its input."""
    return isinstance(exc.__cause__, OSError)


def engine_adapter(sessions: dict[str, str] | None = None) -> Engine:
    return SharedEngine(sessions if sessions is not None else {})


def replay_cases(
    adapter: Engine,
    config: c.RunConfig,
    cases: Sequence[r.CaseRecord],
    document: dict[str, Any] | None,
    *,
    partial: bool = False,
) -> list[r.CaseRecord]:
    with run_scope(config.auth):
        try:
            items = list(adapter.replay_cases(config, cases, document))
        except orchestrator.ReplayLimit as stop:
            if not partial:
                raise Conflict("Replay budget exhausted") from stop
            return [safe_case(item) for item in stop.completed]
        if len(items) != len(cases):
            raise ExecutionFailed("Replay adapter returned a different number of cases")
        return [safe_case(item) for item in items]


def replay_sequence(
    adapter: Engine,
    config: c.RunConfig,
    cases: Sequence[r.CaseRecord],
    document: dict[str, Any] | None,
    sequence_id: str,
) -> list[r.CaseRecord]:
    """Replay a stored sequence through the engine, which binds fresh identifiers."""
    with run_scope(config.auth):
        try:
            items = list(adapter.replay_sequence(config, cases, document, sequence_id))
        except orchestrator.ReplayLimit as stop:
            raise Conflict("Replay budget exhausted") from stop
        if len(items) != sum(case.sequence_id == sequence_id and is_step(case) for case in cases):
            raise ExecutionFailed("Replay adapter returned a different number of cases")
        return [safe_case(item) for item in items]


def violations(case: r.CaseRecord) -> set[tuple[Any, ...]]:
    """The identity of every failed check, as used for shrinking and grouping."""
    return {identity(case, check) for check in case.checks if check.result == "fail"}


def runtime_config(config: c.RunConfig) -> c.RunConfig:
    versions = {
        name: version(name)
        for name in ("api-sentinel", "schemathesis", "hypothesis", "openapi-spec-validator")
    }
    return config.model_copy(update={"engine_versions": {**config.engine_versions, **versions}})


@dataclass
class Sink:
    config: c.RunConfig
    document: dict[str, Any]
    run_id: str = field(default_factory=lambda: uuid4().hex)
    repository: Repository | None = None
    cases: list[r.CaseRecord] = field(default_factory=list)
    failures: list[r.Failure] = field(default_factory=list)
    link_hits: set[tuple[str, str]] = field(default_factory=set)
    phases: list[r.PhaseSummary] = field(default_factory=list)

    plugins: tuple[Plugin, ...] = ()
    user_yaml: str = ""
    observer: Callable[[str, r.Data], None] | None = None

    def case(self, case: r.CaseRecord) -> r.CaseRecord:
        if case.run_id != self.run_id:
            raise ValueError("Case belongs to a different run")
        if self.repository:
            return self.repository.save_case(case)
        with run_scope(self.config.auth):
            result = safe_case(case)
        self.cases.append(result)
        return result

    def failure(self, failure: r.Failure) -> r.Failure:
        if failure.run_id != self.run_id:
            raise ValueError("Failure belongs to a different run")
        if self.repository:
            return self.repository.save_failure(failure)
        with run_scope(self.config.auth):
            group = f"{self.config.project_id}:{failure.fingerprint}"
            result = r.Failure.model_validate(
                redact_record(failure.model_copy(update={"group_id": group}))
            )
        self.failures.append(result)
        return result

    def emit(self, event_type: str, payload: r.Data) -> None:
        if self.observer:
            self.observer(event_type, payload)
        if not self.repository and event_type == "phase_done":
            with run_scope(self.config.auth):
                self.phases.append(perf_stats.phase_summary(redact_fields(payload)))
        if self.repository and event_type not in {
            "run_started",
            "run_done",
            "run_error",
            "run_cancelled",
        }:
            self.repository.append_event(self.run_id, event_type, payload)

    def cancelled(self) -> bool:
        return self.repository.cancelled(self.run_id) if self.repository else False

    def link(self, operation_id: str, label: str) -> None:
        if self.repository:
            self.repository.record_link(self.run_id, operation_id, label)
        else:
            with run_scope(self.config.auth):
                self.link_hits.add((redact(operation_id), redact(label)))


class Capture:
    """Bridge engine observations to the same CLI or durable sink."""

    def __init__(self, sink: Sink):
        self.sink = sink
        self.run_id = sink.run_id
        self.groups: set[str] = set()
        self.reason = ""
        self.message: str | None = None
        self.passed = 0
        self.failed = 0
        self.last_progress: r.Data = {}
        from api_sentinel.spec.registry import index

        self.operations = index(sink.document).operations

    def document(self, version_id: str) -> dict[str, Any]:
        if version_id != self.sink.config.spec_version_id:
            raise ValueError("Mismatched specification")
        return self.sink.document

    def cancelled(self) -> bool:
        return self.sink.cancelled()

    def explain(self, message: str) -> None:
        """Why the run is about to end in an error, kept with the stored run."""
        self.message = message

    def summary(self, row: r.RunSummary) -> None:
        if row.status != "running" and self.sink.repository:
            self.sink.repository.finish_run(self.run_id, row.status, reason=self.message)

    def event(self, event: r.Event) -> None:
        if event.type == "failure":
            return
        if event.type == "run_error":
            self.reason = str(event.payload.get("reason"))
            self.detail = str(event.payload.get("message"))
        payload = event.payload.copy()
        if event.type == "progress":
            self.last_progress = payload
            payload.update(passed=self.passed, failures=self.failed, unique_groups=len(self.groups))
        self.sink.emit(event.type, payload)

    def case(self, record: r.CaseRecord) -> None:
        self.sink.case(record)
        if not any(c.result == "fail" for c in record.checks):
            self.passed += 1

    def link(self, operation_id: str, label: str) -> None:
        self.sink.link(operation_id, label)

    def group_count(self) -> int:
        return len(self.groups)

    def failure(self, original: r.CaseRecord, minimized: r.CaseRecord | None) -> None:
        self.findings(original, minimized, [])

    def findings(
        self, original: r.CaseRecord, minimized: r.CaseRecord | None, replays: list[r.CaseRecord]
    ) -> None:
        from api_sentinel.engine.capture import request_size

        for check in original.checks:
            if check.result != "fail":
                continue
            name = {"auth_enforcement": "ignored_auth", "environment": check.message}.get(
                check.name, check.name
            )
            # Lane DATA's classify takes the constructs and decides if they matter to the check.
            # Until 8M it takes a flag that would excuse every failure. Then: always pass them.
            constructs: dict[str, Any] = (
                {"unsupported": self.operations[original.operation_id].unsupported}
                if hasattr(classification, "unverifiable")
                else {}
            )
            finding = classify(
                original,
                name,
                **constructs,
                documented_statuses=tuple(self.operations[original.operation_id].responses),
                request_valid=False if name == "negative_data_rejection" else None,
            )
            if finding is None:
                continue

            # The same check can fail for another reason, which is a different defect.
            def matches(
                case: r.CaseRecord, expected: tuple[Any, ...] = identity(original, check)
            ) -> bool:
                return expected in violations(case)

            final = minimized if minimized and matches(minimized) else None
            schema_path, message = violation(check.name, check.message)
            failure = failure_record(
                original,
                finding,
                check.name,
                self.sink.config.seed,
                schema_path=schema_path,
                message=message,
                minimized=final,
                attempted_minimization=original.phase in ("positive", "negative")
                or (original.step_index == 3 and check.message == LIFECYCLE_MISMATCH),
                # Replays of a shrunk case say nothing about a check it no longer fails.
                discarded=minimized is not None and final is None,
                replay_outcomes=[matches(item) for item in replays]
                if final or not minimized
                else [],
            )
            saved = self.sink.failure(failure)
            self.groups.add(saved.group_id)
            self.failed += 1
            self.sink.emit(
                "failure",
                {
                    **saved.model_dump(mode="json"),
                    "failure_id": saved.id,
                    "original_size": cast(Any, request_size(original.request).model_dump()),
                    "minimized_size": cast(Any, request_size(final.request).model_dump())
                    if final
                    else None,
                },
            )
            if self.last_progress:
                self.sink.emit(
                    "progress",
                    {
                        **self.last_progress,
                        "failures": self.failed,
                        "unique_groups": len(self.groups),
                    },
                )


def run_in_process(
    adapter: Engine,
    sink: Sink,
) -> tuple[r.Report, list[r.CaseRecord]]:
    from hashlib import sha256

    from api_sentinel.server.ingestion import registry

    repo = sink.repository
    start = now()
    if repo:
        repo.mark_running(sink.run_id)
    try:
        adapter.run(sink.config, sink)
    except KeyboardInterrupt:
        if repo:
            repo.finish_run(sink.run_id, "cancelled", reason="Execution interrupted")
        raise
    except TargetUnavailable as exc:
        if repo:
            repo.finish_run(sink.run_id, "error", reason=str(exc))
        raise
    except (ConnectionError, TimeoutError):
        if repo:
            repo.finish_run(sink.run_id, "error", reason="Target was unavailable")
        raise TargetUnavailable("Target was unavailable") from None
    except InvalidRun as exc:
        with run_scope(sink.config.auth):
            message = f"Invalid run configuration: {orchestrator.first_line(exc)}"
        if repo:
            repo.finish_run(sink.run_id, "error", reason=message)
        raise ConfigError(message) from None
    except Exception as exc:  # noqa: BLE001 - engine failures cross the CLI boundary as exit code 4.
        if isinstance(exc, ExecutionFailed):
            message = str(exc)
        else:
            with run_scope(sink.config.auth):
                message = f"Engine execution failed: {orchestrator.describe(exc)}"
        if repo:
            repo.finish_run(sink.run_id, "error", reason=message)
        raise ExecutionFailed(message) from None
    if repo:
        repo.finish_run(sink.run_id, "completed")
        return repo.report(sink.run_id), repo.cases(sink.run_id)
    finished = now()
    for failure in perf_stats.threshold_failures(sink.run_id, sink.config, sink.cases):
        sink.failure(failure)
    groups: dict[str, r.FailureGroup] = {}
    for failure in sink.failures:
        if failure.group_id not in groups:
            groups[failure.group_id] = r.FailureGroup(
                id=failure.group_id,
                project_id=sink.config.project_id,
                fingerprint=failure.fingerprint,
                first_seen_run=sink.run_id,
                last_seen_run=sink.run_id,
                occurrences=0,
                representative_failure_id=failure.id,
                status="open",
            )
        groups[failure.group_id].occurrences += 1
    by_id = {case.id: case for case in sink.cases}
    failures = {failure.id: failure for failure in sink.failures}
    with run_scope(sink.config.auth):
        described = [
            grouping.described(
                group,
                failures[group.representative_failure_id],
                by_id[failures[group.representative_failure_id].original_case_id],
                first_seen=start,
                occurrences_in_run=group.occurrences,
            )
            for group in groups.values()
        ]
    operations = registry(sink.document)
    checked = preflight.assess(sink.config, operations, security_schemes(sink.document))
    report = r.Report(
        run=r.RunSummary(
            id=sink.run_id,
            config=sink.config,
            spec_sha256=sha256(serializable(sink.document)).hexdigest(),
            environment=environment(),
            status="completed",
            started_at=start,
            finished_at=finished,
            cases=len(sink.cases),
            failures=len(sink.failures),
            unique_groups=len(groups),
            passed=sum(not any(c.result == "fail" for c in case.checks) for case in sink.cases),
            warnings=checked.warnings,
        ),
        failures=sink.failures,
        phases=sink.phases,
        groups=described,
        coverage=coverage.summarize(sink.run_id, operations, sink.cases, link_hits=sink.link_hits),
        performance=perf_stats.summarize(
            sink.run_id,
            [perf_stats.sample(case) for case in sink.cases],
            perf_stats.performance_seconds(sink.phases),
            perf_stats.measured_counts(sink.cases),
        ),
        limitations=sorted(
            {f"Unsupported spec construct: {item}" for op in operations for item in op.unsupported}
        )
        + checked.limitations,
    )
    return report, sink.cases
