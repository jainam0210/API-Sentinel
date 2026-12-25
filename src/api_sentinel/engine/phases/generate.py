"""Sequential strategies. Hypothesis owns generation and shrinking only."""

from collections.abc import Callable, Iterator
from copy import deepcopy
from itertools import islice
from typing import Any

import schemathesis as st
import yaml
from hypothesis import HealthCheck, Phase, given, seed, settings
from hypothesis.errors import FlakyFailure, Unsatisfiable
from hypothesis.reporting import with_reporter
from hypothesis.strategies import SearchStrategy

from api_sentinel.analysis.fingerprint import normalize_message, normalize_path, violation
from api_sentinel.contracts import CaseRecord
from api_sentinel.contracts.results import CheckResult
from api_sentinel.security.fetch import MAX_BYTES

from ..budget import StopRun

type Op = st.APIOperation[Any, Any, Any, Any]
type Case = st.Case[Any]
type Send = Callable[[Case], CaseRecord | None]
type Capture = Callable[[CaseRecord, CaseRecord | None], None]


class CaseFileError(ValueError):
    """A problem in the user's case file. The message never quotes the file."""


def user_file(text: str) -> dict[str, Any]:
    """YAML cases: [{operation: 'POST /items', body: {...}, media_type: application/json}]."""
    if len(text.encode()) > MAX_BYTES:
        raise CaseFileError("Invalid case file: it is larger than 5 MiB")
    try:
        if any(
            isinstance(e, yaml.events.AliasEvent) for e in yaml.parse(text, Loader=yaml.SafeLoader)
        ):
            raise CaseFileError("Invalid case file: YAML aliases are not allowed")
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        # The parser's own message repeats the line, which can hold a credential.
        mark = getattr(exc, "problem_mark", None)
        where = f" at line {mark.line + 1}, column {mark.column + 1}" if mark else ""
        raise CaseFileError(f"Invalid case file: YAML error{where}") from None
    if not isinstance(data, dict) or not ({"cases", "links"} & data.keys()):
        raise CaseFileError("Invalid case file: expected cases or links")
    return data


CASE_FIELDS = {"body", "media_type", "headers", "query", "cookies", "path_parameters"}


def user_cases(text: str) -> dict[str, list[dict[str, Any]]]:
    rows = user_file(text).get("cases", [])
    if not isinstance(rows, list):
        raise CaseFileError("Invalid case file: cases must be a list")
    result: dict[str, list[dict[str, Any]]] = {}
    for number, row in enumerate(rows, 1):
        if not isinstance(row, dict) or not isinstance(row.get("operation"), str):
            raise CaseFileError(f"Invalid case file: case {number} needs an operation")
        label = row.pop("operation")
        if set(row) - CASE_FIELDS:
            allowed = ", ".join(sorted(CASE_FIELDS))
            raise CaseFileError(
                f"Invalid case file: case {number} has an unknown field. Use {allowed}"
            )
        if "body" in row:
            row.setdefault("media_type", "application/json")
        result.setdefault(label, []).append(row)
    return result


def boundary(op: Op, limit: int) -> Iterator[Case]:
    schema = op.schema
    cases = schema.iter_coverage_cases(
        op,
        generation_modes=list(st.GenerationMode),
        generation_config=schema.config.generation_for(operation=op, phase="coverage"),
    )

    def edges() -> Iterator[Case]:
        supplemented: set[str | None] = set()
        for case in cases:
            if case.method.upper() != op.method.upper():
                continue
            yield case
            if (
                isinstance(case.body, str)
                and case.media_type not in supplemented
                and case.generation_mode == st.GenerationMode.POSITIVE
            ):
                supplemented.add(case.media_type)
                # Coverage may choose ASCII only and the empty string for invalid formats.
                media = next(item for item in op.body if item.media_type == case.media_type)
                fmt = media.resolved_schema.get("format")
                values = ["雪"]
                if fmt in ("date", "uuid"):
                    values.append("2025-02-30" if fmt == "date" else "not-a-uuid")
                for value in values:
                    extra = op.Case(
                        path_parameters=case.path_parameters,
                        query=case.query,
                        headers=case.headers,
                        cookies=case.cookies,
                        media_type=case.media_type,
                        body=case.body,
                        _meta=deepcopy(case.meta),
                    )
                    extra.body = value
                    yield extra

    yield from islice(edges(), limit)


def identity(record: CaseRecord, check: CheckResult) -> tuple[Any, ...]:
    """What makes two observations one failure, matching the grouping fingerprint.

    Captures made before R-33 was fixed can hold an empty message where others hold the
    check name. Neither says more than that the check failed.
    """
    schema_path, message = violation(check.name, check.message)
    status = record.response.status if record.response else None
    return (
        check.name,
        status // 100 if status else None,
        normalize_path(schema_path),
        normalize_message(message or check.name),
    )


class Finding(AssertionError):
    def __init__(self, record: CaseRecord):
        self.record = record
        super().__init__("Contract check failed")


def property_cases(
    strategy: SearchStrategy[Case],
    number: int,
    limit: int,
    send: Send,
    capture: Capture,
    *,
    shrink: bool = True,
) -> None:
    first: CaseRecord | None = None
    signature: tuple[Any, ...] = ()

    @seed(number)
    @settings(
        max_examples=limit,
        database=None,
        deadline=None,
        report_multiple_bugs=False,
        suppress_health_check=[HealthCheck.too_slow, HealthCheck.filter_too_much],
        phases=[Phase.generate, Phase.shrink] if shrink else [Phase.generate],
    )
    @given(strategy)
    def exercise(case: Case) -> None:
        nonlocal first, signature
        record = send(case)
        if record is None:
            return
        for check in record.checks:
            if check.result == "fail" and check.name != "environment":
                if not shrink:
                    capture(record, None)
                    return
                if first is None:
                    first = record.model_copy(deep=True)
                    signature = identity(record, check)
                # Shrinking must not wander to another defect that fails the same check.
                if identity(record, check) == signature:
                    raise Finding(record)

    try:
        with with_reporter(lambda _: None):
            exercise()
    except Finding as final:
        if first is not None:
            capture(first, final.record)
    except (FlakyFailure, Unsatisfiable):
        if first is not None:
            capture(first, None)
    except StopRun:
        if first is not None:
            capture(first, None)
        raise


def generate(
    op: Op,
    phase: str,
    number: int,
    limit: int,
    send: Send,
    capture: Capture,
    users: list[dict[str, Any]],
) -> None:
    if phase in ("negative", "positive"):
        property_cases(
            op.as_strategy(generation_mode=st.GenerationMode(phase)), number, limit, send, capture
        )
    elif phase == "examples":
        for strategy in op.get_strategies_from_examples()[:limit]:
            property_cases(strategy, number, 1, send, capture, shrink=False)
    else:
        cases = (
            boundary(op, limit)
            if phase == "boundary"
            else (op.Case(**row) for row in users[:limit])
        )
        for case in cases:
            record = send(case)
            if record and any(
                c.result == "fail" and c.name != "environment" for c in record.checks
            ):
                capture(record, None)
