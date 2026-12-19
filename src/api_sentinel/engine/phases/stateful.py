"""Run linked operations through the same bounded transport as individual cases."""

import re
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit
from uuid import uuid4

from hypothesis import Phase, seed, settings
from hypothesis.reporting import with_reporter

from api_sentinel.contracts import CaseRecord, Operation, RunConfig
from api_sentinel.contracts.results import CheckResult
from api_sentinel.security.targets import origin, selected
from api_sentinel.spec.registry import Registry
from api_sentinel.spec.safe_refs import pointer

from .generate import Case

if TYPE_CHECKING:
    from ..orchestrator import Execution


def add_links(doc: dict[str, Any], config: RunConfig) -> None:
    rows: Any = config.strategies.stateful.options.get("links", [])
    for i, row in enumerate(rows):
        source, status = row["from"].split(" -> ")
        method, path = source.split(" ")
        verb, dest = row["to"].split(" ")
        target = doc["paths"][dest][verb.lower()]
        parameters = row["map"]
        if not parameters or any(
            not re.fullmatch(r"path\.\w+", k) or not v.startswith("$response.body#/")
            for k, v in parameters.items()
        ):
            raise ValueError("Invalid link map")
        response = doc["paths"][path][method.lower()]["responses"][status]
        links = response.setdefault("links", {})
        name = f"sentinel_user_{i}"
        if name in links:
            raise ValueError("Duplicate link")
        links[name] = {
            "operationId": target["operationId"],
            "parameters": {k[5:]: v for k, v in parameters.items()},
        }


def bindings(op: Operation, record: CaseRecord, registry: Registry) -> dict[str, dict[str, Any]]:
    response = record.response
    result: dict[str, dict[str, Any]] = {}
    if not response or not isinstance(response.body, dict):
        return result
    links: Any = op.links.get(str(response.status), {})
    for link in links.values():
        target = registry.operations.get(link.get("operationId"))
        if not target:
            continue
        params = {}
        for name, expr in link.get("parameters", {}).items():
            key = name.removeprefix("path.")
            if (
                "{" + key + "}" not in target.path
                or not isinstance(expr, str)
                or not expr.startswith("$response.body#/")
            ):
                continue
            try:
                value = pointer(response.body, expr[14:])
            except ValueError:
                continue
            if isinstance(value, (str, int)) and re.fullmatch(r"[\w~-]+(?:\.[\w~-]+)*", str(value)):
                params[key] = value
        if params and set(params) == set(re.findall(r"{([^}]+)}", target.path)):
            result[target.operation_id] = params
    return result


