import json as codec
from pathlib import Path
from typing import Any, Never

import schemathesis
import typer
from openapi_spec_validator.exceptions import OpenAPISpecValidatorError
from openapi_spec_validator.validation.exceptions import OpenAPIValidationError
from referencing.exceptions import Unresolvable
from yaml import YAMLError

from api_sentinel.spec.validate import load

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


@app.command()
def test(
    spec: Path,
    base_url: str = typer.Option(...),
    config: Path | None = None,
    seed: int | None = None,
    max_examples: int | None = None,
    strategies: str | None = None,
    auth: str | None = None,
    i_am_authorized: bool = False,
    report_dir: Path | None = None,
    format: str | None = None,
    fail_on: str | None = None,
    baseline: Path | None = None,
    save: bool = False,
    allow_unsafe_production: bool = False,
) -> Never:
    raise NotImplementedError


@app.command()
def diff(old: Path, new: Path, fail_on: str | None = None, format: str = "md") -> Never:
    raise NotImplementedError


@app.command()
def replay(failure: Path, base_url: str | None = None) -> Never:
    raise NotImplementedError


@app.command()
def compare(baseline: Path, current: Path) -> Never:
    raise NotImplementedError


@app.command()
def report(run_id: str, format: str = typer.Option(...)) -> Never:
    raise NotImplementedError


@app.command()
def serve(host: str = "127.0.0.1", port: int = 8765) -> Never:
    raise NotImplementedError


@app.command()
def perf(
    spec: Path,
    base_url: str = typer.Option(...),
    duration: int = 30,
    concurrency: int = 4,
    rps: int = 50,
) -> Never:
    raise NotImplementedError


@app.command()
def gc() -> Never:
    raise NotImplementedError
