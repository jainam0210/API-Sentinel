import socket
import time
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from threading import Thread

import httpx
import pytest
import uvicorn

from demo.bookstore.app import create_app

ClientFactory = Callable[..., AbstractContextManager[httpx.Client]]


@pytest.fixture
def demo_client() -> ClientFactory:
    @contextmanager
    def start(variant: str = "correct", *, markers: bool = True) -> Iterator[httpx.Client]:
        server = uvicorn.Server(
            uvicorn.Config(
                create_app(variant, markers=markers),
                access_log=False,
                log_level="warning",
                ws="none",
                timeout_graceful_shutdown=1,
            )
        )
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]
            thread = Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
            thread.start()
            try:
                deadline = time.monotonic() + 5
                while not server.started and thread.is_alive() and time.monotonic() < deadline:
                    time.sleep(0.01)
                assert server.started, "Bookstore failed to start"
                with httpx.Client(
                    base_url=f"http://127.0.0.1:{port}", timeout=5, trust_env=False
                ) as client:
                    yield client
            finally:
                server.should_exit = True
                thread.join(timeout=5)
                assert not thread.is_alive(), "Bookstore failed to shut down"

    return start
