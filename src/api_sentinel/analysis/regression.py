"""Compare stored observations and matched replay results."""

import json
import math
import random
import re
from collections import Counter, defaultdict, deque
from collections.abc import Iterable, Sequence
from statistics import median
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, JsonValue

from api_sentinel.contracts.config import RunConfig
from api_sentinel.contracts.results import (
    CaseRecord,
    Change,
    Comparison,
    DynamicKeys,
    Evidence,
    Failure,
    RegressionReport,
    VolatilePath,
)

from .classify import RULES, TRANSPORT, Finding, temporary_response
from .fingerprint import violation
from .response_keys import child, declared_names, locate


class RegressionOptions(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True, allow_inf_nan=False)
    corpus_per_op: int = Field(default=25, ge=0)
    relative_latency_threshold: float = Field(default=0.25, ge=0)


def options(config: RunConfig) -> RegressionOptions:
    return RegressionOptions.model_validate(
        config.strategies.positive.options.get("regression", {})
    )


def failed(case: CaseRecord) -> bool:
    return any(check.result == "fail" for check in case.checks)


def auxiliary(case: CaseRecord) -> bool:
    """A read that proves ownership, or a reset. It belongs to no step, so it is not replayed."""
    return case.step_index is None and (case.sequence_id is not None or case.phase == "stateful")


def corpus(
    cases: Iterable[CaseRecord],
    seed: int,
    *,
    corpus_per_op: int = 25,
    failing_ids: Iterable[str] = (),
    include_sequences: bool = False,
) -> list[CaseRecord]:
    protected = set(failing_ids)
    random_source = random.Random(seed)
    cases = [case for case in cases if not auxiliary(case)]
    selected = []
    passing: dict[str, list[CaseRecord]] = defaultdict(list)

    # Repeats of one request are told apart by when they were sent. IDs are random, so
    # ordering by them would keep a different repeat, and reply, on every identical run.
    def order(item: CaseRecord) -> tuple[str, str, float, str]:
        sent = item.timestamp.timestamp() if item.timestamp else 0.0
        return item.operation_id, request_key(item), sent, item.id

    for case in sorted(cases, key=order):
        if failed(case) or case.id in protected:
            selected.append(case)
        else:
            passing[case.operation_id].append(case)
    for group in passing.values():
        selected.extend(random_source.sample(group, min(len(group), corpus_per_op)))
    if include_sequences:
        picked = {item.id for item in selected}
        needed = {item.sequence_id for item in selected if item.sequence_id is not None}
        steps: dict[str, list[CaseRecord]] = {}
        for item in cases:
            if item.sequence_id in needed:
                steps.setdefault(item.sequence_id, []).append(item)
        # Replay gives each run of equal sequence IDs its own resources, so every sequence
        # must appear once, whole and in step order.
        selected = []
        for item in cases:
            if item.sequence_id is None:
                if item.id in picked:
                    selected.append(item)
            elif sequence := steps.pop(item.sequence_id, None):
                selected.extend(sorted(sequence, key=lambda step: step.step_index or 0))
    return selected


def request_key(case: CaseRecord) -> str:
    return json.dumps(
        [case.operation_id, case.step_index, case.request.model_dump(mode="json")],
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )


def pointer(parts: tuple[str, ...]) -> str:
    return "".join("/" + part.replace("~", "~0").replace("/", "~1") for part in parts)


_JSONPATH = re.compile(r"\.([A-Za-z_][\w-]*|\*)|\[(\d+|\*)\]|\[['\"]([^'\"]+)['\"]\]")


def path_parts(path: str) -> tuple[str, ...]:
    if path.startswith("/"):
        return tuple(part.replace("~1", "/").replace("~0", "~") for part in path[1:].split("/"))
    if not path.startswith("$"):
        raise ValueError("Expected a JSONPath or JSON pointer")
    parts = []
    end = 1
    for match in _JSONPATH.finditer(path, end):
        if match.start() != end:
            raise ValueError("Unsupported volatile JSONPath")
        parts.append(next(group for group in match.groups() if group is not None))
        end = match.end()
    if end != len(path):
        raise ValueError("Unsupported volatile JSONPath")
    return tuple(parts)


