"""Bundle local files into fragment-only references before a library sees them."""

from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

import yaml


def bundle(source: Path) -> dict[str, Any]:
    source = source.resolve(strict=True)
    root = source.parent
    prefixes = {source: "#"}
    files: dict[str, Any] = {}
    refs: set[str] = set()
    remaining = 5 * 1024 * 1024
    seen: set[int] = set()

    def read(path: Path, depth: int) -> Any:
        nonlocal remaining
        if not path.is_relative_to(root) or not path.is_file():
            raise ValueError("File reference outside spec directory or missing")
        with path.open("rb") as stream:
            data = stream.read(remaining + 1)
        remaining -= len(data)
        if remaining < 0:
            raise ValueError("Spec bundle exceeds 5 MiB")
        obj = yaml.safe_load(data)
        visit(obj, path, depth)
        return obj

    def visit(obj: Any, path: Path, depth: int) -> None:
        if depth > 50:
            raise ValueError("Maximum depth exceeded")
        if not isinstance(obj, (list, dict)):
            return
        if id(obj) in seen:
            raise ValueError("YAML container aliases are unsupported")
        seen.add(id(obj))
        if isinstance(obj, list):
            for value in obj:
                visit(value, path, depth + 1)
            return
        if any(k in obj for k in ("$dynamicRef", "$recursiveRef")):
            raise ValueError("Dynamic references are unsupported")
        if "$ref" in obj:
            ref = obj["$ref"]
            if not isinstance(ref, str):
                raise ValueError("Expected a string reference")
            parts = urlsplit(ref)
            if parts.scheme or parts.netloc or parts.query or parts.path.startswith("/"):
                raise ValueError("Remote or absolute reference blocked")
            target = (path.parent / unquote(parts.path)).resolve() if parts.path else path
            if parts.fragment and not parts.fragment.startswith("/"):
                raise ValueError("Only JSON pointer fragments are supported")
            if target not in prefixes:
                key = str(len(prefixes))
                prefixes[target] = "#/x-sentinel-files/" + key
                files[key] = read(target, depth + 1)
            obj["$ref"] = prefixes[target] + parts.fragment
            refs.add(obj["$ref"])
            if len(refs) > 500:
                raise ValueError("Too many references")
        for child in obj.values():
            visit(child, path, depth + 1)

    spec = read(source, 0)
    if not isinstance(spec, dict) or "x-sentinel-files" in spec:
        raise ValueError("Invalid spec root")
    if files:
        spec["x-sentinel-files"] = files
    check_reference_depth(spec)
    return spec


def check_reference_depth(spec: dict[str, Any]) -> None:
    """Follow pointer edges too. A back edge ends a recursive schema branch."""
    active: set[int] = set()
    heights: dict[int, int] = {}

    def resolve(ref: str) -> Any:
        node: Any = spec
        for part in unquote(ref[1:]).split("/")[1:]:
            token = part.replace("~1", "/").replace("~0", "~")
            if isinstance(node, dict) and token in node:
                node = node[token]
            elif isinstance(node, list) and token.isdecimal() and int(token) < len(node):
                node = node[int(token)]
            else:
                raise ValueError("Unresolved JSON pointer")
        return node

    def walk(node: Any, depth: int) -> int:
        if not isinstance(node, (dict, list)) or id(node) in active:
            return 0
        if depth > 50:
            raise ValueError("Reference depth exceeded")
        if id(node) not in heights:
            active.add(id(node))
            children = node.values() if isinstance(node, dict) else node
            height = max((walk(child, depth) for child in children), default=0)
            if isinstance(node, dict) and "$ref" in node:
                height = max(height, 1 + walk(resolve(node["$ref"]), depth + 1))
            active.remove(id(node))
            heights[id(node)] = height
        if depth + heights[id(node)] > 50:
            raise ValueError("Reference depth exceeded")
        return heights[id(node)]

    walk(spec, 0)
