"""The expression language has no Python object access or unbounded operators."""

import ast
from time import monotonic
from typing import Any

import simpleeval  # type: ignore[import-untyped]

ALLOWED = (
    ast.Expression,
    ast.Load,
    ast.Name,
    ast.Constant,
    ast.Attribute,
    ast.Compare,
    ast.Eq,
    ast.NotEq,
    ast.Lt,
    ast.LtE,
    ast.Gt,
    ast.GtE,
    ast.BoolOp,
    ast.And,
    ast.Or,
    ast.Call,
    ast.UnaryOp,
    ast.Not,
    ast.USub,
)


def parse(expression: str) -> ast.expr:
    if len(expression) > 1024:
        raise ValueError("Invariant too long")
    try:
        tree = ast.parse(expression, mode="eval")
    except (SyntaxError, RecursionError):
        raise ValueError("Invalid invariant syntax") from None
    for i, node in enumerate(ast.walk(tree)):
        if (
            i >= 96
            or not isinstance(node, ALLOWED)
            or isinstance(node, ast.Name)
            and node.id not in ("request", "response", "len")
            or isinstance(node, ast.Attribute)
            and node.attr.startswith("_")
            or isinstance(node, ast.Call)
            and (
                not isinstance(node.func, ast.Name)
                or node.func.id != "len"
                or len(node.args) != 1
                or node.keywords
            )
        ):
            raise ValueError("Forbidden invariant expression")
    return tree.body


def evaluate(
    expression: str, request: dict[str, Any], response: dict[str, Any], *, timeout: float = 0.025
) -> bool:
    deadline = monotonic() + timeout
    tree = parse(expression)
    evaluator = simpleeval.SimpleEval(
        names={"request": request, "response": response}, functions={"len": len}, allowed_attrs={}
    )

    def lookup(node: ast.Attribute) -> Any:
        data = evaluator._eval(node.value)
        if type(data) is not dict:
            raise ValueError("Expected JSON object")
        return data[node.attr]

    evaluator.nodes[ast.Attribute] = lookup

    def bounded(fn: Any) -> Any:
        def visit(node: ast.AST) -> Any:
            if monotonic() >= deadline:
                raise TimeoutError("Invariant deadline exceeded")
            return fn(node)

        return visit

    evaluator.nodes = {k: bounded(fn) for k, fn in evaluator.nodes.items()}
    result = evaluator._eval(tree)
    if monotonic() >= deadline:
        raise TimeoutError("Invariant deadline exceeded")
    if type(result) is not bool:
        raise ValueError("Invariant must return boolean")
    return result
