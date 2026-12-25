"""Transactional adapters between the SQLite schema and versioned contracts."""

import hashlib
import json
import platform
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from itertools import batched
from time import monotonic
from typing import TYPE_CHECKING, Any, overload
from uuid import uuid4

from sqlalchemy import Engine, Select, func, select, text, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from api_sentinel.analysis import coverage, grouping, perf_stats, preflight, regression
from api_sentinel.contracts import api as a
from api_sentinel.contracts import config as c
from api_sentinel.contracts import results as r
from api_sentinel.security.redact import clean_text, redact, redact_fields, redact_record
from api_sentinel.spec.registry import declared_schemes, security_schemes

from . import models as m
from . import owner
from .capture import run_scope, safe_case
from .database import database, migrate

if TYPE_CHECKING:
    from api_sentinel.engine.events import Sink as WorkerSink

ACTIVE = ("queued", "running")
SUMMARY_ATTEMPTS = 5
TERMINAL = {
    "completed": "run_done",
    "cancelled": "run_cancelled",
    "interrupted": "run_error",
    "error": "run_error",
}


class Missing(LookupError):
    pass


class Conflict(ValueError):
    pass


def finished(row: m.Run) -> Conflict:
    """Refuse a write to a run that has ended, and say how it ended."""
    reason = row.stats_json.get("reason")
    return Conflict(f"Run is already finished: {row.status}{f' ({reason})' if reason else ''}")


def now() -> datetime:
    return datetime.now(UTC)


@overload
def aware(value: datetime) -> datetime: ...


@overload
def aware(value: None) -> None: ...


def aware(value: datetime | None) -> datetime | None:
    return value.replace(tzinfo=UTC) if value is not None and value.tzinfo is None else value


def require[T: m.Base](db: Session, model: type[T], key: str) -> T:
    row = db.get(model, key)
    if row is None:
        raise Missing(f"{model.__tablename__} not found")
    return row


def filtered[T: m.Base](query: Select[T], column: Any, identifier: str | None) -> Select[T]:
    return query if identifier is None else query.where(column == identifier)


def serializable(data: Any) -> bytes:
    return json.dumps(
        data, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    ).encode()


