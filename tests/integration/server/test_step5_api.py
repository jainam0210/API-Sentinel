"""Step 5 hands-on issues served by the API. Each section names its ISSUES.md identifier."""

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from api_sentinel.analysis.classify import classify
from api_sentinel.analysis.grouping import failure_record, summary_line
from api_sentinel.analysis.regression import evidence
from api_sentinel.cli import main
from api_sentinel.cli.output import read_report
from api_sentinel.contracts.api import Settings, SpecImport
from api_sentinel.contracts.config import WRITABLE, AuthConfig, RunConfig
from api_sentinel.contracts.results import CheckResult
from api_sentinel.reports.render import failure_export, report_export
from api_sentinel.reports.reproduction import build
from api_sentinel.server.app import create_app
from api_sentinel.server.ingestion import registry
from api_sentinel.store.repo import Repository
from tests.fixtures.mock_data import case
from tests.fixtures.mock_data import report as mock_report
from tests.integration.cli.test_step5_cli import SPEC


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.setenv("API_SENTINEL_DB", str(tmp_path / "api.db"))
    repository = Repository.open()
    yield repository
    repository.engine.dispose()


@pytest.fixture
def client(repo):
    with TestClient(create_app(repo), base_url="http://127.0.0.1") as client:
        yield client


@pytest.fixture
def version(repo):
    project = repo.create_project("Shop")
    body = SpecImport(
        project_id=project.id, name="shop", label="v1", source_kind="paste", source=""
    )
    return project.id, repo.add_version(body, SPEC, registry(SPEC), "paste").id


def target(env_kind="local", **extra):
    return {
        "name": "shop",
        "base_url": "http://127.0.0.1:8081",
        "env_kind": env_kind,
        "authorized_by": "tester",
        "authorized_at": "2026-01-01T00:00:00Z",
        "allow_private_network": True,
        **extra,
    }


def run_config(version, **extra):
    project_id, version_id = version
    return {"project_id": project_id, "spec_version_id": version_id, "target": target(), **extra}


# I-10 and I-14


@pytest.mark.parametrize(
    "env_kind,methods,rate",
    [
        ("local", WRITABLE, 20),
        ("test", WRITABLE, 20),
        ("staging", ["GET", "HEAD", "OPTIONS"], 2),
        ("production", ["GET", "HEAD", "OPTIONS"], 2),
    ],
)
def test_server_defaults_follow_the_environment(client, version, env_kind, methods, rate):
    project_id, _ = version
    saved = client.post(
        "/api/v1/targets", json={"project_id": project_id, **target(env_kind)}
    ).json()
    assert saved["allowed_methods"] == methods
    config = RunConfig.model_validate(run_config(version, target=target(env_kind)))
    assert config.limits.rate_limit_rps == rate
    assert config.target.allowed_methods == methods


def test_explicit_methods_and_rates_are_kept(version):
    config = RunConfig.model_validate(
        run_config(
            version,
            target=target(allowed_methods=["GET"]),
            limits={"rate_limit_rps": 3},
        )
    )
    assert config.target.allowed_methods == ["GET"] and config.limits.rate_limit_rps == 3


def test_validation_warns_without_refusing_and_the_run_keeps_the_warnings(client, repo, version):
    body = run_config(
        version,
        target=target(allowed_methods=["GET"]),
        limits={"max_requests_total": 1000, "rate_limit_rps": 2, "max_run_seconds": 300},
    )
    checked = client.post("/api/v1/runs/validate", json=body)
    assert checked.status_code == 200, checked.text
    warnings = {item["code"]: item for item in checked.json()["warnings"]}
    assert set(warnings) == {
        "method_not_allowed",
        "auth_not_configured",
        "budget_exceeds_duration",
    }
    assert warnings["method_not_allowed"]["operation_ids"] == ["addItem", "dropItem"]
    assert "500 s" in warnings["budget_exceeds_duration"]["message"]
    assert client.get("/api/v1/runs").json() == []

    run = repo.create_run(RunConfig.model_validate(body))
    assert [item.code for item in run.warnings] == [
        item["code"] for item in checked.json()["warnings"]
    ]
    assert json.loads(client.get(f"/api/v1/runs/{run.id}").text)["warnings"]


