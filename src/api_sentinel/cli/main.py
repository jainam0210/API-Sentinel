import json as codec
import os
import sys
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
from api_sentinel.analysis.regression import options as regression_options
from api_sentinel.contracts.api import SpecImport
from api_sentinel.contracts.config import RunConfig
from api_sentinel.contracts.results import Comparison, DiffRequest
from api_sentinel.diff import oasdiff_runner, policy
from api_sentinel.engine.plugins import load_plugins
from api_sentinel.reports.render import canonical, failure_export, report_export, script_metadata
from api_sentinel.reports.reproduction import ReplayCase, build, confirmed_curl
from api_sentinel.security.credentials import WeakCredential
from api_sentinel.security.redact import clean_text
from api_sentinel.server.ingestion import from_text, registry
from api_sentinel.spec.validate import load
from api_sentinel.store.capture import run_scope
from api_sentinel.store.repo import Repository
from api_sentinel.store.retention import collect

from .configuration import LOOPBACK, boolean, choose, config_for, csv_values, read_config
from .execution import (
    ExecutionFailed,
    Sink,
    TargetUnavailable,
    engine_adapter,
    replay_cases,
    run_in_process,
    runtime_config,
)
from .output import (
    DEFAULT_FAIL_ON,
    POLICIES,
    artifact_json,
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
        # Spec loading already starts its message with a pointer.
        message = reason if reason.startswith("/") else f"{pointer} {reason}"
        typer.echo(clean_text(message), err=True)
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
    typer.echo(clean_text(message), err=True)
    raise typer.Exit(code)


def confirm_curl(include: bool, confirmed: bool, requested: list[str]) -> None:
    if confirmed and not include:
        abort("--yes-include-secrets requires --include-secrets", 2)
    if not include:
        return
    if requested != ["curl"]:
        abort("--include-secrets requires a stdout-only cURL export", 2)
    if not confirmed and (
        not sys.stdin.isatty()
        or not typer.confirm("Print resolved credentials to stdout?", err=True)
    ):
        abort("Confirm credential export interactively or use --yes-include-secrets", 2)


def execute(
    spec: Path,
    config: RunConfig,
    *,
    report_dir: Path | None = None,
    format: str = "json",
    fail_on: str = DEFAULT_FAIL_ON,
    baseline: Path | None = None,
    save: bool = False,
    plugin: list[Path] | None = None,
    user_yaml: Path | None = None,
    include_secrets: bool = False,
) -> None:
    with run_scope(config.auth):
        if config.allow_unsafe_production:
            typer.secho(
                "WARNING Unsafe production override enabled for this run", fg="red", err=True
            )
        requested = formats(csv_values(format))
        policies = policy_tokens(csv_values(fail_on))
        doc = read(spec)
        from api_sentinel.analysis.perf_stats import validate_keys

        validate_keys(config, registry(doc))
        plugins = load_plugins(plugin or [])
        user_cases = user_yaml.read_text() if user_yaml else ""
        if user_cases:
            from api_sentinel.engine.phases.generate import user_file

            links = user_file(user_cases).get("links")
            if links:
                config.strategies.stateful.options["links"] = links
                config = type(config).model_validate(config)
        engine = engine_adapter()
        repo = Repository.open() if save else None
        try:
            if repo:
                existing = next(
                    (project for project in repo.projects() if project.id == config.project_id),
                    None,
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
            sink.plugins = plugins
            sink.user_yaml = user_cases
            result, cases = run_in_process(engine, sink)
            data = {item.id: item for item in cases}
            examples = []
            if any(fmt in {"curl", "pytest"} for fmt in requested):
                operations = {op.operation_id: op for op in registry(doc)}
                for failure in result.failures:
                    original = data.get(failure.original_case_id)
                    minimal = (
                        data.get(failure.minimized_case_id) if failure.minimized_case_id else None
                    )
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
                files = write_reports(report_dir, result, cases, requested, examples, comparison)
                if repo:
                    repo.record_exports(result.run.id, files)
                if comparison:
                    (report_dir / "regression.json").write_text(
                        artifact_json(comparison), encoding="utf-8"
                    )
            if include_secrets:
                metadata = script_metadata(result.run.config.engine_versions, result.limitations)
                typer.echo(metadata + confirmed_curl(examples, config.auth), nl=False)
            elif requested == ["json"]:
                typer.echo(run_json(result, comparison), nl=False)
            elif report_dir is None and len(requested) == 1:
                export = report_export(
                    result,
                    requested[0],
                    cases=examples,
                    comparisons=[comparison] if comparison else (),
                )
                typer.echo(export.content, nl=False)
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
    fail_on: str | None = typer.Option(
        None,
        help="Comma-separated policies that make the exit code 1: "
        f"{', '.join(POLICIES)}. Default: all of them.",
    ),
    baseline: Path | None = None,
    save: bool | None = typer.Option(None, "--save"),
    include_secrets: bool = False,
    yes_include_secrets: bool = False,
    corpus_per_op: int | None = None,
    relative_latency_threshold: float | None = None,
    plugin: list[Path] | None = None,
    user_yaml: Path | None = None,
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
            corpus_per_op=corpus_per_op,
            relative_latency_threshold=relative_latency_threshold,
        )
        directory = choose(report_dir, "report_dir", settings.get("report_dir"))
        baseline_input = choose(baseline, "baseline", settings.get("baseline"))
        selected_format = choose(format, "format", settings.get("format"), "json")
        confirm_curl(
            include_secrets,
            yes_include_secrets,
            csv_values(selected_format) if not directory else [],
        )
        execute(
            spec,
            run_config,
            plugin=plugin,
            user_yaml=user_yaml,
            report_dir=Path(directory) if directory else None,
            format=selected_format,
            fail_on=choose(fail_on, "fail_on", settings.get("fail_on"), DEFAULT_FAIL_ON),
            baseline=Path(baseline_input) if baseline_input else None,
            save=boolean(choose(save, "save", settings.get("save"), False)),
            include_secrets=include_secrets,
        )
    except WeakCredential as exc:
        abort(str(exc), 2)
    except (OSError, ValueError, TypeError):
        abort("Invalid test configuration or input file", 2)
    except ExecutionFailed as exc:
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
    config: Path | None = None,
    auth: str | None = None,
    base_url: str | None = None,
    i_am_authorized: bool | None = typer.Option(None, "--i-am-authorized"),
) -> None:
    """Replay an exported JSON case through the shared engine."""
    try:
        item = ReplayCase.model_validate_json(failure.read_bytes())
        case = item.case
        if case.request.body_truncated or case.sequence_id is not None:
            abort("Replay a saved sequence with: replay-sequence RUN_ID SEQUENCE_ID", 2)
        run_config = config_for(
            read_config(
                config or (Path(path) if (path := os.getenv("API_SENTINEL_CONFIG")) else None)
            ),
            auth=auth,
            base_url=base_url or item.base_url,
            authorized=i_am_authorized,
        )
        document = (
            from_text(codec.dumps(item.specification)) if item.specification is not None else None
        )
        result = replay_cases(engine_adapter(), runtime_config(run_config), [case], document)[0]
    except WeakCredential as exc:
        abort(str(exc), 2)
    except (
        OSError,
        ValueError,
        TypeError,
        OpenAPIValidationError,
        OpenAPISpecValidatorError,
        Unresolvable,
    ):
        abort("Invalid replay configuration or case file", 2)
    except ExecutionFailed as exc:
        abort(str(exc), 4)
    except TargetUnavailable as exc:
        abort(str(exc), 3)
    with run_scope(run_config.auth):
        typer.echo(artifact_json(result), nl=False)
    if result.response is None:
        raise typer.Exit(3)
    if any(
        check.name == item.failure.check_name and check.result == "fail" for check in result.checks
    ):
        raise typer.Exit(1)


