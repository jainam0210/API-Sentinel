"""Canonical serialization and human-readable run reports."""

import csv
import io
import json
import re
import xml.etree.ElementTree as xml
from collections.abc import Sequence
from html import escape
from typing import Any, Literal
from urllib.parse import quote

from jinja2 import Environment, PackageLoader, select_autoescape

from api_sentinel.analysis.coverage import documented_status_hits
from api_sentinel.analysis.regression import UNKNOWN_VOLATILE, hidden_changes
from api_sentinel.contracts.api import Export
from api_sentinel.contracts.config import AuthConfig
from api_sentinel.contracts.results import (
    Failure,
    RegressionReport,
    Report,
    SpecDiffReport,
    VolatilePath,
)
from api_sentinel.security.redact import clean_text, redact, redact_record
from api_sentinel.store.capture import run_scope
from api_sentinel.store.spec_data import spec_data

from . import pytest_export
from .reproduction import ReplayCase, curl, placeholder_notes, placeholders
from .spec_location import Region, SpecLocation

type Format = Literal["json", "md", "html", "junit", "sarif", "csv", "curl", "pytest"]

MEDIA: dict[str, str] = {
    "json": "application/json",
    "md": "text/markdown",
    "html": "text/html",
    "junit": "application/xml",
    "sarif": "application/sarif+json",
    "csv": "text/csv",
    "curl": "text/x-shellscript",
    "pytest": "text/x-python",
}
_ENV = Environment(
    loader=PackageLoader("api_sentinel.reports"), autoescape=select_autoescape(("html",))
)

DEFECT = {"confirmed_contract_violation", "potential_implementation_defect"}
EXTENSIONS = {"junit": "xml", "sarif": "sarif", "curl": "sh", "pytest": "py"}
REGRESSION_SECTIONS = {
    "newly_failing": "Newly failing",
    "resolved": "Resolved",
    "persistent": "Persistent",
    "behaviour_changed": "Behaviour changed",
    "status_changed": "Status changed",
    "latency_changed": "Latency changed",
}


def canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n"


def script_metadata(versions: dict[str, str], limitations: list[str]) -> str:
    # JSON strings keep control characters and multiline values inside one comment.
    return (
        "# Engine versions " + json.dumps(versions, sort_keys=True) + "\n"
        "# Limitations " + json.dumps(redact(limitations)) + "\n"
    )


def masked(item: ReplayCase) -> ReplayCase:
    """Mask a case again under the current scope, before anything is written from it."""
    data = redact_record(item.model_copy(update={"specification": None, "expectation": {}}))
    # Schemas name fields like "password" without holding one. spec_data keeps their shape.
    data["expectation"] = spec_data(item.expectation)
    data["specification"] = spec_data(item.specification)
    return ReplayCase.model_validate(data)


def failure_export(
    item: ReplayCase, format: Literal["curl", "pytest", "json"], auth: AuthConfig | None = None
) -> Export:
    item = masked(item)
    found: dict[str, str] = {}
    if format == "curl":
        auth = auth or AuthConfig()
        found = placeholders([item], auth)
        content = placeholder_notes(found, auth) + curl(item)
    elif format == "pytest":
        content = pytest_export.render([item])
    else:
        content = canonical(item.model_dump(mode="json", by_alias=True))
    if format in {"curl", "pytest"}:
        sent = item.failure.timestamp
        observed = f"# Failing request sent {sent.isoformat()}\n" if sent else ""
        content = script_metadata(item.engine_versions, item.limitations) + observed + content
    return Export(format=format, content=content, media_type=MEDIA[format], placeholders=found)


def throughput(value: float | None) -> str:
    return "throughput n/a (no performance phase)" if value is None else f"{value:.2f} req/s"


def markdown_text(value: str) -> str:
    return re.sub(r"([\\`*_\[\]|!#])", r"\\\1", escape(value)).replace("\r", " ").replace("\n", " ")


CLEANUP = {
    "created": "created",
    "deleted": "deletes accepted",
    "removed": "confirmed removed",
    "still_present": "accepted but still present",
    "unverified": "removal not verified",
    "teardown": "of them at teardown",
    "unconfirmed": "unconfirmed leftovers",
    "unidentified": "unidentified",
    "failed": "failed deletes",
    "refused": "refused deletes",
}


