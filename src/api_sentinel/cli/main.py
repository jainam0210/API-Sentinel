import json as codec
import os
import sys
from pathlib import Path
from typing import Annotated, Any, Never

import schemathesis
import typer
import uvicorn
from openapi_spec_validator.exceptions import OpenAPISpecValidatorError
from openapi_spec_validator.validation.exceptions import OpenAPIValidationError
from referencing.exceptions import Unresolvable
from yaml import YAMLError

from api_sentinel.analysis import preflight
from api_sentinel.analysis.perf_stats import validate_keys
from api_sentinel.analysis.regression import attach_failures
from api_sentinel.analysis.regression import compare as compare_runs
from api_sentinel.analysis.regression import options as regression_options
from api_sentinel.contracts.api import SpecImport
from api_sentinel.contracts.config import RunConfig
from api_sentinel.contracts.results import Comparison, DiffRequest
from api_sentinel.diff import oasdiff_runner, policy
from api_sentinel.engine.capture import is_step
from api_sentinel.engine.phases.generate import CaseFileError, user_file
from api_sentinel.engine.phases.generate import user_cases as parse_cases
from api_sentinel.engine.plugins import load_plugins
from api_sentinel.reports.render import canonical, failure_export, report_export, script_metadata
from api_sentinel.reports.reproduction import ReplayCase, build, confirmed_curl
from api_sentinel.reports.spec_location import local_spec
from api_sentinel.security.credentials import WeakCredential
from api_sentinel.security.redact import clean_text, redact
from api_sentinel.security.targets import is_loopback_host
from api_sentinel.server.ingestion import from_text, registry
from api_sentinel.spec.registry import security_schemes
from api_sentinel.spec.validate import load
from api_sentinel.store.capture import run_scope
from api_sentinel.store.repo import Conflict, Repository
from api_sentinel.store.retention import collect

from .configuration import (
    AUTH_FORMS,
    ConfigError,
    boolean,
    choose,
    config_for,
    csv_values,
    read_config,
)
from .execution import (
    ExecutionFailed,
    Sink,
    TargetUnavailable,
    engine_adapter,
    replay_cases,
    run_in_process,
    runtime_config,
    unreachable,
    violations,
)
from .output import (
    DEFAULT_FAIL_ON,
    POLICIES,
    artifact_json,
    compare_archive,
    comparison_text,
    exit_code,
    formats,
    incomplete,
    load_archive,
    policy_tokens,
    run_json,
    summary,
    write_reports,
)
from .progress import Progress

app = typer.Typer(no_args_is_help=True, pretty_exceptions_show_locals=False)

SPEC_HELP = "OpenAPI 2 or 3 document, YAML or JSON. Example: demo/specs/v1.yaml"
BASE_URL_HELP = (
    "Target http or https URL. Loopback URLs take every method except TRACE. "
    "Example: http://127.0.0.1:8081"
)
CONFIG_HELP = (
    "TOML run configuration. Default: sentinel.toml if present. Example: examples/bookstore.toml"
)
AUTH_HELP = (
    f"{AUTH_FORMS}. Values are read from the environment. "
    "Example: api_key:header:X-API-Key:env:BOOK_KEY"
)
AUTHORIZED_HELP = (
    "Confirm you may test this target. Required for non-loopback URLs. Example: --i-am-authorized"
)
LABEL_HELP = 'A name for this run in run lists, up to 200 characters. Example: "after fix 42"'
QUIET_HELP = "No progress lines on stderr. Example: --quiet"
JSON_HELP = (
    "Print the full JSON report on stdout instead of the summary, without progress lines. "
    "Example: --json"
)
JsonOutput = Annotated[bool, typer.Option("--json", help=JSON_HELP)]
PROJECT_HELP = (
    "With --save, the project to store the run in, created if new. Default: CLI runs. "
    "Example: bookstore"
)
ProjectName = Annotated[str | None, typer.Option("--project", help=PROJECT_HELP)]
SECRETS_HELP = (
    "Print resolved credentials in a cURL export on stdout. Asks first. "
    "Example: --format curl --include-secrets"
)
YES_HELP = "Skip that question. Needs --include-secrets. Example: --yes-include-secrets"
FORMATS_HELP = "json, md, html, junit, sarif, csv, curl or pytest"
STDOUT_HELP = "Written to --report-dir; without it, one format other than json is printed."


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
def validate(spec: Annotated[Path, typer.Argument(help=SPEC_HELP)]) -> None:
    """Validate a local YAML or JSON OpenAPI document."""
    read(spec)
    typer.echo("Valid OpenAPI document")


