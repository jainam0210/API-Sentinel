from typing import Literal

from fastapi import APIRouter

from api_sentinel.contracts import api as a
from api_sentinel.contracts import config as c
from api_sentinel.contracts import results as r
from api_sentinel.diff.oasdiff_runner import run as run_diff
from api_sentinel.reports import render
from api_sentinel.server import ingestion
from api_sentinel.server.dependencies import Repo, UseCases, WorkerRuns
from api_sentinel.store.repo import Conflict
from api_sentinel.store.retention import collect

router = APIRouter()


@router.post("/sessions")
def create_session(body: a.SessionInput, services: UseCases) -> a.SessionRef:
    return a.SessionRef(reference=services.session(body.value.get_secret_value()))


@router.get("/projects")
def projects(repo: Repo) -> list[a.Project]:
    return repo.projects()


@router.post("/projects")
def create_project(body: a.Name, repo: Repo) -> a.Project:
    return repo.create_project(body.name)


@router.get("/projects/{project_id}")
def project(project_id: str, repo: Repo) -> a.Project:
    return repo.project(project_id)


@router.patch("/projects/{project_id}")
def update_project(project_id: str, body: a.Name, repo: Repo) -> a.Project:
    return repo.project(project_id, body.name)


@router.delete("/projects/{project_id}")
def delete_project(project_id: str, repo: Repo) -> a.Deleted:
    repo.delete_project(project_id)
    return a.Deleted(id=project_id)


@router.get("/specs")
def specs(repo: Repo, project_id: str | None = None) -> list[a.Specification]:
    return repo.specs(project_id)


@router.post("/specs/import")
def import_spec(body: a.SpecImport, repo: Repo) -> a.SpecVersion:
    return ingestion.import_version(repo, body)


@router.get("/specs/{spec_id}")
def spec(spec_id: str, repo: Repo) -> a.Specification:
    return repo.spec(spec_id)


@router.get("/specs/{spec_id}/versions")
def versions(spec_id: str, repo: Repo) -> list[a.SpecVersion]:
    return repo.versions(spec_id)


@router.post("/specs/{spec_id}/versions")
def add_version(spec_id: str, body: a.SpecImport, repo: Repo) -> a.SpecVersion:
    return ingestion.import_version(repo, body, spec_id)


@router.post("/specs/{spec_id}/refresh")
def refresh(spec_id: str, repo: Repo) -> a.SpecVersion:
    return ingestion.refresh(repo, spec_id)


@router.delete("/specs/{spec_id}/versions/{version_id}")
def delete_version(spec_id: str, version_id: str, repo: Repo) -> a.Deleted:
    repo.delete_version(spec_id, version_id)
    return a.Deleted(id=version_id)


@router.get("/specs/{spec_id}/versions/{version_id}/operations")
def operations(spec_id: str, version_id: str, repo: Repo) -> list[a.Operation]:
    return repo.operations(version_id, spec_id=spec_id)


@router.get("/targets")
def targets(repo: Repo, project_id: str | None = None) -> list[a.SavedTarget]:
    return repo.targets(project_id)


@router.post("/targets")
def create_target(body: a.TargetInput, repo: Repo) -> a.SavedTarget:
    return repo.save_target(body)


@router.get("/targets/{target_id}")
def target(target_id: str, repo: Repo) -> a.SavedTarget:
    return repo.target(target_id)


@router.put("/targets/{target_id}")
def update_target(target_id: str, body: a.TargetInput, repo: Repo) -> a.SavedTarget:
    return repo.save_target(body, target_id)


@router.delete("/targets/{target_id}")
def delete_target(target_id: str, repo: Repo) -> a.Deleted:
    repo.delete_target(target_id)
    return a.Deleted(id=target_id)


@router.get("/configs")
def configs(repo: Repo, project_id: str | None = None) -> list[a.SavedConfig]:
    return repo.configs(project_id)


@router.post("/configs")
def save_config(body: a.ConfigInput, repo: Repo) -> a.SavedConfig:
    return repo.save_config(body)


@router.delete("/configs/{config_id}")
def delete_config(config_id: str, repo: Repo) -> a.Deleted:
    repo.delete_config(config_id)
    return a.Deleted(id=config_id)


@router.get("/runs")
def runs(repo: Repo, project_id: str | None = None) -> list[r.RunSummary]:
    return repo.runs(project_id)


@router.post("/runs")
def create_run(body: c.RunConfig, supervisor: WorkerRuns) -> r.RunSummary:
    return supervisor.submit(body)


@router.get("/runs/{run_id}")
def run(run_id: str, repo: Repo) -> r.RunSummary:
    return repo.run(run_id)