@app.command("replay-sequence")
def replay_sequence(run_id: str, sequence_id: str) -> None:
    """Replay one sequence of a saved run with fresh identifiers and cleanup."""
    from api_sentinel.server.services import Services
    from api_sentinel.store.repo import Conflict, Missing

    repo = Repository.open()
    try:
        config = repo.run(run_id).config
        results = Services(repo).replay_sequence(run_id, sequence_id)
    except Missing:
        abort("Unknown run or sequence in the local database", 2)
    except (Conflict, WeakCredential) as exc:
        abort(str(exc), 2)
    except ExecutionFailed as exc:
        abort(str(exc), 4)
    finally:
        repo.engine.dispose()
    with run_scope(config.auth):
        typer.echo(artifact_json(results), nl=False)
    if any(item.response is None for item in results):
        raise typer.Exit(3)
    if any(c.result == "fail" for item in results for c in item.checks):
        raise typer.Exit(1)


@app.command()
def compare(
    baseline: str,
    current: str,
    stored: bool = typer.Option(False, help="Read both arguments as stored run IDs."),
    replay: bool = typer.Option(False, help="Replay the stored baseline corpus on both targets."),
) -> None:
    """Compare archived reports or two runs in the local database."""
    if replay and not stored:
        abort("Corpus replay requires --stored and two run IDs", 2)
    if stored:
        from api_sentinel.server.services import Services
        from api_sentinel.store.repo import Conflict, Missing

        repo = Repository.open()
        try:
            old = repo.run(baseline)
            result = Services(repo).compare(
                Comparison(
                    project_id=old.config.project_id,
                    run_a=baseline,
                    run_b=current,
                    kind="replay" if replay else "compare",
                )
            )
            typer.echo(artifact_json(result), nl=False)
        except Missing:
            abort("Both stored runs must exist in the same project", 2)
        except (Conflict, WeakCredential) as exc:
            abort(str(exc), 2)
        except ExecutionFailed as exc:
            abort(str(exc), 4)
        finally:
            repo.engine.dispose()
        return
    try:
        new, cases = load_archive(Path(current))
        old_report, baseline_cases = load_archive(Path(baseline))
        result = compare_runs(
            Comparison(
                project_id=new.run.config.project_id, run_a=old_report.run.id, run_b=new.run.id
            ),
            baseline_cases,
            cases,
            ignore_volatile=old_report.run.config.checks.ignore_volatile,
            relative_threshold=regression_options(new.run.config).relative_latency_threshold,
        )
    except (OSError, ValueError, TypeError):
        abort("Invalid run report or missing replay corpus file", 2)
    with run_scope(old_report.run.config.auth), run_scope(new.run.config.auth):
        typer.echo(artifact_json(result), nl=False)