@app.command()
def inspect(
    spec: Annotated[Path, typer.Argument(help=SPEC_HELP)],
    json: Annotated[
        bool, typer.Option(help="Print the operations as a JSON array. Example: --json")
    ] = False,
) -> None:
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
    quiet: bool = False,
    project_name: str | None = None,
    as_json: bool = False,
) -> None:
    if project_name is not None and not (save and project_name.strip()):
        abort("--project takes a project name and applies to --save", 2)
    with run_scope(config.auth):
        if config.allow_unsafe_production:
            typer.secho(
                "WARNING Unsafe production override enabled for this run", fg="red", err=True
            )
        requested = formats(csv_values(format))
        policies = policy_tokens(csv_values(fail_on))
        doc = read(spec)
        validate_keys(config, registry(doc))
        # Read the operation lines now, so an edit made during the run cannot move them.
        location = local_spec(spec, registry(doc)) if "sarif" in requested else None
        plugins = load_plugins(plugin or [])
        user_cases = user_yaml.read_text() if user_yaml else ""
        if user_cases:
            links = user_file(user_cases).get("links")
            parse_cases(user_cases)  # Report a bad case before anything is sent or stored.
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
                if project_name is not None:
                    existing = next(
                        (item for item in repo.projects() if item.name == redact(project_name)),
                        None,
                    )
                project = existing or repo.create_project(project_name or "CLI runs")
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
            checked = preflight.assess(config, registry(doc), security_schemes(doc))
            for warning in checked.warnings:
                typer.echo(clean_text(f"Warning: {warning.message}"), err=True)
            run_id = repo.create_run(config).id if repo else None
            if run_id:
                # Said before the run, so an interrupted or failed one can still be found.
                typer.echo(clean_text(f'Saving run {run_id} to project "{project.name}"'), err=True)
            sink = (
                Sink(config, doc, repository=repo)
                if run_id is None
                else Sink(config, doc, run_id, repo)
            )
            sink.plugins = plugins
            sink.user_yaml = user_cases
            if not (quiet or as_json):
                sink.observer = Progress()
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
            written: list[str] = []
            summarized = False
            if report_dir is not None:
                files = write_reports(
                    report_dir, result, cases, requested, examples, comparison, location
                )
                written = list(files.values())
                if repo:
                    repo.record_exports(result.run.id, files)
                if comparison:
                    (report_dir / "regression.json").write_text(
                        artifact_json(comparison), encoding="utf-8"
                    )
                    written.append(str((report_dir / "regression.json").resolve()))
            if include_secrets:
                metadata = script_metadata(result.run.config.engine_versions, result.limitations)
                typer.echo(metadata + confirmed_curl(examples, config.auth), nl=False)
            elif as_json:
                typer.echo(run_json(result, comparison), nl=False)
            elif report_dir is None and len(requested) == 1 and requested != ["json"]:
                export = report_export(
                    result,
                    requested[0],
                    cases=examples,
                    comparisons=[comparison] if comparison else (),
                    spec=location,
                )
                typer.echo(export.content, nl=False)
            else:
                summarized = True
                typer.echo(
                    summary(result, cases, checked.limitations, written, comparison), nl=False
                )
            if not summarized:
                for line in incomplete(result, cases):
                    typer.echo(clean_text(line), err=True)
            if code := exit_code(result, cases, policies, comparison):
                raise typer.Exit(code)
        finally:
            if repo:
                repo.engine.dispose()