def phase_facts(phase: dict[str, Any]) -> list[tuple[str, str]]:
    """Name what a phase reported, in the order every readable format shows it."""
    facts: list[tuple[str, str]] = []
    for key, title in (
        ("label", "Label"),
        ("stopped", "Stopped early"),
        ("skipped_reason", "Not run"),
        ("lifecycle", "Lifecycle"),
    ):
        if phase.get(key):
            facts.append((title, str(phase[key])))
    if phase.get("skipped"):
        facts.append(("Skipped cases", str(phase["skipped"])))
    if phase.get("requests") is not None:
        rate = phase.get("requests_per_second")
        measurement = (
            f"{phase['requests']} requests in {phase['duration_seconds']:.2f} s"
            f" at {rate:.2f} req/s, concurrency {phase['concurrency']}"
        )
        facts.append(("Measurement", measurement))
    if (reproduction := phase.get("reproduction")) and any(reproduction.values()):
        counted = (
            f"{reproduction.get('complete', 0)} measured with three replays,"
            f" {reproduction.get('incomplete', 0)} incomplete"
        )
        facts.append(("Reproduction", counted))
    if cleanup := phase.get("cleanup"):
        counts = ", ".join(f"{title} {cleanup.get(k, 0)}" for k, title in CLEANUP.items())
        facts.append(("Cleanup", counts))
    if phase.get("stateful_minimization"):
        facts.append(("Stateful minimization", phase["stateful_minimization"]))
    return facts


def volatile_rows(comparison: dict[str, Any]) -> list[tuple[str, str, str]] | None:
    """Path, source and hidden changes of each ignored path. None when they were not recorded."""
    if comparison["volatile_paths"] is None:
        return None
    paths = [VolatilePath.model_validate(item) for item in comparison["volatile_paths"]]
    return [(p.path or "(whole body)", p.source, hidden_changes([p])) for p in paths]