@app.command()
def report(
    run_id: str,
    failure_id: str | None = None,
    format: str = typer.Option(...),
    include_secrets: bool = False,
    yes_include_secrets: bool = False,
) -> None:
    """Export a stored run report."""
    from api_sentinel.server.services import Services
    from api_sentinel.store.repo import Missing

    try:
        selected = formats([format])[0]
        confirm_curl(include_secrets, yes_include_secrets, [selected])
        repo = Repository.open()
        try:
            result = repo.report(run_id)
            services = Services(repo)
            if failure_id:
                if selected not in ("curl", "pytest", "json") or include_secrets:
                    abort("Use redacted JSON, cURL or pytest for individual failures", 2)
                failure = repo.failure(failure_id)
                if failure.run_id != run_id:
                    abort("Failure does not belong to this run", 2)
                with run_scope(result.run.config.auth):
                    example = services.example(failure, include_specification=selected != "curl")
                    example.engine_versions = result.run.config.engine_versions
                    example.limitations = result.limitations
                    typer.echo(failure_export(example, selected).content, nl=False)
                return
            if include_secrets:
                examples = [services.example(item) for item in result.failures]
                content = script_metadata(result.run.config.engine_versions, result.limitations)
                content += confirmed_curl(examples, result.run.config.auth)
            else:
                content = services.export_report(result, selected).content
            typer.echo(content, nl=False)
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
    base_url: str | None = None,
    duration: int | None = None,
    concurrency: int | None = None,
    rps: int | None = None,
    config: Path | None = None,
    save: bool | None = typer.Option(None, "--save"),
    report_dir: Path | None = None,
    format: str | None = None,
    i_am_authorized: bool | None = typer.Option(None, "--i-am-authorized"),
) -> None:
    """Run a controlled performance measurement through the shared engine."""
    try:
        settings = read_config(
            config or (Path(source) if (source := os.getenv("API_SENTINEL_CONFIG")) else None)
        )
        settings["limits"] = {
            "max_run_seconds": 30,
            "concurrency": 4,
            "rate_limit_rps": 50,
            **settings.get("limits", {}),
        }
        limits = {
            name: value
            for name, value in (
                ("max_run_seconds", duration),
                ("concurrency", concurrency),
                ("rate_limit_rps", rps),
            )
            if value is not None
        }
        run_config = config_for(
            settings,
            base_url=base_url,
            strategies="performance",
            authorized=i_am_authorized,
            limit_flags=limits,
        )
        directory = choose(report_dir, "report_dir", settings.get("report_dir"))
        typer.echo("Controlled measurement, not a load test", err=True)
        execute(
            spec,
            run_config,
            report_dir=Path(directory) if directory else None,
            format=choose(format, "format", settings.get("format"), "json"),
            fail_on="perf",
            save=boolean(choose(save, "save", settings.get("save"), False)),
        )
    except (OSError, ValueError, TypeError):
        abort("Invalid performance configuration", 2)
    except ExecutionFailed as exc:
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
