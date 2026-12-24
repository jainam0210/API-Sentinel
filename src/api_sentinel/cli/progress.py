"""Live progress on stderr, fed by the engine events a run already emits."""

from collections.abc import Callable
from time import monotonic

import typer

from api_sentinel.analysis.preflight import plural
from api_sentinel.contracts.results import Data
from api_sentinel.security.redact import clean_text

# A new line when the operation changes, but never faster than this, and at least this often.
MINIMUM_GAP = 0.2
HEARTBEAT = 2.0


def stderr(line: str) -> None:
    typer.echo(clean_text(line), err=True)


class Progress:
    def __init__(
        self, write: Callable[[str], None] = stderr, clock: Callable[[], float] = monotonic
    ):
        self.write = write
        self.clock = clock
        self.cases = 0
        self.failures = 0
        self.current = ("", "")
        self.shown = ("", "")
        self.last = float("-inf")

    def counts(self) -> str:
        return f"{plural(self.cases, 'case')}, {plural(self.failures, 'failure')}"

    def line(self) -> None:
        phase, operation = self.current
        self.write(f"[{phase}] {operation}: {self.counts()}")
        self.shown, self.last = self.current, self.clock()

    def __call__(self, event: str, payload: Data) -> None:
        if event == "phase_started":
            self.write(f"[{payload['phase']}] started")
        elif event == "phase_done":
            self.write(f"[{payload['phase']}] done: {self.counts()}")
        elif event == "failure":
            self.failures += 1
        elif event == "case_done":
            self.cases += 1
            self.current = (str(payload["phase"]), str(payload["operation_id"]))
            waited = self.clock() - self.last
            # Performance alternates operations on every request, so only time paces it.
            changed = self.current != self.shown and self.current[0] != "performance"
            if waited >= HEARTBEAT or (changed and waited >= MINIMUM_GAP):
                self.line()