class Repository:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine
        self.sessions: dict[str, str] = {}
        self.beats: dict[str, float] = {}

    @classmethod
    def open(cls) -> "Repository":
        engine = database()
        try:
            migrate(engine)
        except BaseException:
            engine.dispose()
            raise
        return cls(engine)

    @contextmanager
    def session(self, *, write: bool = False) -> Iterator[Session]:
        with Session(self.engine) as db, db.begin():
            if write:
                db.execute(text("BEGIN IMMEDIATE"))
            yield db

    def projects(self) -> list[a.Project]:
        with self.session() as db:
            return [
                a.Project(id=row.id, name=row.name, created_at=aware(row.created_at))
                for row in db.scalars(
                    select(m.Project).order_by(m.Project.created_at, m.Project.id)
                )
            ]

    def project(self, identifier: str, name: str | None = None) -> a.Project:
        with self.session(write=name is not None) as db:
            row = require(db, m.Project, identifier)
            if name is not None:
                row.name = redact(name)
            return a.Project(id=row.id, name=row.name, created_at=aware(row.created_at))

    def create_project(self, name: str) -> a.Project:
        result = a.Project(id=uuid4().hex, name=redact(name), created_at=now())
        with self.session(write=True) as db:
            db.add(m.Project(**result.model_dump()))
        return result

    def delete_project(self, identifier: str) -> None:
        with self.session(write=True) as db:
            row = require(db, m.Project, identifier)
            if db.scalar(
                select(m.Run.id)
                .where(m.Run.project_id == identifier, m.Run.status.in_(ACTIVE))
                .limit(1)
            ):
                raise Conflict("Cancel active runs before deleting this project")
            db.delete(row)

    def specs(self, project_id: str | None) -> list[a.Specification]:
        with self.session() as db:
            query = filtered(select(m.Spec), m.Spec.project_id, project_id).order_by(
                m.Spec.name, m.Spec.id
            )
            return [
                a.Specification.model_validate(row, from_attributes=True)
                for row in db.scalars(query)
            ]

    def spec(self, identifier: str) -> a.Specification:
        with self.session() as db:
            return a.Specification.model_validate(
                require(db, m.Spec, identifier), from_attributes=True
            )

    def versions(self, spec_id: str) -> list[a.SpecVersion]:
        with self.session() as db:
            require(db, m.Spec, spec_id)
            return [
                version_record(row)
                for row in db.scalars(
                    select(m.SpecVersion)
                    .where(m.SpecVersion.spec_id == spec_id)
                    .order_by(m.SpecVersion.imported_at, m.SpecVersion.id)
                )
            ]

    def add_version(
        self,
        body: a.SpecImport,
        document: dict[str, Any],
        operations: list[a.Operation],
        source_ref: str,
        *,
        spec_id: str | None = None,
    ) -> a.SpecVersion:
        raw = serializable(document)
        with self.session(write=True) as db:
            require(db, m.Project, body.project_id)
            if spec_id is None:
                spec_id = uuid4().hex
                db.add(m.Spec(id=spec_id, project_id=body.project_id, name=body.name))
                db.flush()
            elif require(db, m.Spec, spec_id).project_id != body.project_id:
                raise Missing("Specification does not belong to this project")
            row = m.SpecVersion(
                id=uuid4().hex,
                spec_id=spec_id,
                label=body.label,
                sha256=hashlib.sha256(raw).hexdigest(),
                source_kind=body.source_kind,
                source_ref=redact(source_ref),
                raw_json=raw,
                imported_at=now(),
                openapi_version=document.get("openapi") or document["swagger"],
                unsupported_json=sorted({item for op in operations for item in op.unsupported}),
            )
            db.add(row)
            db.flush()
            for op in operations:
                db.add(
                    m.Operation(
                        id=uuid4().hex,
                        spec_version_id=row.id,
                        operation_id=op.operation_id,
                        method=op.method,
                        path=op.path,
                        tags=op.tags,
                        summary=op.summary,
                        security_json=op.security,
                        schema_refs_json=op.model_dump(mode="json"),
                    )
                )
            return version_record(row)

    def document(
        self, version_id: str, *, project_id: str | None = None, spec_id: str | None = None
    ) -> dict[str, Any]:
        with self.session() as db:
            row = require(db, m.SpecVersion, version_id)
            if spec_id is not None and row.spec_id != spec_id:
                raise Missing("Version does not belong to this specification")
            if project_id is not None and require(db, m.Spec, row.spec_id).project_id != project_id:
                raise Missing("Version does not belong to this project")
            return dict(json.loads(row.raw_json))

    def spec_source(self, version_id: str) -> tuple[str, str]:
        """How a version was imported, and the URL or name kept for it."""
        with self.session() as db:
            row = require(db, m.SpecVersion, version_id)
            return row.source_kind, row.source_ref

    def delete_version(self, spec_id: str, version_id: str) -> None:
        with self.session(write=True) as db:
            row = require(db, m.SpecVersion, version_id)
            if row.spec_id != spec_id:
                raise Missing("Version does not belong to this specification")
            if db.scalar(select(m.Run.id).where(m.Run.spec_version_id == version_id).limit(1)):
                raise Conflict("Delete the runs that reference this version first")
            db.delete(row)

    def operations(self, version_id: str, *, spec_id: str | None = None) -> list[a.Operation]:
        with self.session() as db:
            version = require(db, m.SpecVersion, version_id)
            if spec_id is not None and version.spec_id != spec_id:
                raise Missing("Version does not belong to this specification")
            totals: dict[str, int] = {}
            exercised: set[str] = set()
            if spec_id is not None:
                count = (
                    select(m.Failure.operation_id, func.count(m.Failure.id))
                    .join(m.Run)
                    .join(m.SpecVersion)
                    .where(m.SpecVersion.spec_id == version.spec_id)
                    .group_by(m.Failure.operation_id)
                )
                totals = {operation_id: count for operation_id, count in db.execute(count)}
                for stats in db.scalars(
                    select(m.Run.stats_json).where(m.Run.spec_version_id == version_id)
                ):
                    exercised.update(stats.get("tested_operations", []))
                exercised.update(
                    db.scalars(
                        select(m.CaseRecord.operation_id)
                        .join(m.Run)
                        .where(m.Run.spec_version_id == version_id)
                        .distinct()
                    )
                )
            schemes = declared_schemes(json.loads(version.raw_json))
            return [
                operation_record(row).model_copy(
                    update={
                        "failure_count": totals.get(row.operation_id, 0),
                        "coverage": float(row.operation_id in exercised),
                        "security_schemes": [
                            scheme
                            for scheme in schemes
                            if any(scheme.id in item for item in row.security_json)
                        ],
                    }
                )
                for row in db.scalars(
                    select(m.Operation)
                    .where(m.Operation.spec_version_id == version_id)
                    .order_by(m.Operation.path, m.Operation.method, m.Operation.operation_id)
                )
            ]

    def targets(self, project_id: str | None) -> list[a.SavedTarget]:
        with self.session() as db:
            query = filtered(
                select(m.Target).where(~m.Target.archived), m.Target.project_id, project_id
            )
            return [
                target_record(row) for row in db.scalars(query.order_by(m.Target.name, m.Target.id))
            ]

    def target(self, identifier: str) -> a.SavedTarget:
        with self.session() as db:
            row = require(db, m.Target, identifier)
            if row.archived:
                raise Missing("Target not found")
            return target_record(row)

    def save_target(self, body: a.TargetInput, identifier: str | None = None) -> a.SavedTarget:
        with self.session(write=True) as db:
            require(db, m.Project, body.project_id)
            fields = target_fields(body.project_id, body)
            if identifier is None:
                row = m.Target(id=uuid4().hex, archived=False, **fields)
                db.add(row)
            else:
                row = require(db, m.Target, identifier)
                if row.archived or row.project_id != body.project_id:
                    raise Missing("Target not found in this project")
                for key, value in fields.items():
                    setattr(row, key, value)
            return target_record(row)

    def delete_target(self, identifier: str) -> None:
        with self.session(write=True) as db:
            row = require(db, m.Target, identifier)
            if row.archived:
                raise Missing("Target not found")
            if db.scalar(select(m.Run.id).where(m.Run.target_id == identifier).limit(1)):
                row.archived = True
            else:
                db.delete(row)

    def configs(self, project_id: str | None) -> list[a.SavedConfig]:
        with self.session() as db:
            query = filtered(select(m.RunConfig), m.RunConfig.project_id, project_id)
            return [
                a.SavedConfig(
                    id=row.id, name=row.name, config=c.RunConfig.model_validate(row.config_json)
                )
                for row in db.scalars(query.order_by(m.RunConfig.name, m.RunConfig.id))
            ]

    def save_config(self, body: a.ConfigInput) -> a.SavedConfig:
        with self.session(write=True) as db:
            check_version(db, body.config)
            result = a.SavedConfig(id=uuid4().hex, name=redact(body.name), config=body.config)
            db.add(
                m.RunConfig(
                    id=result.id,
                    project_id=body.config.project_id,
                    name=result.name,
                    config_json=body.config.model_dump(mode="json", by_alias=True),
                )
            )
            return result

    def delete_config(self, identifier: str) -> None:
        with self.session(write=True) as db:
            db.delete(require(db, m.RunConfig, identifier))

    def runs(self, project_id: str | None) -> list[r.RunSummary]:
        with self.session() as db:
            query = filtered(select(m.Run), m.Run.project_id, project_id)
            return [run_summary(db, row) for row in db.scalars(query.order_by(*run_order()))]

    def run(self, identifier: str) -> r.RunSummary:
        with self.session() as db:
            return run_summary(db, require(db, m.Run, identifier))

    def session_values(self, config: c.RunConfig) -> dict[str, str]:
        keys = {ref[8:] for ref in config.auth.references().values() if ref.startswith("session:")}
        try:
            return {key: self.sessions[key] for key in keys}
        except KeyError:
            raise Conflict("Session credential unavailable") from None

    def preflight(self, config: c.RunConfig) -> preflight.Preflight:
        with self.session() as db:
            check_version(db, config)
        return preflight.assess(
            config,
            self.operations(config.spec_version_id),
            security_schemes(self.document(config.spec_version_id)),
        )

    def create_run(self, config: c.RunConfig, *, identifier: str | None = None) -> r.RunSummary:
        try:
            regression.options(config)
            if perf_stats.thresholds(config).p95_ms:
                perf_stats.validate_keys(config, self.operations(config.spec_version_id))
        except ValueError:
            raise Conflict("Invalid regression or performance options") from None
        checked = self.preflight(config)
        with run_scope(config.auth), self.session(write=True) as db:
            version = check_version(db, config)
            target = m.Target(
                id=uuid4().hex, archived=True, **target_fields(config.project_id, config.target)
            )
            db.add(target)
            db.flush()
            row = m.Run(
                id=identifier or uuid4().hex,
                project_id=config.project_id,
                spec_version_id=version.id,
                target_id=target.id,
                config_json=config.model_dump(mode="json", by_alias=True),
                seed=config.seed,
                status="queued",
                created_at=now(),
                started_at=None,
                finished_at=None,
                versions_json=config.engine_versions,
                env_json=environment(),
                stats_json={
                    "spec_sha256": version.sha256,
                    "warnings": [item.model_dump(mode="json") for item in checked.warnings],
                    "limitations": checked.limitations,
                },
                cancel_requested=False,
                owner=owner.current(),
                heartbeat=now(),
            )
            db.add(row)
            db.flush()
            return run_summary(db, row)

    def delete_run(self, identifier: str) -> None:
        with self.session(write=True) as db:
            row = require(db, m.Run, identifier)
            if row.status in ACTIVE:
                raise Conflict("Cancel the run before deleting it")
            affected = set(
                db.scalars(select(m.Failure.group_id).where(m.Failure.run_id == identifier))
            )
            target = db.get(m.Target, row.target_id)
            db.delete(row)
            db.flush()
            for group_id in affected:
                recompute_group(db, group_id)
            if (
                target
                and target.archived
                and not db.scalar(select(m.Run.id).where(m.Run.target_id == target.id).limit(1))
            ):
                db.delete(target)

    def events(self, run_id: str, after: int, *, limit: int = 250) -> tuple[list[r.Event], bool]:
        with self.session() as db:
            # SQLite's legacy transaction mode does not start a read transaction on SELECT.
            db.execute(text("BEGIN"))
            row = require(db, m.Run, run_id)
            query = (
                select(m.Event)
                .where(m.Event.run_id == run_id, m.Event.seq > after)
                .order_by(m.Event.seq)
                .limit(limit)
            )
            return [
                r.Event.model_validate(
                    {
                        "run_id": item.run_id,
                        "seq": item.seq,
                        "ts": aware(item.ts),
                        "type": item.type,
                        "payload": item.payload_json,
                    }
                )
                for item in db.scalars(query)
            ], row.status not in ACTIVE

    def append_event(self, run_id: str, event_type: str, payload: r.Data) -> r.Event:
        with self.session(write=True) as db:
            row = require(db, m.Run, run_id)
            if row.status not in ACTIVE:
                raise finished(row)
            config = c.RunConfig.model_validate(row.config_json)
            with run_scope(config.auth):
                return add_event(db, run_id, event_type, payload)

    def mark_running(self, run_id: str) -> r.RunSummary:
        with self.session(write=True) as db:
            row = require(db, m.Run, run_id)
            if row.status == "queued" and not row.cancel_requested:
                row.status = "running"
                row.started_at = now()
                row.owner, row.heartbeat = owner.current(), now()
                add_event(
                    db,
                    run_id,
                    "run_started",
                    {
                        "allow_unsafe_production": row.config_json.get(
                            "allow_unsafe_production", False
                        ),
                        "seed": row.config_json["seed"],
                    },
                )
            return run_summary(db, row)

    def request_cancel(self, run_id: str) -> r.RunSummary:
        with self.session(write=True) as db:
            row = require(db, m.Run, run_id)
            if row.status in ACTIVE:
                row.cancel_requested = True
            return run_summary(db, row)

    def cancelled(self, run_id: str) -> bool:
        # The engine asks before every request, which makes this the sign that it is alive.
        if monotonic() - self.beats.get(run_id, float("-inf")) >= owner.BEAT_SECONDS:
            self.beats[run_id] = monotonic()
            with suppress(OperationalError):  # A busy database only delays the next beat.
                self.beat([run_id])
        with self.session() as db:
            row = require(db, m.Run, run_id)
            return row.cancel_requested or row.status not in ACTIVE

    def beat(self, run_ids: list[str]) -> None:
        """Say that this process still runs these runs. It cannot speak for another owner."""
        with self.session(write=True) as db:
            db.execute(
                update(m.Run)
                .where(
                    m.Run.id.in_(run_ids),
                    m.Run.status.in_(ACTIVE),
                    m.Run.owner == owner.current(),
                )
                .values(heartbeat=now())
            )

    def claim(self, run_id: str) -> None:
        """Make this process the owner of a run that another one started for it."""
        with self.session(write=True) as db:
            row = require(db, m.Run, run_id)
            if row.status != "running":
                raise Conflict("Run is not active")
            row.owner, row.heartbeat = owner.current(), now()

    def finish_run(self, run_id: str, status: str, *, reason: str | None = None) -> r.RunSummary:
        """End a run. Its summary is computed before the write lock is taken (D-log-68)."""
        for attempt in range(SUMMARY_ATTEMPTS):
            with self.session() as db:
                db.execute(text("BEGIN"))
                row = require(db, m.Run, run_id)
                if row.status not in ACTIVE:
                    return run_summary(db, row)
                prepared = prepare(db, row, completed=status == "completed")
            with self.session(write=True) as db:
                row = require(db, m.Run, run_id)
                if row.status not in ACTIVE:
                    return run_summary(db, row)
                if prepared.basis != basis(db, row):
                    if attempt < SUMMARY_ATTEMPTS - 1:
                        continue
                    # Something keeps writing to the run. Hold the lock rather than loop.
                    prepared = prepare(db, row, completed=status == "completed")
                if row.cancel_requested and status in {"completed", "interrupted"}:
                    status = "cancelled"
                finish(db, row, status, reason, prepared)
                return run_summary(db, row)
        raise AssertionError("unreachable")

    def interrupt_active(self) -> None:
        """End the runs whose process is gone. Another live process may share this database."""
        with self.session() as db:
            query = select(m.Run.id, m.Run.owner, m.Run.heartbeat)
            rows = db.execute(query.where(m.Run.status.in_(ACTIVE))).all()
        for run_id, holder, heartbeat in rows:
            if owner.gone(holder, aware(heartbeat), now()):
                self.finish_run(
                    run_id,
                    "interrupted",
                    reason="The process that ran it stopped before the run finished",
                )

    def record_link(self, run_id: str, operation_id: str, label: str) -> None:
        with self.session(write=True) as db:
            row = require(db, m.Run, run_id)
            with run_scope(c.RunConfig.model_validate(row.config_json).auth):
                hits = {tuple(hit) for hit in row.stats_json.get("link_hits", [])}
                hits.add((redact(operation_id), redact(label)))
                row.stats_json = {**row.stats_json, "link_hits": sorted(hits)}
                db.flush()

    def cases(self, run_id: str) -> list[r.CaseRecord]:
        with self.session() as db:
            require(db, m.Run, run_id)
            return run_cases(db, run_id)

    def save_case(self, case: r.CaseRecord) -> r.CaseRecord:
        with self.session(write=True) as db:
            row = require(db, m.Run, case.run_id)
            if row.status not in ACTIVE:
                raise finished(row)
            config = c.RunConfig.model_validate(row.config_json)
            with run_scope(config.auth):
                safe = safe_case(case)
                existing = db.get(m.CaseRecord, safe.id)
                if existing is not None:
                    if case_record(existing) != safe:
                        raise Conflict("Case ID is already in use")
                    return safe
                db.add(
                    m.CaseRecord(
                        id=safe.id,
                        run_id=safe.run_id,
                        operation_id=safe.operation_id,
                        phase=safe.phase,
                        kind=safe.kind,
                        request_json=safe.request.model_dump(mode="json"),
                        response_json=safe.response.model_dump(mode="json")
                        if safe.response
                        else None,
                        elapsed_ms=safe.elapsed_ms,
                        checks_json=[item.model_dump(mode="json") for item in safe.checks],
                        sequence_id=safe.sequence_id,
                        step_index=safe.step_index,
                        in_corpus=False,
                        timestamp=safe.timestamp,
                    )
                )
                sample = perf_stats.sample(safe)
                db.add(
                    m.PerfSample(
                        run_id=safe.run_id,
                        operation_id=sample.operation_id,
                        elapsed_ms=sample.elapsed_ms,
                        ok=sample.ok,
                        timeout=sample.timeout,
                    )
                )
                db.flush()
                return safe

    def failures(
        self, *, project_id: str | None = None, run_id: str | None = None
    ) -> list[r.Failure]:
        with self.session() as db:
            query = select(m.Failure).join(m.Run)
            if run_id is not None:
                require(db, m.Run, run_id)
                query = query.where(m.Failure.run_id == run_id)
            query = filtered(query, m.Run.project_id, project_id)
            return [
                r.Failure.model_validate(item, from_attributes=True)
                for item in db.scalars(query.order_by(*run_order(), text("failure.rowid")))
            ]

    def failure(self, failure_id: str) -> r.Failure:
        with self.session() as db:
            return r.Failure.model_validate(
                require(db, m.Failure, failure_id), from_attributes=True
            )

    def failure_cases(self, failure_id: str) -> tuple[r.CaseRecord, r.CaseRecord | None]:
        with self.session() as db:
            row = require(db, m.Failure, failure_id)
            original = case_record(require(db, m.CaseRecord, row.original_case_id))
            minimized = (
                case_record(require(db, m.CaseRecord, row.minimized_case_id))
                if row.minimized_case_id
                else None
            )
            return original, minimized

    def save_failure(self, failure: r.Failure) -> r.Failure:
        with self.session(write=True) as db:
            row = require(db, m.Run, failure.run_id)
            if row.status not in ACTIVE:
                raise finished(row)
            with run_scope(c.RunConfig.model_validate(row.config_json).auth):
                for case_id in filter(None, (failure.original_case_id, failure.minimized_case_id)):
                    case = require(db, m.CaseRecord, case_id)
                    if case.run_id != row.id or case.operation_id != failure.operation_id:
                        raise Conflict("Failure case does not belong to the run and operation")
                if existing := db.get(m.Failure, failure.id):
                    persisted = r.Failure.model_validate(existing, from_attributes=True)
                    if persisted.model_dump(exclude={"group_id"}) != redact(
                        failure.model_dump(exclude={"group_id"})
                    ):
                        raise Conflict("Failure ID is already in use")
                    return persisted
                from .groups import save_grouped

                return save_grouped(db, row, failure)

    def groups(self, project_id: str | None, *, run_id: str | None = None) -> list[r.FailureGroup]:
        """A project's groups, or only those one run observed."""
        with self.session() as db:
            query = filtered(select(m.FailureGroup), m.FailureGroup.project_id, project_id)
            if run_id is not None:
                require(db, m.Run, run_id)
                query = query.where(
                    m.FailureGroup.id.in_(
                        select(m.Failure.group_id).where(m.Failure.run_id == run_id)
                    )
                )
            return [
                group_record(db, item, run_id)
                for item in db.scalars(query.order_by(m.FailureGroup.fingerprint))
            ]

    def group(self, identifier: str, *, run_id: str | None = None) -> r.FailureGroup:
        with self.session() as db:
            if run_id is not None:
                require(db, m.Run, run_id)
            return group_record(db, require(db, m.FailureGroup, identifier), run_id)

    def coverage(self, run_id: str) -> r.CoverageReport:
        with self.session() as db:
            return run_coverage(db, require(db, m.Run, run_id))

    def performance(self, run_id: str) -> r.PerfSummary:
        with self.session() as db:
            return run_performance(db, require(db, m.Run, run_id))

    def report(self, run_id: str) -> r.Report:
        with self.session() as db:
            db.execute(text("BEGIN"))
            row = require(db, m.Run, run_id)
            failures = [
                r.Failure.model_validate(item, from_attributes=True)
                for item in db.scalars(
                    select(m.Failure)
                    .where(m.Failure.run_id == run_id)
                    .order_by(text("failure.rowid"))
                )
            ]
            groups = db.scalars(
                select(m.FailureGroup)
                .where(m.FailureGroup.id.in_({item.group_id for item in failures}))
                .order_by(m.FailureGroup.fingerprint)
            )
            limitations: list[str] = [
                f"Unsupported spec construct: {item}"
                for item in require(db, m.SpecVersion, row.spec_version_id).unsupported_json
            ]
            limitations.extend(row.stats_json.get("limitations", []))
            limitations.extend(row.stats_json.get("unevaluated_thresholds", []))
            if row.status != "completed":
                limitations.append(f"Run status: {row.status}. Results may be partial.")
            if row.stats_json.get("pruned"):
                limitations.append("Retention kept failures, the replay corpus and run summaries.")
            return r.Report(
                run=run_summary(db, row),
                failures=failures,
                groups=[group_record(db, item, run_id) for item in groups],
                coverage=run_coverage(db, row),
                performance=run_performance(db, row),
                limitations=limitations,
                phases=run_phases(db, run_id),
            )

    def comparisons(
        self, project_id: str | None, *, run_id: str | None = None
    ) -> list[r.RegressionReport]:
        with self.session() as db:
            query = filtered(select(m.Comparison), m.Comparison.project_id, project_id)
            if run_id is not None:
                query = query.where((m.Comparison.run_a == run_id) | (m.Comparison.run_b == run_id))
            return [
                r.RegressionReport.model_validate(row.result_json)
                for row in db.scalars(
                    query.order_by(m.Comparison.created_at.desc(), m.Comparison.id)
                )
            ]

    def comparison(self, identifier: str) -> r.RegressionReport:
        with self.session() as db:
            return r.RegressionReport.model_validate(
                require(db, m.Comparison, identifier).result_json
            )

    def save_comparison(self, report: r.RegressionReport) -> r.RegressionReport:
        with self.session(write=True) as db:
            old, new = [
                require(db, m.Run, identifier) for identifier in (report.run_a, report.run_b)
            ]
            if old.project_id != report.project_id or new.project_id != report.project_id:
                raise Missing("Run does not belong to this project")
            with (
                run_scope(c.RunConfig.model_validate(old.config_json).auth),
                run_scope(c.RunConfig.model_validate(new.config_json).auth),
            ):
                db.add(
                    m.Comparison(
                        id=report.id,
                        project_id=report.project_id,
                        run_a=report.run_a,
                        run_b=report.run_b,
                        kind=report.kind,
                        created_at=now(),
                        result_json=redact_record(report),
                    )
                )
                db.flush()
        return self.comparison(report.id)

    def diffs(
        self, project_id: str | None, *, version_id: str | None = None
    ) -> list[r.SpecDiffReport]:
        with self.session() as db:
            query = filtered(select(m.SpecDiff), m.SpecDiff.project_id, project_id)
            if version_id is not None:
                query = query.where(
                    (m.SpecDiff.old_version_id == version_id)
                    | (m.SpecDiff.new_version_id == version_id)
                )
            return [
                r.SpecDiffReport.model_validate(row.result_json)
                for row in db.scalars(query.order_by(m.SpecDiff.created_at.desc(), m.SpecDiff.id))
            ]

    def diff(self, identifier: str) -> r.SpecDiffReport:
        with self.session() as db:
            return r.SpecDiffReport.model_validate(require(db, m.SpecDiff, identifier).result_json)

    def save_diff(self, report: r.SpecDiffReport) -> r.SpecDiffReport:
        with self.session(write=True) as db:
            for identifier in (report.old_version_id, report.new_version_id):
                version = require(db, m.SpecVersion, identifier)
                if require(db, m.Spec, version.spec_id).project_id != report.project_id:
                    raise Missing("Version does not belong to this project")
            db.add(
                m.SpecDiff(
                    id=report.id,
                    project_id=report.project_id,
                    old_version_id=report.old_version_id,
                    new_version_id=report.new_version_id,
                    oasdiff_version=report.oasdiff_version,
                    created_at=now(),
                    result_json=report.model_dump(mode="json"),
                )
            )
        return self.diff(report.id)

    def record_exports(self, run_id: str, files: dict[str, str]) -> None:
        with self.session(write=True) as db:
            row = require(db, m.Run, run_id)
            with run_scope(c.RunConfig.model_validate(row.config_json).auth):
                db.add_all(
                    m.Report(
                        id=uuid4().hex,
                        run_id=run_id,
                        format=fmt,
                        path=redact(path),
                        created_at=now(),
                    )
                    for fmt, path in files.items()
                )
                db.flush()

    def settings(self, body: a.Settings | None = None) -> a.Settings:
        with self.session(write=body is not None) as db:
            row = db.get(m.Settings, 1)
            if body is None:
                return (
                    a.Settings.model_validate(row, from_attributes=True)
                    if row
                    else a.Settings.model_validate({})
                )
            if row is None:
                db.add(m.Settings(id=1, **body.model_dump()))
            else:
                row.retention_runs = body.retention_runs
                row.max_concurrent_runs = body.max_concurrent_runs
            return body


