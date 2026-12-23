"""Single synchronous execution loop used by the CLI and worker."""

import http.client
import json
import platform
import traceback
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from functools import partial
from importlib.metadata import version
from itertools import groupby
from pathlib import Path
from threading import Lock
from time import monotonic
from typing import Any

import schemathesis as st
from schemathesis.core.parameters import ParameterLocation

from api_sentinel.contracts import CaseRecord, Operation, RunConfig, RunSummary
from api_sentinel.security.redact import clean_text, credential_scope, redact
from api_sentinel.security.targets import Pins, authorize, selected
from api_sentinel.spec.registry import Registry, digest, index
from api_sentinel.spec.validate import load

from .auth import Credentials
from .budget import Budget, StopRun
from .capture import encoded, request_size
from .checks import ACCEPTANCE
from .events import Events, Sink
from .invariants import parse
from .phases.generate import Case, generate, property_cases, user_cases
from .phases.stateful import Sequence as Steps
from .phases.stateful import add_links, cleanup_stats, discover, repeat, stateful
from .plugins import Plugin
from .transport import Transport

PERFORMANCE_LABEL = "controlled measurement, not a load test"


class Execution:
    def __init__(self, row: RunSummary, sink: Sink, transport: Transport, events: Events):
        self.row = row
        self.sink = sink
        self.transport = transport
        self.events = events
        self.budget = transport.credentials.budget
        self.skipped = 0
        # Delete operations that already removed something in a fuzzing phase.
        self.deleted: set[tuple[str, str]] = set()
        self.record_lock = Lock()
        self.details: dict[str, Any] = {}
        self.attempts = {"complete": 0, "incomplete": 0}
        self.reproduced: dict[tuple[Any, ...], list[CaseRecord]] = {}

    def capture(
        self,
        first: CaseRecord,
        final: CaseRecord | None,
        replays: list[CaseRecord] | None = None,
    ) -> None:
        findings = getattr(self.sink, "findings", None)
        # A property shrink counts only when the body became strictly smaller.
        if (
            final
            and replays is None
            and (
                first.request.body_truncated
                or final.request.body_truncated
                or len(encoded(final.request.body)) >= len(encoded(first.request.body))
            )
        ):
            final = None
        if findings is not None:
            if replays is None:
                replays = (
                    self.reproduce(final)
                    if final
                    else self.measure(first, lambda: self.reproduce(first))
                )
            findings(first, final, replays)
        else:
            self.sink.failure(first, final)
        self.row.failures += 1
        self.events.emit(
            "failure",
            original_case_id=first.id,
            minimized_case_id=final.id if final else None,
            original_size=request_size(first.request).model_dump(),
            minimized_size=request_size(final.request).model_dump() if final else None,
            classification="environment"
            if any(c.name == "environment" for c in first.checks)
            else None,
        )

    def measure(
        self, record: CaseRecord, attempt: Callable[[], list[CaseRecord]], context: str = ""
    ) -> list[CaseRecord]:
        """Replay each distinct failure once per run so repeats cannot drain the budget.

        Later observations with the same operation, phase, status and failed checks carry
        the outcome measured for the first one.
        """
        key = (
            record.operation_id,
            record.phase,
            context,
            negative_input(record),
            judged(record),
            record.response.status if record.response else None,
            tuple((c.name, c.message) for c in record.checks if c.result == "fail"),
        )
        if key in self.reproduced:
            return self.reproduced[key]
        replays = attempt()
        if replays:
            self.reproduced[key] = replays
        return replays

    def conclusive(self, replays: list[CaseRecord]) -> list[CaseRecord]:
        """Three answered attempts support a label. Fewer are counted and discarded."""
        self.attempts["complete" if len(replays) == 3 else "incomplete"] += 1
        return replays if len(replays) == 3 else []

    def reproduce(self, record: CaseRecord) -> list[CaseRecord]:
        """Replay one case three times."""
        if (
            record.phase == "performance"
            or record.request.body_truncated
            or any(c.name == "environment" for c in record.checks)
        ):
            return []
        op = self.registry.operations[record.operation_id]
        replays = []
        for _ in range(3):
            try:
                attempt = self.transport.send(
                    restore(self.schema, op, record),
                    op,
                    "replay",
                    probe=any(c.name == "auth_enforcement" for c in record.checks)
                    and len(record.checks) == 1,
                    negative_input=negative_input(record),
                    judged=judged(record),
                )
            except (StopRun, ValueError):
                break
            self.record(attempt, "replay")
            if any(c.name == "environment" for c in attempt.checks):
                break
            replays.append(attempt)
        return self.conclusive(replays)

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

    def fuzz(self, case: Case, op: Operation, phase: str) -> CaseRecord | None:
        """Send a generated case, limiting what delete operations destroy.

        One accepted delete shows that the operation answers as documented. Further deletes
        naming a valid identifier in the phase would only remove data that reads still
        need, so they are withheld, even when another part of them is invalid. An invalid
        identifier is still sent, as is every user case. An accepted delete that failed a
        check is not counted, so that it can be shrunk.
        """
        destructive = phase != "user" and op.method == "DELETE" and names_resource(case)
        key = (phase, op.operation_id)
        if destructive and key in self.deleted:
            with self.record_lock:
                self.details["withheld_deletes"] = self.details.get("withheld_deletes", 0) + 1
            return None
        record = self.send(case, op, phase)
        if (
            destructive
            and record
            and record.response
            and 200 <= record.response.status < 300
            and not any(c.result == "fail" for c in record.checks)
        ):
            self.deleted.add(key)
        return record

    def operation(
        self, op: Operation, schema: Any, phase: str, users: list[dict[str, Any]]
    ) -> None:
        config = self.row.config

        def send(case: Case) -> CaseRecord | None:
            return self.fuzz(case, op, phase)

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
            self.attempts = {"complete": 0, "incomplete": 0}
            self.details = {"reproduction": self.attempts}
            if phase == "stateful":
                self.events.emit(
                    "phase_started", phase=phase, warning="Stateful testing may modify target data"
                )
            elif phase == "performance":
                self.events.emit("phase_started", phase=phase, label=PERFORMANCE_LABEL)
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
                except StopRun as stop:
                    # Cleanup and minimization outcomes stay visible after an early stop.
                    if self.details:
                        self.events.emit(
                            "phase_done",
                            phase=phase,
                            skipped=self.skipped,
                            stopped=str(stop),
                            **self.details,
                        )
                    raise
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
            self.events.emit("phase_done", phase=phase, skipped=self.skipped, **self.details)


