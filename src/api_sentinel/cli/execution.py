"""The shared engine boundary for CLI runs and API replay."""

from collections.abc import Sequence
from dataclasses import dataclass, field
from importlib import import_module
from importlib.metadata import version
from typing import Any, Protocol
from uuid import uuid4

from api_sentinel.analysis import coverage, perf_stats
from api_sentinel.contracts import config as c
from api_sentinel.contracts import results as r
from api_sentinel.security.redact import redact
from api_sentinel.store.capture import run_scope, safe_case
from api_sentinel.store.repo import Repository, environment, now, serializable


class EngineUnavailable(RuntimeError):
    pass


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


def engine_adapter() -> Engine:
    try:
        module = import_module("api_sentinel.engine.orchestrator")
    except ModuleNotFoundError as exc:
        if exc.name != "api_sentinel.engine.orchestrator":
            raise
        raise EngineUnavailable("The Lane A engine is unavailable in this build") from None
    adapter: Engine = module
    return adapter


def replay_cases(
    adapter: Engine,
    config: c.RunConfig,
    cases: Sequence[r.CaseRecord],
    document: dict[str, Any] | None,
) -> list[r.CaseRecord]:
    method = getattr(adapter, "replay_cases", None)
    if method is None:
        raise EngineUnavailable("The Lane A replay adapter is unavailable in this build")
    with run_scope(config.auth):
        items = list(method(config, cases, document))
        if len(items) != len(cases):
            raise ExecutionFailed("Replay adapter returned a different number of cases")
        return [safe_case(item) for item in items]


def runtime_config(config: c.RunConfig) -> c.RunConfig:
    versions = {name: version(name) for name in ("api-sentinel", "schemathesis", "hypothesis")}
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
            result = r.Failure.model_validate(
                redact(
                    {
                        **failure.model_dump(),
                        "group_id": f"{self.config.project_id}:{failure.fingerprint}",
                    }
                )
            )
        self.failures.append(result)
        return result

    def emit(self, event_type: str, payload: r.Data) -> None:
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
    except (ConnectionError, TimeoutError):
        if repo:
            repo.finish_run(sink.run_id, "error", reason="Target was unavailable")
        raise TargetUnavailable("Target was unavailable") from None
    except Exception:  # noqa: BLE001 - engine failures cross the CLI boundary as exit code 4.
        if repo:
            repo.finish_run(sink.run_id, "error", reason="Engine execution failed")
        raise ExecutionFailed("Engine execution failed") from None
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
    operations = registry(sink.document)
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
        ),
        failures=sink.failures,
        groups=list(groups.values()),
        coverage=coverage.summarize(sink.run_id, operations, sink.cases, link_hits=sink.link_hits),
        performance=perf_stats.summarize(
            sink.run_id,
            [perf_stats.sample(case) for case in sink.cases],
            (finished - start).total_seconds(),
        ),
        limitations=sorted(
            {f"Unsupported spec construct: {item}" for op in operations for item in op.unsupported}
        ),
    )
    return report, sink.cases