def version_record(row: m.SpecVersion) -> a.SpecVersion:
    return a.SpecVersion.model_validate(
        {
            "security_schemes": declared_schemes(json.loads(row.raw_json)),
            "id": row.id,
            "spec_id": row.spec_id,
            "label": row.label,
            "sha256": row.sha256,
            "source_kind": row.source_kind,
            "source_ref": row.source_ref,
            "openapi_version": row.openapi_version,
            "imported_at": aware(row.imported_at),
            "unsupported": row.unsupported_json,
        }
    )


def operation_record(row: m.Operation) -> a.Operation:
    fields = dict(row.schema_refs_json) if isinstance(row.schema_refs_json, dict) else {}
    return a.Operation(
        operation_id=row.operation_id,
        method=row.method,
        path=row.path,
        tags=row.tags,
        summary=row.summary or "",
        description=fields.get("description", ""),
        parameters=fields.get("parameters", []),
        request=fields.get("request", {}),
        responses=fields.get("responses", {}),
        security=row.security_json,
        links=fields.get("links", {}),
        unsupported=fields.get("unsupported", []),
        coverage=0.0,
        failure_count=0,
    )


def target_fields(project_id: str, target: c.Target) -> dict[str, Any]:
    if target.base_url.host not in {"localhost", "127.0.0.1", "[::1]", "::1"} and (
        not target.authorized_by.strip() or target.authorized_at > now()
    ):
        raise Conflict("Provide a name and an authorization time at or before the current time")
    return {
        "project_id": project_id,
        "name": target.name,
        "base_url": str(target.base_url),
        "env_kind": target.env_kind,
        "authorized_by": target.authorized_by,
        "authorized_at": target.authorized_at,
        "allow_private": target.allow_private_network,
        "allowed_methods": target.allowed_methods,
        "extra_allowed_hosts": target.extra_allowed_hosts,
    }


