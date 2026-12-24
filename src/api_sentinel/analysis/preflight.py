"""Compare a run configuration with the specification, without sending anything."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from api_sentinel.contracts.api import Operation
from api_sentinel.contracts.config import SAFE, AuthConfig, RunConfig
from api_sentinel.contracts.results import RunWarning
from api_sentinel.security.targets import exclusion_rule


@dataclass(frozen=True)
class Preflight:
    warnings: list[RunWarning]
    limitations: list[str]


def plural(count: int, noun: str = "operation") -> str:
    return f"{count} {noun}{'' if count == 1 else 's'}"


def written_fields(auth: AuthConfig) -> set[tuple[str, str]]:
    """The request fields the configured authentication fills in."""
    if auth.kind in ("bearer", "basic", "oauth2_cc"):
        return {("header", "authorization")}
    if auth.kind == "api_key":
        return {(str(auth.location), str(auth.name).lower())}
    if auth.kind == "headers":
        return {("header", name.lower()) for name in auth.values}
    return set()


def is_covered(scheme: Mapping[str, Any], auth: AuthConfig) -> bool:
    written = written_fields(auth)
    kind = scheme.get("type")
    if kind == "apiKey":
        return (str(scheme.get("in")), str(scheme.get("name")).lower()) in written
    basic = kind == "basic" or str(scheme.get("scheme", "")).lower() == "basic"
    if (auth.kind == "basic" and not basic) or (auth.kind in ("bearer", "oauth2_cc") and basic):
        return False
    return ("header", "authorization") in written


def scheme_label(name: str, scheme: Mapping[str, Any]) -> str:
    kind = scheme.get("type")
    if kind == "apiKey":
        return f"an API key ({scheme.get('in')} {scheme.get('name')})"
    if kind == "http":
        return f"{str(scheme.get('scheme', 'HTTP')).capitalize()} auth"
    labels = {"basic": "Basic auth", "oauth2": "OAuth 2", "openIdConnect": "OpenID Connect"}
    return labels.get(str(kind), f"security scheme {name}")


def missing_auth(operation: Operation, schemes: Mapping[str, Any], auth: AuthConfig) -> str | None:
    """What an operation needs that is not configured, or None when a request can satisfy it."""
    requirements = operation.security
    if not requirements or not all(requirements):
        return None
    alternatives = []
    for requirement in requirements:
        lacking = [
            scheme_label(name, schemes.get(name) or {})
            for name in requirement
            if not is_covered(schemes.get(name) or {}, auth)
        ]
        if not lacking:
            return None
        alternatives.append(" and ".join(lacking))
    return " or ".join(dict.fromkeys(alternatives))


def assess(
    config: RunConfig, operations: Sequence[Operation], schemes: Mapping[str, Any]
) -> Preflight:
    chosen: list[Operation] = []
    # Chosen by the user, so listed as limitations but not warned about.
    excluded: list[str] = []
    for op in sorted(operations, key=lambda op: (op.path, op.method)):
        rule = exclusion_rule(config.selection, op.operation_id, op.method, op.path, op.tags)
        if rule is None:
            chosen.append(op)
        else:
            excluded.append(
                f"Skipped {op.operation_id} ({op.method} {op.path}): excluded by selection: {rule}."
            )
    allowed = set(config.target.allowed_methods)
    skipped = [op for op in chosen if op.method not in allowed]
    unauthorized: dict[str, list[Operation]] = {}
    for op in chosen:
        if op.method in allowed and (need := missing_auth(op, schemes, config.auth)):
            unauthorized.setdefault(need, []).append(op)
    strategies = [
        name
        for name in type(config.strategies).model_fields
        if getattr(config.strategies, name).enabled
    ]

    warnings = []
    limitations = [
        f"Skipped {op.operation_id} ({op.method} {op.path}): the target does not allow {op.method}."
        for op in skipped
    ] + excluded
    if skipped:
        methods = ", ".join(sorted({op.method for op in skipped}))
        warnings.append(
            RunWarning(
                code="method_not_allowed",
                message=f"{plural(len(skipped))} will be skipped: the target does not allow "
                f"{methods}. Requested strategies ({', '.join(strategies)}) cannot run on them.",
                operation_ids=[op.operation_id for op in skipped],
            )
        )
    for need, items in unauthorized.items():
        verb = "requires" if len(items) == 1 else "require"
        warnings.append(
            RunWarning(
                code="auth_not_configured",
                message=f"{plural(len(items))} {verb} {need}, which is not configured",
                operation_ids=[op.operation_id for op in items],
            )
        )
        limitations.extend(
            f"{op.operation_id} ({op.method} {op.path}) requires {need}, which is not "
            "configured: its behaviour behind authentication was not tested."
            for op in items
        )
    for strategy in strategies:
        # Performance measures safe methods only, whatever the target allows.
        safe_only = strategy == "performance"
        blocked = sum(not safe_only or op.method in SAFE for op in skipped)
        unmet = sum(
            not safe_only or op.method in SAFE for items in unauthorized.values() for op in items
        )
        if blocked or unmet:
            reasons = []
            if blocked:
                reasons.append(f"method not allowed: {blocked}")
            if unmet:
                reasons.append(f"authentication not configured: {unmet}")
            limitations.append(
                f"Strategy {strategy} could not run on {plural(blocked + unmet)} "
                f"({'; '.join(reasons)})."
            )

    limits = config.limits
    needed = limits.max_requests_total / limits.rate_limit_rps
    if needed > limits.max_run_seconds:
        warnings.append(
            RunWarning(
                code="budget_exceeds_duration",
                message=f"{limits.max_requests_total} requests at {limits.rate_limit_rps:g} per "
                f"second need about {needed:.0f} s, more than the {limits.max_run_seconds} s run "
                "limit, so the run can stop on time first.",
            )
        )
    return Preflight(warnings, limitations)
