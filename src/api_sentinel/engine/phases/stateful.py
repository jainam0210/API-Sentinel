"""Run linked operations through the same bounded transport as individual cases."""

import json
import re
from collections.abc import Callable, Iterable, Mapping
from copy import deepcopy
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, cast
from urllib.parse import urlsplit
from uuid import uuid4

from hypothesis import Phase, seed, settings
from hypothesis.errors import Flaky
from hypothesis.reporting import with_reporter
from schemathesis import GenerationMode

from api_sentinel.contracts import CaseRecord, Operation, RunConfig
from api_sentinel.contracts.results import CheckResult
from api_sentinel.security.redact import sensitive
from api_sentinel.security.targets import origin, selected
from api_sentinel.spec.registry import Registry, resolve
from api_sentinel.spec.safe_refs import pointer

from ..budget import InvalidRun, StopRun
from .generate import Case, property_cases

if TYPE_CHECKING:
    from ..orchestrator import Execution
    from ..transport import Transport


@dataclass(frozen=True)
class Link:
    """One explicit, inferred or user transition with replayable value expressions."""

    source: str
    status: str
    name: str
    target: str
    inferred: bool
    values: tuple[tuple[str, str, str], ...]


def add_links(doc: dict[str, Any], config: RunConfig) -> None:
    rows: Any = config.strategies.stateful.options.get("links", [])
    if not isinstance(rows, list) or any(
        not isinstance(row, dict) or set(row) != {"from", "to", "map"} for row in rows
    ):
        raise ValueError("Each link needs from, to and map")
    for i, row in enumerate(rows):
        left = re.fullmatch(r"([A-Z]+) (/\S*) -> (\w+)", str(row["from"]))
        right = re.fullmatch(r"([A-Z]+) (/\S*)", str(row["to"]))
        if not left or not right:
            raise ValueError("Invalid link operation")
        method, path, status = left.groups()
        verb, dest = right.groups()
        try:
            target = resolve(doc, doc["paths"][dest])[verb.lower()]
            responses = resolve(doc, doc["paths"][path])[method.lower()]["responses"]
            response = responses[status]
        except KeyError:
            raise ValueError("Link refers to an undocumented operation or status") from None
        parameters = row["map"]
        if (
            not isinstance(parameters, dict)
            or not parameters
            or any(
                not re.fullmatch(r"(path|query)\.\w+", k)
                or not isinstance(v, str)
                or not v.startswith("$response.body#/")
                for k, v in parameters.items()
            )
        ):
            raise ValueError("Invalid link map")
        # Copy a shared response before editing so other operations do not gain this link.
        response = responses[status] = deepcopy(resolve(doc, response))
        links = response.setdefault("links", {})
        name = f"sentinel_user_{i}"
        if name in links:
            raise ValueError("Duplicate link")
        escaped = dest.replace("~", "~0").replace("/", "~1")
        links[name] = {
            **(
                {"operationId": target["operationId"]}
                if "operationId" in target
                else {"operationRef": f"#/paths/{escaped}/{verb.lower()}"}
            ),
            "parameters": dict(parameters),
        }


def discover(machine: Any, registry: Registry) -> tuple[Link, ...]:
    """Flatten the library's resolved transitions, including those it inferred."""
    ids = {f"{op.method} {op.path}": op.operation_id for op in registry.operations.values()}
    result = []
    for transitions in machine._transitions.operations.values():
        for link in transitions.outgoing:
            values = [
                (item.container_name, item.name, item.expression)
                for item in link.parameters
                if isinstance(item.expression, str)
            ]
            if isinstance(link.body, dict):
                values.extend(("body", k, v) for k, v in link.body.items() if isinstance(v, str))
            result.append(
                Link(
                    ids[link.source.label],
                    str(link.status_code),
                    link.name,
                    ids[link.target.label],
                    link.is_inferred,
                    tuple(values),
                )
            )
    return tuple(result)


def applicable(links: tuple[Link, ...], record: CaseRecord) -> list[Link]:
    if not record.response:
        return []
    status = str(record.response.status)
    rows = [link for link in links if link.source == record.operation_id]
    for key in (status, status[0] + "XX", "DEFAULT"):
        if found := [link for link in rows if link.status.upper() == key]:
            return found
    return []


