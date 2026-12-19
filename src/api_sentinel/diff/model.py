"""Normalize oasdiff output and resolve source locations to spec fragments."""

from dataclasses import dataclass
from typing import Any

import yaml
from pydantic import JsonValue

from api_sentinel.contracts.results import SpecChange
from api_sentinel.security.redact import redact

from .explain import Severity, direction, explain

_LEVELS: dict[int | str, Severity] = {
    3: "breaking",
    2: "potentially_breaking",
    1: "non_breaking",
    "ERR": "breaking",
    "WARN": "potentially_breaking",
    "INFO": "non_breaking",
}

type Pointer = tuple[str | int, ...]


@dataclass
class Source:
    document: dict[str, Any]
    locations: dict[tuple[int, int], Pointer]

    @classmethod
    def parse(cls, document: dict[str, Any], serialized: str) -> "Source":
        locations: dict[tuple[int, int], Pointer] = {}

        def walk(node: yaml.Node, path: Pointer) -> None:
            locations[node.start_mark.line + 1, node.start_mark.column + 1] = path
            if isinstance(node, yaml.MappingNode):
                for key, value in node.value:
                    if isinstance(key, yaml.ScalarNode):
                        child = (*path, key.value)
                        locations[key.start_mark.line + 1, key.start_mark.column + 1] = child
                        walk(value, child)
            elif isinstance(node, yaml.SequenceNode):
                for index, item in enumerate(node.value):
                    walk(item, (*path, index))

        root = yaml.compose(serialized, Loader=yaml.SafeLoader)
        if root is not None:
            walk(root, ())
        return cls(document, locations)

    def pointer(self, location: Any) -> Pointer | None:
        if isinstance(location, dict):
            line, column = location.get("line"), location.get("column")
            if isinstance(line, int) and isinstance(column, int):
                return self.locations.get((line, column))
        return None

    def fragment(self, pointer: Pointer) -> JsonValue:
        value: Any = self.document
        try:
            for token in pointer:
                value = value[token]
        except (KeyError, IndexError, TypeError):
            return None
        fragment: JsonValue = redact(value)
        return fragment


def normalize(raw: dict[str, Any], old: Source, new: Source) -> SpecChange:
    change_id = str(raw["id"])
    level = raw["level"]
    if level not in _LEVELS:
        raise ValueError("Unrecognized oasdiff severity")
    severity = _LEVELS[level]
    flow = direction(change_id)
    method, path = raw.get("operation", ""), raw.get("path", "")
    operation_id = (
        raw.get("operationId") or " ".join(filter(None, [method, path])) or "(specification)"
    )
    fallback: Pointer = (
        ("paths", path, method.lower()) if method and path else ("paths", path) if path else ()
    )
    old_pointer = change_pointer(old.pointer(raw.get("baseSource")), change_id)
    new_pointer = change_pointer(new.pointer(raw.get("revisionSource")), change_id)
    if "parameter" in change_id.split("-"):
        if old_pointer is None and new_pointer is not None:
            old_pointer = corresponding_parameter(old, new, new_pointer)
        elif new_pointer is None and old_pointer is not None:
            new_pointer = corresponding_parameter(new, old, old_pointer)
    return SpecChange(
        operation_id=operation_id,
        severity=severity,
        direction=flow,
        explanation=redact(explain(change_id, raw["text"], flow, severity)),
        old=old.fragment(old_pointer if old_pointer is not None else new_pointer or fallback),
        new=new.fragment(new_pointer if new_pointer is not None else old_pointer or fallback),
    )


def change_pointer(pointer: Pointer | None, change_id: str) -> Pointer | None:
    if pointer and "parameter" in change_id.split("-") and "parameters" in pointer:
        position = pointer.index("parameters") + 2
        return pointer[:position]
    if pointer and change_id.endswith(("property-became-required", "property-became-optional")):
        if pointer[-1] == "required":
            return pointer[:-1]
        if len(pointer) >= 2 and isinstance(pointer[-1], int) and pointer[-2] == "required":
            return pointer[:-2]
    return pointer


def corresponding_parameter(other: Source, source: Source, pointer: Pointer) -> Pointer:
    if not pointer or not isinstance(pointer[-1], int):
        return pointer
    parameter = source.fragment(pointer)
    collection = other.fragment(pointer[:-1])
    if isinstance(parameter, dict) and isinstance(collection, list):
        for index, candidate in enumerate(collection):
            if isinstance(candidate, dict) and all(
                candidate.get(key) == parameter.get(key) for key in ("name", "in")
            ):
                return (*pointer[:-1], index)
    # An unmapped parameter has no corresponding fragment.
    return (*pointer[:-1], "_missing")
