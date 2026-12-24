from collections.abc import Callable
from threading import Lock
from time import monotonic, sleep

from api_sentinel.contracts.config import Limits


class StopRun(BaseException):
    """Escape Hypothesis without shrinking a cancellation or a budget stop."""


class InvalidRun(ValueError):
    """Settings the user can correct. Any other ValueError is a defect in the tool."""


class Budget:
    """Capacity-one token bucket shared by target traffic and token requests."""

    def __init__(self, limits: Limits, cancelled: Callable[[], bool]):
        self.limits = limits
        self.cancelled = cancelled
        self.end = monotonic() + limits.max_run_seconds
        self.next_send = 0.0
        self.count = 0
        self.lock = Lock()
        self.reserved = 0
        self.cleaning = False
        # Hypothesis can replace an escaping StopRun with its own consistency error.
        self.stopped = ""

    def deadline(self) -> float:
        if self.cleaning or not self.reserved:
            return self.end
        return self.end - self.reserved * (
            1 / self.limits.rate_limit_rps + min(0.25, self.limits.request_timeout_s)
        )

    def stop(self, reason: str) -> StopRun:
        # Nothing was ever sent to an unreachable target, so no other reason can replace it.
        if self.stopped != "unreachable":
            self.stopped = reason
        return StopRun(self.stopped)

    def poll(self) -> None:
        # Every worker stops, including one that is waiting for its turn to send.
        if self.stopped == "unreachable":
            raise StopRun("unreachable")
        if not self.cleaning and self.cancelled():
            raise self.stop("cancelled")
        if monotonic() >= self.deadline():
            raise self.stop("time")

    def acquire(self) -> float:
        with self.lock:
            while True:
                self.poll()
                if (
                    self.count + (0 if self.cleaning else self.reserved)
                    >= self.limits.max_requests_total
                ):
                    raise self.stop("requests")
                wait = self.next_send - monotonic()
                if wait <= 0:
                    break
                sleep(min(wait, 0.05))
            self.next_send = monotonic() + 1 / self.limits.rate_limit_rps
            self.count += 1
            return min(self.deadline() - monotonic(), self.limits.request_timeout_s)