def value(expression: str, record: CaseRecord) -> str | int | None:
    """Read one identifier from a redacted capture. Wildcards and masked values stay unknown."""
    source: Any = None
    if expression.startswith("$response.body#/") and record.response:
        source, ref = record.response.body, expression[14:]
    elif expression.startswith("$request.path."):
        source, ref = record.request.path, "#/" + expression[14:]
    else:
        return None
    if not isinstance(source, (dict, list)):
        return None
    try:
        found = pointer(cast(dict[str, Any], source), ref)
    except ValueError:
        return None
    if isinstance(found, bool) or not isinstance(found, (str, int)):
        return None
    return found if re.fullmatch(r"[\w~-]+(?:\.[\w~-]+)*", str(found)) else None


@dataclass(frozen=True)
class Deletion:
    target: Operation
    params: dict[str, Any]
    inferred: bool
    field: str
    identifier: str


def linked_path(link: Link, record: CaseRecord, target: Operation) -> dict[str, Any] | None:
    """Every path parameter of the resource a link names, or None if any part is unknown.

    Nested collections share their parent identifiers with the source request. A parameter
    that the link maps must resolve: the source value may name a different parent.
    """
    names = re.findall(r"{([^}]+)}", target.path)
    mapped = {
        name: value(expression, record)
        for location, name, expression in link.values
        if location == "path_parameters"
    }
    params = {k: v for k, v in record.request.path.items() if k in names} | mapped
    if not mapped or set(params) != set(names) or any(v is None for v in params.values()):
        return None
    return params


def deletions(links: tuple[Link, ...], record: CaseRecord, registry: Registry) -> list[Deletion]:
    """Find delete calls that may address the resource in this create response."""
    result = []
    source = registry.operations[record.operation_id]
    for link in applicable(links, record):
        target = registry.operations[link.target]
        if not removes(link, source, target):
            continue
        params = linked_path(link, record, target)
        if params is None:
            continue
        # The last parameter identifies the resource itself. Earlier ones name its parents.
        own = re.findall(r"{([^}]+)}", target.path)[-1]
        field = next(
            (
                expression.rpartition("/")[2]
                for location, name, expression in link.values
                if location == "path_parameters" and name == own
            ),
            "",
        )
        result.append(Deletion(target, params, link.inferred, field, str(params[own])))
    # Declared links are statements by the spec or the user, so they outrank a guess.
    return sorted(result, key=lambda item: item.inferred)


def lists(body: Any, field: str, identifier: str) -> bool:
    if isinstance(body, dict):
        return str(body.get(field)) == identifier or any(
            lists(item, field, identifier) for item in body.values()
        )
    return isinstance(body, list) and any(lists(item, field, identifier) for item in body)


def collections(body: Any, path: tuple[str, ...] = ()) -> dict[tuple[str, ...], list[Any]]:
    """The arrays of a listing by location. Arrays inside a row belong to that row."""
    if isinstance(body, list):
        return {path: body}
    found: dict[tuple[str, ...], list[Any]] = {}
    if isinstance(body, dict):
        for key, item in body.items():
            found.update(collections(item, (*path, key)))
    return found


def appeared(
    before: Any, after: Any, field: str, identifier: str, marks: Mapping[str, str]
) -> bool:
    """Whether one new row has this identifier and the value only this create sent.

    A listing may be one page of a collection, so a row that was missing from it may still
    have existed. Every earlier row must remain listed, or the page has moved.
    """
    if not marks or lists(before, field, identifier):
        return False
    old = collections(before)
    hits = [
        (path, row)
        for path, rows in collections(after).items()
        for row in rows
        if isinstance(row, dict) and str(row.get(field)) == identifier
    ]
    if len(hits) != 1 or hits[0][0] not in old:
        return False
    path, row = hits[0]
    listed = {str(item.get(field)) for item in collections(after)[path] if isinstance(item, dict)}
    if any(
        not isinstance(item, dict) or field not in item or str(item[field]) not in listed
        for item in old[path]
    ):
        return False
    # The API may change the case of a value or leave some fields out of a listing.
    echoed = [str(row[name]).casefold() == text for name, text in marks.items() if name in row]
    return bool(echoed) and all(echoed)


# Keywords that can make a changed or added property invalid.
CONDITIONS = {"not", "if", "oneOf", "anyOf", "maxProperties", "propertyNames"} | {
    "dependencies",
    "dependentRequired",
    "dependentSchemas",
}


