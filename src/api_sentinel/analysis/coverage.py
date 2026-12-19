"""Compute coverage from the version registry and the recorded requests."""

from collections import defaultdict
from collections.abc import Iterable

from api_sentinel.contracts.api import Operation
from api_sentinel.contracts.results import CaseRecord, CoverageReport, OperationCoverage


def documented_status_hits(documented: Iterable[str], observed: Iterable[int]) -> set[str]:
    codes = {code.upper() for code in documented}
    hits = set()
    for status in observed:
        match = next(
            (code for code in (str(status), f"{status // 100}XX", "DEFAULT") if code in codes),
            None,
        )
        if match is not None:
            hits.add(match)
    return hits


def summarize(
    run_id: str,
    operations: Iterable[Operation],
    cases: Iterable[CaseRecord],
    *,
    link_hits: Iterable[tuple[str, str]] = (),
) -> CoverageReport:
    seen: dict[str, list[CaseRecord]] = defaultdict(list)
    for case in cases:
        seen[case.operation_id].append(case)
    links: dict[str, set[str]] = defaultdict(set)
    for operation_id, label in link_hits:
        links[operation_id].add(label)
    coverage = []
    for op in operations:
        observed = seen.get(op.operation_id, [])
        exercised = set()
        for parameter in op.parameters:
            location = parameter.get("in")
            name = parameter.get("name")
            if not isinstance(name, str) or location not in (
                "path",
                "query",
                "header",
                "cookie",
                "body",
                "formData",
            ):
                continue
            for case in observed:
                request = case.request
                if location in ("body", "formData"):
                    present = (
                        request.body is not None
                        if location == "body"
                        else isinstance(request.body, dict) and name in request.body
                    )
                elif location == "header":
                    present = any(key.casefold() == name.casefold() for key in request.headers)
                else:
                    source = (
                        request.path
                        if location == "path"
                        else request.query
                        if location == "query"
                        else request.cookies
                    )
                    present = name in source
                if present:
                    exercised.add(f"{location}.{name}")
                    break
        coverage.append(
            OperationCoverage(
                operation_id=op.operation_id,
                positive=sum(case.kind == "positive" for case in observed),
                negative=sum(case.kind == "negative" for case in observed),
                parameters_exercised=sorted(exercised),
                documented_statuses=sorted(op.responses),
                documented_statuses_observed=len(
                    documented_status_hits(
                        op.responses, (case.response.status for case in observed if case.response)
                    )
                ),
                observed_statuses=sorted(
                    {case.response.status for case in observed if case.response}
                ),
                links_exercised=sorted(links[op.operation_id]),
            )
        )
    return CoverageReport(
        run_id=run_id,
        operations_tested=sum(item.operation_id in seen for item in coverage),
        operations_total=len(coverage),
        operations=coverage,
    )
