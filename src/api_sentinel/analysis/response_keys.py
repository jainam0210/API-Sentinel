"""Tell object keys that are data, such as identifiers in a map, from property names."""

from collections.abc import Iterator, Sequence
from typing import Any

from api_sentinel.contracts.results import DynamicKeys
from api_sentinel.spec.safe_refs import pointer

type Schema = dict[str, Any]
_BRANCHES = ("allOf", "anyOf", "oneOf")
_ALTERNATIVES = ("if", "then", "else")
ANY = "*"


def child(path: str, token: str) -> str:
    return f"{path}/{token.replace('~', '~0').replace('/', '~1')}"


def expand(document: Schema, schemas: Sequence[Any]) -> list[Schema]:
    """The schemas that apply to one value, through references and combinators."""
    found: list[Schema] = []
    seen: set[int] = set()
    queue = list(schemas)
    while queue:
        schema = queue.pop(0)
        if not isinstance(schema, dict) or id(schema) in seen:
            continue
        seen.add(id(schema))
        found.append(schema)
        if isinstance(ref := schema.get("$ref"), str) and ref.startswith("#"):
            try:
                queue.append(pointer(document, ref))
            except ValueError:
                pass  # An unresolved reference describes no keys.
        for name in _BRANCHES:
            if isinstance(branches := schema.get(name), list):
                queue.extend(branches)
        queue.extend(schema.get(name) for name in _ALTERNATIVES)
    return found


def dynamic_keys(document: Schema, schema: Any, body: Any) -> list[DynamicKeys]:
    """The objects in this body whose undeclared keys the schema describes as a map."""
    found: dict[str, set[str]] = {}

    def values(at: Any, schemas: list[Schema], path: str) -> Iterator[tuple[Any, list[Any], str]]:
        if isinstance(at, list):
            items = [s[k] for s in schemas for k in ("items", "additionalItems") if k in s]
            prefix = [s.get("prefixItems") for s in schemas]
            for index, value in enumerate(at):
                fixed = [p[index] for p in prefix if isinstance(p, list) and index < len(p)]
                yield value, [*items, *fixed], f"{path}/{ANY}"
        elif isinstance(at, dict):
            declared: dict[str, list[Any]] = {}
            for s in schemas:
                if isinstance(properties := s.get("properties"), dict):
                    for name, definition in properties.items():
                        declared.setdefault(name, []).append(definition)
            maps = [s["additionalProperties"] for s in schemas if s.get("additionalProperties")]
            for s in schemas:
                if isinstance(patterns := s.get("patternProperties"), dict):
                    maps.extend(patterns.values())
            # A schema that only allows extra properties says nothing about them.
            if any(isinstance(item, dict) for item in maps) or (maps and not declared):
                found.setdefault(path, set()).update(declared)
            for key, value in at.items():
                if key in declared:
                    yield value, declared[key], child(path, key)
                elif path in found:
                    yield value, maps, f"{path}/{ANY}"

    stack = [(body, [schema], "")]
    while stack:
        at, schemas, path = stack.pop()
        if isinstance(at, (dict, list)) and at:
            stack.extend(values(at, expand(document, schemas), path))
    return [DynamicKeys(path=path, declared=sorted(names)) for path, names in sorted(found.items())]


def declared_names(keys: Sequence[DynamicKeys]) -> dict[str, set[str]]:
    result: dict[str, set[str]] = {}
    for item in keys:
        result.setdefault(item.path, set()).update(item.declared)
    return result


def locate(path: Sequence[str | int], keys: Sequence[DynamicKeys]) -> str:
    """A pointer to a value, with every key that is data written as *."""
    names = declared_names(keys)
    shown = general = ""
    for token in path:
        if isinstance(token, int):
            shown, general = f"{shown}/{token}", f"{general}/{ANY}"
        elif general in names and token not in names[general]:
            shown, general = f"{shown}/{ANY}", f"{general}/{ANY}"
        else:
            shown, general = child(shown, token), child(general, token)
    return shown
