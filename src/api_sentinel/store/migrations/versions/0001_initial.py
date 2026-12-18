"""initial

Revision ID: 0001
Revises:
Create Date: 2026-12-18 13:39:35.278301

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from api_sentinel.store.migrations.guards_0001 import TABLES, guards

# revision identifiers, used by Alembic.
revision: str = "0001"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "project",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "auth_ref",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("project_id", sa.String(), nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("config_json", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["project.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_auth_ref_project_id"), "auth_ref", ["project_id"], unique=False)
    op.create_table(
        "failure_group",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("project_id", sa.String(), nullable=False),
        sa.Column("fingerprint", sa.String(), nullable=False),
        sa.Column("first_seen_run", sa.String(), nullable=False),
        sa.Column("last_seen_run", sa.String(), nullable=False),
        sa.Column("occurrences", sa.Integer(), nullable=False),
        sa.Column("representative_failure_id", sa.String(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["project.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "fingerprint"),
    )
    op.create_index(
        op.f("ix_failure_group_project_id"), "failure_group", ["project_id"], unique=False
    )
    op.create_table(
        "run_config",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("project_id", sa.String(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("config_json", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["project.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_run_config_project_id"), "run_config", ["project_id"], unique=False)
    op.create_table(
        "spec",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("project_id", sa.String(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["project.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_spec_project_id"), "spec", ["project_id"], unique=False)
    op.create_table(
        "target",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("project_id", sa.String(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("base_url", sa.String(), nullable=False),
        sa.Column("env_kind", sa.String(), nullable=False),
        sa.Column("authorized_by", sa.String(), nullable=False),
        sa.Column("authorized_at", sa.DateTime(), nullable=False),
        sa.Column("allow_private", sa.Boolean(), nullable=False),
        sa.Column("allowed_methods", sa.JSON(), nullable=False),
        sa.Column("extra_allowed_hosts", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["project.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_target_project_id"), "target", ["project_id"], unique=False)
    op.create_table(
        "spec_version",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("spec_id", sa.String(), nullable=False),
        sa.Column("label", sa.String(), nullable=False),
        sa.Column("sha256", sa.String(), nullable=False),
        sa.Column("source_kind", sa.String(), nullable=False),
        sa.Column("source_ref", sa.String(), nullable=False),
        sa.Column("raw_json", sa.LargeBinary(), nullable=False),
        sa.Column("openapi_version", sa.String(), nullable=False),
        sa.Column("imported_at", sa.DateTime(), nullable=False),
        sa.Column("unsupported_json", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(["spec_id"], ["spec.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_spec_version_spec_id"), "spec_version", ["spec_id"], unique=False)
    op.create_table(
        "operation",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("spec_version_id", sa.String(), nullable=False),
        sa.Column("operation_id", sa.String(), nullable=False),
        sa.Column("method", sa.String(), nullable=False),
        sa.Column("path", sa.String(), nullable=False),
        sa.Column("tags", sa.JSON(), nullable=False),
        sa.Column("summary", sa.String(), nullable=True),
        sa.Column("security_json", sa.JSON(), nullable=False),
        sa.Column("schema_refs_json", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(["spec_version_id"], ["spec_version.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_operation_spec_version_id"), "operation", ["spec_version_id"], unique=False
    )
    op.create_table(
        "run",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("project_id", sa.String(), nullable=False),
        sa.Column("spec_version_id", sa.String(), nullable=False),
        sa.Column("target_id", sa.String(), nullable=False),
        sa.Column("config_json", sa.JSON(), nullable=False),
        sa.Column("seed", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("started_at", sa.DateTime(), nullable=True),
        sa.Column("finished_at", sa.DateTime(), nullable=True),
        sa.Column("versions_json", sa.JSON(), nullable=False),
        sa.Column("env_json", sa.JSON(), nullable=False),
        sa.Column("stats_json", sa.JSON(), nullable=False),
        sa.Column("cancel_requested", sa.Boolean(), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["project.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["spec_version_id"], ["spec_version.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["target_id"], ["target.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_run_project_id"), "run", ["project_id"], unique=False)
    op.create_index(op.f("ix_run_spec_version_id"), "run", ["spec_version_id"], unique=False)
    op.create_index(op.f("ix_run_target_id"), "run", ["target_id"], unique=False)
    op.create_table(
        "spec_diff",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("project_id", sa.String(), nullable=False),
        sa.Column("old_version_id", sa.String(), nullable=False),
        sa.Column("new_version_id", sa.String(), nullable=False),
        sa.Column("result_json", sa.JSON(), nullable=False),
        sa.Column("oasdiff_version", sa.String(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["new_version_id"], ["spec_version.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["old_version_id"], ["spec_version.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["project_id"], ["project.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_spec_diff_new_version_id"), "spec_diff", ["new_version_id"], unique=False
    )
    op.create_index(
        op.f("ix_spec_diff_old_version_id"), "spec_diff", ["old_version_id"], unique=False
    )
    op.create_index(op.f("ix_spec_diff_project_id"), "spec_diff", ["project_id"], unique=False)
    op.create_table(
        "case_record",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("run_id", sa.String(), nullable=False),
        sa.Column("operation_id", sa.String(), nullable=False),
        sa.Column("phase", sa.String(), nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("request_json", sa.JSON(), nullable=False),
        sa.Column("response_json", sa.JSON(), nullable=True),
        sa.Column("elapsed_ms", sa.Double(), nullable=False),
        sa.Column("checks_json", sa.JSON(), nullable=False),
        sa.Column("sequence_id", sa.String(), nullable=True),
        sa.Column("step_index", sa.Integer(), nullable=True),
        sa.Column("in_corpus", sa.Boolean(), nullable=False),
        sa.ForeignKeyConstraint(["run_id"], ["run.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_case_record_run_id"), "case_record", ["run_id"], unique=False)
    op.create_table(
        "comparison",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("project_id", sa.String(), nullable=False),
        sa.Column("run_a", sa.String(), nullable=False),
        sa.Column("run_b", sa.String(), nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("result_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["project.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["run_a"], ["run.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["run_b"], ["run.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_comparison_project_id"), "comparison", ["project_id"], unique=False)
    op.create_index(op.f("ix_comparison_run_a"), "comparison", ["run_a"], unique=False)
    op.create_index(op.f("ix_comparison_run_b"), "comparison", ["run_b"], unique=False)
    op.create_table(
        "event",
        sa.Column("run_id", sa.String(), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("ts", sa.DateTime(), nullable=False),
        sa.Column("type", sa.String(), nullable=False),
        sa.Column("payload_json", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(["run_id"], ["run.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("run_id", "seq"),
    )
    op.create_table(
        "perf_sample",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("run_id", sa.String(), nullable=False),
        sa.Column("operation_id", sa.String(), nullable=False),
        sa.Column("elapsed_ms", sa.Double(), nullable=False),
        sa.Column("ok", sa.Boolean(), nullable=False),
        sa.ForeignKeyConstraint(["run_id"], ["run.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_perf_sample_run_id"), "perf_sample", ["run_id"], unique=False)
    op.create_table(
        "report",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("run_id", sa.String(), nullable=False),
        sa.Column("format", sa.String(), nullable=False),
        sa.Column("path", sa.String(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["run_id"], ["run.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_report_run_id"), "report", ["run_id"], unique=False)
    op.create_table(
        "failure",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("run_id", sa.String(), nullable=False),
        sa.Column("group_id", sa.String(), nullable=False),
        sa.Column("category", sa.String(), nullable=False),
        sa.Column("classification", sa.String(), nullable=False),
        sa.Column("explanation", sa.String(), nullable=False),
        sa.Column("check_name", sa.String(), nullable=False),
        sa.Column("operation_id", sa.String(), nullable=False),
        sa.Column("original_case_id", sa.String(), nullable=False),
        sa.Column("minimized_case_id", sa.String(), nullable=True),
        sa.Column("minimization", sa.String(), nullable=False),
        sa.Column("reproducibility", sa.String(), nullable=False),
        sa.Column("seed", sa.Integer(), nullable=False),
        sa.Column("fingerprint", sa.String(), nullable=False),
        sa.ForeignKeyConstraint(["group_id"], ["failure_group.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["minimized_case_id"], ["case_record.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["original_case_id"], ["case_record.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["run_id"], ["run.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_failure_group_id"), "failure", ["group_id"], unique=False)
    op.create_index(
        op.f("ix_failure_minimized_case_id"), "failure", ["minimized_case_id"], unique=False
    )
    op.create_index(
        op.f("ix_failure_original_case_id"), "failure", ["original_case_id"], unique=False
    )
    op.create_index(op.f("ix_failure_run_id"), "failure", ["run_id"], unique=False)

    # SQLite automatically drops each guard with its table on downgrade.
    for table in TABLES:
        for statement in guards(table):
            op.get_bind().exec_driver_sql(statement)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(op.f("ix_failure_run_id"), table_name="failure")
    op.drop_index(op.f("ix_failure_original_case_id"), table_name="failure")
    op.drop_index(op.f("ix_failure_minimized_case_id"), table_name="failure")
    op.drop_index(op.f("ix_failure_group_id"), table_name="failure")
    op.drop_table("failure")
    op.drop_index(op.f("ix_report_run_id"), table_name="report")
    op.drop_table("report")
    op.drop_index(op.f("ix_perf_sample_run_id"), table_name="perf_sample")
    op.drop_table("perf_sample")
    op.drop_table("event")
    op.drop_index(op.f("ix_comparison_run_b"), table_name="comparison")
    op.drop_index(op.f("ix_comparison_run_a"), table_name="comparison")
    op.drop_index(op.f("ix_comparison_project_id"), table_name="comparison")
    op.drop_table("comparison")
    op.drop_index(op.f("ix_case_record_run_id"), table_name="case_record")
    op.drop_table("case_record")
    op.drop_index(op.f("ix_spec_diff_project_id"), table_name="spec_diff")
    op.drop_index(op.f("ix_spec_diff_old_version_id"), table_name="spec_diff")
    op.drop_index(op.f("ix_spec_diff_new_version_id"), table_name="spec_diff")
    op.drop_table("spec_diff")
    op.drop_index(op.f("ix_run_target_id"), table_name="run")
    op.drop_index(op.f("ix_run_spec_version_id"), table_name="run")
    op.drop_index(op.f("ix_run_project_id"), table_name="run")
    op.drop_table("run")
    op.drop_index(op.f("ix_operation_spec_version_id"), table_name="operation")
    op.drop_table("operation")
    op.drop_index(op.f("ix_spec_version_spec_id"), table_name="spec_version")
    op.drop_table("spec_version")
    op.drop_index(op.f("ix_target_project_id"), table_name="target")
    op.drop_table("target")
    op.drop_index(op.f("ix_spec_project_id"), table_name="spec")
    op.drop_table("spec")
    op.drop_index(op.f("ix_run_config_project_id"), table_name="run_config")
    op.drop_table("run_config")
    op.drop_index(op.f("ix_failure_group_project_id"), table_name="failure_group")
    op.drop_table("failure_group")
    op.drop_index(op.f("ix_auth_ref_project_id"), table_name="auth_ref")
    op.drop_table("auth_ref")
    op.drop_table("project")
