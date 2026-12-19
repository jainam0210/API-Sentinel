import json as codec
import os
from pathlib import Path
from typing import Any, Never

import schemathesis
import typer
import uvicorn
from openapi_spec_validator.exceptions import OpenAPISpecValidatorError
from openapi_spec_validator.validation.exceptions import OpenAPIValidationError
from referencing.exceptions import Unresolvable
from yaml import YAMLError

from api_sentinel.analysis.regression import compare as compare_runs
from api_sentinel.contracts.api import SpecImport
from api_sentinel.contracts.config import RunConfig
from api_sentinel.contracts.results import Comparison, DiffRequest
from api_sentinel.diff import oasdiff_runner, policy
from api_sentinel.reports.render import canonical, report_export
from api_sentinel.reports.reproduction import ReplayCase, build
from api_sentinel.server.ingestion import from_text, registry
from api_sentinel.spec.validate import load
from api_sentinel.store.repo import Repository
from api_sentinel.store.retention import collect

from .configuration import LOOPBACK, boolean, choose, config_for, csv_values, read_config
from .execution import (
    EngineUnavailable,
    ExecutionFailed,
    Sink,
    TargetUnavailable,
    engine_adapter,
    replay_cases,
    run_in_process,
    runtime_config,
)
from .output import (
    compare_archive,
    exit_code,
    formats,
    load_archive,
    policy_tokens,
    run_json,
    write_reports,
)

app = typer.Typer(no_args_is_help=True, pretty_exceptions_show_locals=False)


def read(spec: Path) -> dict[str, Any]:
    try:
        return load(spec)
    except (
        OSError,
        ValueError,
        TypeError,
        RecursionError,
        YAMLError,
        OpenAPISpecValidatorError,
        OpenAPIValidationError,
        Unresolvable,
    ) as exc:
        pointer = "/" + "/".join(
            str(i).replace("~", "~0").replace("/", "~1") for i in getattr(exc, "absolute_path", [])
        )
        reason = str(exc) if type(exc) is ValueError else type(exc).__name__
        if validator := getattr(exc, "validator", None):
            reason = f"Failed {validator} validation"
        typer.echo(f"{pointer} {reason}", err=True)
        raise typer.Exit(2) from None


@app.command()
def validate(spec: Path) -> None:
    """Validate a local YAML or JSON OpenAPI document."""
    read(spec)
    typer.echo("Valid OpenAPI document")


@app.command()
def inspect(spec: Path, json: bool = False) -> None:
    """List operations from a validated local document."""
    schema = schemathesis.openapi.from_dict(read(spec))
    operations = []
    for result in schema.get_all_operations():
        if not hasattr(result, "ok"):
            typer.echo("Unable to load operation", err=True)
            raise typer.Exit(2)
        op = result.ok()
        operations.append(
            {
                "method": op.method.upper(),
                "path": op.path,
                "operation_id": op.definition.raw.get("operationId"),
                "tags": op.definition.raw.get("tags", []),
            }
        )
    if json:
        typer.echo(codec.dumps(operations))
    else:
        for item in operations:
            typer.echo(f"{item['method']} {item['path']} {item['operation_id'] or ''}")


def abort(message: str, code: int) -> Never:
    typer.echo(message, err=True)
    raise typer.Exit(code)