def markdown(data: dict[str, Any]) -> str:
    run = data["run"]
    config = run["config"]
    target = config["target"]
    lines = [
        "# API Sentinel run",
        "",
        f"Run {markdown_text(run['id'])} · {run['status']}",
        "",
        f"Project {markdown_text(config['project_id'])} · Spec version {markdown_text(config['spec_version_id'])}",
        f"Target {markdown_text(target['name'])} ({target['env_kind']})",
        "",
        f"{run['unique_groups']} unique failure groups ({run['failures']} observations) · {run['cases']} cases",
        "",
        f"Seed {run['config']['seed']} · Spec SHA-256 {markdown_text(run['spec_sha256'])}",
        "",
        "## Engine versions",
        "",
    ]
    lines.extend(
        f"- {markdown_text(name)} {markdown_text(version)}"
        for name, version in sorted(run["config"]["engine_versions"].items())
    )
    lines.extend(["", "## Failures", ""])
    lines.extend(
        f"- {markdown_text(failure['operation_id'])} · {failure['classification']} · "
        f"{markdown_text(failure['explanation'])} · Minimization {failure['minimization']}"
        f" · Reproducibility {failure['reproducibility']}"
        f" · Observed {failure['timestamp'] or 'not recorded'}"
        for failure in data["failures"]
    )
    if data["phases"]:
        lines.extend(["", "## Phases", ""])
    for phase in data["phases"]:
        facts = phase_facts(phase)
        detail = " · ".join(f"{title}: {markdown_text(value)}" for title, value in facts)
        lines.append(f"- {markdown_text(phase['phase'])}{' · ' if detail else ''}{detail}")
    coverage = data["coverage"]
    lines.extend(
        [
            "",
            f"## {coverage['label']}",
            "",
            f"Operations tested {coverage['operations_tested']}/{coverage['operations_total']}",
            f"Documented status hits {coverage['documented_status_hits']}/{coverage['documented_status_total']}",
            "",
        ]
    )
    for op in coverage["operations"]:
        lines.append(
            f"- {markdown_text(op['operation_id'])} · Positive {op['positive']} · Negative {op['negative']}"
            f" · Documented status hits {op['documented_status_hits']}/{op['documented_status_total']}"
            f" ({', '.join(map(markdown_text, op['documented_statuses']))})"
            f" · Observed statuses {', '.join(map(str, op['observed_statuses']))}"
            f" · Parameters {markdown_text(', '.join(op['parameters_exercised']))}"
            f" · Links {markdown_text(', '.join(op['links_exercised']))}"
        )
    lines.extend(["", "## Performance", ""])
    for op in data["performance"]["operations"]:
        p99 = f"{op['p99_ms']:.2f} ms" if op["p99_ms"] is not None else "n/a (n<100)"
        lines.append(
            f"- {markdown_text(op['operation_id'])} · n={op['n']} · min {op['min_ms']:.2f} ms"
            f" · max {op['max_ms']:.2f} ms · mean {op['mean_ms']:.2f} ms · median {op['median_ms']:.2f} ms"
            f" · p95 {op['p95_ms']:.2f} ms · p99 {p99} · errors {op['error_rate']:.1%}"
            f" · timeouts {op['timeout_rate']:.1%} · {throughput(op['requests_per_second'])}"
        )
    if data.get("comparisons"):
        lines.extend(["", "## Regression comparisons"])
        for comparison in data["comparisons"]:
            lines.extend(
                [
                    "",
                    f"### {markdown_text(comparison['run_a'])} → {markdown_text(comparison['run_b'])} ({comparison['kind']})",
                    "",
                    f"Replay cases omitted {comparison['replay_omitted']}",
                ]
            )
            if comparison["insufficient_samples"]:
                operations = ", ".join(map(markdown_text, comparison["insufficient_samples"]))
                lines.append(f"Insufficient latency samples for {operations}")
            for key, title in REGRESSION_SECTIONS.items():
                changes = comparison[key]
                lines.extend(["", f"- {title} ({len(changes)})"])
                for change in changes:
                    fields = markdown_text(json.dumps(change["fields"], ensure_ascii=False))
                    lines.append(f"  - {markdown_text(change['operation_id'])} · {fields}")
            rows = volatile_rows(comparison)
            total = UNKNOWN_VOLATILE if rows is None else f"({len(rows)})"
            lines.extend(["", f"- Ignored as volatile {total}"])
            lines.extend(
                f"  - {markdown_text(path)} · {source} · hid {hidden}"
                for path, source, hidden in rows or []
            )
    if data.get("spec_diffs"):
        lines.extend(["", "## Specification changes"])
        for diff in data["spec_diffs"]:
            lines.extend(
                [
                    "",
                    f"### {markdown_text(diff['old_version_id'])} → {markdown_text(diff['new_version_id'])}",
                    "",
                    f"oasdiff {markdown_text(diff['oasdiff_version'])}",
                    "",
                ]
            )
            for change in diff["changes"]:
                lines.append(
                    f"- {markdown_text(change['operation_id'])} · {change['severity']}"
                    f" · {change['direction']} · {markdown_text(change['explanation'])}"
                )
            if not diff["changes"]:
                lines.append("No compatibility changes recorded.")
    lines.extend(["", "## Limitations", ""])
    lines.extend(f"- {markdown_text(item)}" for item in data["limitations"] or ["None recorded."])
    return "\n".join(lines) + "\n"


def xml_text(value: str) -> str:
    return re.sub(r"[^\t\n\r\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]", "�", value)


def junit(data: dict[str, Any]) -> str:
    failures = data["failures"]
    suite = xml.Element(
        "testsuite",
        name="API Sentinel",
        tests=str(len(failures) or 1),
        failures=str(sum(item["classification"] in DEFECT for item in failures)),
        skipped=str(sum(item["classification"] not in DEFECT for item in failures)),
    )
    properties = xml.SubElement(suite, "properties")
    for name, value in {
        "run": data["run"]["id"],
        "status": data["run"]["status"],
        "limitations": "\n".join(data["limitations"]),
        **{
            f"engine.{name}": version
            for name, version in data["run"]["config"]["engine_versions"].items()
        },
        **{
            f"phase.{phase['phase']}.{title}": value
            for phase in data["phases"]
            for title, value in phase_facts(phase)
        },
    }.items():
        xml.SubElement(properties, "property", name=xml_text(name), value=xml_text(value))
    if not failures:
        xml.SubElement(suite, "testcase", name="Run observations")
    for failure in failures:
        test = xml.SubElement(
            suite,
            "testcase",
            classname=xml_text(failure["operation_id"]),
            name=xml_text(failure["check_name"]),
        )
        if failure["timestamp"]:
            test.set("timestamp", failure["timestamp"])
        tag = "failure" if failure["classification"] in DEFECT else "skipped"
        xml.SubElement(
            test, tag, message=xml_text(failure["explanation"]), type=failure["classification"]
        ).text = failure["category"]
    return xml.tostring(suite, encoding="unicode", xml_declaration=True) + "\n"


