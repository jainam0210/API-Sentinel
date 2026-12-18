from typing import Literal

from fastapi import APIRouter

from api_sentinel.contracts import api as a
from api_sentinel.contracts import config as c
from api_sentinel.contracts import results as r
from api_sentinel.security.redact import redact
from tests.fixtures import mock_data as mock

router = APIRouter()


@router.get("/projects")
async def projects() -> list[a.Project]:
    return [mock.project]


@router.post("/projects")
async def create_project(body: a.Name) -> a.Project:
    return mock.project


@router.get("/projects/{project_id}")
async def project(project_id: str) -> a.Project:
    return mock.project


@router.patch("/projects/{project_id}")
async def update_project(project_id: str, body: a.Name) -> a.Project:
    return mock.project


@router.delete("/projects/{project_id}")
async def delete_project(project_id: str) -> a.Deleted:
    return a.Deleted(id=project_id)


@router.get("/specs")
async def specs(project_id: str | None = None) -> list[a.Specification]:
    return [mock.spec]


@router.post("/specs/import")
async def import_spec(body: a.SpecImport) -> a.SpecVersion:
    return mock.version


@router.get("/specs/{spec_id}")
async def spec(spec_id: str) -> a.Specification:
    return mock.spec


@router.get("/specs/{spec_id}/versions")
async def versions(spec_id: str) -> list[a.SpecVersion]:
    return [mock.version]


@router.post("/specs/{spec_id}/versions")
async def add_version(spec_id: str, body: a.SpecImport) -> a.SpecVersion:
    return mock.version


@router.post("/specs/{spec_id}/refresh")
async def refresh(spec_id: str) -> a.SpecVersion:
    return mock.version


@router.delete("/specs/{spec_id}/versions/{version_id}")
async def delete_version(spec_id: str, version_id: str) -> a.Deleted:
    return a.Deleted(id=version_id)


@router.get("/specs/{spec_id}/versions/{version_id}/operations")
async def operations(spec_id: str, version_id: str) -> list[a.Operation]:
    return [mock.operation]


@router.get("/targets")
async def targets(project_id: str | None = None) -> list[a.SavedTarget]:
    return [mock.target]


@router.post("/targets")
async def create_target(body: a.TargetInput) -> a.SavedTarget:
    return mock.target


@router.get("/targets/{target_id}")
async def target(target_id: str) -> a.SavedTarget:
    return mock.target


@router.put("/targets/{target_id}")
async def update_target(target_id: str, body: a.TargetInput) -> a.SavedTarget:
    return mock.target


@router.delete("/targets/{target_id}")
async def delete_target(target_id: str) -> a.Deleted:
    return a.Deleted(id=target_id)


@router.get("/configs")
async def configs(project_id: str | None = None) -> list[a.SavedConfig]:
    return [mock.saved]


@router.post("/configs")
async def save_config(body: a.ConfigInput) -> a.SavedConfig:
    return mock.saved


@router.delete("/configs/{config_id}")
async def delete_config(config_id: str) -> a.Deleted:
    return a.Deleted(id=config_id)


@router.get("/runs")
async def runs(project_id: str | None = None) -> list[r.RunSummary]:
    return [mock.run]


@router.post("/runs")
async def create_run(body: c.RunConfig) -> r.RunSummary:
    return mock.run


@router.get("/runs/{run_id}")
async def run(run_id: str) -> r.RunSummary:
    return mock.run


@router.delete("/runs/{run_id}")
async def delete_run(run_id: str) -> a.Deleted:
    return a.Deleted(id=run_id)


@router.post("/runs/{run_id}/cancel")
async def cancel(run_id: str) -> r.RunSummary:
    return mock.cancelled


@router.get("/runs/{run_id}/cases")
async def cases(run_id: str) -> list[r.CaseRecord]:
    return [mock.case]


@router.get("/runs/{run_id}/failures")
async def run_failures(run_id: str) -> list[r.Failure]:
    return [mock.failure]


@router.get("/runs/{run_id}/coverage")
async def coverage(run_id: str) -> r.CoverageReport:
    return mock.coverage


@router.get("/runs/{run_id}/perf")
async def perf(run_id: str) -> r.PerfSummary:
    return mock.perf


@router.get("/failures")
async def failures(project_id: str | None = None) -> list[r.Failure]:
    return [mock.failure]


@router.get("/failures/{failure_id}")
async def failure(failure_id: str) -> r.Failure:
    return mock.failure


@router.post("/failures/{failure_id}/replay")
async def replay(failure_id: str) -> r.CaseRecord:
    return mock.case


@router.get("/failures/{failure_id}/export")
async def failure_export(failure_id: str, format: Literal["curl", "pytest", "json"]) -> a.Export:
    export = mock.failure_exports[format]
    return export.model_copy(update={"content": redact(export.content)})


@router.get("/groups")
async def groups(project_id: str | None = None) -> list[r.FailureGroup]:
    return [mock.group]


@router.get("/groups/{group_id}")
async def group(group_id: str) -> r.FailureGroup:
    return mock.group


@router.get("/compare")
async def comparisons(project_id: str | None = None) -> list[r.RegressionReport]:
    return [mock.comparison]


@router.post("/compare")
async def compare(body: r.Comparison) -> r.RegressionReport:
    return mock.comparison


@router.get("/compare/{comparison_id}")
async def comparison(comparison_id: str) -> r.RegressionReport:
    return mock.comparison


@router.get("/diffs")
async def diffs(project_id: str | None = None) -> list[r.SpecDiffReport]:
    return [mock.diff]


@router.post("/diffs")
async def create_diff(body: r.DiffRequest) -> r.SpecDiffReport:
    return mock.diff


@router.get("/diffs/{diff_id}")
async def diff(diff_id: str) -> r.SpecDiffReport:
    return mock.diff


@router.get("/reports/{run_id}")
async def report(run_id: str) -> r.Report:
    return mock.report


@router.get("/reports/{run_id}/export")
async def report_export(
    run_id: str, format: Literal["curl", "pytest", "json", "md", "html", "junit", "sarif", "csv"]
) -> a.Export:
    export = mock.exports[format]
    return export.model_copy(update={"content": redact(export.content)})


@router.get("/settings")
async def settings() -> a.Settings:
    return mock.settings


@router.put("/settings")
async def update_settings(body: a.Settings) -> a.Settings:
    return mock.settings
