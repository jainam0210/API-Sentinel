"""Build redacted failure records for transactional grouping by the store."""

from collections.abc import Sequence
from uuid import uuid4

from api_sentinel.contracts.results import CaseRecord, Failure

from .classify import Finding
from .fingerprint import fingerprint


def failure_record(
    case: CaseRecord,
    finding: Finding,
    check_name: str,
    seed: int,
    *,
    schema_path: str | Sequence[str | int] = (),
    message: str = "",
    minimized: CaseRecord | None = None,
    replay_outcomes: Sequence[bool] = (),
    attempted_minimization: bool = False,
) -> Failure:
    return Failure(
        id=uuid4().hex,
        run_id=case.run_id,
        group_id="",
        category=finding.category,
        classification=finding.classification,
        explanation=finding.explanation,
        check_name=check_name,
        operation_id=case.operation_id,
        original_case_id=case.id,
        minimized_case_id=minimized.id if minimized else None,
        minimization="succeeded"
        if minimized
        else "failed"
        if attempted_minimization
        else "not_attempted",
        reproducibility=(
            "not_attempted"
            if len(replay_outcomes) != 3
            else "deterministic"
            if all(replay_outcomes)
            else "flaky"
            if any(replay_outcomes)
            else "not_reproduced"
        ),
        seed=seed,
        timestamp=case.timestamp,
        fingerprint=fingerprint(
            case.operation_id,
            finding.category,
            check_name,
            case.response.status if case.response else None,
            schema_path,
            message,
        ),
    )
