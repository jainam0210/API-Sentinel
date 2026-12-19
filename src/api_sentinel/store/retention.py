"""Preserve fail cases, replay corpora and aggregate summaries during cleanup."""

from sqlalchemy import delete, exists, select

from . import models as m
from .repo import ACTIVE, Repository, run_order, snapshot


def collect(repository: Repository, keep: int | None = None) -> int:
    keep = repository.settings().retention_runs if keep is None else keep
    if keep < 1:
        raise ValueError("Retention must keep at least one full run")
    removed = 0
    with repository.session(write=True) as db:
        for project_id in db.scalars(select(m.Project.id)).all():
            runs = db.scalars(
                select(m.Run)
                .where(m.Run.project_id == project_id, m.Run.status.not_in(ACTIVE))
                .order_by(*run_order())
                .offset(keep)
            ).all()
            for row in runs:
                if row.stats_json.get("pruned"):
                    continue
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
    return removed
