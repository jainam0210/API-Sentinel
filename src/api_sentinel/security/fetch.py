"""One bounded HTTP exchange. No proxy, redirects, cookie jar or automatic retries."""

import http.client
import re
import socket
import ssl
from contextlib import suppress
from dataclasses import dataclass
from threading import Timer
from time import monotonic
from urllib.parse import urlsplit

from .targets import Pin, Pins, origin

MAX_BYTES = 5 * 1024 * 1024
FORBIDDEN = {
    "host",
    "transfer-encoding",
    "content-length",
    "connection",
    "upgrade",
    "expect",
    "te",
    "trailer",
    "proxy-authorization",
    "proxy-connection",
    "accept-encoding",
    "x-http-method-override",
    "x-method-override",
    "x-http-method",
}


@dataclass
class Reply:
    status: int
    headers: dict[str, list[str]]
    content: bytes
    truncated: bool


def exchange(
    pin: Pin,
    url: str,
    method: str,
    headers: dict[str, str],
    body: bytes,
    timeout: float,
    limit: int,
    request_limit: int | None = None,
) -> Reply:
    if origin(url) != pin.origin or not re.fullmatch("[A-Z]+", method):
        raise ValueError("Off-origin or invalid method")
    p = urlsplit(url)
    path = (p.path or "/") + ("?" + p.query if p.query else "")
    if path.startswith("//") or any(
        k.lower() in FORBIDDEN
        or not re.fullmatch(r"[!#$%&'*+.^_`|~0-9a-zA-Z-]+", k)
        or re.search(r"[\x00-\x1f\x7f]", v)
        for k, v in headers.items()
    ):
        raise ValueError("Unsafe request framing")
    if request_limit is not None and (
        len(body) + len(path) + sum(len(k) + len(v) + 4 for k, v in headers.items()) > request_limit
    ):
        raise ValueError("Request too large")
    scheme, host, port = pin.origin
    start = monotonic()
    conn = http.client.HTTPConnection(host, port, timeout=timeout)
    # HTTPConnection would otherwise use port 80 to decide whether to include the port.
    conn.default_port = 443 if scheme == "https" else 80
    conn.auto_open = 0
    sock = socket.socket(socket.AF_INET6 if ":" in pin.address else socket.AF_INET)
    try:
        sock.settimeout(timeout)
        sock.connect((pin.address, port))
        if scheme == "https":
            context = ssl.create_default_context()
            remaining = timeout - (monotonic() - start)
            if remaining <= 0:
                raise TimeoutError
            sock.settimeout(remaining)
            sock = context.wrap_socket(sock, server_hostname=host)
        conn.sock = sock

        def interrupt() -> None:
            with suppress(OSError):
                sock.shutdown(socket.SHUT_RDWR)

        remaining = timeout - (monotonic() - start)
        if remaining <= 0:
            raise TimeoutError
        timer = Timer(remaining, interrupt)
        timer.start()
        try:
            conn.request(method, path, body or None, headers)
            with conn.getresponse() as response:
                data = response.read(limit + 1)
                if monotonic() - start >= timeout:
                    raise TimeoutError
                fields = {k.lower(): response.headers.get_all(k) or [] for k in response.headers}
                return Reply(response.status, fields, data[:limit], len(data) > limit)
        except (http.client.HTTPException, OSError) as exc:
            if monotonic() - start >= timeout:
                raise TimeoutError from exc
            raise
        finally:
            timer.cancel()
    finally:
        conn.close()
        sock.close()


def fetch(url: str, pins: Pins | None = None) -> bytes:
    start = monotonic()
    pin = (pins or Pins()).pin(url)
    remaining = 10 - (monotonic() - start)
    if remaining <= 0:
        raise TimeoutError
    result = exchange(pin, url, "GET", {}, b"", remaining, MAX_BYTES)
    if not 200 <= result.status < 300 or result.truncated:
        raise ValueError("Spec fetch failed or exceeded 5 MiB")
    return result.content