def test_validation_of_an_unknown_version_is_not_found(client, version):
    body = run_config(version, spec_version_id="missing")
    assert client.post("/api/v1/runs/validate", json=body).status_code == 404


# I-12


@pytest.mark.parametrize("reference", ["step5-canary-token", "env:", {"ref": "plain-step5-canary"}])
def test_a_bad_credential_reference_says_how_to_write_it_without_echoing(
    client, version, reference
):
    auth = {"kind": "headers", "values": {"X-Step5-Canary-Name": reference}}
    for path, body in (
        ("/api/v1/runs", run_config(version, auth=auth)),
        ("/api/v1/runs/validate", run_config(version, auth=auth)),
        ("/api/v1/configs", {"name": "n", "config": run_config(version, auth=auth)}),
    ):
        response = client.post(path, json=body)
        assert response.status_code == 422
        (detail,) = response.json()["detail"]
        assert detail["msg"] == "Use env:VARIABLE or session:ID"
        assert detail["loc"][-2:] == ["auth", "values"]
        assert "canary" not in response.text.lower()


# I-35


def refused(name):
    return (
        f"Header {name} cannot carry a credential: API Sentinel's records use a field of that name, "
        "and masking the header would mask the field too"
    )


def credential_header(kind, name):
    if kind == "api_key":
        return {
            "kind": kind,
            "location": "header",
            "name": name,
            "values": {"key": "env:STEP5_KEY"},
        }
    value = "env:STEP5_KEY" if kind == "headers" else {"ref": "env:STEP5_KEY", "secret": False}
    return {"kind": "headers", "values": {"X-First": "env:STEP5_KEY", name: value}}


@pytest.mark.parametrize("kind", ["headers", "identifier", "api_key"])
@pytest.mark.parametrize("name", ["Seed", "seed", "STATUS", "Method", "total", "Body", "fields"])
def test_a_credential_header_named_like_a_record_field_is_refused(client, version, kind, name):
    auth = credential_header(kind, name)
    for path, body, loc in (
        ("/api/v1/runs", run_config(version, auth=auth), ["body", "auth"]),
        ("/api/v1/runs/validate", run_config(version, auth=auth), ["body", "auth"]),
        (
            "/api/v1/configs",
            {"name": "n", "config": run_config(version, auth=auth)},
            ["body", "config", "auth"],
        ),
    ):
        response = client.post(path, json=body)
        assert response.status_code == 422, path
        assert response.json()["detail"] == [
            {"type": "invalid_request", "loc": loc, "msg": refused(name)}
        ]
    assert client.get("/api/v1/configs").json() == []
    assert client.get("/api/v1/runs").json() == []


@pytest.mark.parametrize(
    "location,label,noun",
    [("query", "Query parameter", "parameter"), ("cookie", "Cookie", "cookie")],
)
@pytest.mark.parametrize("name", ["Seed", "status", "CODE"])
def test_a_query_or_cookie_key_named_like_a_record_field_is_refused(
    client, version, location, label, noun, name
):
    auth = {"kind": "api_key", "location": location, "name": name, "values": {"key": "env:KEY"}}
    message = (
        f"{label} {name} cannot carry a credential: API Sentinel's records use a field of that "
        f"name, and masking the {noun} would mask the field too"
    )
    for path, body, loc in (
        ("/api/v1/runs", run_config(version, auth=auth), ["body", "auth"]),
        ("/api/v1/runs/validate", run_config(version, auth=auth), ["body", "auth"]),
        (
            "/api/v1/configs",
            {"name": "n", "config": run_config(version, auth=auth)},
            ["body", "config", "auth"],
        ),
    ):
        response = client.post(path, json=body)
        assert response.status_code == 422, path
        assert response.json()["detail"] == [
            {"type": "invalid_request", "loc": loc, "msg": message}
        ]
    assert client.get("/api/v1/configs").json() == []
    assert client.get("/api/v1/runs").json() == []