FIXED = {"enum", "const", "pattern", "format", "readOnly", "allOf"}
MARK = 32
SHORTEST_MARK = 12


def free_text(
    doc: dict[str, Any], op: Operation, media_type: str | None, body: Mapping[str, Any]
) -> dict[str, int]:
    """Properties of this body that can take any string, with the length of a value for each.

    Only valid parts are offered: a string within its limits, or an optional property that is
    absent. Replacing them cannot repair what a negative case broke.
    """
    request: Any = op.request
    schema = request.get("content", {}).get(media_type, {}).get("schema")
    for item in request.get("parameters", []):  # Swagger 2
        schema = item.get("schema") if item.get("in") == "body" else schema
    if not isinstance(schema, dict):
        return {}
    parts = [resolve(doc, schema)]
    parts.extend(resolve(doc, item) for item in parts[0].get("allOf", []))
    if any(CONDITIONS & part.keys() for part in parts):
        return {}
    found: dict[str, int] = {}
    repeated = set()
    required = {name for part in parts for name in part.get("required", [])}
    for part in parts:
        for name, entry in part.get("properties", {}).items():
            if name in found:
                repeated.add(name)
            found[name] = 0
            item = resolve(doc, entry) if isinstance(entry, dict) else {}
            length = min(MARK, item.get("maxLength", MARK))
            sent = body.get(name)
            valid = (
                isinstance(sent, str)
                and item.get("minLength", 0) <= len(sent) <= item.get("maxLength", len(sent))
                if name in body
                else name not in required
            )
            if (
                valid
                and item.get("type") in ("string", ["string", "null"])
                and not (CONDITIONS | FIXED) & item.keys()
                and item.get("minLength", 0) <= length >= SHORTEST_MARK
                and not sensitive(name)  # A masked capture cannot be compared.
            ):
                found[name] = length
    return {name: size for name, size in found.items() if size and name not in repeated}


def removes(link: Link, source: Operation, target: Operation) -> bool:
    # An inferred link can name an unrelated resource, such as the book in an order.
    # A direct child path is necessary but never proves that the run created the row.
    return target.method == "DELETE" and (
        not link.inferred
        or re.fullmatch(re.escape(source.path.rstrip("/")) + r"/{[^/}]+}", target.path) is not None
    )


def resource(operation: str, params: Mapping[str, Any]) -> tuple[str, str]:
    return operation, json.dumps({k: str(v) for k, v in params.items()}, sort_keys=True)


class Rebinder:
    """Replace recorded identifiers with the ones produced by a fresh replay."""

    def __init__(self, links: tuple[Link, ...], registry: Registry):
        self.links = links
        self.registry = registry
        self.fresh: dict[tuple[str, str, str, str], str | int | None] = {}

    def apply(self, case: Case, operation: str) -> None:
        for location in ("path_parameters", "query", "body"):
            fields = getattr(case, location)
            if not isinstance(fields, Mapping):
                continue
            changes = {}
            for name, old in fields.items():
                key = (operation, location, name, str(old))
                if key in self.fresh:
                    if self.fresh[key] is None:
                        raise ValueError("Replay did not produce a required resource ID")
                    changes[name] = self.fresh[key]
            if changes:
                setattr(case, location, {**fields, **changes})

    def observe(self, old: CaseRecord, new: CaseRecord) -> None:
        for link in applicable(self.links, old):
            path = self.registry.operations[link.target].path
            # Operations on one path template address the same resource.
            siblings = [
                op.operation_id for op in self.registry.operations.values() if op.path == path
            ]
            for location, name, expression in link.values:
                before = value(expression, old)
                if before is None:
                    continue
                after = value(expression, new)
                for target in siblings if location == "path_parameters" else [link.target]:
                    key = (target, location, name, str(before))
                    if after is not None or key not in self.fresh:
                        self.fresh[key] = after


class Unavailable(Exception):
    """End one sequence after a request was refused or produced no response."""


class NotOwned(ValueError):
    """A delete would address a resource this sequence did not create."""


def cleanup_stats() -> dict[str, int]:
    names = ("created", "deleted", "removed", "still_present", "unverified", "teardown")
    return dict.fromkeys((*names, "failed", "unidentified", "unconfirmed", "refused"), 0)


STILL_PRESENT = "Deleted resource is still present"
UNREADABLE = "Created resource cannot be read back"
LIFECYCLE_MISMATCH = "Lifecycle read did not match expected state"


