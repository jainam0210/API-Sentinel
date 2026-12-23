"""Own worker processes and their cancellation lifecycle."""

import json
import os
import subprocess
import sys
from collections import deque
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass, field
from threading import Event, RLock, Thread
from time import monotonic
from typing import Protocol

from api_sentinel.cli.execution import runtime_config
from api_sentinel.contracts.config import RunConfig
from api_sentinel.contracts.results import RunSummary
from api_sentinel.security.credentials import check_credentials
from api_sentinel.store.repo import ACTIVE, Missing, Repository


class Process(Protocol):
    def poll(self) -> int | None: ...
    def terminate(self) -> None: ...
    def kill(self) -> None: ...


@dataclass
class Worker:
    process: Process
    cancelled: Event = field(default_factory=Event)
    thread: Thread | None = None


def spawn_worker(repository: Repository, run_id: str) -> Process:
    database_path = repository.engine.url.database
    env = {**os.environ, "API_SENTINEL_DB": database_path} if database_path else None
    session = repository.session_values(repository.run(run_id).config)
    process = subprocess.Popen(
        [sys.executable, "-m", "api_sentinel.worker", run_id],
        env=env,
        stdin=subprocess.PIPE if session else subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    if process.stdin:
        with process.stdin:
            process.stdin.write(json.dumps(session).encode())
    return process


class Supervisor:
    def __init__(
        self,
        repository: Repository,
        *,
        spawn: Callable[[Repository, str], Process] = spawn_worker,
        cancel_grace: float = 5,
        terminate_grace: float = 1,
        poll_interval: float = 0.1,
    ) -> None:
        self.repository = repository
        self.spawn = spawn
        self.cancel_grace = cancel_grace
        self.terminate_grace = terminate_grace
        self.poll_interval = poll_interval
        self.lock = RLock()
        self.pending: deque[str] = deque()
        self.workers: dict[str, Worker] = {}
        self.closing = False

    def submit(self, config: RunConfig) -> RunSummary:
        with self.lock:
            from api_sentinel.security.redact import credential_scope

            values = self.repository.session_values(config)
            references = config.auth.secret_references()
            check_credentials(references, values)
            secrets = [values[ref[8:]] for ref in references.values() if ref.startswith("session:")]
            with credential_scope(values=secrets, headers=config.auth.secret_names()):
                run = self.repository.create_run(runtime_config(config))
            self.pending.append(run.id)
            self.drain()
            return self.repository.run(run.id)

    def drain(self) -> None:
        with self.lock:
            limit = self.repository.settings().max_concurrent_runs
            while self.pending and not self.closing and len(self.workers) < limit:
                run_id = self.pending.popleft()
                run = self.repository.mark_running(run_id)
                if run.status != "running":
                    self.repository.finish_run(run_id, "cancelled")
                    continue
                try:
                    process = self.spawn(self.repository, run_id)
                except OSError:
                    self.repository.finish_run(run_id, "error", reason="Worker could not start")
                    continue
                worker = self.workers[run_id] = Worker(process)
                worker.thread = Thread(target=self.monitor, args=(run_id, worker), daemon=True)
                worker.thread.start()

    def cancel(self, run_id: str) -> RunSummary:
        with self.lock:
            run = self.repository.request_cancel(run_id)
            if run.status not in ACTIVE:
                return run
            if run_id in self.pending:
                self.pending.remove(run_id)
                return self.repository.finish_run(run_id, "cancelled")
            worker = self.workers.get(run_id)
            if worker:
                worker.cancelled.set()
                return run
            return self.repository.finish_run(run_id, "cancelled")

    def monitor(self, run_id: str, worker: Worker) -> None:
        deadline = None
        stage = 0
        sleeper = Event()
        while worker.process.poll() is None:
            if worker.cancelled.is_set():
                if deadline is None:
                    deadline = monotonic() + self.cancel_grace
                if monotonic() >= deadline:
                    try:
                        if stage == 0:
                            worker.process.terminate()
                        elif stage == 1:
                            worker.process.kill()
                    except ProcessLookupError:
                        pass
                    stage += 1
                    deadline = monotonic() + self.terminate_grace
                sleeper.wait(self.poll_interval)
            else:
                worker.cancelled.wait(self.poll_interval)
        with self.lock:
            status = "cancelled" if worker.cancelled.is_set() else "interrupted"
            # A worker can commit its terminal state before the process reaps.
            with suppress(Missing):
                self.repository.finish_run(
                    run_id, status, reason="Worker exited before finalizing the run"
                )
            self.workers.pop(run_id, None)
            if not self.closing:
                self.drain()

    def close(self) -> None:
        with self.lock:
            self.closing = True
            threads = [item.thread for item in self.workers.values()]
            for run_id in [*self.pending, *self.workers]:
                try:
                    self.cancel(run_id)
                except Missing:
                    if worker := self.workers.get(run_id):
                        worker.cancelled.set()
        for thread in threads:
            if thread:
                thread.join(self.cancel_grace + self.terminate_grace + 2 * self.poll_interval + 1)
