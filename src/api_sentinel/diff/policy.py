"""CI thresholds use severity from the pinned diff engine."""

from html import escape

from api_sentinel.contracts.results import SpecDiffReport

_RANK = {"breaking": 2, "potentially_breaking": 1, "non_breaking": 0}


def fails(report: SpecDiffReport, threshold: str | None) -> bool:
    if threshold is None:
        return False
    if threshold not in {"breaking", "potentially_breaking"}:
        raise ValueError("Invalid spec diff policy")
    return any(_RANK[change.severity] >= _RANK[threshold] for change in report.changes)


def markdown(report: SpecDiffReport) -> str:
    lines = ["# Specification changes", "", f"oasdiff {report.oasdiff_version}", ""]
    if not report.changes:
        lines.append("No changes reported.")
    for change in report.changes:
        lines.append(
            f"- **{change.severity}** {escape(change.operation_id)} — {escape(change.explanation)}"
        )
    return "\n".join(lines) + "\n"