def still_present(record: CaseRecord) -> bool:
    return any(c.message == STILL_PRESENT and c.result == "fail" for c in record.checks)


def refusal_expected(record: CaseRecord) -> None:
    """A read of a deleted resource that is refused is the right answer, not a rejection."""
    for check in record.checks:
        if check.name == "positive_data_acceptance":
            check.result, check.message = "skip", ""


class Sequence:
    """Send ordered steps, prove ownership and delete what the sequence created.

    Generated, reproduced and stored sequences all use this class.
    """

    def __init__(
        self,
        config: RunConfig,
        transport: "Transport",
        registry: Registry,
        links: tuple[Link, ...],
        schema: Any,
        record: Callable[[CaseRecord], object],
        stats: dict[str, int],
        phase: str,
    ):
        self.config = config
        self.transport = transport
        self.budget = transport.credentials.budget
        self.registry = registry
        self.links = links
        self.schema = schema
        self.record = record
        self.stats = stats
        self.phase = phase
        self.id = uuid4().hex
        self.previous = ""
        self.records: list[CaseRecord] = []
        self.pending: dict[tuple[str, str], tuple[Operation, dict[str, Any]]] = {}
        self.owned: set[tuple[str, str]] = set()
        # How many steps had run when a resource was deleted. Earlier links no longer name it.
        self.retired: dict[tuple[str, str], int] = {}
        # The read that checked the delete made by the last call, if it made one.
        self.verification: CaseRecord | None = None

    def reader(self, target: Operation) -> Operation | None:
        """The read that can show whether a delete on this path removed the resource."""
        return next(
            (
                item
                for item in self.registry.operations.values()
                if item.method == "GET"
                and item.path == target.path
                and self.allowed(item)
                and not any(p.get("required") and p["in"] != "path" for p in item.parameters)
            ),
            None,
        )

    def cost(self, target: Operation) -> int:
        """Requests to hold back for one delete and the read that verifies it."""
        return 1 + (self.reader(target) is not None)

    def held(self, without: tuple[str, str] | None = None) -> int:
        return sum(self.cost(t) for key, (t, _) in self.pending.items() if key != without)

    def confirm_removed(self, target: Operation, params: Mapping[str, Any]) -> None:
        """Read back an accepted delete. Only a 404 or 410 confirms the removal."""
        reader = self.reader(target)
        if reader is None:
            self.stats["unverified"] += 1
            return
        case = self.schema[reader.path]["GET"].Case(path_parameters=dict(params))
        # Finish the evidence for a delete that already happened, even after cancellation.
        cleaning, self.budget.cleaning = self.budget.cleaning, True
        try:
            record = self.transport.send(case, reader, "stateful")
        except (StopRun, ValueError) as stop:
            self.stats["unverified"] += 1
            if isinstance(stop, StopRun):
                raise
            return
        finally:
            self.budget.cleaning = cleaning
        self.transport.stateful_response = None
        record = self.stamp(record)
        status = record.response.status if record.response else 0
        if status in (404, 410):
            self.stats["removed"] += 1
            refusal_expected(record)
        elif 200 <= status < 300:
            self.stats["still_present"] += 1
            record.checks.append(
                CheckResult(name="stateful_inconsistency", result="fail", message=STILL_PRESENT)
            )
        else:
            self.stats["unverified"] += 1
        self.previous = reader.operation_id
        self.records.append(record)
        self.record(record)
        self.verification = record

    def stamp(self, record: CaseRecord) -> CaseRecord:
        """Place a captured request at the next step of this sequence."""
        return record.model_copy(
            update={
                "phase": self.phase,
                "kind": self.phase,
                "sequence_id": self.id,
                "step_index": len(self.records),
            }
        )

    def allowed(self, op: Operation) -> bool:
        return selected(self.config, op.operation_id, op.method, op.path, op.tags)

    def declared(self, op: Operation, params: Mapping[str, Any]) -> bool:
        """Whether an explicit or user link since the last delete names this exact resource."""
        key = resource(op.operation_id, params)
        for record in self.records[self.retired.get(key, 0) :]:
            for link in applicable(self.links, record):
                if link.inferred or link.target != op.operation_id:
                    continue
                named = linked_path(link, record, op)
                if named is not None and resource(op.operation_id, named) == key:
                    return True
        return False

    def just_created(self, op: Operation, path: Mapping[str, Any]) -> bool:
        """Whether a 201 create in this sequence linked to this read, with no delete since."""
        expected = {k: str(v) for k, v in path.items()}
        created = False
        for record in self.records:
            source = self.registry.operations[record.operation_id]
            if source.method == "DELETE":
                removed = record.request.path.items()
                created = created and not all(expected.get(k) == str(v) for k, v in removed)
            child = re.escape(source.path.rstrip("/")) + r"/{[^/}]+}"
            if not (
                source.method == "POST"
                and record.response
                and record.response.status == 201
                and re.fullmatch(child, op.path)
            ):
                continue
            for link in applicable(self.links, record):
                if link.target != op.operation_id:
                    continue
                named = linked_path(link, record, op)
                if named and {k: str(v) for k, v in named.items()} == expected:
                    created = True
        return created

    def listing(self, source: Operation, path: Mapping[str, Any]) -> Any:
        """Read the collection once. None means that it cannot serve as evidence."""
        op = next(
            (
                item
                for item in self.registry.operations.values()
                if item.method == "GET" and item.path == source.path and self.allowed(item)
            ),
            None,
        )
        if op is None or any(p.get("required") and p["in"] != "path" for p in op.parameters):
            return None
        case = self.schema[op.path]["GET"].Case(path_parameters=dict(path))
        try:
            record = self.transport.send(case, op, "stateful")
        except ValueError:
            return None
        self.transport.stateful_response = None
        # It belongs to this sequence but is not one of its steps, so it has no step number.
        self.record(
            record.model_copy(
                update={"phase": self.phase, "kind": self.phase, "sequence_id": self.id}
            )
        )
        reply = record.response
        if not reply or reply.status != 200 or reply.body_truncated:
            return None
        return reply.body if isinstance(reply.body, (dict, list)) else None

    def mark(self, op: Operation, case: Case) -> dict[str, str]:
        """Put a value nobody else sends into a create body, to recognise its row.

        Every eligible property present gets one, so that an upsert matching on text cannot
        find an existing row. Without any, one optional property is added.
        """
        if not isinstance(case.body, Mapping):
            return {}
        sizes = free_text(self.schema.raw_schema, op, case.media_type, case.body)
        names = [name for name in sizes if name in case.body] or list(sizes)[:1]
        marks = {name: uuid4().hex[: sizes[name]] for name in names}
        if marks:
            case.body = {**case.body, **marks}
        return marks

    def confirm(
        self,
        item: Deletion,
        source: Operation,
        path: Mapping[str, Any],
        before: Any,
        marks: Mapping[str, str],
    ) -> bool:
        """An inferred delete needs one new row that carries the value this create sent."""
        if not item.inferred:
            return True
        if before is None or not marks or lists(before, item.field, item.identifier):
            return False
        # Finish the evidence for a resource that already exists even after cancellation.
        self.budget.cleaning = True
        try:
            after = self.listing(source, path)
        finally:
            self.budget.cleaning = False
        return after is not None and appeared(before, after, item.field, item.identifier, marks)

    def call(
        self, case: Case, *, negative: bool = False, judged: bool = True
    ) -> tuple[CaseRecord, Any]:
        op = self.registry.operations[
            next(
                key
                for key, item in self.registry.operations.items()
                if (item.method, item.path) == (case.method.upper(), case.path)
            )
        ]
        self.verification = None
        path = dict(case.path_parameters or {})
        key = resource(op.operation_id, path)
        if op.method == "DELETE" and key not in self.owned and not self.declared(op, path):
            self.stats["refused"] += 1
            raise NotOwned("Delete needs a resource created by this sequence")
        cleaners = [
            link
            for link in self.links
            if op.method == "POST"
            and link.source == op.operation_id
            and removes(link, op, self.registry.operations[link.target])
            and self.allowed(self.registry.operations[link.target])
        ]
        guess = bool(cleaners) and all(link.inferred for link in cleaners)
        deleting = op.method == "DELETE" and key in self.pending
        # Hold capacity for every other pending delete and its verification, for the read that
        # verifies this delete, and for the second listing when ownership is inferred.
        cleanup = max(
            (self.cost(self.registry.operations[link.target]) for link in cleaners), default=0
        )
        self.budget.reserved = (
            self.held(without=key) + (deleting and self.cost(op) - 1) + cleanup + guess
        )
        try:
            before = self.listing(op, path) if guess else None
            marks = self.mark(op, case) if before is not None else {}
            record = self.transport.send(
                case, op, "stateful", negative_input=negative, judged=judged
            )
        finally:
            self.budget.reserved = self.held()
        wire = self.transport.stateful_response
        self.transport.stateful_response = None
        record = self.stamp(record)
        verify(self.config, record, self.previous)
        status = record.response.status if record.response else 0
        if (
            op.method == "GET"
            and not negative
            and case.generation_mode != GenerationMode.NEGATIVE
            and status in (404, 410)
            and not any(c.name == "stateful_inconsistency" for c in record.checks)
            and self.just_created(op, path)
        ):
            record.checks.append(
                CheckResult(name="stateful_inconsistency", result="fail", message=UNREADABLE)
            )
        self.previous = op.operation_id
        self.records.append(record)
        gone = deleting and (200 <= status < 300 or status in (404, 410))
        if op.method == "DELETE" and (200 <= status < 300 or status in (404, 410)):
            self.owned.discard(key)
            self.retired[key] = len(self.records)
        if gone:
            del self.pending[key]
            self.stats["deleted"] += 1
            self.stats["teardown"] += self.budget.cleaning
        self.record(record)
        if gone:
            self.budget.reserved = self.held()
            self.confirm_removed(op, path)
        if cleaners and (not status or 200 <= status < 300):
            self.track(op, path, record, before, marks)
        self.budget.reserved = self.held()
        return record, wire

    def track(
        self,
        op: Operation,
        path: dict[str, Any],
        record: CaseRecord,
        before: Any,
        marks: Mapping[str, str],
    ) -> None:
        found = [
            item
            for item in deletions(self.links, record, self.registry)
            if self.allowed(item.target)
        ]
        if not found:
            self.stats["unidentified"] += 1
        elif not self.confirm(found[0], op, path, before, marks):
            self.stats["unconfirmed"] += 1
        else:
            item = found[0]
            key = resource(item.target.operation_id, item.params)
            self.stats["created"] += key not in self.owned
            self.owned.add(key)
            self.pending[key] = (item.target, item.params)

    def cleanup(self) -> None:
        self.budget.cleaning = True
        try:
            for target, params in list(self.pending.values()):
                # One failed delete must not strand the remaining resources.
                try:
                    self.call(self.schema[target.path][target.method].Case(path_parameters=params))
                except ValueError:
                    continue
        finally:
            self.budget.cleaning = False
            self.budget.reserved = 0
            self.stats["failed"] += len(self.pending)
            self.pending.clear()


