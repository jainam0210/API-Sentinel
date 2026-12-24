"""Build redacted failure records for transactional grouping by the store."""

from collections.abc import Sequence
from datetime import datetime
from uuid import uuid4

from api_sentinel.contracts.results import CaseRecord, Failure, FailureGroup

from .classify import Finding
from .fingerprint import fingerprint, violation

# Why a phase sends a failing request as it is, without shrinking it.
UNSHRUNK = {
    "examples": "an example from the specification, sent as written",
    "boundary": "a boundary case: one deliberate value, sent as generated",
    "user": "your own case, sent as written",
    "stateful": "a stateful step: it depends on the requests before it",
    "performance": "a performance sample, sent as generated",
}


def minimization_reason(
    case: CaseRecord, check_name: str, *, succeeded: bool, attempted: bool, discarded: bool
) -> str:
    """One line saying why the failing request was, or was not, made smaller."""
    if succeeded:
        return "a smaller request fails the same way"
    if case.response is None:
        return "no response to compare a smaller request with"
    if check_name == "ignored_auth":
        return "an authentication check: the request is sent as generated, without credentials"
    if not attempted:
        return UNSHRUNK.get(case.phase, "this phase does not shrink requests")
    request = case.request
    if request.body is None and not request.path and not request.query:
        return "nothing to shrink: no body, path or query values"
    if discarded:
        return "the smaller request found no longer fails this check"
    return "no smaller failing request was found"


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
    discarded: bool = False,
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
        minimization_reason=minimization_reason(
            case,
            check_name,
            succeeded=minimized is not None,
            attempted=attempted_minimization,
            discarded=discarded,
        ),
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


def summary_line(failure: Failure, case: CaseRecord) -> str:
    """What happened in one line: the check's own words if it had any, else the explanation."""
    messages = [
        check.message
        for check in case.checks
        if check.name == failure.check_name and check.result == "fail"
    ] or [""]
    status = case.response.status if case.response else None
    # One check can report several violations. Describe the one this failure is about.
    message = next(
        (
            text
            for text in messages
            if fingerprint(
                failure.operation_id,
                failure.category,
                failure.check_name,
                status,
                *violation(failure.check_name, text),
            )
            == failure.fingerprint
        ),
        messages[0],
    )
    path, detail = violation(failure.check_name, message)
    if not detail or detail.startswith(failure.check_name):
        detail = failure.explanation.split(". ")[0].rstrip(".")
    elif case.response is None:
        detail = f"{failure.explanation.rstrip('.')} ({detail})"
    where = f" at {path}" if path else ""
    ending = f" (status {status})" if status else ""
    return f"{detail}{where}{ending}"


def described(
    group: FailureGroup,
    failure: Failure,
    case: CaseRecord,
    *,
    first_seen: datetime | None,
    occurrences_in_run: int | None,
) -> FailureGroup:
    """A group with what its representative failure and request show about it."""
    return group.model_copy(
        update={
            "operation_id": failure.operation_id,
            "method": case.request.method,
            "path": case.request.path_template,
            "category": failure.category,
            "classification": failure.classification,
            "summary": summary_line(failure, case),
            "first_seen": first_seen,
            "occurrences_in_run": occurrences_in_run,
        }
    )