def target_record(row: m.Target) -> a.SavedTarget:
    return a.SavedTarget.model_validate(
        {
            "id": row.id,
            "project_id": row.project_id,
            "name": row.name,
            "base_url": row.base_url,
            "env_kind": row.env_kind,
            "authorized_by": row.authorized_by,
            "authorized_at": aware(row.authorized_at),
            "allow_private_network": row.allow_private,
            "allowed_methods": row.allowed_methods,
            "extra_allowed_hosts": row.extra_allowed_hosts,
        }
    )


def check_version(db: Session, config: c.RunConfig) -> m.SpecVersion:
    row = require(db, m.SpecVersion, config.spec_version_id)
    if require(db, m.Spec, row.spec_id).project_id != config.project_id:
        raise Missing("Version does not belong to this project")
    return row


def run_order() -> tuple[Any, Any]:
    return func.coalesce(m.Run.created_at, m.Run.started_at, m.Run.finished_at).desc(), text(
        "run.rowid DESC"
    )


def group_record(db: Session, row: m.FailureGroup, run_id: str | None) -> r.FailureGroup:
    failure = require(db, m.Failure, row.representative_failure_id)
    case = require(db, m.CaseRecord, failure.original_case_id)
    first = require(db, m.Run, row.first_seen_run)
    in_run = None
    if run_id is not None:
        in_run = db.scalar(
            select(func.count())
            .select_from(m.Failure)
            .where(m.Failure.group_id == row.id, m.Failure.run_id == run_id)
        )
    return grouping.described(
        r.FailureGroup.model_validate(row, from_attributes=True),
        r.Failure.model_validate(failure, from_attributes=True),
        case_record(case),
        first_seen=aware(first.started_at or first.created_at),
        occurrences_in_run=in_run,
    )


