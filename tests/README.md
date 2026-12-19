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
| unit/analysis/test_classification_grouping.py | Unit | F-08–F-11 classification table, capture records, fingerprint normalization and reproducibility labels |
| unit/analysis/test_regression.py | Unit | F-12 corpus, comparison, volatility, environment exclusion and latency |
| unit/analysis/test_coverage_perf.py | Unit | F-15 and F-18 quantiles, rates, p99 cutoff, parameters, statuses and links |
| unit/diff/test_oasdiff.py | Unit and binary integration | F-13 pinned oasdiff commands, severity, direction, fragments and CI policy |
| unit/reports/test_exports.py | Unit and local fixture integration | F-11 and F-21 redaction for each format, literal cURL arguments, HTML escaping and executable pytest checks |
| unit/store/test_repository.py | Persistence integration | §6 and F-10 migration from 0001, history, concurrent grouping, retention, record bounds and settings |
| unit/server/test_supervisor.py | Unit | D8/F-16 capacity, cancellation, signal escalation, exit and restart recovery |
| integration/server/test_live_api.py | API integration | F-01/F-03 lifecycle/explorer, F-11/F-12 replay, F-13/F-21 exports, F-16 SSE resume and settings |
| integration/cli/test_engine_commands.py | CLI integration | F-19 precedence, authorization, policy exits, reports, replay, comparison, persistence and performance options |
| fixtures/mock_data.py | Shared fixtures | Synthetic §4 contracts for tests |
| ../web/src/App.test.tsx | Frontend | F-17 navigation and text escaping |
| e2e/test_cli.py | §17.10 | Installed CLI against a temporary local spec |
| ../web/e2e/shell.spec.ts | §17.10 | Browser to Vite to API, navigation with a Bookstore fixture project |

Run `make check` for fast tests and `make e2e` for the smoke workflows. The
existing Playwright shell expects a Bookstore project in the selected database.
Lane B execution tests exercise the engine boundary with a fake until Lane A
is integrated.