def verify(config: RunConfig, record: CaseRecord, previous: str) -> None:
    crud: Any = config.strategies.stateful.options.get("crud")
    if not crud or not record.response or record.operation_id != crud["read"]:
        return
    status = record.response.status
    body = record.response.body
    if previous == crud["delete"]:
        ok = status in (404, 410)
        if ok:
            refusal_expected(record)
    elif previous == crud["update"]:
        ok = (
            status < 300
            and isinstance(body, dict)
            and all(k in body and body[k] == v for k, v in crud["changes"].items())
        )
    else:
        ok = status < 300
    if not ok:
        record.checks.append(
            CheckResult(
                name="stateful_inconsistency",
                result="fail",
                message=LIFECYCLE_MISMATCH,
            )
        )


def repeat(
    steps: Sequence,
    records: Iterable[CaseRecord],
    done: Callable[[int, CaseRecord], object] | None = None,
) -> list[CaseRecord]:
    """Replay recorded steps with fresh identifiers. Always clean up, even when stopped.

    `done` receives the position of the recorded step and its replay. A replayed delete can add
    a verification read that the recorded run did not make, so the two are not counted alike.
    """
    from ..orchestrator import judged, negative_input, restore

    binder = Rebinder(steps.links, steps.registry)
    results = []
    previous: CaseRecord | None = None
    try:
        for position, item in enumerate(records):
            op = steps.registry.operations.get(item.operation_id)
            if not op:
                raise ValueError("Missing replay operation")
            checked = steps.verification
            if (
                checked
                and previous
                and checked.operation_id == item.operation_id
                and item.request.path == previous.request.path
            ):
                # Replaying the delete already made this recorded verification read.
                actual, steps.verification = checked, None
            else:
                case = restore(steps.schema, op, item)
                binder.apply(case, op.operation_id)
                actual, _ = steps.call(case, negative=negative_input(item), judged=judged(item))
            previous = item
            binder.observe(item, actual)
            results.append(actual)
            if done:
                done(position, actual)
    finally:
        steps.cleanup()
    return results


