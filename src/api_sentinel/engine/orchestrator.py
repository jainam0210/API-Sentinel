"""Single synchronous execution loop used by the CLI and worker."""

import http.client
import json
import platform
from collections.abc import Callable, Mapping, Sequence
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
from .phases.stateful import add_links, bindings, stateful, verify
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
        findings = getattr(self.sink, "findings", None)
        if findings is not None:
            replays = []
            if final and not first.request.body_truncated and not final.request.body_truncated:
                from .capture import encoded

                if len(encoded(final.request.body)) >= len(encoded(first.request.body)):
                    final = None
                else:
                    op = self.registry.operations[first.operation_id]
                    for _ in range(3):
                        try:
                            record = self.transport.send(
                                restore(self.schema, op, final),
                                op,
                                "replay",
                                negative_input=final.kind == "negative",
                            )
                            self.record(record, "replay")
                        except (StopRun, ValueError):
                            break
                        if record:
                            replays.append(record)
            findings(first, final if replays else None, replays)
        else:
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
        self.schema = schema
        self.registry = registry
        hooks = {"performance": performance, "stateful": stateful, **hooks}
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
    if user_yaml:
        from .phases.generate import user_file

        links = user_file(user_yaml).get("links")
        if links:
            config.strategies.stateful.options["links"] = links
            config = RunConfig.model_validate(config)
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
        add_links(validated, config)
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


def restore(schema: Any, op: Operation, record: CaseRecord) -> Case:
    """Construct a fresh library case only for the indexed operation."""
    from api_sentinel.security.redact import MASK

    request = record.request
    if request.body_truncated or (request.method, request.path_template) != (op.method, op.path):
        raise ValueError("Incomplete or incompatible replay")
    fields: dict[str, Any] = {
        "path_parameters": request.path,
        "headers": {
            k: v
            for k, v in request.headers.items()
            if v != MASK and k.lower() not in {"content-type", "authorization", "cookie"}
        },
        "query": {k: v for k, v in request.query.items() if v != MASK},
        "cookies": {k: v for k, v in request.cookies.items() if v != MASK},
    }
    if request.content_type or request.body is not None:
        fields.update(body=request.body, media_type=request.content_type)
    case: Case = schema[op.path][op.method].Case(**fields)
    return case


class ReplayLimit(ValueError):
    def __init__(self, completed: list[CaseRecord]):
        super().__init__("Replay budget exhausted")
        self.completed = completed


def replay_cases(
    config: RunConfig,
    cases: Sequence[CaseRecord],
    document: dict[str, Any],
    *,
    session: Mapping[str, str] | None = None,
) -> list[CaseRecord]:
    if (
        config.target.env_kind == "production"
        and not config.allow_unsafe_production
        and any(
            record.kind in {"negative", "boundary", "stateful", "performance"} for record in cases
        )
    ):
        raise ValueError("Unsafe production replay")
    doc = load(json.dumps(document).encode(), stored=True)
    add_links(doc, config)
    registry = index(doc)
    schema = st.openapi.from_dict(doc)
    pins = Pins(config.target.env_kind == "local" or config.target.allow_private_network)
    credentials = Credentials(
        config.auth, session or {}, pins, Budget(config.limits, lambda: False)
    )
    pin = authorize(config, pins)
    import asyncio

    if not cases:
        return []
    transport = Transport(config, pin, credentials, cases[0].run_id)
    fresh: dict[tuple[str, str], dict[str, Any]] = {}

    def binding_key(operation: str, params: Mapping[str, Any]) -> tuple[str, str]:
        return operation, json.dumps({k: str(v) for k, v in params.items()}, sort_keys=True)

    previous = ""

    def replay(record: CaseRecord) -> CaseRecord:
        nonlocal previous
        seq = record.sequence_id
        op = registry.operations.get(record.operation_id)
        if not op:
            raise ValueError("Missing replay operation")
        case = restore(schema, op, record)
        if seq and (params := fresh.get(binding_key(op.operation_id, record.request.path))):
            case.path_parameters = params
        probe = any(c.name == "auth_enforcement" for c in record.checks)
        negative = record.kind == "negative" or any(
            c.name == "negative_data_rejection" and c.result != "skip" for c in record.checks
        )
        actual = transport.send(case, op, "replay", probe=probe, negative_input=negative)
        if seq:
            actual.sequence_id = seq
            actual.step_index = record.step_index
            verify(config, actual, previous)
            previous = op.operation_id
            values = bindings(op, actual, registry)
            old = bindings(op, record, registry)
            crud: Any = config.strategies.stateful.options.get("crud")
            if crud and op.operation_id == crud["create"]:
                for name in ("read", "update", "delete"):
                    old[crud[name]] = old[crud["delete"]]
                    values[crud[name]] = values[crud["delete"]]
            for name, params in old.items():
                if name not in values:
                    raise ValueError("Replay did not produce a required resource ID")
                fresh[binding_key(name, params)] = values[name]
        return actual

    results: list[CaseRecord] = []

    async def ordered() -> list[CaseRecord]:
        nonlocal previous
        batch: list[CaseRecord] = []
        seq = None

        async def flush() -> None:
            if batch:
                rows = await asyncio.gather(
                    *(asyncio.to_thread(replay, item) for item in batch), return_exceptions=True
                )
                for row in rows:
                    if isinstance(row, BaseException):
                        raise row
                    results.append(row)
                batch.clear()

        for record in cases:
            if record.sequence_id or record.request.method not in {"GET", "HEAD", "OPTIONS"}:
                await flush()
                if record.sequence_id != seq:
                    fresh.clear()
                    previous = ""
                    seq = record.sequence_id
                results.append(replay(record))
            else:
                batch.append(record)
                if len(batch) >= config.limits.concurrency:
                    await flush()
        await flush()
        return results

    with credential_scope(values=credentials.masks(), headers=config.auth.credential_names()):
        try:
            return asyncio.run(ordered())
        except StopRun:
            raise ReplayLimit(results) from None


def performance(execution: Execution, registry: Registry) -> None:
    import asyncio

    config = execution.row.config
    limits = config.limits
    samples: list[tuple[Case, Operation]] = []

    def collect(case: Case, *, op: Operation) -> None:
        samples.append((case, op))

    for op in registry.operations.values():
        if op.method in {"GET", "HEAD", "OPTIONS"} and selected(
            config, op.operation_id, op.method, op.path, op.tags
        ):
            strategy = execution.schema[op.path][op.method].as_strategy(
                generation_mode=st.GenerationMode.POSITIVE
            )
            property_cases(
                strategy, config.seed, 1, partial(collect, op=op), execution.capture, shrink=False
            )
    if not samples:
        raise ValueError("No safe operations for performance testing")

    async def measure() -> None:
        slots = asyncio.Semaphore(limits.concurrency)

        async def send(case: Case, op: Operation) -> None:
            async with slots:
                record = await asyncio.to_thread(execution.send, case, op, "performance")
                if record and any(
                    c.result == "fail" and c.name != "environment" for c in record.checks
                ):
                    execution.capture(record, None)

        offset = 0
        while execution.budget.count < limits.max_requests_total:
            execution.budget.poll()
            before = execution.budget.count
            batch = min(limits.concurrency, limits.max_requests_total - before)
            outcomes = await asyncio.gather(
                *(send(*samples[i % len(samples)]) for i in range(offset, offset + batch)),
                return_exceptions=True,
            )
            for outcome in outcomes:
                if isinstance(outcome, BaseException):
                    raise outcome
            if before == execution.budget.count:
                raise ValueError("No valid performance samples")
            offset += batch

    asyncio.run(measure())