@app.command()
def test(
    spec: Annotated[Path, typer.Argument(help=SPEC_HELP)],
    base_url: Annotated[str | None, typer.Option(help=BASE_URL_HELP)] = None,
    config: Annotated[Path | None, typer.Option(help=CONFIG_HELP)] = None,
    seed: Annotated[
        int | None,
        typer.Option(help="Seed for generated cases, 0 to 9007199254740991. Example: 42"),
    ] = None,
    max_examples: Annotated[
        int | None,
        typer.Option(help="Generated cases per operation and strategy, 1 to 10000. Example: 20"),
    ] = None,
    strategies: Annotated[
        str | None,
        typer.Option(
            help="Comma-separated: examples, positive, negative, boundary, stateful, performance. "
            "Default: examples,positive. Example: positive,negative,boundary"
        ),
    ] = None,
    auth: Annotated[str | None, typer.Option(help=AUTH_HELP)] = None,
    i_am_authorized: Annotated[
        bool | None, typer.Option("--i-am-authorized", help=AUTHORIZED_HELP)
    ] = None,
    report_dir: Annotated[
        Path | None, typer.Option(help="Directory that receives the report files. Example: reports")
    ] = None,
    format: Annotated[
        str | None,
        typer.Option(
            help=f"Comma-separated report formats: {FORMATS_HELP}. {STDOUT_HELP} "
            "Example: json,html,junit"
        ),
    ] = None,
    fail_on: Annotated[
        str | None,
        typer.Option(
            help=f"Comma-separated policies that make the exit code 1: {', '.join(POLICIES)}. "
            "Default: all of them. Example: server-error,contract"
        ),
    ] = None,
    baseline: Annotated[
        Path | None,
        typer.Option(
            help="Earlier run.json to compare this run with. Example: reports/base/run.json"
        ),
    ] = None,
    save: Annotated[
        bool | None,
        typer.Option("--save", help="Store the run in the local database. Example: --save"),
    ] = None,
    include_secrets: Annotated[bool, typer.Option(help=SECRETS_HELP)] = False,
    yes_include_secrets: Annotated[bool, typer.Option(help=YES_HELP)] = False,
    corpus_per_op: Annotated[
        int | None,
        typer.Option(help="Passing cases per operation kept for replay, 0 or more. Example: 25"),
    ] = None,
    relative_latency_threshold: Annotated[
        float | None,
        typer.Option(
            help="Latency growth that counts as a change, 0 or more (0.25 is 25%). Example: 0.5"
        ),
    ] = None,
    plugin: Annotated[
        list[Path] | None,
        typer.Option(
            help="Local Python file with custom checks. It runs as your user. Example: checks.py"
        ),
    ] = None,
    user_yaml: Annotated[
        Path | None,
        typer.Option(help="YAML file with your own cases or stateful links. Example: cases.yaml"),
    ] = None,
    allow_unsafe_production: Annotated[
        bool | None,
        typer.Option(
            "--allow-unsafe-production",
            help="Allow writes and faster rates on a production target. Example: --allow-unsafe-production",
        ),
    ] = None,
    quiet: Annotated[bool, typer.Option("--quiet", help=QUIET_HELP)] = False,
    project: ProjectName = None,
    as_json: JsonOutput = False,
    label: Annotated[str | None, typer.Option(help=LABEL_HELP)] = None,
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
        baseline_input = choose(baseline, "baseline", settings.get("baseline"))
        if baseline_input:
            # Different seeds send different requests, which cannot be compared. A chosen seed wins.
            old, _ = load_archive(Path(baseline_input))
            seed = choose(seed, "seed", settings.get("seed"), old.run.config.seed)
        run_config = config_for(
            settings,
            base_url=base_url,
            seed=seed,
            max_examples=max_examples,
            strategies=strategies,
            auth=auth,
            authorized=i_am_authorized,
            unsafe=allow_unsafe_production,
            label=label,
            corpus_per_op=corpus_per_op,
            relative_latency_threshold=relative_latency_threshold,
        )
        directory = choose(report_dir, "report_dir", settings.get("report_dir"))
        selected_format = choose(format, "format", settings.get("format"), "json")
        if as_json and include_secrets:
            abort("--json and --include-secrets cannot be combined", 2)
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
            quiet=quiet,
            project_name=project,
            as_json=as_json,
        )
    except (ConfigError, WeakCredential, CaseFileError) as exc:
        abort(str(exc), 2)
    except (OSError, ValueError, TypeError):
        abort("Invalid test configuration or input file", 2)
    except ExecutionFailed as exc:
        abort(str(exc), 4)
    except TargetUnavailable as exc:
        abort(str(exc), 3)