type Path = tuple[str, ...]
type Source = Literal["configured", "detected", "heuristic"]
type Kind = Literal["value", "type", "presence"]
SOURCES: tuple[Source, ...] = ("configured", "detected", "heuristic")
KINDS: tuple[Kind, ...] = ("value", "type", "presence")
_HEURISTIC = re.compile(
    r"^(?:timestamp|created_?at|updated_?at|uuid|id|request[-_]?id|trace[-_]?id|(?:.*[-_])?token)$",
    re.IGNORECASE,
)
_UUID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", re.IGNORECASE)
_DATE_TIME = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})")


def leaves(value: JsonValue, path: Path = ()) -> dict[Path, str]:
    if isinstance(value, dict) and value:
        return {
            p: leaf
            for key, child in value.items()
            for p, leaf in leaves(child, (*path, key)).items()
        }
    if isinstance(value, list) and value:
        return {
            p: leaf
            for i, child in enumerate(value)
            for p, leaf in leaves(child, (*path, str(i))).items()
        }
    return {path: json.dumps(value, sort_keys=True)}


def body(case: CaseRecord) -> JsonValue:
    if case.response is None or case.response.body_truncated:
        return None
    value = case.response.body
    media = (case.response.content_type or "").split(";", 1)[0].strip().lower()
    if isinstance(value, str) and (media == "application/json" or media.endswith("+json")):
        try:
            decoded: JsonValue = json.loads(value)
        except (ValueError, RecursionError):
            return value
        return decoded
    return value


def map_keys(*cases: CaseRecord) -> list[DynamicKeys]:
    """The objects either response schema described as a map when its response was checked."""
    return [key for case in cases for check in case.checks for key in check.dynamic_keys]


def volatile_paths(
    first: CaseRecord,
    second: CaseRecord,
    configured: Iterable[str] = (),
) -> dict[str, Source]:
    result: dict[str, Source] = {pointer(path_parts(path)): "configured" for path in configured}
    if any(
        case.response is None
        or case.response.body_truncated
        or case.response.status >= 500
        or case.kind == "negative"
        or failed(case)
        or environment_case(case)
        for case in (first, second)
    ):
        return result
    bodies = body(first), body(second)
    left, right = map(leaves, bodies)
    keys = map_keys(first, second)
    for path in sorted(left.keys() | right.keys()):
        location = pointer(path)
        if location in result:
            continue
        sample = (left.get(path) or right.get(path) or "").strip('"')
        if (
            (path and _HEURISTIC.fullmatch(path[-1]))
            or _UUID.fullmatch(sample)
            or _DATE_TIME.fullmatch(sample)
        ):
            result[location] = "heuristic"
        elif path not in left or path not in right:
            # A map entry that only one reply has makes every entry like it volatile.
            source = bodies[0] if path in left else bodies[1]
            result[pointer(shown_path(source, path, keys))] = "detected"
        elif left[path] != right[path]:
            result[location] = "detected"
    return result


def skeleton(value: JsonValue) -> JsonValue:
    if isinstance(value, dict):
        return {key: skeleton(child) for key, child in sorted(value.items())}
    if isinstance(value, list):
        return [skeleton(child) for child in value]
    return {type(None): "null", bool: "boolean", int: "integer", float: "number", str: "string"}[
        type(value)
    ]


def combine(shapes: list[JsonValue]) -> JsonValue:
    """One shape for all the entries of a map, however many each side happens to hold."""
    if shapes and all(isinstance(shape, dict) for shape in shapes):
        members: dict[str, list[JsonValue]] = defaultdict(list)
        for shape in shapes:
            for key, value in shape.items() if isinstance(shape, dict) else ():
                members[key].append(value)
        return {key: combine(values) for key, values in sorted(members.items())}
    if shapes and all(isinstance(shape, list) for shape in shapes):
        items = [item for shape in shapes if isinstance(shape, list) for item in shape]
        return {"*": combine(items)} if items else {}
    kinds = sorted({json.dumps(shape) if not isinstance(shape, str) else shape for shape in shapes})
    return "|".join(kinds)