def environment() -> dict[str, str]:
    return {"os": platform.platform(), "python": platform.python_version()}


def run_summary(db: Session, row: m.Run) -> r.RunSummary:
    stats = row.stats_json
    version = require(db, m.SpecVersion, row.spec_version_id)
    if {"cases", "failures", "unique_groups"} <= stats.keys():
        cases, failures, groups = stats["cases"], stats["failures"], stats["unique_groups"]
    else:
        cases = db.scalar(
            select(func.count()).select_from(m.CaseRecord).where(m.CaseRecord.run_id == row.id)
        )
        failures, groups = db.execute(
            select(func.count(m.Failure.id), func.count(func.distinct(m.Failure.group_id))).where(
                m.Failure.run_id == row.id
            )
        ).one()
    return r.RunSummary.model_validate(
        {
            "id": row.id,
            "config": c.RunConfig.model_validate(row.config_json),
            "spec_sha256": stats.get("spec_sha256") or version.sha256,
            "spec_label": version.label,
            "environment": row.env_json,
            "status": row.status,
            "started_at": aware(row.started_at),
            "finished_at": aware(row.finished_at),
            "cases": cases or 0,
            "failures": failures,
            "unique_groups": groups,
            "passed": stats.get("passed"),
            "warnings": stats.get("warnings", []),
            "reason": stats.get("reason"),
        }
    )