@app.command()
def diff(
    old: Annotated[
        Path, typer.Argument(help="Earlier OpenAPI document. Example: demo/specs/v1.yaml")
    ],
    new: Annotated[
        Path, typer.Argument(help="Later OpenAPI document. Example: demo/specs/v2.yaml")
    ],
    fail_on: Annotated[
        str | None,
        typer.Option(
            help="Exit 1 at this severity: breaking or potentially_breaking. Example: breaking"
        ),
    ] = None,
    format: Annotated[str, typer.Option(help="md or json. Example: json")] = "md",
) -> None:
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
    failure: Annotated[
        Path, typer.Argument(help="Exported failure case in JSON. Example: failure.json")
    ],
    config: Annotated[Path | None, typer.Option(help=CONFIG_HELP)] = None,
    auth: Annotated[str | None, typer.Option(help=AUTH_HELP)] = None,
    base_url: Annotated[
        str | None,
        typer.Option(
            help="Replay against this URL. Default: the exported one. Example: http://127.0.0.1:8081"
        ),
    ] = None,
    i_am_authorized: Annotated[
        bool | None, typer.Option("--i-am-authorized", help=AUTHORIZED_HELP)
    ] = None,
) -> None:
    """Replay an exported JSON case through the shared engine."""
    try:
        item = ReplayCase.model_validate_json(failure.read_bytes())
        case = item.case
        if case.request.body_truncated or is_step(case):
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
    except (ConfigError, WeakCredential) as exc:
        abort(str(exc), 2)
    except Conflict as exc:
        abort(str(exc), 3 if unreachable(exc) else 2)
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
    name = item.failure.check_name
    ran = {check.name for check in result.checks}
    if name not in ran and "environment" not in ran:
        # An export does not carry plugins or invariants, so nothing was learned about them.
        abort(
            f"The replay did not run the check {clean_text(name)}. Pass --config with the settings "
            "of the run, or run test again for a plugin",
            2,
        )
    observed = {found for found in violations(result) if found[0] == name}
    # The exported case shows what failed. Without a failed check, only its name is known.
    recorded = {found for found in violations(case) if found[0] == name}
    if observed & recorded or (observed and not recorded):
        raise typer.Exit(1)
    if violations(result):
        typer.echo(
            "The recorded failure did not recur. The replay failed in a different way.", err=True
        )


@app.command("replay-sequence")
def replay_sequence(
    run_id: Annotated[
        str, typer.Argument(help="ID of a saved run. Example: 3f2b9c0d8e1a4f6b9d2c5a7e1b4f8c0d")
    ],
    sequence_id: Annotated[
        str,
        typer.Argument(
            help="Sequence ID from a case of that run. Example: 9a1c4e7b2d5f8a0c3e6b9d2f5a8c1e4b"
        ),
    ],
) -> None:
    """Replay one sequence of a saved run with fresh identifiers and cleanup."""
    from api_sentinel.server.services import Services
    from api_sentinel.store.repo import Missing

    repo = Repository.open()
    try:
        config = repo.run(run_id).config
        results = Services(repo).replay_sequence(run_id, sequence_id)
    except Missing:
        abort("Unknown run or sequence in the local database", 2)
    except Conflict as exc:
        abort(str(exc), 3 if unreachable(exc) else 2)
    except WeakCredential as exc:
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
    baseline: Annotated[
        str,
        typer.Argument(
            help="Earlier run.json, or a run ID with --stored. Example: reports/base/run.json"
        ),
    ],
    current: Annotated[
        str,
        typer.Argument(
            help="Later run.json, or a run ID with --stored. Example: reports/new/run.json"
        ),
    ],
    stored: Annotated[
        bool, typer.Option(help="Read both arguments as stored run IDs. Example: --stored")
    ] = False,
    replay: Annotated[
        bool,
        typer.Option(
            help="Replay the baseline corpus on both targets. Needs --stored. Example: --replay"
        ),
    ] = False,
    json_output: JsonOutput = False,
) -> None:
    """Compare archived reports or two runs in the local database."""
    if replay and not stored:
        abort("Corpus replay requires --stored and two run IDs", 2)
    if stored:
        from api_sentinel.server.services import Services
        from api_sentinel.store.repo import Missing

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
            typer.echo(artifact_json(result) if json_output else comparison_text(result), nl=False)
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
        result = attach_failures(result, old_report.failures, new.failures)
    except (OSError, ValueError, TypeError):
        abort("Invalid run report or missing replay corpus file", 2)
    with run_scope(old_report.run.config.auth), run_scope(new.run.config.auth):
        typer.echo(artifact_json(result) if json_output else comparison_text(result), nl=False)