def sarif_rule(category: str) -> dict[str, Any]:
    """Code scanning asks every rule for two descriptions and help text."""
    title = category.replace("_", " ").capitalize()
    return {
        "id": category,
        "shortDescription": {"text": title},
        "fullDescription": {"text": f"API Sentinel reported a failure in the category {category}."},
        "help": {"text": "Reproduce it from the run's cURL or pytest export."},
    }


def sarif_location(spec: SpecLocation, operation: str, shown: str) -> dict[str, Any]:
    """Point at the operation in the tested document. `shown` is its masked name."""
    region = spec.regions.get(operation, Region())
    return {
        "physicalLocation": {
            "artifactLocation": {"uri": quote(clean_text(spec.name), safe="/")},
            "region": {
                "startLine": region.line,
                "startColumn": region.start_column,
                "endLine": region.line,
                "endColumn": region.end_column,
            },
        },
        "logicalLocations": [{"name": shown, "fullyQualifiedName": shown, "kind": "resource"}],
    }


def sarif(data: dict[str, Any], spec: SpecLocation, operations: Sequence[str]) -> str:
    results: list[dict[str, Any]] = []
    rules = set()
    for item, operation in zip(data["failures"], operations, strict=True):
        rules.add(item["category"])
        results.append(
            {
                "ruleId": item["category"],
                "level": "error" if item["classification"] in DEFECT else "note",
                "message": {"text": item["explanation"]},
                "locations": [sarif_location(spec, operation, item["operation_id"])],
                # Code scanning tells alerts apart by primaryLocationLineHash alone. Left to
                # the uploader it would follow the line, which every failure of an operation shares.
                "partialFingerprints": {
                    "apiSentinel/v1": item["fingerprint"],
                    "primaryLocationLineHash": item["fingerprint"],
                },
                "properties": {
                    "operation": item["operation_id"],
                    "classification": item["classification"],
                    "timestamp": item["timestamp"],
                },
            }
        )
    return canonical(
        {
            "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
            "version": "2.1.0",
            "runs": [
                {
                    "tool": {
                        "driver": {
                            "name": "API Sentinel",
                            "rules": [sarif_rule(rule) for rule in sorted(rules)],
                        }
                    },
                    "results": results,
                    "properties": {
                        "runId": data["run"]["id"],
                        "limitations": data["limitations"],
                        "phases": data["phases"],
                        "engineVersions": data["run"]["config"]["engine_versions"],
                    },
                }
            ],
        }
    )


def csv_cell(value: Any) -> Any:
    if isinstance(value, str) and (
        value.startswith(("\r", "\n", "\t")) or value.lstrip().startswith(("=", "+", "-", "@"))
    ):
        return "'" + value
    return value


def tables(data: dict[str, Any]) -> str:
    stream = io.StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(("table", "operation_id", "metric", "value"))
    versions = data["run"]["config"]["engine_versions"]
    for name, version in sorted(versions.items() or [("engine", "None recorded.")]):
        writer.writerow(("engine_versions", "", csv_cell(name), csv_cell(version)))
    for limitation in data["limitations"] or ["None recorded."]:
        writer.writerow(("limitations", "", "limitation", csv_cell(limitation)))
    for failure in data["failures"]:
        writer.writerow(
            (
                "failures",
                csv_cell(failure["operation_id"]),
                csv_cell(failure["check_name"]),
                failure["timestamp"] or "not recorded",
            )
        )
    for phase in data["phases"]:
        for title, value in phase_facts(phase):
            writer.writerow(("phases", phase["phase"], title, csv_cell(value)))
    missing = {"p99_ms": "n/a (n<100)", "requests_per_second": "n/a (no performance phase)"}
    for operation in data["performance"]["operations"]:
        for key, value in operation.items():
            if key != "operation_id":
                writer.writerow(
                    (
                        "latency",
                        csv_cell(operation["operation_id"]),
                        key,
                        missing[key] if value is None else value,
                    )
                )
    label = data["coverage"]["label"]
    for key in (
        "operations_tested",
        "operations_total",
        "documented_status_hits",
        "documented_status_total",
    ):
        writer.writerow((label, "", key, data["coverage"][key]))
    for operation in data["coverage"]["operations"]:
        for key, value in operation.items():
            if key != "operation_id":
                writer.writerow(
                    (
                        label,
                        csv_cell(operation["operation_id"]),
                        key,
                        csv_cell(canonical(value).strip()) if isinstance(value, list) else value,
                    )
                )
    return stream.getvalue()


