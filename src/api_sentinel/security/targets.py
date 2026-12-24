"""Per-run address pins. The socket connects to the checked numeric address only."""

import ipaddress
import socket
from concurrent.futures import Future
from dataclasses import dataclass
from datetime import UTC, datetime
from fnmatch import fnmatchcase
from threading import Thread
from typing import Any
from urllib.parse import urlsplit

from api_sentinel.contracts.config import RunConfig, Selection

type Origin = tuple[str, str, int]


def origin(url: str) -> Origin:
    p = urlsplit(url)
    if (
        p.scheme not in ("http", "https")
        or not p.hostname
        or p.username is not None
        or p.fragment
        or "\\" in url
        or "%" in p.hostname
        or p.port == 0
        or any(ord(c) <= 32 or ord(c) == 127 for c in url)
    ):
        raise ValueError("Invalid HTTP origin")
    host = p.hostname.encode("idna").decode().lower().rstrip(".")
    if not host or host == "metadata.google.internal":
        raise ValueError("Forbidden destination")
    return p.scheme, host, p.port or (443 if p.scheme == "https" else 80)


def loopback(address: str) -> bool:
    ip = ipaddress.ip_address(address)
    if isinstance(ip, ipaddress.IPv6Address):
        ip = ip.ipv4_mapped or ip
    return ip.is_loopback


def is_loopback_host(host: str) -> bool:
    """Whether a URL host is this machine: a loopback address or the name localhost.

    authorize() still checks that localhost was pinned to a loopback address.
    """
    host = host.lower().rstrip(".")
    try:
        return host == "localhost" or loopback(host)
    except ValueError:
        return False


@dataclass(frozen=True)
class Pin:
    origin: Origin
    address: str


def resolve(host: str, port: int, timeout: float) -> list[Any]:
    # getaddrinfo has no timeout argument. A late result must never populate a pin.
    future: Future[list[Any]] = Future()

    def lookup() -> None:
        try:
            future.set_result(socket.getaddrinfo(host, port, type=socket.SOCK_STREAM))
        except (OSError, UnicodeError) as exc:
            future.set_exception(exc)

    Thread(target=lookup, daemon=True).start()
    return future.result(timeout=timeout)


class Pins:
    def __init__(self, private: bool = False) -> None:
        self.private = private
        self.cache: dict[str, str] = {}

    def pin(self, url: str, *, verify: bool = False, timeout: float = 10) -> Pin:
        key = origin(url)
        _, host, port = key
        if host not in self.cache or verify:
            answers = resolve(host, port, timeout)
            addresses = []
            for answer in answers:
                ip = ipaddress.ip_address(str(answer[4][0]))
                if isinstance(ip, ipaddress.IPv6Address):
                    ip = ip.ipv4_mapped or ip
                if (
                    ip.is_link_local
                    or ip.is_multicast
                    or ip.is_unspecified
                    or (ip.is_reserved and not ip.is_loopback)
                    or str(ip) in {"fd00:ec2::254", "168.63.129.16", "100.100.100.200"}
                    or (not ip.is_global and not self.private)
                ):
                    raise ValueError("Blocked IP address")
                addresses.append(str(ip))
            if not addresses or self.cache.setdefault(host, addresses[0]) != addresses[0]:
                raise ValueError("Address changed or missing")
        return Pin(key, self.cache[host])


def authorize(config: RunConfig, pins: Pins) -> Pin:
    RunConfig.model_validate(config)
    t = config.target
    pin = pins.pin(
        str(t.base_url), timeout=min(config.limits.max_run_seconds, config.limits.request_timeout_s)
    )
    if pin.origin[1] == "localhost" and not loopback(pin.address):
        # The name alone gives a target its local defaults, so it has to mean this machine.
        raise ValueError("localhost resolved to an address outside this machine")
    if not loopback(pin.address) and (
        not t.authorized_by.strip() or t.authorized_at > datetime.now(UTC)
    ):
        raise ValueError("Named, timed authorization required")
    return pin


def selected(config: RunConfig, operation_id: str, method: str, path: str, tags: list[str]) -> bool:
    return method in config.target.allowed_methods and in_selection(
        config.selection, operation_id, method, path, tags
    )


def in_selection(s: Selection, operation_id: str, method: str, path: str, tags: list[str]) -> bool:
    """Whether the run asked for an operation, before the target's method policy."""
    return exclusion_rule(s, operation_id, method, path, tags) is None


def exclusion_rule(
    s: Selection, operation_id: str, method: str, path: str, tags: list[str]
) -> str | None:
    """The first selection rule that leaves an operation out, or None when it is selected."""
    for pattern in s.exclude:
        if any(fnmatchcase(value, pattern) for value in (operation_id, path, f"{method} {path}")):
            return f'exclude "{pattern}"'
    if s.operation_ids and operation_id not in s.operation_ids:
        return "not in operation_ids"
    if s.tags and not set(tags).intersection(s.tags):
        return f"no tag in tags ({', '.join(s.tags)})"
    if s.methods and method not in s.methods:
        return f"{method} not in methods ({', '.join(s.methods)})"
    if not fnmatchcase(path, s.path_glob):
        return f'path does not match path_glob "{s.path_glob}"'
    return None