@router.delete("/runs/{run_id}")
def delete_run(run_id: str, repo: Repo) -> a.Deleted:
    repo.delete_run(run_id)
    return a.Deleted(id=run_id)


@router.post("/runs/{run_id}/cancel")
def cancel(run_id: str, supervisor: WorkerRuns) -> r.RunSummary:
    return supervisor.cancel(run_id)


@router.get("/runs/{run_id}/cases")
def cases(run_id: str, repo: Repo) -> list[r.CaseRecord]:
    return repo.cases(run_id)


@router.get("/runs/{run_id}/failures")
def run_failures(run_id: str, repo: Repo) -> list[r.Failure]:
    return repo.failures(run_id=run_id)


@router.get("/runs/{run_id}/coverage")
def coverage(run_id: str, repo: Repo) -> r.CoverageReport:
    return repo.coverage(run_id)


@router.get("/runs/{run_id}/perf")
def perf(run_id: str, repo: Repo) -> r.PerfSummary:
    return repo.performance(run_id)


@router.get("/failures")
def failures(repo: Repo, project_id: str | None = None) -> list[r.Failure]:
    return repo.failures(project_id=project_id)


@router.get("/failures/{failure_id}")
def failure(failure_id: str, repo: Repo) -> r.Failure:
    return repo.failure(failure_id)


@router.post("/failures/{failure_id}/replay")
def replay(failure_id: str, services: UseCases) -> r.CaseRecord:
    return services.replay(failure_id)


@router.get("/failures/{failure_id}/export")
def failure_export(
    failure_id: str, format: Literal["curl", "pytest", "json"], repo: Repo, services: UseCases
) -> a.Export:
    from api_sentinel.store.capture import run_scope

    failure = repo.failure(failure_id)
    try:
        report = repo.report(failure.run_id)
        with run_scope(report.run.config.auth):
            item = services.example(failure, include_specification=format in {"json", "pytest"})
            item.engine_versions = report.run.config.engine_versions
            item.limitations = report.limitations
            return render.failure_export(item, format)
    except ValueError as exc:
        raise Conflict(str(exc)) from None


@router.get("/groups")
def groups(repo: Repo, project_id: str | None = None) -> list[r.FailureGroup]:
    return repo.groups(project_id)


@router.get("/groups/{group_id}")
def group(group_id: str, repo: Repo) -> r.FailureGroup:
    return repo.group(group_id)


@router.get("/compare")
def comparisons(repo: Repo, project_id: str | None = None) -> list[r.RegressionReport]:
    return repo.comparisons(project_id)


@router.post("/compare")
def compare(body: r.Comparison, services: UseCases) -> r.RegressionReport:
    return services.compare(body)


@router.get("/compare/{comparison_id}")
def comparison(comparison_id: str, repo: Repo) -> r.RegressionReport:
    return repo.comparison(comparison_id)


@router.get("/diffs")
def diffs(repo: Repo, project_id: str | None = None) -> list[r.SpecDiffReport]:
    return repo.diffs(project_id)


@router.post("/diffs")
def create_diff(body: r.DiffRequest, repo: Repo) -> r.SpecDiffReport:
    old = repo.document(body.old_version_id, project_id=body.project_id)
    new = repo.document(body.new_version_id, project_id=body.project_id)
    return repo.save_diff(run_diff(body, old, new))


@router.get("/diffs/{diff_id}")
def diff(diff_id: str, repo: Repo) -> r.SpecDiffReport:
    return repo.diff(diff_id)


@router.get("/reports/{run_id}")
def report(run_id: str, repo: Repo) -> r.Report:
    return repo.report(run_id)


@router.get("/reports/{run_id}/export")
def report_export(
    run_id: str,
    format: Literal["curl", "pytest", "json", "md", "html", "junit", "sarif", "csv"],
    repo: Repo,
    services: UseCases,
) -> a.Export:
    result = repo.report(run_id)
    examples = (
        [
            services.example(item, include_specification=format == "pytest")
            for item in result.failures
        ]
        if format in {"curl", "pytest"}
        else []
    )
    return render.report_export(result, format, cases=examples)


@router.get("/settings")
def settings(repo: Repo) -> a.StorageSettings:
    from pathlib import Path

    return a.StorageSettings(
        **repo.settings().model_dump(),
        data_dir=str(Path(repo.engine.url.database or ".").resolve().parent),
    )


@router.post("/settings/gc")
def cleanup(repo: Repo) -> a.Cleanup:
    return a.Cleanup(cases_removed=collect(repo))


@router.put("/settings")
def update_settings(body: a.Settings, repo: Repo, supervisor: WorkerRuns) -> a.StorageSettings:
    repo.settings(body)
    collect(repo)
    supervisor.drain()
    return settings(repo)
