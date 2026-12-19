"""Run linked operations through the same bounded transport as individual cases."""

from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit
from uuid import uuid4

from hypothesis import Phase, seed, settings
from hypothesis.reporting import with_reporter

from api_sentinel.contracts import Operation
from api_sentinel.security.targets import origin, selected
from api_sentinel.spec.registry import Registry

from .generate import Case

if TYPE_CHECKING:
    from ..orchestrator import Execution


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

    base = schema.as_state_machine()

    @seed(config.seed)
    class Machine(base):  # type: ignore[misc,valid-type]
        def setup(self) -> None:
            self.sequence = uuid4().hex
            self.position = 0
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
                    link(source, f"{provenance} {transition.id}")
            return result

        def call(self, case: Case, **kwargs: Any) -> Any:
            op = operations[case.method.upper(), case.path]
            self.sources[case.id] = op.operation_id
            record = execution.transport.send(case, op, "stateful")
            record.sequence_id = self.sequence
            record.step_index = self.position
            self.position += 1
            execution.record(record, "stateful")
            if any(c.result == "fail" and c.name != "environment" for c in record.checks):
                execution.capture(record, None)
            wire = execution.transport.stateful_response
            execution.transport.stateful_response = None
            if wire is None or record.response is None:
                raise ValueError("Missing stateful response")
            if op.method == "DELETE" and wire.status_code < 300:
                self.pending.pop((op.operation_id, str(case.path_parameters)), None)
            if op.method == "POST" and wire.status_code == 201:
                links: Any = op.links.get("201", {})
                for link in links.values():
                    target = registry.operations.get(link.get("operationId"))
                    if (
                        not target
                        or (target.method, target.path) not in operations
                        or target.method != "DELETE"
                    ):
                        continue
                    body = record.response.body
                    if not isinstance(body, dict):
                        continue
                    params = {
                        name.removeprefix("path."): body[expr[16:]]
                        for name, expr in link.get("parameters", {}).items()
                        if isinstance(expr, str)
                        and expr.startswith("$response.body#/")
                        and expr[16:] in body
                    }
                    if params and all(
                        isinstance(v, (str, int)) and str(v).isalnum() for v in params.values()
                    ):
                        self.pending[target.operation_id, str(params)] = (target, params)
            return wire

        def validate_response(self, *args: Any, **kwargs: Any) -> None:
            # Transport already evaluated the configured checks before capture.
            return None

        def teardown(self) -> None:
            for target, params in list(self.pending.values()):
                self.call(schema[target.path][target.method].Case(path_parameters=params))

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
