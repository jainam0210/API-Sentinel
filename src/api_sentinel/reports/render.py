"""Canonical serialization and human-readable run reports."""

import csv
import io
import json
import re
import xml.etree.ElementTree as xml
from html import escape
from typing import Any, Literal

from jinja2 import Environment, PackageLoader, select_autoescape

from api_sentinel.contracts.api import Export
from api_sentinel.contracts.results import Failure, Report
from api_sentinel.security.redact import clean_text, redact
from api_sentinel.store.spec_data import spec_data

from . import pytest_export
from .reproduction import ReplayCase, curl, payload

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


def canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n"


def failure_export(item: ReplayCase, format: Literal["curl", "pytest", "json"]) -> Export:
    if format == "curl":
        content = curl(item)
    elif format == "pytest":
        content = pytest_export.render([item])
    else:
        data = redact(item.model_dump(mode="json", exclude={"specification"}))
        data["specification"] = spec_data(item.specification)
        content = canonical(data)
    return Export(format=format, content=clean_text(content), media_type=MEDIA[format])


def markdown_text(value: str) -> str:
    return re.sub(r"([\\`*_\[\]|!#])", r"\\\1", escape(value)).replace("\r", " ").replace("\n", " ")


def markdown(data: dict[str, Any]) -> str:
    run = data["run"]
    lines = [
        "# API Sentinel run",
        "",
        f"Run {markdown_text(run['id'])} · {run['status']}",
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
        for failure in data["failures"]
    )
    coverage = data["coverage"]
    lines.extend(
        [
            "",
            f"## {coverage['label']}",
            "",
            f"Operations tested {coverage['operations_tested']}/{coverage['operations_total']}",
            "",
        ]
    )
    for op in coverage["operations"]:
        lines.append(
            f"- {markdown_text(op['operation_id'])} · Positive {op['positive']} · Negative {op['negative']}"
            f" · Documented statuses {', '.join(map(markdown_text, op['documented_statuses']))}"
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
            f" · timeouts {op['timeout_rate']:.1%} · {op['requests_per_second']:.2f} req/s"
        )
    if data["limitations"]:
        lines.extend(["", "## Limitations", ""])
        lines.extend(f"- {markdown_text(item)}" for item in data["limitations"])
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
        tag = "failure" if failure["classification"] in DEFECT else "skipped"
        xml.SubElement(
            test, tag, message=xml_text(failure["explanation"]), type=failure["classification"]
        ).text = failure["category"]
    return xml.tostring(suite, encoding="unicode", xml_declaration=True) + "\n"


def sarif(data: dict[str, Any]) -> str:
    results: list[dict[str, Any]] = []
    rules = set()
    for item in data["failures"]:
        rules.add(item["category"])
        results.append(
            {
                "ruleId": item["category"],
                "level": "error" if item["classification"] in DEFECT else "note",
                "message": {"text": item["explanation"]},
                "partialFingerprints": {"apiSentinel/v1": item["fingerprint"]},
                "properties": {
                    "operation": item["operation_id"],
                    "classification": item["classification"],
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
                            "rules": [{"id": rule} for rule in sorted(rules)],
                        }
                    },
                    "results": results,
                    "properties": {
                        "runId": data["run"]["id"],
                        "limitations": data["limitations"],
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
    for operation in data["performance"]["operations"]:
        for key, value in operation.items():
            if key != "operation_id":
                writer.writerow(
                    (
                        "latency",
                        csv_cell(operation["operation_id"]),
                        key,
                        "n/a (n<100)" if value is None else value,
                    )
                )
    label = data["coverage"]["label"]
    for key in ("operations_tested", "operations_total"):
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
    report: Report, format: Format, *, cases: list[ReplayCase] | None = None
) -> Export:
    raw = report.model_dump(mode="json", by_alias=True)
    data = redact(raw)
    token_url = raw["run"]["config"]["auth"]["token_url"]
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
    if format in {"curl", "pytest"}:
        scripts = []
        available = []
        skipped = 0
        for item in cases or []:
            try:
                if format == "curl":
                    scripts.append(curl(item))
                else:
                    payload(item)
                    available.append(item)
            except ValueError:
                skipped += 1
        content = "".join(scripts) if format == "curl" else pytest_export.render(available)
        if skipped:
            content = f"# Unavailable request captures: {skipped}\n" + content
    else:
        renderers = {
            "json": canonical,
            "md": markdown,
            "html": _ENV.get_template("report.html").render,
            "junit": junit,
            "sarif": sarif,
            "csv": tables,
        }
        content = renderers[format](data)
    return Export(format=format, content=clean_text(content), media_type=MEDIA[format])


def actionable(failure: Failure) -> bool:
    return failure.classification in DEFECT