def add_event(db: Session, run_id: str, event_type: str, payload: r.Data) -> r.Event:
    seq = db.scalar(select(func.max(m.Event.seq)).where(m.Event.run_id == run_id)) or 0
    same_run = [row.seq for row in db.new if isinstance(row, m.Event) and row.run_id == run_id]
    event = r.Event.model_validate(
        {
            "run_id": run_id,
            "seq": max([seq, *same_run]) + 1,
            "ts": now(),
            "type": event_type,
            "payload": redact_fields(payload),
        }
    )
    db.add(
        m.Event(
            run_id=run_id, seq=event.seq, ts=event.ts, type=event.type, payload_json=event.payload
        )
    )
    return event


def case_record(row: m.CaseRecord) -> r.CaseRecord:
    return r.CaseRecord.model_validate(
        {
            "id": row.id,
            "run_id": row.run_id,
            "operation_id": row.operation_id,
            "phase": row.phase,
            "kind": row.kind,
            "request": row.request_json,
            "response": row.response_json,
            "elapsed_ms": row.elapsed_ms,
            "checks": row.checks_json,
            "sequence_id": row.sequence_id,
            "step_index": row.step_index,
            "timestamp": row.timestamp,
        }
    )


def run_cases(db: Session, run_id: str) -> list[r.CaseRecord]:
    return [
        case_record(item)
        for item in db.scalars(
            select(m.CaseRecord)
            .where(m.CaseRecord.run_id == run_id)
            .order_by(text("case_record.rowid"))
        )
    ]