@app.command()
def report(
    run_id: Annotated[
        str, typer.Argument(help="ID of a saved run. Example: 3f2b9c0d8e1a4f6b9d2c5a7e1b4f8c0d")
    ],
    format: Annotated[str, typer.Option(help=f"One of {FORMATS_HELP}. Example: html")],
    failure_id: Annotated[
        str | None,
        typer.Option(
            help="Export one failure as json, curl or pytest. Example: 5e8d1f3a7c2b4e6d9f0a1c3e5b7d9f1a"
        ),
    ] = None,
    include_secrets: Annotated[bool, typer.Option(help=SECRETS_HELP)] = False,
    yes_include_secrets: Annotated[bool, typer.Option(help=YES_HELP)] = False,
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
                    exported = failure_export(example, selected, result.run.config.auth)
                    typer.echo(exported.content, nl=False)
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
def serve(
    host: Annotated[
        str,
        typer.Option(
            help="Address to bind. Other than loopback needs API_SENTINEL_TOKEN. Example: 127.0.0.1"
        ),
    ] = "127.0.0.1",
    port: Annotated[int, typer.Option(help="Port from 1 to 65535. Example: 8765")] = 8765,
) -> None:
    """Serve the local API and supervise its worker processes."""
    if not is_loopback_host(host) and not os.getenv("API_SENTINEL_TOKEN"):
        abort("Set API_SENTINEL_TOKEN before binding to a non-loopback address", 2)
    if not 1 <= port <= 65535:
        abort("Invalid server port", 2)
    uvicorn.run("api_sentinel.server.app:app", host=host, port=port)


@app.command()
def perf(
    spec: Annotated[Path, typer.Argument(help=SPEC_HELP)],
    base_url: Annotated[str | None, typer.Option(help=BASE_URL_HELP)] = None,
    duration: Annotated[
        int | None, typer.Option(help="Seconds to measure, 1 to 7200. Default: 30. Example: 60")
    ] = None,
    concurrency: Annotated[
        int | None, typer.Option(help="Requests in flight, 1 to 32. Default: 4. Example: 8")
    ] = None,
    rps: Annotated[
        int | None, typer.Option(help="Requests per second, 1 to 200. Default: 50. Example: 20")
    ] = None,
    config: Annotated[Path | None, typer.Option(help=CONFIG_HELP)] = None,
    save: Annotated[
        bool | None,
        typer.Option("--save", help="Store the run in the local database. Example: --save"),
    ] = None,
    report_dir: Annotated[
        Path | None, typer.Option(help="Directory that receives the report files. Example: reports")
    ] = None,
    format: Annotated[
        str | None,
        typer.Option(
            help=f"Comma-separated report formats: {FORMATS_HELP}. {STDOUT_HELP} Example: json,html"
        ),
    ] = None,
    i_am_authorized: Annotated[
        bool | None, typer.Option("--i-am-authorized", help=AUTHORIZED_HELP)
    ] = None,
    quiet: Annotated[bool, typer.Option("--quiet", help=QUIET_HELP)] = False,
    project: ProjectName = None,
    as_json: JsonOutput = False,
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
            quiet=quiet,
            project_name=project,
            as_json=as_json,
        )
    except (ConfigError, WeakCredential) as exc:
        abort(str(exc), 2)
    except (OSError, ValueError, TypeError):
        abort("Invalid performance configuration", 2)
    except ExecutionFailed as exc:
        abort(str(exc), 4)
    except TargetUnavailable as exc:
        abort(str(exc), 3)


@app.command()
def gc() -> None:
    """Apply retention settings to stored runs. Retention is per project."""
    repo = Repository.open()
    try:
        done = collect(repo)
        typer.echo(
            "Retention is per project: the newest "
            f"{preflight.plural(done.retention_runs or 0, 'finished run')} of each project "
            "stay in full."
        )
        for item in done.projects:
            typer.echo(
                clean_text(
                    f'Project "{item.project_name}": '
                    f"{preflight.plural(item.runs_checked, 'run')} checked, "
                    f"{item.runs_kept_in_full} kept in full, "
                    f"{preflight.plural(item.protected_cases, 'protected case')}, "
                    f"{item.cases_removed} removed"
                )
            )
        typer.echo(f"Removed {done.cases_removed} case records")
    finally:
        repo.engine.dispose()