def execute(
    spec: Path,
    config: RunConfig,
    *,
    report_dir: Path | None = None,
    format: str = "json",
    fail_on: str = "server-error,contract,regression,perf",
    baseline: Path | None = None,
    save: bool = False,
) -> None:
    requested = formats(csv_values(format))
    policies = policy_tokens(csv_values(fail_on))
    doc = read(spec)
    engine = engine_adapter()
    repo = Repository.open() if save else None
    try:
        if repo:
            existing = next(
                (project for project in repo.projects() if project.id == config.project_id), None
            )
            if existing is None:
                existing = next(
                    (project for project in repo.projects() if project.name == "CLI runs"), None
                )
            project = existing or repo.create_project("CLI runs")
            version = repo.add_version(
                SpecImport(
                    name=spec.stem,
                    project_id=project.id,
                    label="cli",
                    source_kind="file",
                    source="",
                ),
                doc,
                registry(doc),
                spec.name,
            )
            config = config.model_copy(
                update={"project_id": project.id, "spec_version_id": version.id}
            )
        config = runtime_config(config)
        run_id = repo.create_run(config).id if repo else None
        sink = (
            Sink(config, doc, repository=repo)
            if run_id is None
            else Sink(config, doc, run_id, repo)
        )
        result, cases = run_in_process(engine, sink)
        data = {item.id: item for item in cases}
        examples = []
        if any(fmt in {"curl", "pytest"} for fmt in requested):
            operations = {op.operation_id: op for op in registry(doc)}
            for failure in result.failures:
                original = data.get(failure.original_case_id)
                minimal = data.get(failure.minimized_case_id) if failure.minimized_case_id else None
                op = operations.get(failure.operation_id)
                if original:
                    example = build(
                        failure,
                        original,
                        minimal,
                        str(config.target.base_url),
                        config.auth,
                        {"responses": op.responses} if op else None,
                    )
                    if "pytest" in requested:
                        example.specification = doc
                    examples.append(example)
        comparison = compare_archive(baseline, result, cases) if baseline else None
        if report_dir is not None:
            files = write_reports(report_dir, result, cases, requested, examples)
            if repo:
                repo.record_exports(result.run.id, files)
            if comparison:
                (report_dir / "regression.json").write_text(
                    comparison.model_dump_json(indent=2), encoding="utf-8"
                )
        if requested == ["json"]:
            typer.echo(run_json(result, comparison), nl=False)
        elif report_dir is None and len(requested) == 1:
            typer.echo(report_export(result, requested[0], cases=examples).content, nl=False)
        else:
            typer.echo(
                f"{result.run.unique_groups} unique failure groups ({result.run.failures} observations)"
            )
        if save:
            typer.echo(f"Saved run {result.run.id}", err=True)
        if code := exit_code(result, cases, policies, comparison):
            raise typer.Exit(code)
    finally:
        if repo:
            repo.engine.dispose()


@app.command()
def test(
    spec: Path,
    base_url: str | None = typer.Option(None),
    config: Path | None = None,
    seed: int | None = None,
    max_examples: int | None = None,
    strategies: str | None = None,
    auth: str | None = None,
    i_am_authorized: bool | None = typer.Option(None, "--i-am-authorized"),
    report_dir: Path | None = None,
    format: str | None = None,
    fail_on: str | None = None,
    baseline: Path | None = None,
    save: bool | None = typer.Option(None, "--save"),
    allow_unsafe_production: bool | None = typer.Option(None, "--allow-unsafe-production"),
) -> None:
    """Run API contract checks against the configured target."""
    try:
        settings = read_config(
            config
            or (
                Path(os.environ["API_SENTINEL_CONFIG"])
                if os.getenv("API_SENTINEL_CONFIG")
                else None
            )
        )
        run_config = config_for(
            settings,
            base_url=base_url,
            seed=seed,
            max_examples=max_examples,
            strategies=strategies,
            auth=auth,
            authorized=i_am_authorized,
            unsafe=allow_unsafe_production,
        )
        directory = choose(report_dir, "report_dir", settings.get("report_dir"))
        baseline_input = choose(baseline, "baseline", settings.get("baseline"))
        execute(
            spec,
            run_config,
            report_dir=Path(directory) if directory else None,
            format=choose(format, "format", settings.get("format"), "json"),
            fail_on=choose(
                fail_on, "fail_on", settings.get("fail_on"), "server-error,contract,regression,perf"
            ),
            baseline=Path(baseline_input) if baseline_input else None,
            save=boolean(choose(save, "save", settings.get("save"), False)),
        )
    except (OSError, ValueError, TypeError):
        abort("Invalid test configuration or input file", 2)
    except (EngineUnavailable, ExecutionFailed) as exc:
        abort(str(exc), 4)
    except TargetUnavailable as exc:
        abort(str(exc), 3)


@app.command()
def diff(old: Path, new: Path, fail_on: str | None = None, format: str = "md") -> None:
    """Compare two OpenAPI documents with the pinned oasdiff binary."""
    if format not in {"md", "json"} or fail_on not in {None, "breaking", "potentially_breaking"}:
        abort("Invalid diff format or failure policy", 2)
    base, revision = read(old), read(new)
    try:
        result = oasdiff_runner.run(
            DiffRequest(project_id="cli", old_version_id=old.name, new_version_id=new.name),
            base,
            revision,
        )
    except oasdiff_runner.DiffError as exc:
        abort(str(exc), 4)
    typer.echo(
        canonical(result.model_dump(mode="json")) if format == "json" else policy.markdown(result),
        nl=False,
    )
    if policy.fails(result, fail_on):
        raise typer.Exit(1)


