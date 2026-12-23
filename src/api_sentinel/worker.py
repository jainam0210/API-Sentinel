"""Process entry point. Only the run ID crosses the command line."""

import argparse
import json
import sys
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime
from typing import Protocol

from api_sentinel.contracts import RunConfig, RunSummary
from api_sentinel.engine.events import Sink
from api_sentinel.engine.orchestrator import run
from api_sentinel.store.repo import worker_repository


class Repository(Protocol):
    def worker_inputs(self, run_id: str) -> tuple[RunConfig, Sink, Mapping[str, str]]: ...
    def abandoned(self) -> Iterable[RunSummary]: ...
    def mark_interrupted(self, row: RunSummary) -> None: ...


def recover(repo: Repository) -> None:
    """Server startup hook. Repo selects running rows with no live worker."""
    for row in repo.abandoned():
        if row.status == "running":
            row.status = "interrupted"
            row.finished_at = datetime.now(UTC)
            repo.mark_interrupted(row)


def main(run_id: str, repo: Repository | None = None) -> int:
    if repo is None:
        with worker_repository(run_id) as assignment:
            cfg, output = assignment
            values = (
                json.load(sys.stdin)
                if any(v.startswith("session:") for v in cfg.auth.references().values())
                else {}
            )
            result = run(cfg, output, session=values)
            return int(result.status == "error")
    assert repo is not None
    config, sink, session = repo.worker_inputs(run_id)
    if run_id != sink.run_id:
        raise ValueError("Mismatched worker assignment")
    result = run(config, sink, session=session)
    return 1 if result.status == "error" else 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("run_id")
    raise SystemExit(main(parser.parse_args().run_id))
