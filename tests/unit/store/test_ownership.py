"""R-24 and R-25: who may end a run, and how long ending one blocks other writers."""

import json
import os
import subprocess
import sys
from datetime import timedelta
from threading import Event, Thread

import pytest
from sqlalchemy import select, update

from api_sentinel.store import models as m
from api_sentinel.store import owner
from api_sentinel.store import repo as repo_module
from api_sentinel.store.repo import Conflict, now
from api_sentinel.store.retention import collect
from tests.unit.store.test_repository import configured, record, repository  # noqa: F401


def disown(repo, run_id, value, beat=None):
    with repo.session(write=True) as db:
        db.execute(update(m.Run).where(m.Run.id == run_id).values(owner=value, heartbeat=beat))


def owned_by(**changes):
    return json.dumps({**json.loads(owner.current()), **changes})


def active(repo):
    _, _, config = configured(repo)
    run = repo.create_run(config)
    repo.mark_running(run.id)
    return run.id


def test_startup_leaves_a_run_whose_process_is_alive(repo):
    """A dashboard started beside `test --save` used to interrupt the CLI's run."""
    run_id = active(repo)
    child = subprocess.Popen([sys.executable, "-c", "input()"], stdin=subprocess.PIPE)
    try:
        disown(repo, run_id, owned_by(pid=child.pid, started=owner.started(child.pid)))
        repo.interrupt_active()
        assert repo.run(run_id).status == "running"
        child.kill()
        # Dead but not yet reaped by its parent, so the PID still exists.
        os.waitid(os.P_PID, child.pid, os.WEXITED | os.WNOWAIT)
        repo.interrupt_active()
        assert repo.run(run_id).status == "interrupted"
    finally:
        child.kill()
        child.communicate()


@pytest.mark.parametrize("value", [None, "not json", "{}"])
def test_a_run_without_a_usable_owner_is_interrupted(repo, value):
    run_id = active(repo)
    disown(repo, run_id, value)
    repo.interrupt_active()
    assert repo.run(run_id).status == "interrupted"


def test_a_reused_pid_is_not_the_owner(repo):
    run_id = active(repo)
    disown(repo, run_id, owned_by(started="1"), now())
    repo.interrupt_active()
    assert repo.run(run_id).status == "interrupted"


@pytest.mark.parametrize("age,status", [(1, "running"), (10, "interrupted")])
def test_an_owner_in_another_container_is_judged_by_its_heartbeat(repo, age, status):
    run_id = active(repo)
    disown(repo, run_id, owned_by(host="elsewhere"), now() - timedelta(minutes=age))
    repo.interrupt_active()
    assert repo.run(run_id).status == status


def test_an_active_run_keeps_its_heartbeat_fresh(repo):
    run_id = active(repo)
    old = now() - timedelta(minutes=10)
    disown(repo, run_id, owner.current(), old)
    repo.beats.clear()
    assert not repo.cancelled(run_id)  # The engine asks before every request.

    def beat():
        with repo.session() as db:
            return db.scalar(select(m.Run.heartbeat).where(m.Run.id == run_id))

    assert repo_module.aware(beat()) > old + timedelta(minutes=9)
    # Another process asking about the run does not vouch for its owner.
    disown(repo, run_id, owned_by(pid=1), old)
    repo.beats.clear()
    repo.cancelled(run_id)
    assert repo_module.aware(beat()) == old


def test_an_interrupted_run_says_why(repo):
    run_id = active(repo)
    disown(repo, run_id, None)
    repo.interrupt_active()
    reason = repo.run(run_id).reason
    assert reason and "stopped" in reason
    with pytest.raises(Conflict, match="interrupted") as raised:
        repo.save_case(record(run_id, "late"))
    assert reason in str(raised.value)
    assert repo.report(run_id).run.reason == reason


def test_a_worker_takes_over_the_run_it_was_given(repo):
    from api_sentinel.store.repo import worker_repository

    run_id = active(repo)
    disown(repo, run_id, owned_by(pid=1))
    with worker_repository(run_id), repo.session() as db:
        assert db.get(m.Run, run_id).owner == owner.current()