@app.command()
def replay(
    failure: Path,
    base_url: str | None = None,
    i_am_authorized: bool | None = typer.Option(None, "--i-am-authorized"),
) -> None:
    """Replay an exported JSON case through the shared engine."""
    try:
        item = ReplayCase.model_validate_json(failure.read_bytes())
        case = item.case
        if case.request.body_truncated or case.sequence_id is not None:
            abort("Export a complete standalone request for replay", 2)
        config = config_for(
            read_config(None),
            base_url=base_url or item.base_url,
            authorized=i_am_authorized,
        )
        document = (
            from_text(codec.dumps(item.specification)) if item.specification is not None else None
        )
        result = replay_cases(engine_adapter(), runtime_config(config), [case], document)[0]
    except (
        OSError,
        ValueError,
        TypeError,
        OpenAPIValidationError,
        OpenAPISpecValidatorError,
        Unresolvable,
    ):
        abort("Invalid replay configuration or case file", 2)
    except (EngineUnavailable, ExecutionFailed) as exc:
        abort(str(exc), 4)
    except TargetUnavailable as exc:
        abort(str(exc), 3)
    typer.echo(result.model_dump_json(indent=2))
    if result.response is None:
        raise typer.Exit(3)
    if any(
        check.name == item.failure.check_name and check.result == "fail" for check in result.checks
    ):
        raise typer.Exit(1)


@app.command()
def compare(baseline: Path, current: Path) -> None:
    """Compare JSON run reports and their replay corpus files."""
    try:
        new, cases = load_archive(current)
        old, baseline_cases = load_archive(baseline)
        result = compare_runs(
            Comparison(project_id=new.run.config.project_id, run_a=old.run.id, run_b=new.run.id),
            baseline_cases,
            cases,
            ignore_volatile=old.run.config.checks.ignore_volatile,
        )
    except (OSError, ValueError, TypeError):
        abort("Invalid run report or missing replay corpus file", 2)
    typer.echo(result.model_dump_json(indent=2))


@app.command()
def report(run_id: str, format: str = typer.Option(...)) -> None:
    """Export a stored run report."""
    from api_sentinel.server.services import Services
    from api_sentinel.store.repo import Missing

    try:
        selected = formats([format])[0]
        repo = Repository.open()
        try:
            result = repo.report(run_id)
            services = Services(repo)
            examples = (
                [
                    services.example(item, include_specification=selected == "pytest")
                    for item in result.failures
                ]
                if selected in {"curl", "pytest"}
                else []
            )
            typer.echo(report_export(result, selected, cases=examples).content, nl=False)
        finally:
            repo.engine.dispose()
    except (OSError, ValueError, Missing):
        abort("Unknown run, format or unavailable export", 2)


@app.command()
def serve(host: str = "127.0.0.1", port: int = 8765) -> None:
    """Serve the local API and supervise its worker processes."""
    if host not in LOOPBACK and not os.getenv("API_SENTINEL_TOKEN"):
        abort("Set API_SENTINEL_TOKEN before binding to a non-loopback address", 2)
    if not 1 <= port <= 65535:
        abort("Invalid server port", 2)
    uvicorn.run("api_sentinel.server.app:app", host=host, port=port)


@app.command()
def perf(
    spec: Path,
    base_url: str = typer.Option(...),
    duration: int = 30,
    concurrency: int = 4,
    rps: int = 50,
    i_am_authorized: bool | None = typer.Option(None, "--i-am-authorized"),
) -> None:
    """Run a controlled performance measurement through the shared engine."""
    try:
        if not 1 <= duration <= 7200 or not 1 <= concurrency <= 32 or not 1 <= rps <= 200:
            raise ValueError("Invalid performance limits")
        settings = read_config(None)
        settings["limits"] = {
            **settings.get("limits", {}),
            "max_run_seconds": duration,
            "concurrency": concurrency,
            "rate_limit_rps": rps,
        }
        config = config_for(
            settings, base_url=base_url, strategies="performance", authorized=i_am_authorized
        )
        # These CLI options take precedence over their environment equivalents.
        data = config.model_dump(mode="json", by_alias=True)
        data["limits"].update(max_run_seconds=duration, concurrency=concurrency, rate_limit_rps=rps)
        typer.echo("Controlled measurement, not a load test", err=True)
        execute(spec, RunConfig.model_validate(data), fail_on="perf")
    except (OSError, ValueError, TypeError):
        abort("Invalid performance configuration", 2)
    except (EngineUnavailable, ExecutionFailed) as exc:
        abort(str(exc), 4)
    except TargetUnavailable as exc:
        abort(str(exc), 3)


@app.command()
def gc() -> None:
    """Apply retention settings to stored runs."""
    repo = Repository.open()
    try:
        count = collect(repo)
        typer.echo(f"Removed {count} case records")
    finally:
        repo.engine.dispose()
