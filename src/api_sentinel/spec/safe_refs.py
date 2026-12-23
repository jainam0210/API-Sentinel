"""Bundle local files into fragment-only references before a library sees them."""

import re
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urldefrag, urljoin, urlsplit

import yaml

from api_sentinel.security.fetch import MAX_BYTES, fetch
from api_sentinel.security.targets import Pins, origin

type Source = Path | str | None


def pointer(spec: dict[str, Any], ref: str) -> Any:
    node: Any = spec
    for part in unquote(ref[1:]).split("/")[1:]:
        token = part.replace("~1", "/").replace("~0", "~")
        if isinstance(node, dict) and token in node:
            node = node[token]
        elif (
            isinstance(node, list)
            and re.fullmatch(r"0|[1-9][0-9]*", token)
            and len(token) <= len(str(len(node)))
            and int(token) < len(node)
        ):
            node = node[int(token)]
        else:
            raise ValueError("Unresolved JSON pointer")
    return node


def bundle(
    source: Source,
    *,
    stored: bool = False,
    data: bytes | None = None,
    hosts: tuple[str, ...] = (),
    pins: Pins | None = None,
) -> dict[str, Any]:
    if isinstance(source, Path):
        source = source.resolve(strict=True)
    root = source.parent if isinstance(source, Path) else None
    pins = pins or Pins()
    prefixes: dict[Source, str] = {source: "#"}
    files: dict[str, Any] = {}
    refs: set[str] = set()
    remaining = MAX_BYTES
    locations: dict[int, str] = {}
    seen: set[int] = set()

    def read(path: Source, depth: int) -> Any:
        nonlocal remaining
        if isinstance(path, Path):
            if root is None or not path.is_relative_to(root) or not path.is_file():
                raise ValueError("File reference outside spec directory or missing")
            with path.open("rb") as stream:
                raw = stream.read(remaining + 1)
        elif isinstance(path, str):
            raw = fetch(path, pins)
        elif data is not None:
            raw = data
        else:
            raise ValueError("Missing source")
        remaining -= len(raw)
        if remaining < 0:
            raise ValueError("Spec bundle exceeds 5 MiB")
        # Reject aliases before constructing mappings (including YAML merge keys).
        for event in yaml.parse(raw, Loader=yaml.SafeLoader):
            if isinstance(event, yaml.events.AliasEvent):
                line = event.start_mark.line + 1 if event.start_mark else 1
                message = f"YAML aliases are unsupported at line {line}"
                raise ValueError(message)  # noqa: TRY004 - located input error
        obj = yaml.safe_load(raw)
        visit(obj, path, depth, prefixes[path][1:])
        return obj

    def visit(obj: Any, path: Source, depth: int, location: str) -> None:
        if depth > 50:
            raise ValueError(f"{location or '/'} Maximum depth exceeded")
        if not isinstance(obj, (list, dict)):
            return
        if id(obj) in seen:
            raise ValueError(f"{location or '/'} YAML container aliases are unsupported")
        seen.add(id(obj))
        if isinstance(obj, list):
            for idx, value in enumerate(obj):
                visit(value, path, depth + 1, f"{location}/{idx}")
            return
        if any(k in obj for k in ("$dynamicRef", "$recursiveRef", "$id", "externalValue")):
            raise ValueError(f"{location or '/'} Dynamic references are unsupported")
        if "$ref" in obj:
            locations[id(obj)] = location + "/$ref"
            try:
                rewrite(obj, path, depth)
            except (ValueError, OSError) as exc:
                reason = str(exc) if isinstance(exc, ValueError) else "Reference unavailable"
                raise ValueError(f"{location}/$ref {reason}") from None
        for key, child in obj.items():
            token = str(key).replace("~", "~0").replace("/", "~1")
            visit(child, path, depth + 1, f"{location}/{token}")

    def rewrite(obj: dict[str, Any], path: Source, depth: int) -> None:
        ref = obj["$ref"]
        if not isinstance(ref, str):
            raise ValueError("Expected a string reference")  # noqa: TRY004 - located input error
        base, fragment = urldefrag(ref)
        target: Source = path
        if base:
            if isinstance(path, str) or urlsplit(base).scheme:
                target = urljoin(path if isinstance(path, str) else "", base)
                if origin(target)[1] not in hosts:
                    raise ValueError("Remote reference blocked")
            elif isinstance(path, Path) and not base.startswith("/") and not urlsplit(base).query:
                target = (path.parent / unquote(base)).resolve()
            else:
                raise ValueError("Unconfined reference blocked")
        if fragment and not fragment.startswith("/"):
            raise ValueError("Only JSON pointer fragments are supported")
        if target not in prefixes:
            key = str(len(prefixes))
            prefixes[target] = "#/x-sentinel-files/" + key
            files[key] = read(target, depth + 1)
        obj["$ref"] = prefixes[target] + fragment
        refs.add(obj["$ref"])
        if len(refs) > 500:
            raise ValueError("Too many references")

    spec = read(source, 0)
    if not isinstance(spec, dict) or (not stored and "x-sentinel-files" in spec):
        raise ValueError("Invalid spec root")
    if files:
        spec["x-sentinel-files"] = files
    check_reference_depth(spec, locations)
    return spec


def check_reference_depth(spec: dict[str, Any], locations: dict[int, str]) -> None:
    """Follow pointer edges too. A back edge ends a recursive schema branch."""
    active: set[int] = set()
    heights: dict[int, int] = {}

    def walk(node: Any, depth: int, at: str) -> int:
        if not isinstance(node, (dict, list)) or id(node) in active:
            return 0
        if depth > 50:
            raise ValueError(f"{at} Reference depth exceeded")
        if id(node) not in heights:
            active.add(id(node))
            children = node.values() if isinstance(node, dict) else node
            height = max((walk(child, depth, at) for child in children), default=0)
            if isinstance(node, dict) and "$ref" in node:
                try:
                    target = pointer(spec, node["$ref"])
                except ValueError:
                    raise ValueError(f"{locations[id(node)]} Unresolved JSON pointer") from None
                height = max(height, 1 + walk(target, depth + 1, locations[id(node)]))
            active.remove(id(node))
            heights[id(node)] = height
        if depth + heights[id(node)] > 50:
            at = locations.get(id(node), at)
            raise ValueError(f"{at} Reference depth exceeded")
        return heights[id(node)]

    walk(spec, 0, "/")
