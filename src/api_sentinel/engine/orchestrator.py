"""Single synchronous execution loop used by the CLI and worker."""

import http.client
import json
import platform
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from functools import partial
from importlib.metadata import version
from threading import Lock
from typing import Any

import schemathesis as st

from api_sentinel.contracts import CaseRecord, Operation, RunConfig, RunSummary
from api_sentinel.security.redact import clean_text, credential_scope
from api_sentinel.security.targets import Pins, authorize, selected
from api_sentinel.spec.registry import Registry, digest, index
from api_sentinel.spec.validate import load

from .auth import Credentials
from .budget import Budget, StopRun
from .capture import captured_metrics
from .events import Events, Sink
from .invariants import parse
from .phases.generate import Case, generate, property_cases, user_cases
from .plugins import Plugin
from .transport import Transport


class Execution:
    def __init__(self, row: RunSummary, sink: Sink, transport: Transport, events: Events):
        self.row = row
        self.sink = sink
        self.transport = transport
        self.events = events
        self.budget = transport.credentials.budget
        self.skipped = 0
        self.record_lock = Lock()

    def capture(self, first: CaseRecord, final: CaseRecord | None) -> None:
        self.sink.failure(first, final)
        self.row.failures += 1
        self.events.emit(
            "failure",
            original_case_id=first.id,
            minimized_case_id=final.id if final else None,
            original_size=captured_metrics(first.request),
            minimized_size=captured_metrics(final.request) if final else None,
            classification="environment"
            if any(c.name == "environment" for c in first.checks)
            else None,
        )

    def send(
        self, case: Case, op: Operation, phase: str, *, probe: bool = False
    ) -> CaseRecord | None:
        self.budget.poll()
        try:
            record = self.transport.send(case, op, phase, probe=probe)
        except ValueError:
            with self.record_lock:
                self.skipped += 1
            return None
        with self.record_lock:
            return self.record(record, phase)

    def record(self, record: CaseRecord, phase: str) -> CaseRecord:
        self.sink.case(record)
        self.row.cases += 1
        self.events.emit(
            "case_done", case_id=record.id, operation_id=record.operation_id, phase=phase
        )
        if any(c.name == "environment" for c in record.checks):
            self.capture(record, None)
        self.events.emit("progress", cases=self.row.cases, requests=self.budget.count)
        return record

    def operation(
        self, op: Operation, schema: Any, phase: str, users: list[dict[str, Any]]
    ) -> None:
        config = self.row.config

        def send(case: Case) -> CaseRecord | None:
            return self.send(case, op, phase)

        generate(
            schema[op.path][op.method],
            phase,
            config.seed,
            config.limits.max_examples_per_op,
            send,
            self.capture,
            users,
        )

    def execute(
        self,
        schema: Any,
        registry: Registry,
        user_yaml: str,
        hooks: Mapping[str, Callable[["Execution", Registry], None]],
    ) -> None:
        config = self.row.config
        users = user_cases(user_yaml) if user_yaml else {}
        probes = [
            op
            for op in registry.operations.values()
            if config.auth.kind != "none"
            and {"ignored_auth", "auth_enforcement"}.intersection(config.checks.enabled)
            and op.security
            and all(op.security)
            and selected(config, op.operation_id, op.method, op.path, op.tags)
        ]
        for phase in (
            "examples",
            "positive",
            "negative",
            "boundary",
            "user",
            "stateful",
            "performance",
        ):
            enabled = bool(users) if phase == "user" else getattr(config.strategies, phase).enabled
            if not enabled and not (phase == "examples" and probes):
                continue
            self.budget.poll()
            if phase == "stateful":
                self.events.emit(
                    "phase_started", phase=phase, warning="Stateful testing may modify target data"
                )
            else:
                self.events.emit("phase_started", phase=phase)
            if phase == "examples":
                for op in probes:
                    self.budget.poll()
                    strategy = schema[op.path][op.method].as_strategy(
                        generation_mode=st.GenerationMode.POSITIVE
                    )
                    property_cases(
                        strategy,
                        config.seed,
                        1,
                        partial(self.send, op=op, phase="examples", probe=True),
                        self.capture,
                        shrink=False,
                    )
            if phase in ("stateful", "performance"):
                if phase not in hooks:
                    raise ValueError("Missing phase hook")
                try:
                    if phase == "stateful" and "reset" in hooks:
                        hooks["reset"](self, registry)
                    hooks[phase](self, registry)
                finally:
                    if phase == "stateful" and "cleanup" in hooks:
                        hooks["cleanup"](self, registry)
            elif enabled:
                for op in registry.operations.values():
                    if selected(config, op.operation_id, op.method, op.path, op.tags):
                        self.budget.poll()
                        self.operation(
                            op,
                            schema,
                            phase,
                            users.get(op.operation_id, users.get(f"{op.method} {op.path}", [])),
                        )
            self.events.emit("phase_done", phase=phase, skipped=self.skipped)