def generalize(shape: JsonValue, names: dict[str, set[str]], path: str = "") -> JsonValue:
    """Collapse the entries of each map in a body shape into one, named *."""
    if isinstance(shape, list):
        return [generalize(item, names, f"{path}/*") for item in shape]
    if not isinstance(shape, dict):
        return shape
    result: dict[str, JsonValue] = {}
    entries = []
    for key, value in shape.items():
        if path in names and key not in names[path]:
            entries.append(generalize(value, names, f"{path}/*"))
        else:
            result[key] = generalize(value, names, child(path, key))
    if entries:
        result["*"] = combine(entries)
    return result


def prune(value: JsonValue, patterns: Iterable[Path]) -> JsonValue:
    """Drop the object members a user declared volatile."""
    patterns = tuple(patterns)
    if isinstance(value, dict):
        kept = {}
        for key, item in value.items():
            inner = [p[1:] for p in patterns if p and p[0] in ("*", key)]
            if () not in inner:
                kept[key] = prune(item, inner)
        return kept
    if isinstance(value, list):
        return [
            prune(item, [p[1:] for p in patterns if len(p) > 1 and p[0] in ("*", str(i))])
            for i, item in enumerate(value)
        ]
    return value


def covered(path: Path, patterns: Iterable[Path]) -> bool:
    """Whether a pattern names this path or an object that contains it."""
    return any(
        len(pattern) <= len(path)
        and all(part == "*" or part == actual for part, actual in zip(pattern, path))
        for pattern in patterns
    )


def signature(
    case: CaseRecord,
    names: dict[str, set[str]] | None = None,
    configured: Iterable[Path] = (),
) -> dict[str, JsonValue]:
    response = case.response
    return {
        "status": response.status if response else None,
        "content_type": (response.content_type or "").partition(";")[0].strip().lower()
        if response
        else None,
        "body": generalize(skeleton(prune(body(case), configured)), names or {}),
        "body_truncated": response.body_truncated if response else None,
        "checks": {check.name: check.result for check in case.checks},
    }


def field_diff(
    old: JsonValue, new: JsonValue, path: Path = (), configured: Sequence[Path] = ()
) -> dict[str, JsonValue]:
    if path[:1] == ("body",) and covered(path[1:], configured):
        return {}
    if isinstance(old, dict) and isinstance(new, dict):
        result: dict[str, JsonValue] = {}
        for key in sorted(old.keys() | new.keys()):
            inner = (*path, key)
            if key in old and key in new:
                result.update(field_diff(old[key], new[key], inner, configured))
            # An empty map or list of entries does not describe its entries.
            elif key != "*" and not (path[:1] == ("body",) and covered(inner[1:], configured)):
                result[pointer(inner)] = (
                    {"added": new[key]} if key in new else {"removed": old[key]}
                )
        return result
    if isinstance(old, list) and isinstance(new, list):
        return field_diff(
            {str(i): value for i, value in enumerate(old)},
            {str(i): value for i, value in enumerate(new)},
            path,
            configured,
        )
    return {pointer(path): {"old": old, "new": new}} if old != new else {}


def environment_case(case: CaseRecord) -> bool:
    return temporary_response(case) or any(
        check.name in TRANSPORT and check.result == "fail" for check in case.checks
    )


def shown_path(value: JsonValue, path: Path, keys: Sequence[DynamicKeys]) -> Path:
    """The path of a value in a body, with every key that is data written as *."""
    typed: list[str | int] = []
    for token in path:
        if isinstance(value, list):
            typed.append(int(token))
            value = value[int(token)]
        elif isinstance(value, dict):
            typed.append(token)
            value = value[token]
    return path_parts(locate(typed, keys)) if typed else ()


def scalar_changes(
    old: JsonValue, new: JsonValue, ignored: Iterable[Path], keys: Sequence[DynamicKeys] = ()
) -> tuple[dict[str, JsonValue], dict[str, Path]]:
    """The changed values by location, and the ignored ones with the path that hid each."""
    left, right = leaves(old), leaves(new)
    ignored = tuple(ignored)
    changes: dict[str, JsonValue] = {}
    hidden: dict[str, Path] = {}
    for path in sorted(left.keys() & right.keys()):
        if left[path] == right[path]:
            continue
        before, after = json.loads(left[path]), json.loads(right[path])
        if type(before) is type(after) and not isinstance(before, (dict, list)):
            where = pointer(("body", *shown_path(old, path, keys)))
            rule = next((item for item in ignored if covered(path, [item])), None)
            if rule is None:
                changes.setdefault(where, {"old": before, "new": after})
            else:
                hidden.setdefault(where, rule)
    return changes, hidden


