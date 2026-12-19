"""Single synchronous execution loop used by the CLI and worker."""

import http.client
import ipaddress
import json
import platform
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from importlib.metadata import version
from typing import Any

import schemathesis as st

from api_sentinel.contracts import CaseRecord, Operation, RunConfig, RunSummary
from api_sentinel.security.redact import credential_scope
from api_sentinel.security.targets import Pins, authorize, selected
from api_sentinel.spec.registry import Registry, digest, index
from api_sentinel.spec.validate import load

from .auth import Credentials
from .budget import Budget, StopRun
from .capture import metrics
from .events import Events, Sink
from .invariants import parse
from .phases.generate import Case, generate, user_cases
from .transport import Transport


class Execution:
    def __init__(self, row: RunSummary, sink: Sink, transport: Transport, events: Events):
        self.row = row
        self.sink = sink
        self.transport = transport
        self.events = events
        self.budget = transport.credentials.budget
        self.skipped = 0

    def capture(self, first: CaseRecord, final: CaseRecord | None) -> None:
        self.sink.failure(first, final)
        self.row.failures += 1
        self.events.emit(
            "failure",
            original_case_id=first.id,
            minimized_case_id=final.id if final else None,
            original_size=metrics(first.request.body),
            minimized_size=metrics(final.request.body) if final else None,
            classification="environment"
            if any(c.name == "environment" for c in first.checks)
            else None,
        )

    def send(self, case: Case, op: Operation, phase: str) -> CaseRecord | None:
        self.budget.poll()
        try:
            record = self.transport.send(case, op, phase)
        except ValueError:
            self.skipped += 1
            return None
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
        for phase in (
            "examples",
            "positive",
            "negative",
            "boundary",
            "user",
            "stateful",
            "performance",
        ):
            if not (bool(users) if phase == "user" else getattr(config.strategies, phase).enabled):
                continue
            self.budget.poll()
            self.events.emit("phase_started", phase=phase)
            if phase in ("stateful", "performance"):
                if phase not in hooks:
                    raise ValueError("Missing phase hook")
                hooks[phase](self, registry)
            else:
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
    hooks: Mapping[str, Callable[[Execution, Registry], None]] | None = None,
) -> RunSummary:
    config = RunConfig.model_validate(config)
    config.engine_versions = {
        name: version(name)
        for name in ("api-sentinel", "schemathesis", "hypothesis", "openapi-spec-validator")
    }
    budget = Budget(config.limits, sink.cancelled)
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
    sink.summary(row.model_copy(deep=True))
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
        target = config.target
        pins = Pins(target.env_kind == "local" or target.allow_private_network)
        pin = authorize(config, pins)
        if (
            config.strategies.negative.enabled or config.strategies.boundary.enabled
        ) and not ipaddress.ip_address(pin.address).is_loopback:
            raise ValueError("Generated negative and boundary fixtures require loopback")
        credentials = Credentials(config.auth, session or {}, pins, budget)
        transport = Transport(config, pin, credentials, row.id)
        transport.anonymous_fields += tuple(
            (item["in"], item["name"])
            for item in registry.security_schemes.values()
            if item.get("type") == "apiKey"
        )
        with credential_scope(values=credentials.masks(), headers=config.auth.credential_names()):
            execution = Execution(row, sink, transport, events)
            execution.execute(st.openapi.from_dict(validated), registry, user_yaml, hooks or {})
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
    sink.summary(row)
    events.emit(
        {"completed": "run_done", "cancelled": "run_cancelled", "error": "run_error"}[row.status],
        reason=reason,
        requests=budget.count,
        cases=row.cases,
    )
    return row