@pytest.mark.parametrize("location", ["query", "cookie"])
def test_another_query_or_cookie_key_name_is_accepted(client, version, location):
    auth = {"kind": "api_key", "location": location, "name": "x-seed", "values": {"key": "env:KEY"}}
    response = client.post("/api/v1/runs/validate", json=run_config(version, auth=auth))
    assert response.status_code == 200, response.text


def test_a_stored_run_with_a_reserved_header_still_loads(client, repo, version):
    """A run the original failure left behind must not stop the run list from loading."""
    stored = RunConfig.model_validate(
        run_config(version, auth=credential_header("headers", "Seed"))
    )
    run = repo.create_run(stored)
    listed = client.get("/api/v1/runs")
    assert listed.status_code == 200
    assert [item["id"] for item in listed.json()] == [run.id]
    assert client.get(f"/api/v1/runs/{run.id}").status_code == 200


# I-36


@pytest.mark.parametrize(
    "name,reference",
    [
        ("X-Step5-Canary-Name", "env:A=step5-canary"),
        ("X-Step5-Canary-Name", {"ref": "env:A=step5-canary", "secret": False}),
        ("X-Step5-Canary-Name=env:A", "env:STEP5_KEY"),
    ],
)
def test_a_header_reference_with_a_second_equals_sign_is_refused(client, version, name, reference):
    auth = {"kind": "headers", "values": {"X-First": "env:STEP5_KEY", name: reference}}
    for path, body in (
        ("/api/v1/runs", run_config(version, auth=auth)),
        ("/api/v1/runs/validate", run_config(version, auth=auth)),
        ("/api/v1/configs", {"name": "n", "config": run_config(version, auth=auth)}),
    ):
        response = client.post(path, json=body)
        assert response.status_code == 422, path
        (detail,) = response.json()["detail"]
        assert detail["msg"] == (
            "Header reference 2 has an extra =. "
            "Write each header as Name=env:VARIABLE or Name=session:ID"
        )
        assert detail["loc"][-1] == "auth"
        assert "canary" not in response.text.lower()
    assert client.get("/api/v1/configs").json() == []
    assert client.get("/api/v1/runs").json() == []


def key_header(name):
    return {"kind": "api_key", "location": "header", "name": name, "values": {"key": "env:KEY"}}


def test_an_api_key_header_name_with_an_equals_sign_is_refused(client, version):
    auth = key_header("X-Step5-Canary=env:KEY")
    for path, body in (
        ("/api/v1/runs", run_config(version, auth=auth)),
        ("/api/v1/runs/validate", run_config(version, auth=auth)),
        ("/api/v1/configs", {"name": "n", "config": run_config(version, auth=auth)}),
    ):
        response = client.post(path, json=body)
        assert response.status_code == 422, path
        (detail,) = response.json()["detail"]
        assert detail["msg"] == (
            "The API key header name has an extra =. "
            "Enter the header name alone, for example X-API-Key"
        )
        assert detail["loc"][-1] == "auth"
        assert "canary" not in response.text.lower()
    assert client.get("/api/v1/configs").json() == []
    assert client.get("/api/v1/runs").json() == []


def test_a_stored_run_with_such_a_key_name_still_loads(client, repo, version):
    """The dashboard accepted the name before, so a stored run may hold it."""
    stored = RunConfig.model_validate(run_config(version, auth=key_header("X-Key=env:KEY")))
    run = repo.create_run(stored)
    assert [item["id"] for item in client.get("/api/v1/runs").json()] == [run.id]


