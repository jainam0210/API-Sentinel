from datetime import datetime
from typing import Any

from sqlalchemy import Connection, ForeignKey, Table, UniqueConstraint, event
from sqlalchemy.orm import DeclarativeBase, Mapped, Mapper, mapped_column

from api_sentinel.contracts import config
from api_sentinel.contracts.results import (
    CheckResult,
    RegressionReport,
    RequestRecord,
    ResponseRecord,
    SpecDiffReport,
)

from .migrations.guards_0005 import TABLES, guards
from .types import (
    AuthJSON,
    CompressedSpec,
    FieldJSON,
    RecordJSON,
    RowJSON,
    RunJSON,
    SafeJSON,
    SafeText,
    SecurityJSON,
    SpecJSON,
    UTCDateTime,
    validated,
)


class Base(DeclarativeBase):
    pass


class Project(Base):
    __tablename__ = "project"
    id: Mapped[str] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(SafeText())
    created_at: Mapped[datetime]


class Spec(Base):
    __tablename__ = "spec"
    id: Mapped[str] = mapped_column(primary_key=True)
    project_id: Mapped[str] = mapped_column(
        ForeignKey("project.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(SafeText())


class SpecVersion(Base):
    __tablename__ = "spec_version"
    id: Mapped[str] = mapped_column(primary_key=True)
    spec_id: Mapped[str] = mapped_column(ForeignKey("spec.id", ondelete="CASCADE"), index=True)
    label: Mapped[str]
    sha256: Mapped[str]
    source_kind: Mapped[str]
    source_ref: Mapped[str] = mapped_column(SafeText())
    raw_json: Mapped[bytes] = mapped_column(CompressedSpec())
    openapi_version: Mapped[str]
    imported_at: Mapped[datetime]
    unsupported_json: Mapped[Any] = mapped_column(SafeJSON(), nullable=False)


class Operation(Base):
    __tablename__ = "operation"
    id: Mapped[str] = mapped_column(primary_key=True)
    spec_version_id: Mapped[str] = mapped_column(
        ForeignKey("spec_version.id", ondelete="CASCADE"), index=True
    )
    operation_id: Mapped[str] = mapped_column(SafeText())
    method: Mapped[str]
    path: Mapped[str]
    tags: Mapped[Any] = mapped_column(SafeJSON(), nullable=False)
    summary: Mapped[str | None] = mapped_column(SafeText())
    security_json: Mapped[Any] = mapped_column(SecurityJSON(), nullable=False)
    schema_refs_json: Mapped[Any] = mapped_column(SpecJSON(), nullable=False)


class Target(Base):
    __tablename__ = "target"
    id: Mapped[str] = mapped_column(primary_key=True)
    project_id: Mapped[str] = mapped_column(
        ForeignKey("project.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(SafeText())
    base_url: Mapped[str] = mapped_column(SafeText())
    env_kind: Mapped[str]
    authorized_by: Mapped[str] = mapped_column(SafeText())
    authorized_at: Mapped[datetime]
    allow_private: Mapped[bool]
    allowed_methods: Mapped[Any] = mapped_column(SafeJSON(), nullable=False)
    extra_allowed_hosts: Mapped[Any] = mapped_column(SafeJSON(), nullable=False)
    archived: Mapped[bool] = mapped_column(default=False, server_default="0")


class AuthRef(Base):
    __tablename__ = "auth_ref"
    id: Mapped[str] = mapped_column(primary_key=True)
    project_id: Mapped[str] = mapped_column(
        ForeignKey("project.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str]
    config_json: Mapped[Any] = mapped_column(AuthJSON(), nullable=False)


class RunConfig(Base):
    __tablename__ = "run_config"
    id: Mapped[str] = mapped_column(primary_key=True)
    project_id: Mapped[str] = mapped_column(
        ForeignKey("project.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(SafeText())
    config_json: Mapped[Any] = mapped_column(RunJSON(), nullable=False)


class Run(Base):
    __tablename__ = "run"
    id: Mapped[str] = mapped_column(primary_key=True)
    project_id: Mapped[str] = mapped_column(
        ForeignKey("project.id", ondelete="CASCADE"), index=True
    )
    spec_version_id: Mapped[str] = mapped_column(
        ForeignKey("spec_version.id", ondelete="CASCADE"), index=True
    )
    target_id: Mapped[str] = mapped_column(ForeignKey("target.id", ondelete="CASCADE"), index=True)
    config_json: Mapped[Any] = mapped_column(RunJSON(), nullable=False)
    seed: Mapped[int]
    status: Mapped[str]
    created_at: Mapped[datetime | None]
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]
    versions_json: Mapped[Any] = mapped_column(FieldJSON(), nullable=False)
    env_json: Mapped[Any] = mapped_column(FieldJSON(), nullable=False)
    stats_json: Mapped[Any] = mapped_column(FieldJSON(), nullable=False)
    cancel_requested: Mapped[bool] = mapped_column(default=False)
    owner: Mapped[str | None]
    heartbeat: Mapped[datetime | None]


class Event(Base):
    __tablename__ = "event"
    run_id: Mapped[str] = mapped_column(ForeignKey("run.id", ondelete="CASCADE"), primary_key=True)
    seq: Mapped[int] = mapped_column(primary_key=True)
    ts: Mapped[datetime]
    type: Mapped[str]
    payload_json: Mapped[Any] = mapped_column(FieldJSON(), nullable=False)


class CaseRecord(Base):
    __tablename__ = "case_record"
    id: Mapped[str] = mapped_column(primary_key=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("run.id", ondelete="CASCADE"), index=True)
    operation_id: Mapped[str] = mapped_column(SafeText())
    phase: Mapped[str]
    kind: Mapped[str]
    request_json: Mapped[Any] = mapped_column(RowJSON(RequestRecord), nullable=False)
    response_json: Mapped[Any | None] = mapped_column(RowJSON(ResponseRecord), nullable=True)
    elapsed_ms: Mapped[float]
    checks_json: Mapped[Any] = mapped_column(RowJSON(CheckResult), nullable=False)
    sequence_id: Mapped[str | None]
    step_index: Mapped[int | None]
    in_corpus: Mapped[bool]
    timestamp: Mapped[datetime | None] = mapped_column(UTCDateTime())


class FailureGroup(Base):
    __tablename__ = "failure_group"
    __table_args__ = (UniqueConstraint("project_id", "fingerprint"),)
    id: Mapped[str] = mapped_column(primary_key=True)
    project_id: Mapped[str] = mapped_column(
        ForeignKey("project.id", ondelete="CASCADE"), index=True
    )
    fingerprint: Mapped[str]
    first_seen_run: Mapped[str]
    last_seen_run: Mapped[str]
    occurrences: Mapped[int]
    representative_failure_id: Mapped[str]
    status: Mapped[str]


class Failure(Base):
    __tablename__ = "failure"
    id: Mapped[str] = mapped_column(primary_key=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("run.id", ondelete="CASCADE"), index=True)
    group_id: Mapped[str] = mapped_column(
        ForeignKey("failure_group.id", ondelete="CASCADE"), index=True
    )
    category: Mapped[str]
    classification: Mapped[str]
    explanation: Mapped[str] = mapped_column(SafeText())
    check_name: Mapped[str] = mapped_column(SafeText())
    operation_id: Mapped[str] = mapped_column(SafeText())
    original_case_id: Mapped[str] = mapped_column(
        ForeignKey("case_record.id", ondelete="CASCADE"), index=True
    )
    minimized_case_id: Mapped[str | None] = mapped_column(
        ForeignKey("case_record.id", ondelete="CASCADE"), index=True
    )
    minimization: Mapped[str]
    reproducibility: Mapped[str]
    seed: Mapped[int]
    fingerprint: Mapped[str]
    timestamp: Mapped[datetime | None] = mapped_column(UTCDateTime())
    minimization_reason: Mapped[str | None] = mapped_column(SafeText())


class PerfSample(Base):
    __tablename__ = "perf_sample"
    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("run.id", ondelete="CASCADE"), index=True)
    operation_id: Mapped[str] = mapped_column(SafeText())
    elapsed_ms: Mapped[float]
    ok: Mapped[bool]
    timeout: Mapped[bool] = mapped_column(default=False, server_default="0")


class Comparison(Base):
    __tablename__ = "comparison"
    id: Mapped[str] = mapped_column(primary_key=True)
    project_id: Mapped[str] = mapped_column(
        ForeignKey("project.id", ondelete="CASCADE"), index=True
    )
    run_a: Mapped[str] = mapped_column(ForeignKey("run.id", ondelete="CASCADE"), index=True)
    run_b: Mapped[str] = mapped_column(ForeignKey("run.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str]
    result_json: Mapped[Any] = mapped_column(RecordJSON(RegressionReport), nullable=False)
    created_at: Mapped[datetime]


class SpecDiff(Base):
    __tablename__ = "spec_diff"
    id: Mapped[str] = mapped_column(primary_key=True)
    project_id: Mapped[str] = mapped_column(
        ForeignKey("project.id", ondelete="CASCADE"), index=True
    )
    old_version_id: Mapped[str] = mapped_column(
        ForeignKey("spec_version.id", ondelete="CASCADE"), index=True
    )
    new_version_id: Mapped[str] = mapped_column(
        ForeignKey("spec_version.id", ondelete="CASCADE"), index=True
    )
    result_json: Mapped[Any] = mapped_column(RecordJSON(SpecDiffReport), nullable=False)
    oasdiff_version: Mapped[str]
    created_at: Mapped[datetime]


class Report(Base):
    __tablename__ = "report"
    id: Mapped[str] = mapped_column(primary_key=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("run.id", ondelete="CASCADE"), index=True)
    format: Mapped[str]
    path: Mapped[str]
    created_at: Mapped[datetime]


class Settings(Base):
    __tablename__ = "settings"
    id: Mapped[int] = mapped_column(primary_key=True)
    retention_runs: Mapped[int]
    max_concurrent_runs: Mapped[int]


@event.listens_for(AuthRef, "before_insert")
@event.listens_for(AuthRef, "before_update")
def validate_auth(mapper: Mapper[AuthRef], connection: Connection, row: AuthRef) -> None:
    payload = validated(row.config_json, config.AuthConfig)
    if row.kind != payload["kind"]:
        raise ValueError("Auth kind must match the configuration")
    row.config_json = payload


@event.listens_for(RunConfig, "before_insert")
@event.listens_for(RunConfig, "before_update")
@event.listens_for(Run, "before_insert")
@event.listens_for(Run, "before_update")
def validate_run(mapper: Mapper[Any], connection: Connection, row: RunConfig | Run) -> None:
    row.config_json = validated(row.config_json, config.RunConfig)


def install_guards(table: Table, connection: Connection, **kwargs: Any) -> None:
    if connection.dialect.name == "sqlite":
        for statement in guards(table.name):
            connection.exec_driver_sql(statement)


for table_name in TABLES:
    event.listen(Base.metadata.tables[table_name], "after_create", install_guards)