def run(
    config: RunConfig,
    sink: Sink,
    *,
    session: Mapping[str, str] | None = None,
    user_yaml: str = "",
    plugins: tuple[Plugin, ...] = (),
    hooks: Mapping[str, Callable[[Execution, Registry], None]] | None = None,
) -> RunSummary:
    config = RunConfig.model_validate(config)
    if (
        config.target.env_kind == "production"
        and not config.allow_unsafe_production
        and (config.strategies.negative.enabled or config.strategies.boundary.enabled)
    ):
        raise ValueError("Unsafe production configuration")
    config.engine_versions = {
        name: version(name)
        for name in ("api-sentinel", "schemathesis", "hypothesis", "openapi-spec-validator")
    }
    budget = Budget(config.limits, sink.cancelled)
    target = config.target
    pins = Pins(target.env_kind == "local" or target.allow_private_network)
    credentials = Credentials(config.auth, session or {}, pins, budget)
    with credential_scope(values=credentials.masks(), headers=config.auth.credential_names()):
        return _execute(config, sink, credentials, user_yaml, plugins, hooks or {})


def _snapshot(row: RunSummary) -> RunSummary:
    """Mask resolved values without changing the live execution config."""

    def mask(value: Any) -> Any:
        if isinstance(value, dict):
            return {key: mask(item) for key, item in value.items()}
        if isinstance(value, list):
            return [mask(item) for item in value]
        return clean_text(value) if isinstance(value, str) else value

    # Mask user-controlled text, preserving typed references, enum values,
    # timestamps and generated metadata even for one-character usernames.
    config = row.config
    data = mask(config.model_dump(mode="json"))
    data["target"].update(
        env_kind=config.target.env_kind,
        authorized_at=config.target.authorized_at,
        allowed_methods=config.target.allowed_methods,
    )
    data["selection"]["methods"] = config.selection.methods
    data["auth"].update(
        kind=config.auth.kind, location=config.auth.location, values=config.auth.values
    )
    data["engine_versions"] = config.engine_versions
    snapshot = row.model_copy(deep=True)
    snapshot.config = RunConfig.model_validate(data)
    return snapshot


def _execute(
    config: RunConfig,
    sink: Sink,
    credentials: Credentials,
    user_yaml: str,
    plugins: tuple[Plugin, ...],
    hooks: Mapping[str, Callable[[Execution, Registry], None]],
) -> RunSummary:
    budget = credentials.budget
    doc = sink.document(config.spec_version_id)
    row = RunSummary(
        id=sink.run_id,
        config=config,
        spec_sha256=digest(doc),
        environment={"os": platform.platform(), "python": platform.python_version()},
        started_at=datetime.now(UTC),
        status="running",
        cases=0,
        failures=0,
        unique_groups=0,
    )
    events = Events(sink)
    sink.summary(_snapshot(row))
    events.emit(
        "run_started", seed=config.seed, allow_unsafe_production=config.allow_unsafe_production
    )
    reason = "finished"
    try:
        budget.poll()
        for rule in config.checks.invariants:
            if rule.name == "environment" or rule.name in config.checks.enabled:
                raise ValueError("Reserved check name")
            parse(rule.assertion)
        # Recheck the stored bundle as untrusted data without enabling file or network refs.
        validated = load(json.dumps(doc).encode(), stored=True)
        registry = index(validated)
        pin = authorize(config, credentials.pins)
        transport = Transport(config, pin, credentials, row.id, plugins)
        transport.anonymous_fields += tuple(
            (item["in"], item["name"])
            for item in registry.security_schemes.values()
            if item.get("type") == "apiKey"
        )
        execution = Execution(row, sink, transport, events)
        execution.execute(st.openapi.from_dict(validated), registry, user_yaml, hooks)
        budget.poll()
        if execution.skipped and not row.cases:
            raise ValueError("All requests rejected")
        row.status = "completed"
    except StopRun as stop:
        reason = str(stop)
        row.status = "cancelled" if reason == "cancelled" else "completed"
    except (OSError, http.client.HTTPException):
        row.status = "error"
        reason = "environment"
    except Exception as exc:  # noqa: BLE001 - terminate worker without exposing raw input
        row.status = "error"
        reason = "configuration" if isinstance(exc, (KeyError, ValueError)) else "internal"
    row.finished_at = datetime.now(UTC)
    row.unique_groups = sink.group_count()
    row = _snapshot(row)
    sink.summary(row)
    events.emit(
        {"completed": "run_done", "cancelled": "run_cancelled", "error": "run_error"}[row.status],
        reason=reason,
        requests=budget.count,
        cases=row.cases,
    )
    return row
