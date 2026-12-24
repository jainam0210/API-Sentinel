from threading import Event
from time import monotonic, sleep

import pytest
from sqlalchemy import update
from sqlalchemy.exc import OperationalError

from api_sentinel.server.runs import Supervisor
from api_sentinel.store import models
from tests.unit.store.test_repository import configured, record, repository  # noqa: F401


class FakeProcess:
    def __init__(self):
        self.done = Event()
        self.signals = []

    def poll(self):
        return 0 if self.done.is_set() else None

    def terminate(self):
        self.signals.append("SIGTERM")

    def kill(self):
        self.signals.append("SIGKILL")
        self.done.set()


def wait_for(predicate):
    deadline = monotonic() + 3
    while not predicate() and monotonic() < deadline:
        sleep(0.01)
    assert predicate()


def test_queue_cancellation_and_worker_escalation(repo):
    _, _, config = configured(repo)
    processes = {}

    def spawn(_, identifier):
        process = processes[identifier] = FakeProcess()
        return process

    runs = Supervisor(
        repo, spawn=spawn, cancel_grace=0.06, terminate_grace=0.03, poll_interval=0.005
    )
    try:
        first, second, third = [runs.submit(config) for _ in range(3)]
        assert [first.status, second.status, third.status] == ["running", "queued", "queued"]
        assert list(processes) == [first.id]
        assert runs.cancel(third.id).status == "cancelled"
        assert runs.cancel(first.id).status == "running"
        assert repo.cancelled(first.id)
        assert not processes[first.id].signals
        wait_for(lambda: repo.run(first.id).status == "cancelled" and second.id in processes)
        assert processes[first.id].signals == ["SIGTERM", "SIGKILL"]
        repo.finish_run(second.id, "completed")
        processes[second.id].done.set()
        wait_for(lambda: second.id not in runs.workers)
        assert repo.run(second.id).status == "completed"
        assert processes[second.id].signals == []
    finally:
        runs.close()


def test_unexpected_exit_and_startup_recovery_keep_partial_results(repo):
    _, _, config = configured(repo)
    pending = repo.create_run(config)
    active = repo.create_run(config)
    repo.mark_running(active.id)
    repo.save_case(record(active.id, "old-partial"))
    with repo.session(write=True) as db:
        db.execute(update(models.Run).values(owner=None))  # As left by a process that is gone.
    repo.interrupt_active()
    assert repo.run(pending.id).status == repo.run(active.id).status == "interrupted"
    assert repo.cases(active.id)[0].id == "old-partial"
    assert repo.events(active.id, 0)[0][-1].type == "run_error"

    process = FakeProcess()
    runs = Supervisor(repo, spawn=lambda *_: process, poll_interval=0.005)
    try:
        run = runs.submit(config)
        process.done.set()
        wait_for(lambda: repo.run(run.id).status == "interrupted")
    finally:
        runs.close()


def test_spawn_failure_and_capacity_from_settings(repo):
    from api_sentinel.contracts.api import Settings

    _, _, config = configured(repo)

    def missing(*_):
        raise OSError("local fixture could not start")

    failed = Supervisor(repo, spawn=missing)
    assert failed.submit(config).status == "error"
    failed.close()

    repo.settings(Settings(max_concurrent_runs=2))
    runs = Supervisor(
        repo,
        spawn=lambda *_: FakeProcess(),
        cancel_grace=0.01,
        terminate_grace=0.01,
        poll_interval=0.005,
    )
    try:
        assert [runs.submit(config).status for _ in range(3)] == ["running", "running", "queued"]
    finally:
        runs.close()


def test_finalized_run_can_be_deleted_before_supervisor_reaps_worker(repo):
    _, _, config = configured(repo)
    processes = {}

    def spawn(_, identifier):
        process = processes[identifier] = FakeProcess()
        return process

    runs = Supervisor(repo, spawn=spawn, poll_interval=0.005)
    first = runs.submit(config)
    second = runs.submit(config)
    try:
        repo.finish_run(first.id, "completed")
        repo.delete_run(first.id)
        processes[first.id].done.set()
        wait_for(lambda: second.id in processes)
        assert first.id not in runs.workers
        assert repo.run(second.id).status == "running"
    finally:
        if second.id in processes:
            repo.finish_run(second.id, "completed")
            processes[second.id].done.set()
        runs.close()


@pytest.mark.parametrize("refusals", [2, 10_000])
def test_a_locked_database_does_not_keep_the_worker_slot(repo, monkeypatch, refusals):
    """R-25: the monitor thread used to die on the error, and no later run could start."""
    _, _, config = configured(repo)
    processes = {}

    def spawn(_, identifier):
        process = processes[identifier] = FakeProcess()
        return process

    runs = Supervisor(repo, spawn=spawn, poll_interval=0.005, finish_wait=0.01)
    first, second = runs.submit(config), runs.submit(config)
    original, attempts = repo.finish_run, []

    def finish(run_id, *args, **kwargs):
        if run_id == first.id:
            attempts.append(run_id)
            if len(attempts) <= refusals:
                raise OperationalError("UPDATE run", {}, Exception("database is locked"))
        return original(run_id, *args, **kwargs)

    monkeypatch.setattr(repo, "finish_run", finish)
    try:
        processes[first.id].done.set()
        wait_for(lambda: second.id in processes)
        assert first.id not in runs.workers
        assert repo.run(first.id).status == ("interrupted" if refusals == 2 else "running")
        assert len(attempts) > 1
    finally:
        for process in processes.values():
            process.done.set()
        runs.close()
