"""Cross-run groups are maintained inside the repository write transaction."""

from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from api_sentinel.contracts.results import Failure
from api_sentinel.security.redact import redact_record

from . import models as m
from .repo import recompute_group


def save_grouped(db: Session, run: m.Run, failure: Failure) -> Failure:
    group = db.scalar(
        select(m.FailureGroup).where(
            m.FailureGroup.project_id == run.project_id,
            m.FailureGroup.fingerprint == failure.fingerprint,
        )
    )
    if group is None:
        group = m.FailureGroup(
            id=uuid4().hex,
            project_id=run.project_id,
            fingerprint=failure.fingerprint,
            first_seen_run=run.id,
            last_seen_run=run.id,
            occurrences=0,
            representative_failure_id=failure.id,
            status="open",
        )
        db.add(group)
        db.flush()
    else:
        group.status = "open"
    record = Failure.model_validate(
        redact_record(failure.model_copy(update={"group_id": group.id}))
    )
    db.add(m.Failure(**record.model_dump()))
    db.flush()
    recompute_group(db, group.id)
    return record
