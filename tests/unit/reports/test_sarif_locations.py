"""I-39: code scanning refuses a SARIF result that has no physical location."""

import json
from pathlib import Path

import pytest

from api_sentinel.cli.main import read
from api_sentinel.contracts.api import SpecImport
from api_sentinel.reports.render import report_export
from api_sentinel.reports.spec_location import (
    Region,
    SpecLocation,
    local_spec,
    stored_spec,
)
from api_sentinel.security.redact import credential_scope
from api_sentinel.server.ingestion import registry
from api_sentinel.server.services import Services
from tests.fixtures.mock_data import failure, report
from tests.unit.store.test_repository import DOC, configured, repository  # noqa: F401

ROOT = Path(__file__).parents[3]
SPEC = ROOT / "demo/specs/v1.yaml"


def failing(*operations):
    failures = [
        failure.model_copy(update={"id": str(i), "operation_id": name, "fingerprint": f"print-{i}"})
        for i, name in enumerate(operations)
    ]
    return report.model_copy(update={"failures": failures}, deep=True)


def results(run, spec=None):
    return json.loads(report_export(run, "sarif", spec=spec).content)["runs"][0]["results"]


def physical(result):
    """The first location, after checking what code scanning requires of it."""
    assert len(result["locations"]) >= 1
    location = result["locations"][0]["physicalLocation"]
    region = location["region"]
    assert location["artifactLocation"]["uri"]
    assert region["startLine"] >= 1 and region["endLine"] >= region["startLine"]
    assert 1 <= region["startColumn"] < region["endColumn"]
    return location


def place(result):
    location = physical(result)
    return location["artifactLocation"]["uri"], location["region"]["startLine"]


@pytest.mark.parametrize("spec", [None, SpecLocation("api.yaml", {"books": Region(7, 5, 8)})])
def test_every_result_has_a_location_and_names_its_operation(spec):
    found = results(failing("books", "unlisted"), spec)
    assert len(found) == 2
    for result, operation in zip(found, ("books", "unlisted"), strict=True):
        physical(result)
        assert result["locations"][0]["logicalLocations"] == [
            {"name": operation, "fullyQualifiedName": operation, "kind": "resource"}
        ]
        assert result["properties"]["operation"] == operation
    # An operation without a known line points at the first one.
    assert [place(result)[1] for result in found] == ([1, 1] if spec is None else [7, 1])


def test_failures_on_one_line_stay_separate_alerts():
    found = results(failing("books", "books"))
    assert [item["partialFingerprints"]["primaryLocationLineHash"] for item in found] == [
        "print-0",
        "print-1",
    ]


def test_every_rule_has_the_text_code_scanning_asks_for():
    run = json.loads(report_export(failing("books"), "sarif").content)["runs"][0]
    [rule] = run["tool"]["driver"]["rules"]
    assert rule["id"] == run["results"][0]["ruleId"]
    assert all(rule[key]["text"] for key in ("shortDescription", "fullDescription", "help"))


def test_the_demo_specification_gives_its_path_and_operation_lines():
    operations = registry(read(SPEC))
    spec = local_spec(SPEC, operations, ROOT)
    found = results(failing(*[item.operation_id for item in operations]), spec)
    lines = SPEC.read_text().splitlines()
    for result, operation in zip(found, operations, strict=True):
        uri, line = place(result)
        assert uri == "demo/specs/v1.yaml"
        assert lines[line - 1] == f"    {operation.method.lower()}:"
        path = next(text for text in reversed(lines[: line - 1]) if text.startswith("  /"))
        assert path == f"  {operation.path}:"
        region = physical(result)["region"]
        cut = lines[line - 1][region["startColumn"] - 1 : region["endColumn"] - 1]
        assert cut == operation.method.lower()


OPERATION = {"responses": {"200": {"description": "ok"}}}


