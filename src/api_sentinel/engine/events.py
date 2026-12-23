"""Common engine callbacks for durable and in-memory runs."""

from datetime import UTC, datetime
from typing import Any, Protocol

from api_sentinel.contracts import CaseRecord, Event, RunSummary
from api_sentinel.security.redact import redact_fields
from api_sentinel.spec.registry import Doc


class Sink(Protocol):
    run_id: str

    def document(self, version_id: str) -> Doc: ...
    def cancelled(self) -> bool: ...
    def summary(self, row: RunSummary) -> None: ...
    def event(self, event: Event) -> None: ...
    def case(self, record: CaseRecord) -> None: ...
    def failure(self, original: CaseRecord, minimized: CaseRecord | None) -> None: ...
    def group_count(self) -> int: ...


class Events:
    def __init__(self, sink: Sink):
        self.sink = sink
        self.seq = 0

    def emit(self, kind: str, **payload: Any) -> None:
        self.seq += 1
        self.sink.event(
            Event.model_validate(
                {
                    "run_id": self.sink.run_id,
                    "seq": self.seq,
                    "ts": datetime.now(UTC),
                    "type": kind,
                    "payload": redact_fields(payload),
                }
            )
        )