def run_coverage(
    db: Session, row: m.Run, cases: list[r.CaseRecord] | None = None
) -> r.CoverageReport:
    if saved := row.stats_json.get("coverage"):
        report = r.CoverageReport.model_validate(saved)
        for item in report.operations:
            if "documented_statuses_observed" not in item.model_fields_set:
                item.documented_statuses_observed = len(
                    coverage.documented_status_hits(
                        item.documented_statuses, item.observed_statuses
                    )
                )
        return report
    ops = (
        operation_record(op)
        for op in db.scalars(
            select(m.Operation)
            .where(m.Operation.spec_version_id == row.spec_version_id)
            .order_by(m.Operation.operation_id)
        )
    )
    hits = row.stats_json.get("link_hits", [])
    return coverage.summarize(
        row.id, ops, run_cases(db, row.id) if cases is None else cases, link_hits=hits
    )


def run_performance(
    db: Session, row: m.Run, cases: list[r.CaseRecord] | None = None
) -> r.PerfSummary:
    if saved := row.stats_json.get("performance"):
        return r.PerfSummary.model_validate(saved)
    samples = [
        perf_stats.Sample(item.operation_id, item.elapsed_ms, item.ok, item.timeout)
        for item in db.scalars(select(m.PerfSample).where(m.PerfSample.run_id == row.id))
    ]
    if not samples:
        samples = [
            perf_stats.sample(case) for case in (run_cases(db, row.id) if cases is None else cases)
        ]
    if cases is None:
        query = select(m.CaseRecord.operation_id, func.count()).where(
            m.CaseRecord.run_id == row.id, m.CaseRecord.phase == "performance"
        )
        measured = dict(db.execute(query.group_by(m.CaseRecord.operation_id)).all())
    else:
        measured = perf_stats.measured_counts(cases)
    seconds = perf_stats.performance_seconds(run_phases(db, row.id))
    return perf_stats.summarize(row.id, samples, seconds, measured)


def run_phases(db: Session, run_id: str) -> list[r.PhaseSummary]:
    query = select(m.Event.payload_json).where(
        m.Event.run_id == run_id, m.Event.type == "phase_done"
    )
    return [perf_stats.phase_summary(item) for item in db.scalars(query.order_by(m.Event.seq))]


