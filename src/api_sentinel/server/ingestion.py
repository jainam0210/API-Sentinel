"""Adapt validated documents to the version and operation contracts."""

import json
import os
from typing import Any
from urllib.parse import unquote, urlsplit

from openapi_spec_validator.exceptions import OpenAPISpecValidatorError
from openapi_spec_validator.validation.exceptions import OpenAPIValidationError
from referencing.exceptions import Unresolvable
from yaml import YAMLError

from api_sentinel.contracts import api as a
from api_sentinel.security.targets import Pins
from api_sentinel.spec.validate import load
from api_sentinel.store.repo import Missing, Repository

_METHODS = {"get", "post", "put", "patch", "delete", "head", "options", "trace"}
LOAD_ERRORS = (
    OSError,
    ValueError,
    TypeError,
    RecursionError,
    YAMLError,
    OpenAPISpecValidatorError,
    OpenAPIValidationError,
    Unresolvable,
)


class InvalidSpec(ValueError):
    pass


def from_text(source: str) -> dict[str, Any]:
    if len(source.encode()) > 5 * 1024 * 1024:
        raise InvalidSpec("Spec exceeds 5 MiB")
    return load(source.encode())


def from_url(url: str) -> dict[str, Any]:
    parts = urlsplit(url)
    if (
        parts.scheme not in {"http", "https"}
        or not parts.hostname
        or parts.username
        or parts.password
        or parts.query
        or parts.fragment
    ):
        raise InvalidSpec("Expected an HTTP(S) spec source without credentials, query or fragment")
    # Explicit server opt-in applies only to the exact configured import origin.
    allowed = os.getenv("API_SENTINEL_LOCAL_SPEC_ORIGIN")
    return load(
        url, url=True, pins=Pins(bool(allowed and allowed == f"{parts.scheme}://{parts.netloc}"))
    )


def load_source(body: a.SpecImport) -> tuple[dict[str, Any], str]:
    try:
        if body.source_kind == "url":
            return from_url(body.source), body.source
        return from_text(body.source), body.source_kind
    except LOAD_ERRORS as exc:
        if isinstance(exc, InvalidSpec):
            raise
        if isinstance(exc, ValueError) and str(exc).startswith("/"):
            pointer = str(exc).split(" ", 1)[0]
            if all(
                part
                in {
                    "paths",
                    "components",
                    "info",
                    "responses",
                    "parameters",
                    "schemas",
                    "get",
                    "post",
                    "put",
                    "patch",
                    "delete",
                    "requestBody",
                    "content",
                    "schema",
                    "",
                }
                or part.isdigit()
                for part in pointer.split("/")
            ):
                raise InvalidSpec(f"Invalid OpenAPI document at {pointer}") from None
        location = "/".join(
            str(part).replace("~", "~0").replace("/", "~1")
            for part in getattr(exc, "absolute_path", ())
        )
        raise InvalidSpec(
            f"Invalid OpenAPI document at /{location} ({type(exc).__name__})"
        ) from None


def resolve(document: dict[str, Any], data: Any) -> Any:
    """Resolve only fragment pointers in a document already checked by spec/."""
    visited = set()
    while (
        isinstance(data, dict) and isinstance(ref := data.get("$ref"), str) and ref.startswith("#/")
    ):
        if ref in visited:
            return data
        visited.add(ref)
        siblings = {key: value for key, value in data.items() if key != "$ref"}
        node: Any = document
        try:
            for key in unquote(ref[2:]).split("/"):
                token = key.replace("~1", "/").replace("~0", "~")
                node = node[int(token)] if isinstance(node, list) else node[token]
        except (KeyError, IndexError, ValueError, TypeError):
            return data
        data = {**node, **siblings} if isinstance(node, dict) else node
    return data


def registry(doc: dict[str, Any]) -> list[a.Operation]:
    from api_sentinel.spec.registry import index

    indexed = index(doc).operations
    operations = []
    for path, path_item in doc.get("paths", {}).items():
        if not path.startswith("/"):
            continue
        item = resolve(doc, path_item)
        for method, definition in item.items():
            if method not in _METHODS:
                continue
            op = resolve(doc, definition)
            parameters = {}
            for raw in [*item.get("parameters", []), *op.get("parameters", [])]:
                parameter = resolve(doc, raw)
                parameters[parameter.get("in"), parameter.get("name")] = parameter
            request = resolve(doc, op.get("requestBody") or {})
            if doc.get("swagger") == "2.0":
                body = next(
                    (value for (location, _), value in parameters.items() if location == "body"),
                    None,
                )
                if body:
                    request = {
                        "required": body.get("required", False),
                        "content": {
                            media: {"schema": body.get("schema", {})}
                            for media in op.get(
                                "consumes", doc.get("consumes", ["application/json"])
                            )
                        },
                    }
            responses = {}
            links = {}
            for status, raw in op.get("responses", {}).items():
                response = resolve(doc, raw)
                if "schema" in response:
                    response = {
                        **response,
                        "content": {
                            media: {"schema": response["schema"]}
                            for media in op.get(
                                "produces", doc.get("produces", ["application/json"])
                            )
                        },
                    }
                responses[str(status)] = response
                for label, link in response.get("links", {}).items():
                    links[f"{status}.{label}"] = resolve(doc, link)
            unsupported = set(
                indexed[op.get("operationId") or f"{method.upper()} {path}"].unsupported
            )
            if op.get("callbacks"):
                unsupported.add("callbacks")
            if doc.get("webhooks"):
                unsupported.add("webhooks")
            for message in [request, *responses.values()]:
                for media in message.get("content", {}):
                    if media.endswith(("/xml", "+xml")):
                        unsupported.add(f"media type {media}")
            operations.append(
                a.Operation(
                    operation_id=op.get("operationId") or f"{method.upper()} {path}",
                    method=method.upper(),
                    path=path,
                    tags=op.get("tags", []),
                    summary=op.get("summary", ""),
                    description=op.get("description", ""),
                    parameters=list(parameters.values()),
                    request=request,
                    responses=responses,
                    security=op.get("security", doc.get("security", [])),
                    links=links,
                    unsupported=sorted(unsupported),
                    coverage=0.0,
                    failure_count=0,
                )
            )
    return operations


def import_version(
    repo: Repository, body: a.SpecImport, spec_id: str | None = None
) -> a.SpecVersion:
    document, source_ref = load_source(body)
    try:
        operations = registry(document)
    except (KeyError, TypeError, ValueError) as exc:
        raise InvalidSpec("Invalid operation at /paths") from exc
    return repo.add_version(body, document, operations, source_ref, spec_id=spec_id)


def refresh(repo: Repository, spec_id: str) -> a.SpecVersion:
    spec = repo.spec(spec_id)
    versions = repo.versions(spec_id)
    if not versions:
        raise Missing("The specification has no source to refresh")
    latest = versions[-1]
    labels = {version.label for version in versions}
    number = len(versions) + 1
    while f"v{number}" in labels:
        number += 1
    source = (
        latest.source_ref if latest.source_kind == "url" else json.dumps(repo.document(latest.id))
    )
    body = a.SpecImport(
        project_id=spec.project_id,
        name=spec.name,
        label=f"v{number}",
        source_kind=latest.source_kind,
        source=source,
    )
    return import_version(repo, body, spec_id)
