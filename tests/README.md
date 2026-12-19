# Test map

The standalone brief is absent from this checkout. This map uses the §17 test
families and the exact cross-references available in SPEC §§5, 9 and 10.

| File | Brief §17 family | Scope |
|---|---|---|
| unit/test_contracts.py | Unit | §4 contracts, F-14 auth references, F-16 limits and production guard |
| unit/test_cli.py | Unit | F-02 and F-19 validation, inspection and input errors |
| integration/test_routes.py | API contracts | Frozen OpenAPI paths and schemas, bearer enforcement, redacted validation errors |
| integration/test_migrations.py | Persistence integration | §6 upgrade, schema parity, WAL, foreign keys and downgrade |
| security/test_refs.py | Security | §9.4 local references, symlinks and remote denial |
| security/test_store.py | Security and persistence integration | §9.5 ORM and direct SQLite guards, recursive option validation, DB/WAL, logs, SSE and export canaries |
| unit/spec/test_ingest.py | Unit | F-02 operation matrix, located errors, array pointers, registry and reference limits |
| unit/security/test_policy.py | Security | §9.1–4 authorization, selection, production, DNS, origin and framing |
| unit/engine/test_auth.py | Unit | F-14 credential placement and expiration |
| unit/engine/test_checks.py | Unit | F-05 check outcomes and restricted invariants |
| unit/engine/test_generation.py | Unit | F-04, F-06 and F-11 seeded request hashes, Unicode, invalid formats, media types, YAML cases, shrinking |
| unit/engine/test_limits.py | Security | F-06 request and array caps, §9.5 redaction and body limits |
| integration/engine/test_run.py | Engine integration | F-02, F-04–06, F-11, F-14, F-16 and §9 HTTP fixtures for production guards, plugin loading and isolation, anonymous probes, DNS pinning, OAuth, redaction, serialized size, drip deadlines, examples, YAML, shrink events, stateful hooks and live concurrency. Slow RSS is a fixture measurement only |
| unit/analysis/test_classification_grouping.py | Unit | F-08–F-11 classification table, capture records, fingerprint normalization and reproducibility labels |
| unit/analysis/test_regression.py | Unit | F-12 corpus, comparison, volatility, environment exclusion and latency |
| unit/analysis/test_coverage_perf.py | Unit | F-15 and F-18 quantiles, rates, p99 cutoff, parameters, statuses and links |
| unit/diff/test_oasdiff.py | Unit and binary integration | F-13 pinned oasdiff commands, severity, direction, fragments and CI policy |
| unit/reports/test_exports.py | Unit and local fixture integration | F-11 and F-21 redaction for each format, literal cURL arguments, HTML escaping and executable pytest checks |
| unit/store/test_repository.py | Persistence integration | §6 and F-10 migration from 0001, history, concurrent grouping, retention, record bounds and settings |
| unit/server/test_supervisor.py | Unit | D8/F-16 capacity, cancellation, signal escalation, exit and restart recovery |
| integration/server/test_live_api.py | API integration | F-01/F-03 lifecycle/explorer, F-11/F-12 replay, F-13/F-21 exports, F-16 SSE resume and settings |
| integration/cli/test_engine_commands.py | CLI integration | F-19 precedence, authorization, policy exits, reports, replay, comparison, persistence and performance options |
| fixtures/mock_data.py | Shared fixtures | Synthetic §4 contracts for tests and API responses for the Step 1 server |
| ../web/src/App.test.tsx | Frontend | F-17 navigation and text escaping |
| e2e/test_cli.py | §17.10 | Installed CLI against a temporary local spec |
| ../web/e2e/shell.spec.ts | §17.10 | Browser to Vite to API, navigation with a Bookstore fixture project |

Run `make check` for fast tests and `make e2e` for the smoke workflows. The
existing Playwright shell expects a Bookstore project in the selected database.
Lane B execution tests exercise the engine boundary with a fake until Lane A
is integrated.

## Lane B audit regression tests

| Acceptance | Test |
|---|---|
| §9.5 / F-21 capture and export boundaries | `integration/cli/test_engine_commands.py::test_full_run_canary_covers_sqlite_logs_sse_and_every_export` scans the main DB, WAL, logs, SSE, all eight run renderers, all three failure exporters, `run.corpus.json` and `regression.json`. It injects raw data again after capture to exercise the file writers. |
| F-03 explorer and selection | `integration/server/test_live_api.py::test_project_version_target_config_and_run_history` checks method, path, schemas, inherited and overridden security, and persisted selection. |
| F-08 conflicting evidence | `unit/analysis/test_classification_grouping.py` tests explicitly invalid 5xx input and suppresses negative acceptance on positive cases. |
| F-11 cURL and pytest | `integration/cli/test_engine_commands.py::test_include_secrets_resolves_current_env_for_confirmed_curl_stdout_only` covers interactive and explicit confirmation, destination rejection, env rotation and absence of the literal and shell-quoted credential from files. `unit/reports/test_exports.py` executes supported pytest assertions and checks explicit skip reasons. |
| F-12 corpus and latency | `unit/analysis/test_regression.py` exercises unusable baseline pairs, volatile value/type/presence distinctions, 19 versus 20 samples, and a large median shift with p ≥ 0.01. `integration/server/test_live_api.py::test_api_regression_options_control_replay_corpus_retention_and_latency` checks API forwarding and `integration/cli/test_engine_commands.py::test_cli_regression_options_forward_to_corpus_and_offline_latency` exercises CLI flags, environment and offline archives. |
| F-13 pinned diff and CLI policy | `unit/diff/test_oasdiff.py` runs both commands, checks directional consequences and both source schemas, and covers breaking, warn-only and unchanged exits. Install with `scripts/install_oasdiff.sh` before `make check`. Missing or incorrect oasdiff fails the suite. |
| F-15 / F-19 thresholds and exits | `integration/cli/test_engine_commands.py` checks persisted and in-memory performance failures, explicit overrides of invalid env values, and normal entry-point exits 0–4. Controlled timing is synthetic until the engine integration. |
| F-18 / F-21 counts and metadata | `unit/reports/test_exports.py` covers exact/range/default precedence, per-operation and run totals in Markdown, HTML and JSON, versions and limitations in all report formats and failure exports, and CSV formula escaping. |

For offline comparison, export JSON from each run into a separate directory.
Keep `run.json` with its matching `run.corpus.json`. Run
`api-sentinel compare baseline/run.json current/run.json` from the parent
directory. A missing or mismatched corpus is an input error.
