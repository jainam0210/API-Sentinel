"""Index operations without expanding recursive schemas into trees."""

import hashlib
import json
import re
from dataclasses import dataclass
from typing import Any

from api_sentinel.contracts.api import Operation, SecurityScheme

from .safe_refs import pointer

type Doc = dict[str, Any]
FORMATS = {
    "int32",
    "int64",
    "float",
    "double",
    "byte",
    "binary",
    "date",
    "date-time",
    "password",
    "uuid",
    "email",
    "hostname",
    "ipv4",
    "ipv6",
    "uri",
    "url",
    "time",
    "duration",
    "regex",
    "json-pointer",
}


def digest(doc: Doc) -> str:
    return hashlib.sha256(
        json.dumps(doc, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    ).hexdigest()


def resolve(doc: Doc, node: Doc) -> Doc:
    seen = set()
    while "$ref" in node and node["$ref"] not in seen:
        ref = node["$ref"]
        seen.add(ref)
        node = pointer(doc, ref)
    return node


# Keywords whose values are sample data, and maps whose keys are names rather than keywords.
DATA = {"example", "examples", "default", "enum", "const"}
NAMED = {"properties", "patternProperties", "dependentSchemas", "$defs", "definitions"} | {
    "responses",
    "headers",
    "content",
    "callbacks",
    "encoding",
}
XML = re.compile(r"[/+]xml\b", re.IGNORECASE)


def unsupported(doc: Doc, node: Any) -> list[str]:
    issues = set()
    visited = set()

    def scan(value: Any, named: bool = False) -> None:
        if not isinstance(value, (list, dict)) or id(value) in visited:
            return
        visited.add(id(value))
        if isinstance(value, dict):
            if not named:
                if "$ref" in value:
                    scan(resolve(doc, value))
                if isinstance(fmt := value.get("format"), str) and fmt not in FORMATS:
                    issues.add(f"format: {fmt}")
                if "callbacks" in value:
                    issues.add("callbacks")
            for key, child in value.items():
                if XML.search(key):
                    issues.add("XML")
                if named:
                    scan(child)
                elif key not in DATA and not key.startswith("x-"):
                    scan(child, key in NAMED)
        else:
            for child in value:
                if isinstance(child, str) and XML.search(child):
                    issues.add("XML")
                scan(child)

    scan(node)
    return sorted(issues)


@dataclass
class Registry:
    operations: dict[str, Operation]
    security_schemes: Doc
    servers: list[Doc]
    unsupported: list[str]
    sha256: str


def security_schemes(doc: Doc) -> Doc:
    """Every declared scheme by name, with references followed."""
    schemes: Doc = doc.get("components", {}).get(
        "securitySchemes", doc.get("securityDefinitions", {})
    )
    return {
        name: resolve(doc, entry) if isinstance(entry, dict) else {}
        for name, entry in schemes.items()
    }


def declared_schemes(doc: Doc) -> list[SecurityScheme]:
    def text(value: Any) -> str | None:
        return value if isinstance(value, str) else None

    found = []
    for name, item in security_schemes(doc).items():
        found.append(
            SecurityScheme(
                id=name,
                type=text(item.get("type")) or "unknown",
                scheme=text(item.get("scheme")),
                location=text(item.get("in")),
                name=text(item.get("name")),
            )
        )
    return sorted(found, key=lambda scheme: scheme.id)


def index(doc: Doc) -> Registry:
    operations: dict[str, Operation] = {}
    issues = ["webhooks"] if doc.get("webhooks") else []
    for path, item in doc.get("paths", {}).items():
        if not path.startswith("/"):
            continue
        route = resolve(doc, item)
        for method, op in route.items():
            if method not in ["get", "post", "put", "patch", "delete", "head", "options", "trace"]:
                continue
            key = op.get("operationId") or f"{method.upper()} {path}"
            if key in operations:
                raise ValueError("Ambiguous operation ID")
            params = {}
            for raw in route.get("parameters", []) + op.get("parameters", []):
                param = resolve(doc, raw)
                params[param["in"], param["name"]] = param
            request = resolve(doc, op.get("requestBody", {}))
            if "swagger" in doc:
                request = {k: op.get(k, doc.get(k, [])) for k in ("consumes", "produces")}
                request["parameters"] = [
                    v for (loc, _), v in params.items() if loc in ("body", "formData")
                ]
            responses: Doc = {
                str(k): resolve(doc, v)
                for k, v in op.get("responses", {}).items()
                if not str(k).startswith("x-")
            }
            links = {status: v["links"] for status, v in responses.items() if "links" in v}
            flags = unsupported(doc, [op, list(params.values()), request])
            issues.extend(f"{key}: {flag}" for flag in flags)
            operations[key] = Operation(
                operation_id=key,
                method=method.upper(),
                path=path,
                tags=op.get("tags", []),
                summary=op.get("summary", ""),
                description=op.get("description", ""),
                parameters=list(params.values()),
                request=request,
                responses=responses,
                security=op.get("security", doc.get("security", [])),
                links=links,
                unsupported=flags,
                coverage=0,
                failure_count=0,
            )
    return Registry(
        operations,
        security_schemes(doc),
        doc.get("servers", []),
        issues,
        digest(doc),
    )
