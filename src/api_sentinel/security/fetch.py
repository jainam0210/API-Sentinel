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

FETCH_TIMEOUT = 10.0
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


class ConnectFailed(OSError):
    """No connection was made, so the request never reached the destination."""


class ConnectTimeout(ConnectFailed, TimeoutError):
    pass


@dataclass
class Reply:
    status: int
    headers: dict[str, list[str]]
    content: bytes
    truncated: bool


class SerializedRequest(http.client.HTTPConnection):
    """Collect http.client's exact HTTP/1.1 output before opening a socket."""

    def __init__(self, host: str, port: int, timeout: float):
        super().__init__(host, port, timeout=timeout)
        self.parts: list[bytes] = []

    def send(self, data: object) -> None:
        if not isinstance(data, bytes):
            raise TypeError("Expected serialized bytes")
        self.parts.append(data)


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
    scheme, host, port = pin.origin
    start = monotonic()
    conn = SerializedRequest(host, port, timeout=timeout)
    # HTTPConnection would otherwise use port 80 to decide whether to include the port.
    conn.default_port = 443 if scheme == "https" else 80
    conn.auto_open = 0
    conn.request(method, path, body or None, headers)
    if request_limit is not None and sum(map(len, conn.parts)) > request_limit:
        raise ValueError("Request too large")
    sock = socket.socket(socket.AF_INET6 if ":" in pin.address else socket.AF_INET)
    try:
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
        except TimeoutError as exc:
            raise ConnectTimeout("Connection timed out") from exc
        except OSError as exc:
            raise ConnectFailed(str(exc)) from exc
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
            for part in conn.parts:
                sock.sendall(part)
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
    pin = (pins or Pins()).pin(url, timeout=FETCH_TIMEOUT)
    remaining = FETCH_TIMEOUT - (monotonic() - start)
    if remaining <= 0:
        raise TimeoutError
    result = exchange(pin, url, "GET", {}, b"", remaining, MAX_BYTES)
    if not 200 <= result.status < 300 or result.truncated:
        raise ValueError("Spec fetch failed or exceeded 5 MiB")
    return result.content