def describe(exc: BaseException) -> str:
    """Name the failure, where it was raised and its redacted first line.

    Call inside the run's credential scope. Later lines can quote captured input.
    """
    while isinstance(exc, BaseExceptionGroup):
        exc = exc.exceptions[0]
    lines = str(redact(str(exc))).strip().splitlines()
    frames = [f for f in traceback.extract_tb(exc.__traceback__) if "api_sentinel" in f.filename]
    where = f" at {Path(frames[-1].filename).name}:{frames[-1].lineno}" if frames else ""
    return f"{type(exc).__name__}{where}: {lines[0][:300] if lines else 'no message'}"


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
    failure: dict[str, str] = {}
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
        transport.schemes = registry.security_schemes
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
        with credential_scope(values=credentials.masks(), headers=config.auth.credential_names()):
            failure["message"] = describe(exc)
    row.finished_at = datetime.now(UTC)
    row.unique_groups = sink.group_count()
    row = _snapshot(row)
    sink.summary(row)
    events.emit(
        {"completed": "run_done", "cancelled": "run_cancelled", "error": "run_error"}[row.status],
        reason=reason,
        requests=budget.count,
        cases=row.cases,
        **failure,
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
    if request.body is not None:
        fields.update(body=request.body, media_type=request.content_type)
    elif request.content_type is not None:
        # A boundary case can send a malformed type without a body. Repeat the header as sent.
        fields["headers"]["Content-Type"] = request.content_type
    case: Case = schema[op.path][op.method].Case(**fields)
    return case


def judged(record: CaseRecord) -> bool:
    """A recorded skip of both acceptance checks holds for every replay of that input.

    Invalid input answered with 404 was refused because nothing was there, not because of
    what was wrong with it, so a later success proves nothing about that input.
    """
    if negative_input(record) and record.response and record.response.status == 404:
        return False
    results = [c.result for c in record.checks if c.name in ACCEPTANCE]
    return not results or any(result != "skip" for result in results)


def names_resource(case: Case) -> bool:
    """Whether the identifier a delete carries, in its path or else its query, is valid."""
    components = case.meta.components if case.meta else {}
    identifier = components.get(ParameterLocation.PATH) or components.get(ParameterLocation.QUERY)
    return identifier is None or identifier.mode != st.GenerationMode.NEGATIVE


def negative_input(record: CaseRecord) -> bool:
    """Generation metadata is not stored. The rejection check runs only for invalid input."""
    return record.kind == "negative" or any(
        c.name == "negative_data_rejection" and c.result != "skip" for c in record.checks
    )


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
    transport.schemes = registry.security_schemes
    sequenced = any(record.sequence_id for record in cases)
    links = discover(schema.as_state_machine(), registry) if sequenced else ()

    def replay(record: CaseRecord) -> CaseRecord:
        op = registry.operations.get(record.operation_id)
        if not op:
            raise ValueError("Missing replay operation")
        case = restore(schema, op, record)
        probe = any(c.name == "auth_enforcement" for c in record.checks)
        return transport.send(
            case,
            op,
            "replay",
            probe=probe,
            negative_input=negative_input(record),
            judged=judged(record),
        )

    def replay_steps(records: list[CaseRecord]) -> None:
        steps = Steps(
            config, transport, registry, links, schema, lambda _: None, cleanup_stats(), "replay"
        )

        def done(actual: CaseRecord) -> None:
            old = records[len(steps.records) - 1]
            results.append(
                actual.model_copy(
                    update={"sequence_id": old.sequence_id, "step_index": old.step_index}
                )
            )

        repeat(steps, records, done)

    results: list[CaseRecord] = []

    async def ordered() -> list[CaseRecord]:
        batch: list[CaseRecord] = []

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

        for seq, group in groupby(cases, key=lambda item: item.sequence_id):
            if seq:
                await flush()
                replay_steps(list(group))
                continue
            for record in group:
                if record.request.method not in {"GET", "HEAD", "OPTIONS"}:
                    await flush()
                    results.append(replay(record))
                    continue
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


def replay_sequence(
    config: RunConfig,
    cases: Sequence[CaseRecord],
    document: dict[str, Any],
    sequence_id: str,
    *,
    session: Mapping[str, str] | None = None,
) -> list[CaseRecord]:
    """Replay one stored sequence, whether or not it contains a failure."""
    steps = sorted(
        (case for case in cases if case.sequence_id == sequence_id),
        key=lambda case: case.step_index or 0,
    )
    if not sequence_id or not steps or [c.step_index for c in steps] != list(range(len(steps))):
        raise ValueError("Unknown or incomplete sequence")
    return replay_cases(config, steps, document, session=session)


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

    completed = 0

    async def measure() -> None:
        slots = asyncio.Semaphore(limits.concurrency)
        position = 0

        async def worker() -> None:
            nonlocal position, completed
            while samples:
                case, op = samples[position % len(samples)]
                position += 1
                async with slots:
                    record = await asyncio.to_thread(execution.send, case, op, "performance")
                if record is None:
                    # The request policy rejected this sample. Never retry it.
                    samples[:] = [item for item in samples if item[0] is not case]
                    continue
                completed += 1
                if any(c.result == "fail" and c.name != "environment" for c in record.checks):
                    execution.capture(record, None)

        outcomes = await asyncio.gather(
            *(worker() for _ in range(limits.concurrency)), return_exceptions=True
        )
        failure = next((item for item in outcomes if isinstance(item, BaseException)), None)
        if isinstance(failure, StopRun) and str(failure) in ("requests", "time"):
            return
        if failure:
            raise failure
        raise ValueError("No valid performance samples")

    start = monotonic()
    try:
        asyncio.run(measure())
    finally:
        # A cancelled measurement keeps its duration too.
        elapsed = monotonic() - start
        execution.details.update(
            label=PERFORMANCE_LABEL,
            requests=completed,
            duration_seconds=elapsed,
            requests_per_second=completed / elapsed,
            concurrency=limits.concurrency,
            rate_limit_rps=limits.rate_limit_rps,
        )