@dataclass(frozen=True)
class Prepared:
    """What finishing a run writes, computed without blocking other writers."""

    basis: tuple[Any, ...]
    stats: dict[str, Any]
    threshold_failures: list[r.Failure]
    marks: dict[bool, list[str]]


def basis(db: Session, row: m.Run) -> tuple[Any, ...]:
    """What a summary was computed from. A difference means that it is out of date."""
    counts = [
        db.scalar(select(func.count()).select_from(table).where(table.run_id == row.id))
        for table in (m.CaseRecord, m.Failure, m.Event)
    ]
    return (*counts, serializable(row.stats_json))


def prepare(db: Session, row: m.Run, *, completed: bool = False) -> Prepared:
    config = c.RunConfig.model_validate(row.config_json)
    with run_scope(config.auth):
        cases = run_cases(db, row.id)
        extra = perf_stats.threshold_failures(row.id, config, cases) if completed else []
        report = run_coverage(db, row, cases)
        perf = run_performance(db, row, cases)
        # Kept with the run, because retention later removes the samples that prove it.
        gaps = [clean_text(gap) for gap in perf_stats.unevaluated_thresholds(config, cases)]
    query = select(m.Failure.original_case_id, m.Failure.minimized_case_id)
    stored = db.execute(query.where(m.Failure.run_id == row.id)).all()
    added = [(item.original_case_id, item.minimized_case_id) for item in extra]
    selected = {
        case.id
        for case in regression.corpus(
            cases,
            row.seed,
            failing_ids={key for pair in (*stored, *added) for key in pair if key},
            corpus_per_op=regression.options(config).corpus_per_op,
        )
    }
    sequences = {case.sequence_id for case in cases if case.id in selected and case.sequence_id}
    chosen = {
        case.id
        for case in cases
        if case.id in selected or (case.sequence_id in sequences and not regression.auxiliary(case))
    }
    marked = set(
        db.scalars(
            select(m.CaseRecord.id).where(m.CaseRecord.run_id == row.id, m.CaseRecord.in_corpus)
        )
    )
    return Prepared(
        basis=basis(db, row),
        stats={
            "passed": sum(not any(c.result == "fail" for c in case.checks) for case in cases),
            "coverage": report.model_dump(mode="json"),
            "performance": perf.model_dump(mode="json"),
            "unevaluated_thresholds": gaps,
            "tested_operations": sorted({case.operation_id for case in cases}),
        },
        threshold_failures=extra,
        marks={True: sorted(chosen - marked), False: sorted(marked - chosen)},
    )


def apply(db: Session, row: m.Run, prepared: Prepared) -> None:
    summary = run_summary(db, row)
    row.stats_json = {
        **row.stats_json,
        "cases": summary.cases,
        "failures": summary.failures,
        "unique_groups": summary.unique_groups,
        "spec_sha256": summary.spec_sha256,
        **prepared.stats,
    }
    for value, ids in prepared.marks.items():
        for chunk in batched(ids, 500):
            db.execute(
                update(m.CaseRecord)
                .where(m.CaseRecord.id.in_(chunk))
                .values(in_corpus=value)
                .execution_options(synchronize_session=False)
            )


def finish(db: Session, row: m.Run, status: str, reason: str | None, prepared: Prepared) -> None:
    with run_scope(c.RunConfig.model_validate(row.config_json).auth):
        row.status = status
        row.finished_at = now()
        if status == "completed":
            from .groups import save_grouped

            for failure in prepared.threshold_failures:
                result = save_grouped(db, row, failure)
                add_event(db, row.id, "failure", result.model_dump(mode="json"))
        apply(db, row, prepared)
        if reason:
            row.stats_json = {**row.stats_json, "reason": redact(reason)}
        add_event(
            db,
            row.id,
            TERMINAL[status],
            {"status": status, **({"reason": reason} if reason else {})},
        )
        db.flush()


def recompute_group(db: Session, identifier: str) -> None:
    group = require(db, m.FailureGroup, identifier)
    query = select(m.Failure).join(m.Run).where(m.Failure.group_id == identifier)
    count = db.scalar(
        select(func.count()).select_from(m.Failure).where(m.Failure.group_id == identifier)
    )
    if not count:
        db.delete(group)
        return
    last = db.scalars(query.order_by(*run_order(), text("failure.rowid DESC")).limit(1)).one()
    first = db.scalars(
        query.order_by(
            func.coalesce(m.Run.created_at, m.Run.started_at, m.Run.finished_at),
            text("run.rowid"),
            text("failure.rowid"),
        ).limit(1)
    ).one()
    group.occurrences = count
    group.first_seen_run = first.run_id
    group.last_seen_run = last.run_id
    # The latest run's first observation: usually the simplest input, sent before the run
    # changed target data. The in-memory CLI report chooses the same one.
    group.representative_failure_id = (
        db.scalars(
            query.where(m.Failure.run_id == last.run_id).order_by(text("failure.rowid")).limit(1)
        )
        .one()
        .id
    )


@contextmanager
def worker_repository(run_id: str) -> Iterator[tuple[c.RunConfig, "WorkerSink"]]:
    from api_sentinel.cli.execution import Capture, Sink

    repo = Repository(database())
    try:
        repo.claim(run_id)
        config = repo.run(run_id).config
        sink = Sink(config, repo.document(config.spec_version_id), run_id, repo)
        yield config, Capture(sink)
    except Exception:
        repo.finish_run(run_id, "error", reason="Worker execution failed")
        raise
    finally:
        repo.engine.dispose()
