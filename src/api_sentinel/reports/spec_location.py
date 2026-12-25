"""Where a SARIF result points: the tested OpenAPI document and the operation's line."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import unquote

import yaml

from api_sentinel.contracts.api import Operation

# Named when nothing is known about where the document came from.
UNNAMED = "openapi.json"


@dataclass(frozen=True)
class Region:
    """One line of the document. The default stands for a line that is not known."""

    line: int = 1
    start_column: int = 1
    end_column: int = 2


@dataclass(frozen=True)
class SpecLocation:
    # A relative POSIX path or a file name. The report masks and encodes it when it is written.
    name: str = UNNAMED
    regions: Mapping[str, Region] = field(default_factory=dict)  # by operation ID


def local_spec(
    path: Path, operations: Iterable[Operation], root: Path | None = None
) -> SpecLocation:
    """A file under the root (the working directory) keeps its path and operation lines."""
    resolved = path.resolve()
    base = (root or Path.cwd()).resolve()
    if not resolved.is_relative_to(base):
        # A path outside the checkout means nothing there and may name the home directory.
        return SpecLocation(resolved.name)
    name = resolved.relative_to(base).as_posix()
    return SpecLocation(name, operation_regions(resolved, operations))


def stored_spec(source_kind: str, source_ref: str) -> SpecLocation:
    """A stored version keeps a URL or a file name, never the file itself."""
    if source_kind == "url":
        _, _, address = source_ref.partition("://")
        _, _, path = address.partition("/")
        name = unquote(path.rsplit("/", 1)[-1])
    else:
        # An upload or paste in the dashboard records only its kind.
        name = "" if source_ref == source_kind else source_ref
    return SpecLocation(name or UNNAMED)


def _entry(node: yaml.Node | None, name: str) -> tuple[yaml.Node, yaml.Node] | None:
    if not isinstance(node, yaml.MappingNode):
        return None
    # A repeated key takes its last value, as it does when the document is loaded.
    return next(((key, value) for key, value in reversed(node.value) if key.value == name), None)


def _child(node: yaml.Node | None, name: str) -> yaml.Node | None:
    found = _entry(node, name)
    if found:
        return found[1]
    if isinstance(node, yaml.SequenceNode) and name.isdecimal() and int(name) < len(node.value):
        item: yaml.Node = node.value[int(name)]
        return item
    return None


def _follow(root: yaml.Node | None, node: yaml.Node | None) -> yaml.Node | None:
    """Follow a path item's references within this file. Another file has no line here."""
    seen: set[str] = set()
    while found := _entry(node, "$ref"):
        ref = found[1].value
        if not isinstance(ref, str) or not ref.startswith("#/") or ref in seen:
            return None
        seen.add(ref)
        node = root
        for part in unquote(ref[2:]).split("/"):
            node = _child(node, part.replace("~1", "/").replace("~0", "~"))
    return node


def operation_regions(path: Path, operations: Iterable[Operation]) -> dict[str, Region]:
    """The method key of each operation that this file defines."""
    try:
        text = path.read_text(encoding="utf-8-sig")
        root = yaml.compose(text, Loader=yaml.SafeLoader)
    except (OSError, UnicodeError, yaml.YAMLError, RecursionError):
        return {}  # Results then point at line 1. A report is never lost over a line number.
    paths = _child(root, "paths")
    found = {}
    for operation in operations:
        item = _follow(root, _child(paths, operation.path))
        if entry := _entry(item, operation.method.lower()):
            start, end = entry[0].start_mark.index, entry[0].end_mark.index
            # Count only newlines, as code scanning does. YAML also breaks lines at U+2028.
            column = start - text.rfind("\n", 0, start)
            found[operation.operation_id] = Region(
                text.count("\n", 0, start) + 1, column, column + end - start
            )
    return found
