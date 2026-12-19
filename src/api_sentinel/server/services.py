"""Use cases shared by the contract-preserving HTTP handlers."""

from collections.abc import Callable

from api_sentinel.analysis.regression import compare, corpus, options
from api_sentinel.cli.execution import Engine, engine_adapter, replay_cases
from api_sentinel.contracts import results as r
from api_sentinel.reports.reproduction import ReplayCase, build
from api_sentinel.store.repo import ACTIVE, Conflict, Missing, Repository


class Services:
    def __init__(self, repo: Repository, engine: Callable[[], Engine] | None = None) -> None:
        self.repo = repo
        self.engine = engine or (lambda: engine_adapter(repo.sessions))

    def session(self, value: str) -> str:
        from secrets import token_urlsafe

        if len(self.repo.sessions) >= 256:
            raise Conflict("Session limit reached")
        key = token_urlsafe(24)
        self.repo.sessions[key] = value
        return "session:" + key

    def example(self, failure: r.Failure, *, include_specification: bool = False) -> ReplayCase:
        run = self.repo.run(failure.run_id)
        original, minimized = self.repo.failure_cases(failure.id)
        operation = next(
            (
                op
                for op in self.repo.operations(run.config.spec_version_id)
                if op.operation_id == failure.operation_id
            ),
            None,
        )
        expectation: r.Data = {"responses": operation.responses} if operation else {}
        example = build(
            failure,
            original,
            minimized,
            str(run.config.target.base_url),
            run.config.auth,
            expectation,
        )
        if include_specification:
            example.specification = self.repo.document(run.config.spec_version_id)
        return example

    def replay(self, failure_id: str) -> r.CaseRecord:
        failure = self.repo.failure(failure_id)
        run = self.repo.run(failure.run_id)
        original, minimized = self.repo.failure_cases(failure_id)
        example = minimized or original
        cases = [example]
        if example.sequence_id is not None:
            cases = [
                case for case in self.repo.cases(run.id) if case.sequence_id == example.sequence_id
            ]
            cases.sort(key=lambda case: case.step_index if case.step_index is not None else -1)
        if any(case.request.body_truncated for case in cases):
            raise Conflict("Replay requires complete request bodies")
        document = self.repo.document(run.config.spec_version_id)
        replayed = replay_cases(self.engine(), run.config, cases, document)
        return replayed[next(index for index, case in enumerate(cases) if case.id == example.id)]

    def compare(self, body: r.Comparison) -> r.RegressionReport:
        runs = [self.repo.run(identifier) for identifier in (body.run_a, body.run_b)]
        if any(run.config.project_id != body.project_id for run in runs):
            raise Missing("Run does not belong to this project")
        if any(run.status in ACTIVE for run in runs):
            raise Conflict("Wait for both runs to finish before comparing")
        baseline, current = [self.repo.cases(run.id) for run in runs]
        replays = None
        if body.kind == "replay":
            failures = self.repo.failures(run_id=body.run_a)
            selected = corpus(
                baseline,
                runs[0].config.seed,
                corpus_per_op=options(runs[0].config).corpus_per_op,
                include_sequences=True,
                failing_ids=(
                    case_id
                    for item in failures
                    for case_id in (item.original_case_id, item.minimized_case_id)
                    if case_id
                ),
            )
            if any(case.request.body_truncated for case in selected):
                raise Conflict("Replay corpus contains truncated requests")
            adapter = self.engine()
            old_doc, new_doc = [self.repo.document(run.config.spec_version_id) for run in runs]
            second_observations = [
                case.model_copy(update={"sequence_id": f"second:{case.sequence_id}"})
                if case.sequence_id is not None
                else case
                for case in selected
            ]
            old_samples = replay_cases(
                adapter, runs[0].config, selected + second_observations, old_doc
            )
            replays = dict(
                zip(
                    (item.id for item in selected),
                    zip(
                        old_samples[: len(selected)],
                        old_samples[len(selected) :],
                        strict=True,
                    ),
                    strict=True,
                )
            )
            baseline = selected
            current = replay_cases(adapter, runs[1].config, selected, new_doc)
            # The replay adapter may emit capture-specific IDs. Compare each replay with its input.
            current = [
                result.model_copy(
                    update={
                        "request": source.request,
                        "step_index": source.step_index,
                        "operation_id": source.operation_id,
                    }
                )
                for source, result in zip(selected, current, strict=True)
            ]
        return self.repo.save_comparison(
            compare(
                body,
                baseline,
                current,
                baseline_replays=replays,
                ignore_volatile=runs[0].config.checks.ignore_volatile,
                relative_threshold=options(runs[1].config).relative_latency_threshold,
            )
        )