def general_path(path: Path, bodies: Iterable[JsonValue], names: dict[str, set[str]]) -> Path:
    """A volatile path with list positions and keys that are data written as *."""
    nodes = list(bodies)
    result: Path = ()
    for token in path:
        at = pointer(result)
        is_data = at in names and token not in names[at]
        listed = any(isinstance(node, list) for node in nodes)
        result = (*result, "*" if listed or is_data else token)
        inner: list[JsonValue] = []
        for node in nodes:
            if isinstance(node, list):
                inner.extend(item for i, item in enumerate(node) if token in ("*", str(i)))
            elif isinstance(node, dict):
                inner.extend(item for key, item in node.items() if token in ("*", key))
        nodes = inner
    return result


def hiding_path(location: str, configured: Sequence[Path]) -> Path:
    """The configured path behind a hidden type or presence change. Its location may hold *."""
    path = path_parts(location)[1:]
    matches = [
        rule
        for rule in configured
        if all("*" in (part, actual) or part == actual for part, actual in zip(rule, path))
    ]
    covering = (rule for rule in matches if len(rule) <= len(path))
    return next(covering, (matches or configured)[0])


def volatile_summary(hidden: dict[tuple[Source, str], Counter[Kind]]) -> list[VolatilePath]:
    """Every ignored path: by source, and within a source those that hid the most first."""
    return [
        VolatilePath(
            path=path,
            source=source,
            value_changes=counts["value"],
            type_changes=counts["type"],
            presence_changes=counts["presence"],
        )
        for (source, path), counts in sorted(
            hidden.items(),
            key=lambda item: (SOURCES.index(item[0][0]), -item[1].total(), item[0][1]),
        )
    ]


def mann_whitney(left: Sequence[float], right: Sequence[float]) -> float:
    """Two-sided normal approximation for n >= 20 with tie and continuity corrections."""
    n, m = len(left), len(right)
    counts = Counter([*left, *right])
    left_counts = Counter(left)
    rank_start, rank_sum, tie_sum = 1, 0.0, 0
    for value, count in sorted(counts.items()):
        rank_sum += left_counts[value] * (rank_start + (count - 1) / 2)
        rank_start += count
        tie_sum += count**3 - count
    total = n + m
    variance = n * m / 12 * (total + 1 - tie_sum / (total * (total - 1)))
    if variance <= 0:
        return 1.0
    u = rank_sum - n * (n + 1) / 2
    z = max(0.0, abs(u - n * m / 2) - 0.5) / math.sqrt(variance)
    return math.erfc(z / math.sqrt(2))


def evidence(case: CaseRecord) -> Evidence:
    response = case.response
    paths = (
        violation(check.name, check.message)[0] for check in case.checks if check.result == "fail"
    )
    return Evidence(
        case_id=case.id,
        status=response.status if response else None,
        content_type=response.content_type if response else None,
        schema_path=next((path for path in paths if path), None),
        elapsed_ms=case.elapsed_ms,
    )


def finding_for(old: CaseRecord, new: CaseRecord) -> Finding | None:
    """What the failing side failed, the current one first. Passing pairs have none."""
    for case in (new, old):
        for check in case.checks:
            if check.result == "fail":
                name = {"auth_enforcement": "ignored_auth"}.get(check.name, check.name)
                return RULES.get(
                    name,
                    Finding(
                        "invariant_violation",
                        "potential_implementation_defect",
                        "The response violated a configured invariant.",
                    ),
                )
    return None


