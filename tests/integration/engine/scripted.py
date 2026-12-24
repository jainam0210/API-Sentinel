"""A loopback API whose every answer comes from one function."""

import json
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Lock, Thread
from time import sleep
from typing import Any

type Answer = Callable[[str, str, Any], tuple[int, Any] | str | None]


@contextmanager
def serve(answer: Answer) -> Iterator[tuple[str, list[tuple[str, str]]]]:
    """Yield the URL and the call log.

    An answer of None drops the connection, "hang" replies too late to be read, and "exit"
    answers and then stops listening.
    """
    calls: list[tuple[str, str]] = []
    lock = Lock()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args: Any) -> None:
            pass

        def handle_request(self) -> None:
            raw = self.rfile.read(int(self.headers.get("Content-Length", "0")))
            try:
                body = json.loads(raw)
            except ValueError:
                body = raw
            with lock:
                calls.append((self.command, self.path))
                reply = answer(self.command, self.path, body)
            if reply == "hang":
                sleep(0.6)
            if reply == "exit":
                Thread(target=stop, daemon=True).start()
                reply = 200, {}
            if reply is None or isinstance(reply, str):
                self.close_connection = True
                return
            status, value = reply
            data = b"" if status == 204 else json.dumps(value).encode()
            self.send_response(status)
            if status != 204:
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(data)

        do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = do_HEAD = do_OPTIONS = handle_request

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:

        def stop() -> None:
            server.shutdown()
            server.server_close()

        thread = Thread(target=server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}", calls
        finally:
            server.shutdown()
            thread.join()