def document(paths, **extra):
    return {"openapi": "3.1.0", "info": {"title": "x", "version": "1"}, "paths": paths, **extra}


def test_json_and_referenced_path_items(tmp_path):
    shared = tmp_path / "shared.json"
    shared.write_text(json.dumps({"get": {"operationId": "elsewhere", **OPERATION}}))
    spec = tmp_path / "my api.json"
    text = json.dumps(
        document(
            {
                "/a": {"$ref": "#/components/pathItems/near_item"},
                "/far": {"$ref": "shared.json"},
                "/plain": {"post": OPERATION},
            },
            components={"pathItems": {"near_item": {"get": {"operationId": "near", **OPERATION}}}},
        ),
        indent=2,
        ensure_ascii=False,
    )
    # YAML counts U+2028 as a line break. Code scanning does not.
    spec.write_text(text.replace('"title": "x"', '"title": "x\u2028y"'), encoding="utf-8")
    operations = registry(read(spec))
    location = local_spec(spec, operations, tmp_path)
    lines = spec.read_text(encoding="utf-8").split("\n")

    near, far, plain = results(failing("near", "elsewhere", "POST /plain"), location)

    assert place(near)[0] == "my%20api.json"
    assert lines[place(near)[1] - 1].strip() == '"get": {'
    assert lines[place(plain)[1] - 1].strip() == '"post": {'
    assert place(far) == ("my%20api.json", 1)  # Defined in another file.


def test_a_specification_outside_the_working_directory_gives_only_its_name(tmp_path):
    spec = local_spec(SPEC, registry(read(SPEC)), tmp_path)
    [result] = results(failing("getBook"), spec)
    assert place(result) == ("v1.yaml", 1)
    assert str(ROOT) not in report_export(failing("getBook"), "sarif", spec=spec).content


def test_the_working_directory_is_the_default_root(monkeypatch):
    monkeypatch.chdir(ROOT / "demo")
    assert local_spec(SPEC, []).name == "specs/v1.yaml"


def test_an_unreadable_file_points_at_the_first_line(tmp_path):
    missing = local_spec(tmp_path / "gone.yaml", [], tmp_path)
    assert place(results(failing("books"), missing)[0]) == ("gone.yaml", 1)


@pytest.mark.parametrize(
    ("kind", "ref", "name"),
    [
        ("url", "https://catalog.example.test/api/open%20api.yml", "open api.yml"),
        ("url", "https://catalog.example.test/api/", "openapi.json"),
        ("url", "https://catalog.example.test", "openapi.json"),
        ("url", "https://[REDACTED]/openapi.yml", "openapi.yml"),
        ("file", "v1.yaml", "v1.yaml"),
        ("file", "file", "openapi.json"),
        ("paste", "paste", "openapi.json"),
    ],
)
def test_a_stored_source_gives_a_name_without_its_host(kind, ref, name):
    assert stored_spec(kind, ref) == SpecLocation(name)


def test_an_export_of_a_stored_run_names_the_imported_document(repo):
    project, _, _ = configured(repo)
    url = "https://catalog.example.test/api/openapi.yml"
    version = repo.add_version(
        SpecImport(
            name="Catalog", project_id=project.id, label="url", source_kind="url", source=url
        ),
        DOC,
        [],
        url,
    )
    run = failing("books")
    run.run.config = run.run.config.model_copy(update={"spec_version_id": version.id})
    content = Services(repo).export_report(run, "sarif").content
    [result] = json.loads(content)["runs"][0]["results"]
    assert place(result) == ("openapi.yml", 1)
    assert "catalog.example.test" not in json.dumps(result)


def test_a_credential_in_the_file_name_is_masked():
    secret = "location-canary-5521"
    with credential_scope(values=[secret]):
        content = report_export(
            failing("books"), "sarif", spec=SpecLocation(f"specs/{secret}.yaml")
        ).content
    assert secret not in content and "specs/%5BREDACTED%5D.yaml" in content
