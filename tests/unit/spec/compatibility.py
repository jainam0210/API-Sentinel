"""What each specification version supports, measured. Tests and docs/COMPATIBILITY.md share it.

Regenerate the document with `make gen-compat`.
"""

import json
import tempfile
import warnings
from copy import deepcopy
from pathlib import Path
from typing import Any

import schemathesis as st
from hypothesis import HealthCheck, Phase, given, seed, settings

from api_sentinel.contracts.results import DiffRequest
from api_sentinel.diff import oasdiff_runner
from api_sentinel.server.ingestion import registry
from api_sentinel.spec.validate import load

VERSIONS = {"2.0": "Swagger 2.0", "3.0.3": "OpenAPI 3.0", "3.1.0": "OpenAPI 3.1"}
OLD, OAS30, OAS31 = VERSIONS
MODERN = (OAS30, OAS31)
OP = ("paths", "/x", "post")
REPLY = (*OP, "responses", "200")
TEXT = {"type": "string"}
YES = "Yes"
ABSENT = "Not in this version"
type Changes = dict[tuple[str, ...], Any]


def body(schema: dict[str, Any], media: str = "application/json") -> dict[str, Changes]:
    modern = {(*OP, "requestBody"): {"content": {media: {"schema": schema}}}}
    old = {
        (*OP, "consumes"): [media],
        (*OP, "parameters"): [{"in": "body", "name": "b", "schema": schema}],
    }
    return {OLD: old, OAS30: modern, OAS31: modern}


def parameter(place: str, **extra: Any) -> dict[str, Changes]:
    old = {(*OP, "parameters"): [{"in": place, "name": "p", **TEXT, **extra}]}
    modern = {(*OP, "parameters"): [{"in": place, "name": "p", "schema": {**TEXT, **extra}}]}
    return {OLD: old, OAS30: modern, OAS31: modern}


def scheme(old: dict[str, Any] | None, modern: dict[str, Any]) -> dict[str, Changes]:
    used = {(*OP, "security"): [{"auth": []}]}
    result = {v: {("components", "securitySchemes"): {"auth": modern}, **used} for v in MODERN}
    if old:
        result[OLD] = {("securityDefinitions",): {"auth": old}, **used}
    return result


def modern(changes: Changes) -> dict[str, Changes]:
    return dict.fromkeys(MODERN, changes)


def only(changes: dict[str, Changes], *versions: str) -> dict[str, Changes]:
    return {version: changes[version] for version in versions}


def media(old: Changes, kind: str) -> dict[str, Changes]:
    return {OLD: old, **modern({(*REPLY, "content"): {kind: {"schema": {"type": "object"}}}})}


def node(prefix: str) -> dict[str, Any]:
    return {"type": "object", "properties": {"next": {"$ref": f"{prefix}/Node"}}}


def recursive() -> dict[str, Changes]:
    places = {OLD: ("definitions",), OAS30: ("components", "schemas")}
    places[OAS31] = places[OAS30]
    result = {}
    for version, place in places.items():
        prefix = "#/" + "/".join(place)
        result[version] = {
            place: {"Node": node(prefix)},
            **body({"$ref": f"{prefix}/Node"})[version],
        }
    return result


FORM = {"type": "object", "properties": {"a": TEXT}}
UPLOAD = {"type": "object", "properties": {"file": {"type": "string", "format": "binary"}}}
FLOW = {"tokenUrl": "https://auth.example/token", "scopes": {}}
PET = {
    "type": "object",
    "required": ["kind"],
    "discriminator": {"propertyName": "kind"},
    "properties": {"kind": TEXT},
}
# Constructs by name. A version that is missing does not define the construct.
CONSTRUCTS: dict[str, dict[str, Changes]] = {
    "JSON request body": body(FORM),
    "JSON response schema": media({(*REPLY, "schema"): {"type": "object"}}, "application/json"),
    "Query parameter": parameter("query"),
    "Header parameter": parameter("header"),
    "Cookie parameter": only(parameter("cookie"), *MODERN),
    "Form body": {
        OLD: {
            (*OP, "consumes"): ["application/x-www-form-urlencoded"],
            (*OP, "parameters"): [{"in": "formData", "name": "a", **TEXT}],
        },
        **only(body(FORM, "application/x-www-form-urlencoded"), *MODERN),
    },
    "File upload": {
        OLD: {
            (*OP, "consumes"): ["multipart/form-data"],
            (*OP, "parameters"): [{"in": "formData", "name": "file", "type": "file"}],
        },
        **only(body(UPLOAD, "multipart/form-data"), *MODERN),
    },
    "XML request body": body(FORM, "application/xml"),
    "XML response": media(
        {(*OP, "produces"): ["application/xml"], (*REPLY, "schema"): {"type": "object"}},
        "application/xml",
    ),
    "`allOf`": body({"allOf": [FORM, {"required": ["a"]}]}),
    "`oneOf`, `anyOf`": only(body({"oneOf": [TEXT, {"anyOf": [FORM]}]}), *MODERN),
    "`discriminator`": {
        OLD: body({**PET, "discriminator": "kind"})[OLD],
        **only(body(PET), *MODERN),
    },
    "`nullable`": only(body({**TEXT, "nullable": True}), OAS30),
    "Type lists, such as `[string, null]`": only(body({"type": ["string", "null"]}), OAS31),
    "`const`, `prefixItems`": only(body({"type": "array", "prefixItems": [{"const": 1}]}), OAS31),
    "`patternProperties`": only(body({"type": "object", "patternProperties": {"^a": TEXT}}), OAS31),
    "Recursive schema": recursive(),
    "Unknown string format": parameter("query", format="iban"),
    "Response links": modern({(*REPLY, "links"): {"self": {"operationId": "x"}}}),
    "Callbacks": modern({(*OP, "callbacks"): {"done": {}}}),
    "Webhooks": {
        OAS31: {("webhooks",): {"new": {"post": {"responses": {"200": {"description": "ok"}}}}}}
    },
    "API key": scheme(*[{"type": "apiKey", "in": "header", "name": "X-Key"}] * 2),
    "HTTP basic": scheme({"type": "basic"}, {"type": "http", "scheme": "basic"}),
    "HTTP bearer": scheme(None, {"type": "http", "scheme": "bearer"}),
    "OAuth 2 client credentials": scheme(
        {"type": "oauth2", "flow": "application", **FLOW},
        {"type": "oauth2", "flows": {"clientCredentials": FLOW}},
    ),
    "`$ref` to another file": body({"$ref": "other.json"}),
    "`$ref` to a URL, by default": body({"$ref": "https://specs.example/other.json"}),
    "`$dynamicRef`": only(body({"$dynamicRef": "#node"}), OAS31),
}


