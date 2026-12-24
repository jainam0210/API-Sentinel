"""Preserve fail cases, replay corpora and aggregate summaries during cleanup."""

from sqlalchemy import delete, exists, func, select

from api_sentinel.contracts.api import Cleanup, ProjectCleanup

from . import models as m
from .repo import ACTIVE, Repository, run_order, snapshot


def collect(repository: Repository, keep: int | None = None) -> Cleanup:
    """Apply retention to each project on its own and say what happened in each."""
    keep = repository.settings().retention_runs if keep is None else keep
    if keep < 1:
        raise ValueError("Retention must keep at least one full run")
    projects = []
    with repository.session(write=True) as db:
        for project in db.scalars(
            select(m.Project).order_by(m.Project.created_at, m.Project.id)
        ).all():
            runs = db.scalars(
                select(m.Run)
                .where(m.Run.project_id == project.id, m.Run.status.not_in(ACTIVE))
                .order_by(*run_order())
            ).all()
            removed = protected = 0
            for row in runs[keep:]:
                if not row.stats_json.get("pruned"):
                    snapshot(db, row)
                    db.flush()
                    referenced = exists(
                        select(m.Failure.id).where(
                            (m.Failure.original_case_id == m.CaseRecord.id)
                            | (m.Failure.minimized_case_id == m.CaseRecord.id)
                        )
                    )
                    result = db.execute(
                        delete(m.CaseRecord)
                        .where(
                            m.CaseRecord.run_id == row.id,
                            ~m.CaseRecord.in_corpus,
                            ~referenced,
                        )
                        .returning(m.CaseRecord.id)
                    )
                    removed += len(result.all())
                    db.execute(delete(m.PerfSample).where(m.PerfSample.run_id == row.id))
                    db.execute(
                        delete(m.Event).where(
                            m.Event.run_id == row.id, m.Event.type.in_(("case_done", "progress"))
                        )
                    )
                    row.stats_json = {**row.stats_json, "pruned": True}
                protected += (
                    db.scalar(
                        select(func.count())
                        .select_from(m.CaseRecord)
                        .where(m.CaseRecord.run_id == row.id)
                    )
                    or 0
                )
            projects.append(
                ProjectCleanup(
                    project_id=project.id,
                    project_name=project.name,
                    runs_checked=len(runs),
                    runs_kept_in_full=sum(not row.stats_json.get("pruned") for row in runs[:keep]),
                    protected_cases=protected,
                    cases_removed=removed,
                )
            )
    return Cleanup(
        cases_removed=sum(item.cases_removed for item in projects),
        retention_runs=keep,
        projects=projects,
    )
