"""Preserve fail cases, replay corpora and aggregate summaries during cleanup."""

from sqlalchemy import delete, exists, func, select, text

from api_sentinel.contracts.api import Cleanup, ProjectCleanup

from . import models as m
from .repo import ACTIVE, Repository, apply, prepare, run_order


def collect(repository: Repository, keep: int | None = None) -> Cleanup:
    """Apply retention to each project on its own and say what happened in each."""
    keep = repository.settings().retention_runs if keep is None else keep
    if keep < 1:
        raise ValueError("Retention must keep at least one full run")
    with repository.session() as db:
        found = db.execute(
            select(m.Project.id, m.Project.name).order_by(m.Project.created_at, m.Project.id)
        )
        named = found.all()
    projects = []
    for project_id, name in named:
        with repository.session() as db:
            rows = db.scalars(
                select(m.Run)
                .where(m.Run.project_id == project_id, m.Run.status.not_in(ACTIVE))
                .order_by(*run_order())
            )
            runs = [(row.id, bool(row.stats_json.get("pruned"))) for row in rows]
        # One short transaction per run, so a cleanup of many runs never holds the lock.
        removed = sum(prune(repository, run_id) for run_id, pruned in runs[keep:] if not pruned)
        with repository.session() as db:
            protected = db.scalar(
                select(func.count())
                .select_from(m.CaseRecord)
                .where(m.CaseRecord.run_id.in_([run_id for run_id, _ in runs[keep:]]))
            )
        projects.append(
            ProjectCleanup(
                project_id=project_id,
                project_name=name,
                runs_checked=len(runs),
                runs_kept_in_full=sum(not pruned for _, pruned in runs[:keep]),
                protected_cases=protected or 0,
                cases_removed=removed,
            )
        )
    return Cleanup(
        cases_removed=sum(item.cases_removed for item in projects),
        retention_runs=keep,
        projects=projects,
    )


def prune(repository: Repository, run_id: str) -> int:
    """Drop what a finished run does not need, and count the cases removed."""
    with repository.session() as db:
        db.execute(text("BEGIN"))
        row = db.get(m.Run, run_id)
        if row is None:
            return 0
        prepared = prepare(db, row)
    with repository.session(write=True) as db:
        row = db.get(m.Run, run_id)
        if row is None:
            return 0  # Deleted since the first read. A finished run does not change otherwise.
        apply(db, row, prepared)
        referenced = exists(
            select(m.Failure.id).where(
                (m.Failure.original_case_id == m.CaseRecord.id)
                | (m.Failure.minimized_case_id == m.CaseRecord.id)
            )
        )
        result = db.execute(
            delete(m.CaseRecord)
            .where(m.CaseRecord.run_id == run_id, ~m.CaseRecord.in_corpus, ~referenced)
            .returning(m.CaseRecord.id)
        )
        removed = len(result.all())
        db.execute(delete(m.PerfSample).where(m.PerfSample.run_id == run_id))
        db.execute(
            delete(m.Event).where(
                m.Event.run_id == run_id, m.Event.type.in_(("case_done", "progress"))
            )
        )
        row.stats_json = {**row.stats_json, "pruned": True}
        return removed