# R-25


@pytest.fixture
def paused(monkeypatch):
    """Stop the summary at its slowest part until the test lets it continue."""
    reached, resume = Event(), Event()
    original = repo_module.regression.corpus

    def slow(*args, **kwargs):
        reached.set()
        assert resume.wait(20)
        return original(*args, **kwargs)

    monkeypatch.setattr(repo_module.regression, "corpus", slow)
    yield reached, resume
    resume.set()


def in_thread(action):
    errors = []

    def call():
        try:
            action()
        except BaseException as error:  # noqa: BLE001 - re-raised by the test.
            errors.append(error)

    thread = Thread(target=call)
    thread.start()
    return thread, errors


@pytest.mark.parametrize("work", ["finish", "retention"])
def test_another_writer_succeeds_while_a_run_is_summarized(repo, paused, work):
    reached, resume = paused
    run_id = active(repo)
    repo.save_case(record(run_id, "one"))
    if work == "retention":
        resume.set()
        repo.finish_run(run_id, "completed")
        _, _, config = configured(repo, "second")
        project = repo.run(run_id).config.project_id
        config = config.model_copy(
            update={
                "project_id": project,
                "spec_version_id": repo.run(run_id).config.spec_version_id,
            }
        )
        later = repo.create_run(config).id
        repo.mark_running(later)
        repo.finish_run(later, "completed")
        reached.clear()
        resume.clear()
        thread, errors = in_thread(lambda: collect(repo, 1))
    else:
        thread, errors = in_thread(lambda: repo.finish_run(run_id, "completed"))
    assert reached.wait(20)
    try:
        repo.create_project("written meanwhile")  # Locked out for five seconds before the fix.
    finally:
        resume.set()
        thread.join(20)
    assert not errors
    assert repo.run(run_id).status == "completed"


def test_a_case_saved_while_the_run_is_summarized_is_counted(repo, paused):
    reached, resume = paused
    run_id = active(repo)
    repo.save_case(record(run_id, "one"))
    thread, errors = in_thread(lambda: repo.finish_run(run_id, "completed"))
    assert reached.wait(20)
    repo.save_case(record(run_id, "two", failing=True))
    resume.set()
    thread.join(20)
    assert not errors
    row = repo.run(run_id)
    assert (row.status, row.cases, row.passed) == ("completed", 2, 1)
    with repo.session() as db:
        kept = select(m.CaseRecord.id).where(m.CaseRecord.in_corpus)
        assert set(db.scalars(kept)) == {"one", "two"}


def test_a_minimized_case_outside_the_corpus_survives_retention(repo):
    """R-30: the failure still points at it after cleanup."""
    from api_sentinel.analysis.classify import classify
    from tests.unit.store.test_repository import failure_record

    run_id = active(repo)
    original = repo.save_case(record(run_id, "original", response_status=500, failing=True))
    minimal = record(run_id, "minimal", response_status=500)
    repo.save_case(minimal)
    repo.save_case(record(run_id, "ordinary"))
    failure = failure_record(
        original, classify(original, "not_a_server_error"), "not_a_server_error", 42
    ).model_copy(update={"minimized_case_id": "minimal"})
    repo.save_failure(failure)
    repo.finish_run(run_id, "completed")
    # A run finished by an older version did not mark this case.
    with repo.session(write=True) as db:
        db.execute(update(m.CaseRecord).values(in_corpus=False))
        row = db.get(m.Run, run_id)
        row.stats_json = {**row.stats_json, "pruned": False}
    newer = repo.create_run(repo.run(run_id).config).id
    repo.finish_run(newer, "completed")
    from api_sentinel.store import retention

    before = retention.apply
    try:
        retention.apply = lambda *_: None  # Nothing re-marks it, so only the guard is left.
        collect(repo, 1)
    finally:
        retention.apply = before
    assert {case.id for case in repo.cases(run_id)} == {"original", "minimal"}
