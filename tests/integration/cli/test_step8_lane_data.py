"""Step 8 call sites for lane DATA: R-08, R-15, R-16, R-24 and R-26.

Tests marked with `after_merge` need code that exists only on step8/data. They are skipped
until both lanes are merged at 8M, where every one of them has to run.
"""

import json

import pytest

from api_sentinel.analysis import classify, regression
from api_sentinel.contracts import results as r
from tests.integration.cli.test_step5_cli import invoke, workspace
from tests.integration.engine.scripted import serve
from tests.integration.engine.test_run import Memory

__all__ = ["workspace"]


def after_merge(present):
    return pytest.mark.skipif(not present, reason="needs step8/data; complete at 8M")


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


@after_merge(hasattr(regression, "comparison_lines"))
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


@after_merge("reason" in r.RunSummary.model_fields)
def test_the_summary_says_why_a_run_ended_early():
    from api_sentinel.cli.output import summary
    from tests.fixtures.mock_data import report

    ended = report.model_copy(deep=True)
    ended.run.reason = "Engine stopped"
    text = summary(ended, [], [], [], None)
    assert "Reason: Engine stopped" in text


@after_merge("dynamic_keys" in r.CheckResult.model_fields)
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
    kept = [c for case in sink.cases for c in case.checks if getattr(c, "dynamic_keys", None)]
    assert kept and all(c.dynamic_keys[0].declared == ["total"] for c in kept)


@after_merge(hasattr(classify, "unverifiable"))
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