def verify(config: RunConfig, record: CaseRecord, previous: str) -> None:
    crud: Any = config.strategies.stateful.options.get("crud")
    if not crud or not record.response or record.operation_id != crud["read"]:
        return
    status = record.response.status
    body = record.response.body
    if previous == crud["delete"]:
        ok = status in (404, 410)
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
                message="Lifecycle read did not match expected state",
            )
        )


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
            raise ValueError("Reset requires a selected same-origin test operation")
        path = urlsplit(reset).path
        if urlsplit(reset).query or ("POST", path) not in operations:
            raise ValueError("Reset is outside selection")
        result = execution.send(schema[path]["POST"].Case(), operations["POST", path], "stateful")
        if not result or not result.response or result.response.status >= 300:
            raise ValueError("Reset failed")
        schema = schema.exclude(path=path, method="POST")

    crud: Any = config.strategies.stateful.options.get("crud")
    budget = execution.budget
    base = schema.as_state_machine()

    @seed(config.seed)
    class Machine(base):  # type: ignore[misc,valid-type]
        def setup(self) -> None:
            self.sequence = uuid4().hex
            self.position = 0
            self.previous = ""
            self.records: list[CaseRecord] = []
            self.sources: dict[str, str] = {}
            self.pending: dict[tuple[str, str], tuple[Operation, dict[str, Any]]] = {}

        def step(self, input: Any) -> Any:
            result = super().step(input)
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
            op = operations[case.method.upper(), case.path]
            self.sources[case.id] = op.operation_id
            has_delete = op.method == "POST" and any(
                candidate.method == "DELETE" and (candidate.method, candidate.path) in operations
                for candidate in registry.operations.values()
            )
            budget.reserved = len(self.pending) + int(has_delete)
            record = execution.transport.send(case, op, "stateful")
            record.sequence_id = self.sequence
            record.step_index = self.position
            self.position += 1
            verify(config, record, self.previous)
            self.previous = op.operation_id
            self.records.append(record)
            wire = execution.transport.stateful_response
            execution.transport.stateful_response = None
            if wire and op.method == "DELETE" and wire.status_code < 300:
                self.pending.pop((op.operation_id, str(dict(case.path_parameters or {}))), None)
            if has_delete:
                for key, params in bindings(op, record, registry).items():
                    target = registry.operations[key]
                    if target.method == "DELETE" and (target.method, target.path) in operations:
                        self.pending[key, str(params)] = (target, params)
            budget.reserved = len(self.pending)
            execution.record(record, "stateful")
            if not crud and any(
                c.result == "fail" and c.name != "environment" for c in record.checks
            ):
                execution.capture(record, None)
            if wire is None or record.response is None:
                raise ValueError("Missing stateful response")
            return wire

        def validate_response(self, *args: Any, **kwargs: Any) -> None:
            # Transport already evaluated the configured checks before capture.
            return None

        def teardown(self) -> None:
            budget.cleaning = True
            try:
                for target, params in list(self.pending.values()):
                    self.call(schema[target.path][target.method].Case(path_parameters=params))
            finally:
                budget.cleaning = False
                budget.reserved = 0
            if self.pending:
                raise ValueError("Cleanup failed")

    if crud:
        create, read, update, delete = [
            registry.operations[crud[k]] for k in ("create", "read", "update", "delete")
        ]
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
            raise ValueError("Invalid confirmed CRUD scenario")
        links: Any = create.links.get("201", {})
        names = {link.get("operationId"): name for name, link in links.items()}
        if delete.operation_id not in names:
            raise ValueError("A delete link is required")

        def scenario(records: list[CaseRecord], short: bool) -> None:
            machine = Machine()
            machine.records = records
            try:
                fields: dict[str, Any] = {}
                if "body" in crud:
                    fields.update(body=crud["body"], media_type="application/json")
                machine.call(schema[create.path]["POST"].Case(**fields))
                params = bindings(create, records[0], registry).get(delete.operation_id)
                if not params:
                    raise ValueError("No created resource identifier")
                steps = [update, read, delete] if short else [read, update, read, delete, read]
                for op in steps:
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
            finally:
                machine.teardown()

        records: list[CaseRecord] = []
        shorter: list[CaseRecord] = []
        try:
            scenario(records, False)
            if any(c.name == "stateful_inconsistency" for c in records[3].checks):
                scenario(shorter, True)
        finally:
            for item in records:
                if any(c.result == "fail" and c.name != "environment" for c in item.checks):
                    match = (
                        shorter[2]
                        if item.step_index == 3
                        and len(shorter) >= 3
                        and any(c.name == "stateful_inconsistency" for c in shorter[2].checks)
                        else None
                    )
                    if match and (findings := getattr(execution.sink, "findings", None)):
                        findings(item, match, [])
                        execution.row.failures += 1
                    elif match:
                        execution.sink.failure(item, match)
                    else:
                        execution.capture(item, None)
        return

    with with_reporter(lambda _: None):
        Machine.run(
            settings=settings(
                max_examples=config.limits.max_examples_per_op,
                stateful_step_count=config.limits.max_stateful_steps,
                database=None,
                deadline=None,
                phases=[Phase.generate],
            )
        )
