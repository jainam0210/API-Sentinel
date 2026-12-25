"""Use cases shared by the contract-preserving HTTP handlers."""

from collections.abc import Callable

from api_sentinel.analysis.regression import attach_failures, auxiliary, compare, corpus, options
from api_sentinel.cli.execution import (
    Engine,
    engine_adapter,
    replay_cases,
    replay_sequence,
)
from api_sentinel.contracts import api as a
from api_sentinel.contracts import results as r
from api_sentinel.contracts.api import Export
from api_sentinel.reports.render import Format, report_export
from api_sentinel.reports.reproduction import ReplayCase, build
from api_sentinel.reports.spec_location import stored_spec
from api_sentinel.security.credentials import check_credentials
from api_sentinel.store.repo import ACTIVE, Conflict, Missing, Repository


def complete_prefix(cases: list[r.CaseRecord], count: int) -> int:
    # Never compare a prefix that splits a dependency chain.
    count = max(0, count)
    if count >= len(cases):
        return len(cases)
    incomplete = {case.sequence_id for case in cases[count:] if case.sequence_id}
    for index in range(count - 1, -1, -1):
        if cases[index].sequence_id in incomplete:
            incomplete.update(case.sequence_id for case in cases[index:count] if case.sequence_id)
            count = index
    return count


def forget_replayed_ids(report: r.RegressionReport) -> None:
    """Replayed responses are not stored, so evidence on either side points at no case."""
    for changes in (
        report.newly_failing,
        report.resolved,
        report.persistent,
        report.behaviour_changed,
        report.status_changed,
    ):
        for change in changes:
            for side in (change.baseline, change.current):
                if side:
                    side.case_id = None


class Services:
    def __init__(self, repo: Repository, engine: Callable[[], Engine] | None = None) -> None:
        self.repo = repo
        self.engine = engine or (lambda: engine_adapter(repo.sessions))

    def save_config(self, body: a.ConfigInput) -> a.SavedConfig:
        check_credentials(body.config.auth.secret_references(), self.repo.sessions)
        return self.repo.save_config(body)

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

    def export_report(self, report: r.Report, format: Format) -> Export:
        if format in {"curl", "pytest"}:
            examples = [
                self.example(item, include_specification=format == "pytest")
                for item in report.failures
            ]
            return report_export(report, format, cases=examples)
        if format in {"json", "md", "html"}:
            config = report.run.config
            return report_export(
                report,
                format,
                comparisons=self.repo.comparisons(config.project_id, run_id=report.run.id),
                spec_diffs=self.repo.diffs(config.project_id, version_id=config.spec_version_id),
            )
        if format == "sarif":
            source = self.repo.spec_source(report.run.config.spec_version_id)
            return report_export(report, format, spec=stored_spec(*source))
        return report_export(report, format)

    def replay(self, failure_id: str) -> r.CaseRecord:
        failure = self.repo.failure(failure_id)
        run = self.repo.run(failure.run_id)
        original, minimized = self.repo.failure_cases(failure_id)
        example = minimized or original
        if example.sequence_id is not None and example.step_index is not None:
            return self.replay_sequence(run.id, example.sequence_id)[example.step_index]
        if example.request.body_truncated:
            raise Conflict("Replay requires complete request bodies")
        document = self.repo.document(run.config.spec_version_id)
        return replay_cases(self.engine(), run.config, [example], document)[0]

    def replay_sequence(self, run_id: str, sequence_id: str) -> list[r.CaseRecord]:
        run = self.repo.run(run_id)
        cases = [
            case
            for case in self.repo.cases(run_id)
            if case.sequence_id == sequence_id and not auxiliary(case)
        ]
        if not cases:
            raise Missing("Sequence not found")
        if any(case.request.body_truncated for case in cases):
            raise Conflict("Replay requires complete request bodies")
        document = self.repo.document(run.config.spec_version_id)
        return replay_sequence(self.engine(), run.config, cases, document, sequence_id)

    def compare(self, body: r.Comparison) -> r.RegressionReport:
        runs = [self.repo.run(identifier) for identifier in (body.run_a, body.run_b)]
        if any(run.config.project_id != body.project_id for run in runs):
            raise Missing("Run does not belong to this project")
        if any(run.status in ACTIVE for run in runs):
            raise Conflict("Wait for both runs to finish before comparing")
        baseline, current = [self.repo.cases(run.id) for run in runs]
        replays = None
        omitted = 0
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
            # Admit whole sequences against two baseline passes and one candidate pass.
            from collections import Counter

            remaining = min(
                runs[0].config.limits.max_requests_total // 2,
                runs[1].config.limits.max_requests_total,
            )
            sizes = Counter(case.sequence_id for case in selected if case.sequence_id)
            admitted = set()
            bounded = []
            for case in selected:
                seq = case.sequence_id
                if not seq or seq not in admitted:
                    needed = sizes[seq] if seq else 1
                    if needed > remaining:
                        continue
                    remaining -= needed
                    if seq:
                        admitted.add(seq)
                bounded.append(case)
            omitted = len(selected) - len(bounded)
            selected = bounded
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
                adapter, runs[0].config, selected + second_observations, old_doc, partial=True
            )
            split = len(selected)
            count = complete_prefix(selected, len(old_samples) - split)
            current = (
                replay_cases(adapter, runs[1].config, selected[:count], new_doc, partial=True)
                if count
                else []
            )
            count = complete_prefix(selected, len(current))
            omitted += split - count
            selected = selected[:count]
            current = current[:count]
            replays = {
                item.id: (old_samples[i], old_samples[split + i]) for i, item in enumerate(selected)
            }
            baseline = [
                sample.model_copy(
                    update={
                        "id": source.id,
                        "request": source.request,
                        "step_index": source.step_index,
                    }
                )
                for source, sample in zip(selected, old_samples[: len(selected)], strict=True)
            ]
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
        report = compare(
            body,
            baseline,
            current,
            baseline_replays=replays,
            ignore_volatile=runs[0].config.checks.ignore_volatile,
            relative_threshold=options(runs[1].config).relative_latency_threshold,
        )
        if body.kind == "replay":
            # Both sides were just sent again. A failure recorded earlier describes neither.
            forget_replayed_ids(report)
        else:
            report = attach_failures(
                report,
                self.repo.failures(run_id=body.run_a),
                self.repo.failures(run_id=body.run_b),
            )
        report.replay_omitted = omitted
        return self.repo.save_comparison(report)
