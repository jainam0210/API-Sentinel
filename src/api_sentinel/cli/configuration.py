"""Load the local CLI configuration with explicit precedence."""

import getpass
import os
import tomllib
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from api_sentinel.analysis.perf_stats import thresholds
from api_sentinel.analysis.regression import options as regression_options
from api_sentinel.contracts.config import RunConfig
from api_sentinel.store.repo import now

LOOPBACK = frozenset({"127.0.0.1", "::1", "localhost"})
STRATEGIES = frozenset({"examples", "positive", "negative", "boundary", "stateful", "performance"})


def read_config(path: Path | None) -> dict[str, Any]:
    source = path or Path("sentinel.toml")
    if path is None and not source.exists():
        return {}
    with source.open("rb") as stream:
        return tomllib.load(stream)


def choose(flag: Any, key: str, configured: Any, default: Any = None) -> Any:
    if flag is not None:
        return flag
    if (value := os.getenv(f"API_SENTINEL_{key.upper()}")) is not None:
        return value
    return configured if configured is not None else default


def boolean(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str) and value.lower() in {"true", "1", "yes", "false", "0", "no"}:
        return value.lower() in {"true", "1", "yes"}
    raise ValueError("Expected a boolean setting")


def csv_values(value: str) -> list[str]:
    return [item.strip() for item in value.split(",") if item.strip()]


def references(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    if value == "none":
        return {"kind": "none"}
    if isinstance(value, str) and value.startswith("bearer:"):
        return {"kind": "bearer", "values": {"token": value.removeprefix("bearer:")}}
    raise ValueError("Use bearer:env:VARIABLE or configure credential references in TOML")


def config_for(
    settings: dict[str, Any],
    *,
    base_url: str | None,
    seed: int | None = None,
    max_examples: int | None = None,
    strategies: str | None = None,
    auth: str | None = None,
    authorized: bool | None = None,
    unsafe: bool | None = None,
    corpus_per_op: int | None = None,
    relative_latency_threshold: float | None = None,
    limit_flags: dict[str, int] | None = None,
) -> RunConfig:
    target = dict(settings.get("target", {}))
    url = choose(base_url, "base_url", target.get("base_url", settings.get("base_url")))
    if not isinstance(url, str):
        raise TypeError("A target base URL is required")
    hostname = urlsplit(url).hostname
    local = hostname in LOOPBACK
    approved = boolean(choose(authorized, "authorized", settings.get("authorized"), False))
    if not local and not approved:
        raise ValueError("Provide --i-am-authorized or authorized = true for non-loopback targets")
    target.setdefault("authorized_by", getpass.getuser())
    target.setdefault("authorized_at", now())
    target.setdefault("name", hostname or "Target")
    target.setdefault("env_kind", "local" if local else "test")
    target["base_url"] = url

    limits = dict(settings.get("limits", {}))
    values = choose(
        max_examples,
        "max_examples",
        limits.get("max_examples_per_op", settings.get("max_examples")),
    )
    if values is not None:
        limits["max_examples_per_op"] = values
    for name in (
        "max_requests_total",
        "max_run_seconds",
        "request_timeout_s",
        "rate_limit_rps",
        "concurrency",
        "max_request_bytes",
        "max_response_bytes",
        "max_stateful_steps",
    ):
        if (value := choose((limit_flags or {}).get(name), name, limits.get(name))) is not None:
            limits[name] = value

    phase_flags = choose(strategies, "strategies", settings.get("strategies"))
    phases: Any = {}
    phase_options = settings.get("strategies", {})
    if isinstance(phase_flags, str):
        names = set(csv_values(phase_flags))
        if not names or names - STRATEGIES:
            raise ValueError("Unknown strategy")
        phases = {
            name: {
                "enabled": name in names,
                "options": (
                    phase_options.get(name, {}).get("options", {})
                    if isinstance(phase_options, dict) and isinstance(phase_options.get(name), dict)
                    else {}
                ),
            }
            for name in STRATEGIES
        }
    elif isinstance(phase_flags, dict):
        phases = {
            key: {"enabled": value} if isinstance(value, bool) else value
            for key, value in phase_flags.items()
        }
    elif phase_flags is not None:
        raise ValueError("Invalid strategies setting")

    data = {
        "project_id": settings.get("project_id", "cli"),
        "spec_version_id": settings.get("spec_version_id", "local"),
        "target": target,
        "limits": limits,
        "strategies": phases,
        "selection": settings.get("selection", {}),
        "checks": settings.get("checks", {}),
        "auth": references(choose(auth, "auth", settings.get("auth"), "none")),
        "allow_unsafe_production": boolean(
            choose(
                unsafe, "allow_unsafe_production", settings.get("allow_unsafe_production"), False
            )
        ),
    }
    if (chosen_seed := choose(seed, "seed", settings.get("seed"))) is not None:
        data["seed"] = chosen_seed
    regression = settings.get("regression", {})
    if not isinstance(regression, dict):
        raise TypeError("Expected a regression settings table")
    run = RunConfig.model_validate(data)
    stored = run.strategies.positive.options
    configured = stored.get("regression", {})
    if not isinstance(configured, dict):
        raise TypeError("Expected regression options")
    configured = {**configured, **regression}
    for key, flag in (
        ("corpus_per_op", corpus_per_op),
        ("relative_latency_threshold", relative_latency_threshold),
    ):
        if (chosen := choose(flag, key, configured.get(key))) is not None:
            configured[key] = chosen
    if configured:
        stored["regression"] = configured
        stored["regression"] = regression_options(run).model_dump(mode="json", exclude_unset=True)
    thresholds(run)
    return RunConfig.model_validate(run)