@pytest.mark.parametrize("name", [None, "", "   "])
def test_an_api_key_needs_a_name(client, version, name):
    auth = {"kind": "api_key", "location": "header", "name": name, "values": {"key": "env:KEY"}}
    response = client.post("/api/v1/runs/validate", json=run_config(version, auth=auth))
    assert response.status_code == 422
    assert "for example header X-API-Key" in response.json()["detail"][0]["msg"]


def test_other_invalid_requests_stay_generic(client):
    response = client.post("/api/v1/projects", json={"step5-canary": 1})
    assert response.json()["detail"] == [
        {"type": "invalid_request", "loc": ["request"], "msg": "Invalid request data"}
    ]


# I-13


def test_versions_and_operations_name_their_security_schemes(client, repo, version):
    project_id, version_id = version
    (spec,) = client.get("/api/v1/specs", params={"project_id": project_id}).json()
    (listed,) = client.get(f"/api/v1/specs/{spec['id']}/versions").json()
    key = {"id": "Key", "type": "apiKey", "scheme": None, "location": "header", "name": "X-API-Key"}
    token = {"id": "Token", "type": "http", "scheme": "bearer", "location": None, "name": None}
    assert listed["security_schemes"] == [key, token]
    operations = client.get(f"/api/v1/specs/{spec['id']}/versions/{version_id}/operations").json()
    named = {item["operation_id"]: item["security_schemes"] for item in operations}
    assert named == {"addItem": [key], "me": [token], "listItems": [], "dropItem": []}


# I-17 and I-19


