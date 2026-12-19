from collections.abc import Callable
from threading import Lock
from time import monotonic, sleep

from api_sentinel.contracts.config import Limits


class StopRun(BaseException):
    """Escape Hypothesis without shrinking a cancellation or a budget stop."""


class Budget:
    """Capacity-one token bucket shared by target traffic and token requests."""

    def __init__(self, limits: Limits, cancelled: Callable[[], bool]):
        self.limits = limits
        self.cancelled = cancelled
        self.end = monotonic() + limits.max_run_seconds
        self.next_send = 0.0
        self.count = 0
        self.lock = Lock()

    def poll(self) -> None:
        if self.cancelled():
            raise StopRun("cancelled")
        if monotonic() >= self.end:
            raise StopRun("time")

    def acquire(self) -> float:
        with self.lock:
            while True:
                self.poll()
                if self.count >= self.limits.max_requests_total:
                    raise StopRun("requests")
                wait = self.next_send - monotonic()
                if wait <= 0:
                    break
                sleep(min(wait, 0.05))
            self.next_send = monotonic() + 1 / self.limits.rate_limit_rps
            self.count += 1
            return min(self.end - monotonic(), self.limits.request_timeout_s)
