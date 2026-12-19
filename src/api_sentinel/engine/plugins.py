"""Trusted local Python checks. No discovery or process-wide registry."""

from collections.abc import Callable, Iterable
from inspect import isfunction
from pathlib import Path
from runpy import run_path
from typing import Any
from urllib.parse import urlsplit

from api_sentinel.contracts import CheckResult
from api_sentinel.security.redact import redact

type Plugin = Callable[[dict[str, Any], dict[str, Any]], bool]


def check(function: Plugin) -> Plugin:
    """Mark a module-level predicate for inclusion by load_plugins."""
    function.__dict__["sentinel_check"] = True
    return function


def load_plugins(paths: Iterable[str | Path]) -> tuple[Plugin, ...]:
    checks: dict[str, Plugin] = {}
    for path in paths:
        raw = str(path)
        if urlsplit(raw).scheme or raw.startswith(("//", "\\")) or Path(raw).suffix != ".py":
            raise ValueError("Expected a local Python file")
        try:
            source = Path(raw).resolve(strict=True)
            if source.suffix != ".py" or not source.is_file():
                raise ValueError
            namespace = run_path(str(source))
        except (Exception, SystemExit):  # noqa: BLE001 - isolate trusted plugin errors
            raise ValueError("Cannot load local Python check") from None
        for function in namespace.values():
            if (
                isfunction(function)
                and function.__module__ == namespace["__name__"]
                and getattr(function, "sentinel_check", False)
            ):
                if function.__name__ in checks:
                    raise ValueError("Duplicate plugin check")
                checks[function.__name__] = function
    return tuple(checks.values())


def evaluate(plugin: Plugin, request: dict[str, Any], reply: dict[str, Any]) -> CheckResult:
    name = "plugin." + plugin.__name__
    try:
        passed = plugin(redact(request), redact(reply))
        if not isinstance(passed, bool):
            raise TypeError
    except (Exception, SystemExit):  # noqa: BLE001 - isolate trusted plugin errors
        return CheckResult(name=name, result="fail", message="Plugin check error")
    return CheckResult(name=name, result="pass" if passed else "fail")