def attach_failures(
    report: RegressionReport, baseline: Sequence[Failure], current: Sequence[Failure]
) -> RegressionReport:
    """Link each finding to the failures recorded for its two requests, where there are any."""
    before, after = [
        {
            case_id: failure
            for failure in reversed(failures)
            for case_id in (failure.original_case_id, failure.minimized_case_id)
            if case_id
        }
        for failures in (baseline, current)
    ]
    for changes in (
        report.newly_failing,
        report.resolved,
        report.persistent,
        report.behaviour_changed,
        report.status_changed,
    ):
        for index, change in enumerate(changes):
            if change.baseline is None or change.current is None:
                continue
            old = before.get(change.baseline.case_id or "")
            new = after.get(change.current.case_id or "")
            update: dict[str, object] = {
                "baseline": change.baseline.model_copy(
                    update={"failure_id": old.id if old else None}
                ),
                "current": change.current.model_copy(
                    update={"failure_id": new.id if new else None}
                ),
            }
            if shown := new or old:
                update.update(category=shown.category, explanation=shown.explanation)
            changes[index] = change.model_copy(update=update)
    return report


def compare(
    request: Comparison,
    baseline: Sequence[CaseRecord],
    current: Sequence[CaseRecord],
    *,
    ignore_volatile: Iterable[str] = (),
    baseline_replays: dict[str, tuple[CaseRecord, CaseRecord]] | None = None,
    relative_threshold: float = 0.25,
) -> RegressionReport:
    report = RegressionReport(
        **request.model_dump(),
        id=uuid4().hex,
        newly_failing=[],
        resolved=[],
        persistent=[],
        behaviour_changed=[],
        status_changed=[],
        latency_changed=[],
        insufficient_samples=[],
    )
    configured = tuple(ignore_volatile)
    configured_paths = [path_parts(path) for path in configured]
    hidden: dict[tuple[Source, str], Counter[Kind]] = {
        ("configured", pointer(path)): Counter() for path in configured_paths
    }
    baseline_replays = baseline_replays or {}
    matched: dict[str, deque[CaseRecord]] = defaultdict(deque)
    for case in current:
        matched[request_key(case)].append(case)
    # Latency pairs come from the same request on both sides, so a different mix of requests
    # cannot look like a slower operation.
    elapsed: dict[str, list[tuple[float, float]]] = defaultdict(list)
    compared = 0
    for old in baseline:
        candidates = matched.get(request_key(old))
        if not candidates:
            report.unmatched += 1
            continue
        new = candidates.popleft()
        finding = finding_for(old, new)
        change = Change(
            operation_id=old.operation_id,
            case_id=old.id,
            method=old.request.method,
            path=old.request.path_template,
            category=finding.category if finding else None,
            explanation=finding.explanation if finding else None,
            baseline=evidence(old),
            current=evidence(new),
        )
        if old.response is None or environment_case(old):
            report.no_response += 1
            continue
        if new.response is None:
            report.status_changed.append(
                change.model_copy(update={"fields": {"old": old.response.status, "new": None}})
            )
            compared += 1
            continue
        if environment_case(new):
            report.no_response += 1
            continue
        compared += 1
        elapsed[old.operation_id].append((old.elapsed_ms, new.elapsed_ms))
        if failed(new):
            (report.persistent if failed(old) else report.newly_failing).append(change)
        elif failed(old):
            report.resolved.append(change)
        first, second = baseline_replays.get(old.id, (old, old))
        volatile = volatile_paths(first, second, configured)
        bodies = body(first), body(second)
        volatile_names = declared_names(map_keys(first, second, old, new))
        rules: dict[Path, Counter[Kind]] = {}
        for location, source in volatile.items():
            path = path_parts(location) if location else ()
            shown = path if source == "configured" else general_path(path, bodies, volatile_names)
            rules[path] = hidden.setdefault((source, pointer(shown)), Counter())
        keys = map_keys(old, new)
        names = declared_names(keys)
        old_sig, new_sig = [signature(case, names, configured_paths) for case in (old, new)]
        if old_sig["status"] != new_sig["status"]:
            report.status_changed.append(
                change.model_copy(
                    update={
                        "fields": {"old": old_sig["status"], "new": new_sig["status"]},
                    }
                )
            )
        fields = field_diff(old_sig, new_sig, configured=configured_paths)
        # A change counts as hidden only if this comparison would otherwise have reported it.
        suppressed: dict[str, tuple[Kind, Path]] = {}
        if configured_paths:
            unfiltered = field_diff(signature(old, names), signature(new, names))
            for location, detail in unfiltered.items():
                if location not in fields:
                    changed = isinstance(detail, dict) and "old" in detail
                    kind: Kind = "type" if changed else "presence"
                    suppressed[location] = kind, hiding_path(location, configured_paths)
        if not old.response.body_truncated and not new.response.body_truncated:
            values, quiet = scalar_changes(body(old), body(new), rules, keys)
            fields.update(values)
            for location, path in quiet.items():
                suppressed.setdefault(location, ("value", path))
        for location, (kind, path) in suppressed.items():
            if location not in fields:
                rules[path][kind] += 1
        if fields:
            report.behaviour_changed.append(change.model_copy(update={"fields": fields}))

    report.volatile_paths = volatile_summary(hidden)
    if baseline and compared < len(baseline) / 2:
        report.warnings.append(
            f"Only {compared} of {len(baseline)} baseline requests were compared, so this "
            "result says little. Run both with the same seed, strategies and limits."
        )
    for operation_id in sorted({case.operation_id for case in (*baseline, *current)}):
        pairs = elapsed.get(operation_id, [])
        left, right = [old for old, _ in pairs], [new for _, new in pairs]
        if len(pairs) < 20:
            report.insufficient_samples.append(operation_id)
            continue
        old_ms, new_ms = median(left), median(right)
        if new_ms > old_ms and new_ms >= old_ms * (1 + relative_threshold):
            p_value = mann_whitney(left, right)
            if p_value < 0.01:
                measured = next(c for c in current if c.operation_id == operation_id)
                report.latency_changed.append(
                    Change(
                        operation_id=operation_id,
                        case_id="",
                        method=measured.request.method,
                        path=measured.request.path_template,
                        fields={
                            "old_median_ms": old_ms,
                            "new_median_ms": new_ms,
                            "p_value": p_value,
                        },
                    )
                )
    return report