def document(version: str, changes: Changes) -> dict[str, Any]:
    result: dict[str, Any] = {
        "swagger" if version == OLD else "openapi": version,
        "info": {"title": "Compatibility", "version": "1"},
        "paths": {
            "/x": {"post": {"operationId": "x", "responses": {"200": {"description": "ok"}}}}
        },
    }
    for path, value in changes.items():
        at = result
        for part in path[:-1]:
            at = at.setdefault(part, {})
        at[path[-1]] = deepcopy(value)
    return result


def generates(doc: dict[str, Any]) -> bool:
    """Whether the library can draw a request for the operation."""
    drawn = []

    @seed(0)
    @settings(max_examples=1, database=None, deadline=None, phases=[Phase.generate],
              suppress_health_check=list(HealthCheck))  # fmt: skip
    @given(st.openapi.from_dict(doc)["/x"]["POST"].as_strategy())
    def draw(case: Any) -> None:
        drawn.append(case)

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        try:
            draw()
        except Exception:  # noqa: BLE001 - any failure is the measurement.
            return False
    return bool(drawn)


def measure(name: str, version: str) -> str:
    """Import a document that uses the construct, index it and draw one request."""
    if version not in CONSTRUCTS[name]:
        return ABSENT
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder, "spec.json")
        path.write_text(json.dumps(document(version, CONSTRUCTS[name][version])))
        Path(folder, "other.json").write_text(json.dumps(FORM))
        try:
            doc = load(path)
        except ValueError as error:
            return f"Refused: {str(error).partition(' ')[2]}"
    (operation,) = registry(doc)
    flags = ", ".join(f"`{flag}`" for flag in operation.unsupported)
    notes = [f"flagged {flags}"] if flags else []
    if not generates(doc):
        notes.append("no request can be generated")
    return f"Imports, {', '.join(notes)}" if notes else YES


def changed(version: str, name: str) -> tuple[dict[str, Any], dict[str, Any]]:
    old = document(version, parameter("query", enum=["a", "b"])[version])
    new = document(version, parameter("query", enum=["a"])[version])
    old["paths"]["/y"] = deepcopy(old["paths"]["/x"])
    old["paths"]["/y"]["post"]["operationId"] = "y"
    if name == "Narrowed request enum":
        new["paths"]["/y"] = deepcopy(old["paths"]["/y"])
    else:
        new["paths"]["/x"] = deepcopy(old["paths"]["/x"])
    return old, new


DIFFS = ("Removed operation", "Narrowed request enum")


def measure_diff(name: str, version: str) -> str:
    request = DiffRequest(project_id="p", old_version_id="1", new_version_id="2")
    try:
        report = oasdiff_runner.run(request, *changed(version, name))
    except oasdiff_runner.DiffError as error:
        return f"Fails: {error}"
    return ", ".join(sorted({c.severity.replace("_", " ") for c in report.changes})) or "Missed"


def table(first: str, names: Any, cell: Any) -> list[str]:
    lines = [f"| {first} | {' | '.join(VERSIONS.values())} |", "|---" * 4 + "|"]
    return lines + [
        f"| {name} | {' | '.join(cell(name, version) for version in VERSIONS)} |" for name in names
    ]


def render() -> str:
    return "\n".join(
        [
            "# Specification compatibility",
            "",
            "Generated by `make gen-compat` from `tests/unit/spec/compatibility.py`. Do not edit.",
            "A test fails when this file no longer matches what the code does.",
            "",
            "## Import and generation",
            "",
            "Each cell comes from importing a small document that uses the construct, indexing",
            "it and drawing one request for the operation with a fixed seed.",
            "",
            f"- **{YES}**: it imports without a flag and a request can be generated. This does not",
            "  mean that every use of the construct was tried.",
            "- **Flagged**: it imports, and the operation lists the construct as not fully",
            "  checked.",
            "- **Refused**: the import stops with this message.",
            "",
            *table("Construct", CONSTRUCTS, measure),
            "",
            "Server URLs in a document are never used. The target is always configured.",
            "",
            "## Spec diff",
            "",
            "What the pinned oasdiff reports for one breaking change, by severity. **Missed**",
            "means an empty report, so an empty Swagger 2.0 diff does not show that two",
            "versions are compatible. Convert both to OpenAPI 3 to compare more than operations.",
            "",
            *table("Change", DIFFS, measure_diff),
            "",
        ]
    )


if __name__ == "__main__":
    print(render(), end="")