def valid_body(operation: Any, number: int) -> dict[str, Any]:
    """Draw one schema-valid request body for a lifecycle create without a configured one."""
    drawn: dict[str, Any] = {}

    def keep(case: Case) -> None:
        drawn.update(body=case.body, media_type=case.media_type)

    if not operation.body:
        return drawn
    strategy = operation.as_strategy(generation_mode=GenerationMode.POSITIVE)
    property_cases(strategy, number, 1, keep, lambda first, final: None, shrink=False)
    return drawn


def stateful(execution: "Execution", registry: Registry) -> None:
    config = execution.row.config
    operations = {
        (op.method, op.path): op
        for op in registry.operations.values()
        if selected(config, op.operation_id, op.method, op.path, op.tags)
    }
    schema = execution.schema.include(
        func=lambda ctx: (ctx.operation.method.upper(), ctx.operation.path) in operations
    )
    reset = config.strategies.stateful.options.get("reset_url")
    if reset:
        if (
            not isinstance(reset, str)
            or config.target.env_kind == "production"
            or origin(reset) != origin(str(config.target.base_url))
        ):
            raise InvalidRun("Reset requires a selected same-origin test operation")
        path = urlsplit(reset).path
        if urlsplit(reset).query or ("POST", path) not in operations:
            raise InvalidRun("Reset is outside selection")
        result = execution.send(schema[path]["POST"].Case(), operations["POST", path], "stateful")
        if not result or not result.response or result.response.status >= 300:
            raise InvalidRun("Reset failed")
        schema = schema.exclude(path=path, method="POST")

    crud: Any = config.strategies.stateful.options.get("crud")
    budget = execution.budget
    base: Any = schema.as_state_machine()
    links = discover(base, registry)
    if not crud and not links:
        execution.details.update(skipped_reason="No linked operations selected")
        return
    tally = {"sequences": 0}
    stats = cleanup_stats()
    execution.details.update(cleanup=stats, stateful_minimization="not achieved")

    def sequence(phase: str) -> Sequence:
        return Sequence(
            config,
            execution.transport,
            registry,
            links,
            execution.schema,
            lambda record: execution.record(record, phase),
            stats,
            phase,
        )

    class Machine(base):  # type: ignore[misc]
        def setup(self) -> None:
            self.sources: dict[str, str] = {}
            self.steps = sequence("stateful")

        def step(self, input: Any) -> Any:
            try:
                result = super().step(input)
            except Unavailable:
                return None
            transition = input.transition
            if transition and input.is_applied:
                source = self.sources.get(transition.parent_id)
                link = getattr(execution.sink, "link", None)
                if source and link:
                    provenance = "inferred" if transition.is_inferred else "explicit"
                    if "sentinel_user_" in str(transition.id):
                        provenance = "user"
                    link(source, f"{provenance} {transition.id}")
            return result

        def call(self, case: Case, **kwargs: Any) -> Any:
            self.sources[case.id] = operations[case.method.upper(), case.path].operation_id
            try:
                record, wire = self.steps.call(case)
            except NotOwned:
                raise Unavailable from None
            except ValueError:
                execution.skipped += 1
                raise Unavailable from None
            if wire is None or record.response is None:
                raise Unavailable
            return wire

        def validate_response(self, *args: Any, **kwargs: Any) -> None:
            # Transport already evaluated the configured checks before capture.
            return None

        def teardown(self) -> None:
            count = len(self.steps.records)
            tally["sequences"] += 1
            try:
                self.steps.cleanup()
            finally:
                # The confirmed scenario reports after trying a shorter sequence.
                # From teardown only a delete that did not remove is a finding.
                for index, item in enumerate([] if crud else self.steps.records):
                    if failing(item) if index < count else still_present(item):
                        report(item, self.steps.records)

    def failing(record: CaseRecord) -> bool:
        return any(c.result == "fail" and c.name != "environment" for c in record.checks)

    def report(item: CaseRecord, records: list[CaseRecord]) -> None:
        index = item.step_index or 0
        execution.capture(
            item,
            None,
            execution.measure(
                item,
                lambda: reproduce(records[: index + 1], index),
                records[index - 1].operation_id if index else "",
            ),
        )

    def reproduce(records: list[CaseRecord], index: int) -> list[CaseRecord]:
        """Run a sequence three times with fresh identifiers, cleaning up each time."""
        if any(item.request.body_truncated for item in records):
            return []
        results = []
        for _ in range(3):
            steps = sequence("replay")
            try:
                replayed = repeat(steps, records)
            except (StopRun, ValueError):
                break
            if replayed[index].response is None:
                break
            results.append(replayed[index])
        return execution.conclusive(results)

    if crud:
        try:
            create, read, update, delete = [
                registry.operations[crud[k]] for k in ("create", "read", "update", "delete")
            ]
        except (KeyError, TypeError):
            raise InvalidRun(
                "The CRUD scenario names an operation that is not in the specification"
            ) from None
        if (
            config.limits.max_stateful_steps < 6
            or create.method != "POST"
            or read.method != "GET"
            or update.method not in ("PATCH", "PUT")
            or delete.method != "DELETE"
            or read.path != update.path
            or read.path != delete.path
            or not crud["changes"]
            or not {"404", "410"}.intersection(read.responses)
            or any((op.method, op.path) not in operations for op in (create, read, update, delete))
        ):
            raise InvalidRun("Invalid confirmed CRUD scenario")
        names = {
            link.target: link.name
            for link in links
            if link.source == create.operation_id and link.status == "201" and not link.inferred
        }
        if delete.operation_id not in names:
            raise InvalidRun("A delete link is required")

        def scenario(records: list[CaseRecord], short: bool) -> None:
            machine = Machine()
            machine.steps.records = records
            try:
                machine.call(schema[create.path]["POST"].Case(**created))
                params = next(
                    (
                        item.params
                        for item in deletions(links, records[0], registry)
                        if item.target == delete
                    ),
                    None,
                )
                if not params:
                    # The create response is already captured with its failed checks.
                    execution.details["lifecycle"] = "not completed"
                    return
                steps = [update, read, delete] if short else [read, update, read, delete]
                for op in [*steps, None]:
                    if op is None:
                        # An accepted delete was already read back. Read after a refused one too.
                        if records[-1].operation_id != delete.operation_id:
                            break
                        op = read
                    kwargs = (
                        {"body": crud["changes"], "media_type": "application/json"}
                        if op == update
                        else {}
                    )
                    machine.call(schema[op.path][op.method].Case(path_parameters=params, **kwargs))
                    hit = getattr(execution.sink, "link", None)
                    if hit and op.operation_id in names:
                        name = names[op.operation_id]
                        hit(
                            create.operation_id,
                            ("user " if name.startswith("sentinel_user_") else "explicit ") + name,
                        )
            except Unavailable:
                execution.details["lifecycle"] = "not completed"
            finally:
                machine.teardown()

        if "body" in crud:
            created = {"body": crud["body"], "media_type": "application/json"}
        else:
            created = valid_body(schema[create.path]["POST"], config.seed)
        records: list[CaseRecord] = []
        shorter: list[CaseRecord] = []
        try:
            scenario(records, False)
            if len(records) > 3 and any(
                c.name == "stateful_inconsistency" for c in records[3].checks
            ):
                scenario(shorter, True)
        finally:
            for item in records:
                if not failing(item):
                    continue
                if (
                    item.step_index == 3
                    and len(shorter) >= 3
                    and any(c.name == "stateful_inconsistency" for c in shorter[2].checks)
                ):
                    execution.details["stateful_minimization"] = "supported"
                    execution.capture(item, shorter[2], reproduce(shorter[:3], 2))
                else:
                    report(item, records)
        return

    # Fresh identifiers can make Hypothesis see a repeated prefix diverge. Continue with a
    # derived seed for the remaining sequences instead of losing the rest of the phase.
    restarts = 0
    for restarts in range(5):
        remaining = config.limits.max_examples_per_op - tally["sequences"]
        if remaining <= 0:
            break
        seed(config.seed + restarts)(Machine)
        try:
            with with_reporter(lambda _: None):
                Machine.run(
                    settings=settings(
                        max_examples=remaining,
                        stateful_step_count=config.limits.max_stateful_steps,
                        database=None,
                        deadline=None,
                        phases=[Phase.generate],
                    )
                )
            break
        except Flaky:
            if budget.stopped:
                raise StopRun(budget.stopped) from None
    execution.details["restarts"] = restarts