def count(number: int, one: str, many: str) -> str:
    return f"{number} {one if number == 1 else many}"


def hidden_changes(paths: Iterable[VolatilePath]) -> str:
    """How many changes the paths hid, such as "3 changes (2 value, 1 type)"."""
    counts: Counter[Kind] = Counter()
    for item in paths:
        counts["value"] += item.value_changes
        counts["type"] += item.type_changes
        counts["presence"] += item.presence_changes
    kinds = ", ".join(f"{counts[kind]} {kind}" for kind in KINDS if counts[kind])
    return count(counts.total(), "change", "changes") + (f" ({kinds})" if kinds else "")


UNKNOWN_VOLATILE = "unknown (this comparison was stored before the ignored paths were recorded)"


def volatile_lines(report: RegressionReport) -> list[str]:
    """One line for each source of volatile paths. The full list is in the reports."""
    if report.volatile_paths is None:
        return [f"Ignored as volatile: {UNKNOWN_VOLATILE}"]
    return [
        f"Ignored as volatile, {source}: {count(len(paths), 'path', 'paths')} "
        f"hid {hidden_changes(paths)}"
        for source in SOURCES
        if (paths := [item for item in report.volatile_paths if item.source == source])
    ]


def comparison_lines(report: RegressionReport) -> list[str]:
    """The summary a terminal prints, with every kind of change and what was not compared."""
    counts = [
        f"{len(report.newly_failing)} newly failing",
        f"{len(report.resolved)} resolved",
        f"{len(report.persistent)} persistent",
        count(len(report.behaviour_changed), "behaviour change", "behaviour changes"),
        count(len(report.status_changed), "status change", "status changes"),
        count(len(report.latency_changed), "latency change", "latency changes"),
    ]
    lines = [f"Against the baseline: {', '.join(counts)}"]
    if report.unmatched or report.no_response:
        lines.append(
            f"Not compared: {count(report.unmatched, 'baseline request', 'baseline requests')} "
            f"not sent again, {report.no_response} without a usable response"
        )
    return [*lines, *volatile_lines(report), *report.warnings]
