"""Step 8, where the CLI and engine use the comparison, storage and classification work.

R-08, R-15, R-16, R-24 and R-26. R-35 was added after Step 9.
"""

import json

import pytest

from tests.integration.cli.test_step5_cli import invoke, workspace
from tests.integration.engine.scripted import serve
from tests.integration.engine.test_run import Memory

__all__ = ["workspace"]


def spec(schema=None, **operation):
    response = {"description": "ok"}
    if schema:
        response["content"] = {"application/json": {"schema": schema}}
    return {
        "openapi": "3.0.3",
        "info": {"title": "Lanes", "version": "1"},
        "paths": {"/a": {"get": {"operationId": "read", "responses": {"200": response}}}},
    }


@pytest.fixture
def project(workspace):
    (workspace / "spec.json").write_text(json.dumps(spec()))
    return workspace


def run(url, *extra):
    result = invoke("test", "spec.json", "--base-url", url, "--strategies", "positive", *extra)
    assert result.exit_code in (0, 1), result.output
    return result


def stored_seed(folder):
    return json.loads((folder / "run.json").read_text())["run"]["config"]["seed"]


@pytest.mark.parametrize(
    ("toml", "extra", "expected"),
    [
        ("", [], 4242),
        ("", ["--seed", "7"], 7),
        ("seed = 8\n", [], 8),
    ],
    ids=["baseline", "option", "configured"],
)
@pytest.mark.parametrize("from_config", [False, True])
def test_a_run_uses_the_seed_of_its_baseline(project, toml, extra, expected, from_config):
    """Only a seed nobody chose is replaced, whether the option or the file names a baseline."""
    with serve(lambda *_: (200, {})) as (url, _):
        run(url, "--seed", "4242", "--report-dir", "old")
        if from_config:
            toml += 'baseline = "old/run.json"\n'
        else:
            extra = [*extra, "--baseline", "old/run.json"]
        (project / "sentinel.toml").write_text(toml)
        run(url, *extra, "--config", "sentinel.toml", "--report-dir", "new")
    assert stored_seed(project / "new") == expected


def test_an_unreadable_baseline_is_refused_before_anything_is_sent(project):
    with serve(lambda *_: (200, {})) as (url, calls):
        result = invoke("test", "spec.json", "--base-url", url, "--baseline", "absent.json")
    assert result.exit_code == 2 and not calls


def test_the_summary_prints_every_kind_of_change(project):
    with serve(lambda *_: (200, {})) as (url, _):
        run(url, "--report-dir", "old")
        out = run(url, "--baseline", "old/run.json", "--report-dir", "new").stdout
    assert "Against the baseline: 0 newly failing" in out and "behaviour change" in out


def test_the_summary_still_compares_with_the_baseline(project):
    with serve(lambda *_: (200, {})) as (url, _):
        run(url, "--report-dir", "old")
        out = run(url, "--baseline", "old/run.json", "--report-dir", "new").stdout
    assert out.count("Against the baseline: 0 newly failing") == 1


def test_the_summary_says_why_a_run_ended_early():
    from api_sentinel.cli.output import summary
    from tests.fixtures.mock_data import report

    ended = report.model_copy(deep=True)
    ended.run.reason = "Engine stopped"
    text = summary(ended, [], [], [], None)
    assert "Reason: Engine stopped" in text


def test_captured_checks_keep_the_keys_that_are_data():
    schema = {
        "type": "object",
        "properties": {"total": {"type": "integer"}},
        "additionalProperties": {"type": "integer"},
    }
    with serve(lambda *_: (200, {"total": 1, "alice": "x"})) as (url, _):
        sink = Memory(url)
        sink.document = lambda _: spec(schema)
        sink.config.target.allowed_methods = ["GET"]
        sink.execute()
    kept = [c for case in sink.cases for c in case.checks if c.dynamic_keys]
    assert kept and all(c.dynamic_keys[0].declared == ["total"] for c in kept)


def test_a_check_on_an_unsupported_construct_is_not_a_violation(project):
    assert findings(project, "positive_data_acceptance") == {"unsupported_validation"}


def test_an_unrelated_failure_keeps_its_classification(project):
    """The operation has an unsupported format, which says nothing about its status codes."""
    assert "unsupported_validation" not in findings(project, "status_code_conformance")


def findings(project, check):
    document = spec()
    document["paths"]["/a"]["get"]["parameters"] = [
        {
            "in": "query",
            "name": "when",
            "required": True,
            "schema": {"type": "string", "format": "x-custom"},
        }
    ]
    (project / "spec.json").write_text(json.dumps(document))
    with serve(lambda *_: (422, {})) as (url, _):
        run(url, "--report-dir", "o")
    failures = json.loads((project / "o" / "run.json").read_text())["failures"]
    found = {f["classification"] for f in failures if f["check_name"] == check}
    assert found
    return found


# R-35


def changing(*_):
    changing.calls += 1
    return 200, {"id": changing.calls, "count": changing.calls}


@pytest.fixture
def two_runs(project, monkeypatch):
    """Two saved runs of an API whose id and count change with every reply."""
    monkeypatch.setattr(changing, "calls", 0, raising=False)
    (project / "sentinel.toml").write_text('[checks]\nignore_volatile = ["$.count"]\n')
    with serve(changing) as (url, _):
        for name in ("old", "new"):
            run(url, "--seed", "1", "--save", "--report-dir", name)
        yield [
            json.loads((project / n / "run.json").read_text())["run"]["id"] for n in ("old", "new")
        ]


@pytest.mark.parametrize("stored", [False, True])
def test_compare_summarises_volatile_paths_and_lists_them_with_json(two_runs, stored):
    args = [*two_runs, "--stored"] if stored else ["old/run.json", "new/run.json"]
    short = invoke("compare", *args)
    assert short.exit_code == 0, short.output
    assert "Against the baseline: 0 newly failing" in short.stdout
    assert "Ignored as volatile, configured: 1 path hid " in short.stdout
    assert "Ignored as volatile, heuristic: 1 path hid " in short.stdout
    assert "/count" not in short.stdout
    full = invoke("compare", *args, "--json")
    assert full.exit_code == 0, full.output
    rows = {row["path"]: row for row in json.loads(full.stdout)["volatile_paths"]}
    assert {path: row["source"] for path, row in rows.items()} == {
        "/count": "configured",
        "/id": "heuristic",
    }
    assert all(row["value_changes"] > 0 for row in rows.values())


def test_a_comparison_stored_before_the_change_still_loads(two_runs):
    from sqlalchemy import text

    from api_sentinel.store.repo import Repository

    created = json.loads(invoke("compare", *two_runs, "--stored", "--json").stdout)
    repo = Repository.open()
    try:
        with repo.engine.begin() as db:
            db.execute(
                text("UPDATE comparison SET result_json = json_remove(result_json, :key)"),
                {"key": "$.volatile_paths"},
            )
        older = repo.comparison(created["id"])
        assert older.volatile_paths is None
        assert [item.id for item in repo.comparisons(older.project_id)] == [older.id]
    finally:
        repo.engine.dispose()
    exported = invoke("report", two_runs[1], "--format", "md")
    assert "Ignored as volatile unknown" in exported.stdout
    # The runs behind it can be compared again, which records the paths.
    assert "Ignored as volatile, configured" in invoke("compare", *two_runs, "--stored").stdout