@pytest.fixture
def two_runs(tmp_path, monkeypatch, repo):
    """Two saved CLI runs of the same broken API: listItems fails both times."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / "spec.json").write_text(json.dumps(SPEC))
    (tmp_path / "sentinel.toml").write_text(
        "seed = 7\n[limits]\nmax_examples_per_op = 2\nrate_limit_rps = 200\n"
    )

    class Broken(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            self.send_response(500)
            self.send_header("Content-Length", "0")
            self.end_headers()

    with ThreadingHTTPServer(("127.0.0.1", 0), Broken) as server:
        Thread(target=server.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{server.server_port}"
        for _ in range(2):
            result = CliRunner().invoke(
                main.app,
                ["test", "spec.json", "--base-url", url, "--strategies", "positive", "--save",
                 "--report-dir", "out"],
            )  # fmt: skip
            assert result.exit_code == 1, (result.output, result.exception)
        server.shutdown()
    return [run.id for run in repo.runs(None)][::-1], read_report(tmp_path / "out" / "run.json")


def test_failure_groups_describe_themselves_and_count_this_run(client, repo, two_runs):
    (first, second), report = two_runs
    groups = client.get("/api/v1/groups", params={"run_id": second}).json()
    group = next(item for item in groups if item["operation_id"] == "listItems"
                 and item["category"] == "unexpected_server_error")  # fmt: skip
    assert (group["method"], group["path"]) == ("GET", "/items")
    assert group["classification"] == "potential_implementation_defect"
    assert group["summary"].startswith("The server returned a 5xx response")
    assert group["summary"].endswith("(status 500)")
    assert group["first_seen"].startswith(repo.run(first).started_at.strftime("%Y-%m-%dT%H:%M"))
    assert group["occurrences"] == 2 * group["occurrences_in_run"] > 0
    whole = client.get(f"/api/v1/groups/{group['id']}").json()
    assert whole["occurrences_in_run"] is None and whole["summary"] == group["summary"]
    one = client.get(f"/api/v1/groups/{group['id']}", params={"run_id": second}).json()
    assert one["occurrences_in_run"] == group["occurrences_in_run"]
    assert client.get("/api/v1/groups", params={"run_id": "missing"}).status_code == 404
    stored = repo.report(second)
    in_report = next(item for item in stored.groups if item.id == group["id"])
    assert in_report.occurrences_in_run == group["occurrences_in_run"]
    # The report the CLI writes for the second run says the same.
    written = next(item for item in report.groups if item.id == group["id"])
    assert written == in_report


def test_a_group_summary_prefers_the_checks_own_words():
    failed = case.model_copy(deep=True)
    failed.checks = [CheckResult(name="stateful_inconsistency", result="fail",
                                 message="Deleted resource is still present")]  # fmt: skip
    finding = classify(failed, "stateful_inconsistency")
    failure = failure_record(failed, finding, "stateful_inconsistency", 1)
    line = summary_line(failure, failed)
    assert line == f"Deleted resource is still present (status {failed.response.status})"


# I-20


@pytest.mark.parametrize(
    "auth,variable,reference,note,header",
    [
        (
            {"kind": "api_key", "location": "header", "name": "X-API-Key",
             "values": {"key": "env:STEP5_KEY"}},
            "API_SENTINEL_X_API_KEY", "env:STEP5_KEY", "the value of env:STEP5_KEY",
            "'X-API-Key: '\"${API_SENTINEL_X_API_KEY",
        ),
        (
            {"kind": "headers", "values": {"Authorization": "env:STEP5_KEY"}},
            "API_SENTINEL_AUTHORIZATION", "env:STEP5_KEY", "the value of env:STEP5_KEY",
            "'Authorization: '\"${API_SENTINEL_AUTHORIZATION",
        ),
        (
            {"kind": "bearer", "values": {"token": "env:STEP5_KEY"}},
            "API_SENTINEL_AUTHORIZATION", "env:STEP5_KEY", "the value of env:STEP5_KEY",
            "'Authorization: Bearer '\"${API_SENTINEL_AUTHORIZATION",
        ),
        (
            {"kind": "basic", "values": {"username": "env:STEP5_USER", "password": "env:STEP5_KEY"}},
            "API_SENTINEL_AUTHORIZATION", "env:STEP5_USER, env:STEP5_KEY",
            "the base64 of user:password from env:STEP5_USER, env:STEP5_KEY",
            "'Authorization: Basic '\"${API_SENTINEL_AUTHORIZATION",
        ),
    ],
)  # fmt: skip
def test_curl_exports_say_what_each_variable_holds(auth, variable, reference, note, header):
    failed = case.model_copy(deep=True)
    failed.checks = [CheckResult(name="not_a_server_error", result="fail")]
    finding = classify(failed, "content_type_conformance")
    failure = failure_record(failed, finding, "content_type_conformance", 1)
    configured = AuthConfig.model_validate(auth)
    item = build(failure, failed, None, "http://127.0.0.1:8081", configured)
    exported = failure_export(item, "curl", configured)
    assert exported.placeholders == {variable: reference}
    assert f"# Set {variable} to {note} before running\n" in exported.content
    # A variable holding a whole header value gets no scheme written in front of it.
    assert header in exported.content
    report = mock_report.model_copy(deep=True)
    report.run.config.auth = configured
    whole = report_export(report, "curl", cases=[item])
    assert whole.placeholders == exported.placeholders
    assert f"# Set {variable} to {note} before running\n" in whole.content


# I-22


@pytest.fixture
def fixed_and_broken(tmp_path, monkeypatch, repo):
    """A saved run of a broken /items and one of a repaired copy, both still being served."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / "spec.json").write_text(json.dumps(SPEC))
    (tmp_path / "sentinel.toml").write_text(
        "seed = 7\n[selection]\noperation_ids = ['listItems']\n"
        "[limits]\nmax_examples_per_op = 2\nrate_limit_rps = 200\n"
    )

    def answering(status):
        class Shop(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                self.send_response(status)
                self.send_header("Content-Length", "0")
                self.end_headers()

        server = ThreadingHTTPServer(("127.0.0.1", 0), Shop)
        Thread(target=server.serve_forever, daemon=True).start()
        return server

    servers = []
    for name, status, code in (("broken", 500, 1), ("fixed", 200, 0)):
        servers.append(answering(status))
        url = f"http://127.0.0.1:{servers[-1].server_port}"
        result = CliRunner().invoke(
            main.app,
            ["test", "spec.json", "--base-url", url, "--strategies", "positive", "--save",
             "--report-dir", name],
        )  # fmt: skip
        assert result.exit_code == code, (result.output, result.exception)
    yield [run.id for run in repo.runs(None)][::-1]
    for server in servers:
        server.shutdown()
        server.server_close()


@pytest.mark.parametrize("replayed", [False, True])
def test_comparison_findings_carry_both_sides_of_the_evidence(
    client, repo, fixed_and_broken, replayed
):
    first, second = fixed_and_broken
    response = client.post(
        "/api/v1/compare",
        json={
            "project_id": repo.run(first).config.project_id,
            "run_a": first,
            "run_b": second,
            "kind": "replay" if replayed else "compare",
        },
    )
    assert response.status_code == 200, response.text
    finding = response.json()["resolved"][0]
    assert (finding["method"], finding["path"]) == ("GET", "/items")
    assert finding["category"] == "unexpected_server_error"
    assert finding["explanation"].startswith("The server returned a 5xx response")
    baseline, current = finding["baseline"], finding["current"]
    assert (baseline["status"], current["status"]) == (500, 200)
    assert baseline["elapsed_ms"] >= 0 and current["elapsed_ms"] >= 0
    assert finding["case_id"] in {item.id for item in repo.cases(first)}
    assert current["failure_id"] is None
    if replayed:
        # Both sides were sent again, so neither answer is the stored one (R-14).
        assert baseline["case_id"] is baseline["failure_id"] is current["case_id"] is None
        return
    assert baseline["failure_id"] in {item.id for item in repo.failures(run_id=first)}
    assert baseline["case_id"] == finding["case_id"]
    assert current["case_id"] in {item.id for item in repo.cases(second)}


def test_archived_reports_compare_with_the_same_evidence(fixed_and_broken):
    result = CliRunner().invoke(
        main.app, ["compare", "broken/run.json", "fixed/run.json", "--json"]
    )
    assert result.exit_code == 0, (result.output, result.exception)
    finding = json.loads(result.stdout)["resolved"][0]
    assert finding["baseline"]["failure_id"] and finding["category"] == "unexpected_server_error"
    backwards = CliRunner().invoke(
        main.app, ["compare", "fixed/run.json", "broken/run.json", "--json"]
    )
    (finding, *_) = json.loads(backwards.stdout)["newly_failing"]
    assert finding["current"]["failure_id"] and finding["baseline"]["status"] == 200


def test_evidence_names_the_failing_schema_path():
    failed = case.model_copy(deep=True)
    failed.checks = [CheckResult(name="response_schema_conformance", result="fail",
                                 message="response_schema_conformance /items/0/isbn")]  # fmt: skip
    observed = evidence(failed)
    assert observed.schema_path == "/items/0/isbn"
    assert observed.content_type == failed.response.content_type


# I-23


def test_settings_report_the_database_file_and_its_size(client, repo, two_runs):
    body = client.get("/api/v1/settings").json()
    path = Path(body["database_path"])
    assert path == Path(repo.engine.url.database).resolve() and str(path.parent) == body["data_dir"]
    log = path.with_name(path.name + "-wal")
    stored = sum(item.stat().st_size for item in (path, log) if item.is_file())
    assert body["database_size_bytes"] == stored >= path.stat().st_size > 0


# I-25, I-32


def test_cleanup_is_reported_per_project(client, repo, two_runs, monkeypatch):
    repo.settings(Settings(retention_runs=1))
    saved = repo.runs(None)[0].config.project_id
    empty = repo.create_project("Untouched")
    done = client.post("/api/v1/settings/gc").json()
    assert done["retention_runs"] == 1
    by_name = {item["project_name"]: item for item in done["projects"]}
    used = next(item for item in done["projects"] if item["project_id"] == saved)
    older = repo.runs(saved)[-1]  # Newest first.
    assert (used["runs_checked"], used["runs_kept_in_full"]) == (2, 1)
    assert used["protected_cases"] == len(repo.cases(older.id)) > 0
    assert used["cases_removed"] == done["cases_removed"]
    assert by_name["Untouched"] == {"project_id": empty.id, "project_name": "Untouched",
                                    "runs_checked": 0, "runs_kept_in_full": 0,
                                    "protected_cases": 0, "cases_removed": 0}  # fmt: skip
    printed = CliRunner().invoke(main.app, ["gc"])
    assert printed.exit_code == 0, (printed.output, printed.exception)
    assert "Retention is per project: the newest 1 finished run of each project" in printed.stdout
    assert f'Project "{used["project_name"]}": 2 runs checked, 1 kept in full' in printed.stdout
    assert 'Project "Untouched": 0 runs checked' in printed.stdout


def test_cleanup_counts_each_project_on_its_own(client, repo):
    repo.settings(Settings(retention_runs=1))
    projects = []
    for name, total in (("One", 40), ("Two", 30)):
        project = repo.create_project(name)
        vid = repo.add_version(
            SpecImport(name="s", project_id=project.id, label="1", source_kind="paste", source="s"),
            SPEC,
            registry(SPEC),
            "s",
        ).id
        config = RunConfig.model_validate(
            {"project_id": project.id, "spec_version_id": vid, "seed": 1,
             "target": {"name": "t", "base_url": "http://127.0.0.1:8081", "env_kind": "local",
                        "authorized_by": "tester", "authorized_at": "2026-01-01T00:00:00Z"}}
        )  # fmt: skip
        old = repo.create_run(config).id
        repo.mark_running(old)
        for index in range(total):
            repo.save_case(case.model_copy(update={"id": f"{name}-{index}", "run_id": old,
                                                   "checks": []}))  # fmt: skip
        repo.finish_run(old, "completed")
        recent = repo.create_run(config).id
        repo.mark_running(recent)
        repo.finish_run(recent, "completed")
        projects.append((name, total, old))
    done = client.post("/api/v1/settings/gc").json()
    by_name = {item["project_name"]: item for item in done["projects"]}
    for name, total, old in projects:
        kept = len(repo.cases(old))
        assert by_name[name]["protected_cases"] == kept
        assert by_name[name]["cases_removed"] == total - kept > 0
    assert done["cases_removed"] == sum(item["cases_removed"] for item in by_name.values())


def test_saved_runs_go_to_the_named_project_and_say_so(tmp_path, monkeypatch, repo):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "spec.json").write_text(json.dumps(SPEC))
    (tmp_path / "sentinel.toml").write_text(
        "seed = 7\n[selection]\noperation_ids = ['listItems']\n"
        "[limits]\nmax_examples_per_op = 1\nrate_limit_rps = 200\n"
    )
    # Nothing listens on port 9: a run that fails to connect still says where it was saved.
    arguments = ["test", "spec.json", "--base-url", "http://127.0.0.1:9", "--strategies",
                 "positive", "--quiet"]  # fmt: skip
    for extra, expected in (([], "CLI runs"), (["--project", "Shelf"], "Shelf"),
                            (["--project", "Shelf"], "Shelf")):  # fmt: skip
        result = CliRunner().invoke(main.app, [*arguments, "--save", *extra])
        assert result.exit_code == 3, (result.output, result.exception)
        assert f'to project "{expected}"' in result.stderr
    assert sorted(item.name for item in repo.projects()) == ["CLI runs", "Shelf"]
    shelf = next(item for item in repo.projects() if item.name == "Shelf")
    assert len(repo.runs(shelf.id)) == 2
    unsaved = CliRunner().invoke(main.app, [*arguments, "--project", "Shelf"])
    assert unsaved.exit_code == 2 and "applies to --save" in unsaved.stderr
    assert len(repo.projects()) == 2