def report_export(
    report: Report,
    format: Format,
    *,
    cases: list[ReplayCase] | None = None,
    comparisons: Sequence[RegressionReport] = (),
    spec_diffs: Sequence[SpecDiffReport] = (),
    spec: SpecLocation | None = None,
) -> Export:
    with run_scope(report.run.config.auth):
        return _report_export(report, format, cases, comparisons, spec_diffs, spec)


def _report_export(
    report: Report,
    format: Format,
    cases: list[ReplayCase] | None,
    comparisons: Sequence[RegressionReport],
    spec_diffs: Sequence[SpecDiffReport],
    spec: SpecLocation | None,
) -> Export:
    raw = report.model_dump(mode="json", by_alias=True)
    coverage = raw["coverage"]
    for operation in coverage["operations"]:
        operation["documented_status_hits"] = len(
            documented_status_hits(operation["documented_statuses"], operation["observed_statuses"])
        )
        operation["documented_status_total"] = len(operation["documented_statuses"])
    totals = ("documented_status_hits", "documented_status_total")
    for key in totals:
        coverage[key] = sum(operation[key] for operation in coverage["operations"])
    # Mask field by field. Masking the finished text would also rewrite times and counts.
    data = redact_record(report)
    if comparisons:
        data["comparisons"] = redact_record(list(comparisons))
    if spec_diffs:
        data["spec_diffs"] = redact_record(list(spec_diffs))
    data["coverage"].update({key: coverage[key] for key in totals})
    for safe, counted in zip(data["coverage"]["operations"], coverage["operations"], strict=True):
        safe.update({key: counted[key] for key in totals})
    auth = raw["run"]["config"]["auth"]
    references = auth["values"]
    named = [(key, ref if isinstance(ref, str) else ref["ref"]) for key, ref in references.items()]
    if all(clean_text(key) == key and clean_text(ref) == ref for key, ref in named):
        data["run"]["config"]["auth"]["values"] = references
    else:
        data["run"]["config"]["auth"] = {"kind": "none"}
    token_url = auth["token_url"] if data["run"]["config"]["auth"]["kind"] != "none" else None
    if token_url:
        from urllib.parse import urlsplit

        safe_url = clean_text(token_url)
        if safe_url != token_url:
            # The URL may carry a configured secret in the path. Preserve a
            # valid URL shape for consumers of the canonical Report contract.
            safe_url = "https://redacted.invalid/"
        parts = urlsplit(safe_url)
        data["run"]["config"]["auth"]["token_url"] = safe_url
        data["run"]["config"]["target"]["extra_allowed_hosts"] = sorted(
            {
                *data["run"]["config"]["target"]["extra_allowed_hosts"],
                parts.hostname or "redacted.invalid",
            }
        )
    found: dict[str, str] = {}
    if format in {"curl", "pytest"}:
        cases = [masked(item) for item in cases or []]
        metadata = script_metadata(data["run"]["config"]["engine_versions"], data["limitations"])
        if format == "pytest":
            content = metadata + pytest_export.render(cases or [])
        else:
            scripts = []
            skipped = 0
            for item in cases or []:
                try:
                    scripts.append(curl(item))
                except ValueError:
                    skipped += 1
            unavailable = f"# Unavailable request captures: {skipped}\n" if skipped else ""
            configured = report.run.config.auth
            found = placeholders(cases or [], configured)
            notes = placeholder_notes(found, configured)
            content = metadata + notes + unavailable + "".join(scripts)
    elif format == "html":
        content = _ENV.get_template("report.html").render(
            data,
            regression_sections=REGRESSION_SECTIONS,
            phase_facts=phase_facts,
            volatile_rows=volatile_rows,
            unknown_volatile=UNKNOWN_VOLATILE,
        )
    elif format == "sarif":
        operations = [item.operation_id for item in report.failures]
        content = sarif(data, spec or SpecLocation(), operations)
    else:
        renderers = {
            "json": canonical,
            "md": markdown,
            "junit": junit,
            "csv": tables,
        }
        content = renderers[format](data)
    return Export(format=format, content=content, media_type=MEDIA[format], placeholders=found)


def actionable(failure: Failure) -> bool:
    return failure.classification in DEFECT
