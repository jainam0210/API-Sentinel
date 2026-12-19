# Test map

The standalone brief is absent from this checkout. This map uses the §17 test
families and the exact cross-references available in SPEC §§5, 9 and 10.

| File | Brief §17 family | Scope |
|---|---|---|
| unit/test_contracts.py | Unit | §4 contracts, F-14 auth references, F-16 limits and production guard |
| unit/test_cli.py | Unit | F-02 and F-19 validation, inspection and explicit stubs |
| integration/test_routes.py | API contracts | Every OpenAPI operation, response validation, exports, SSE framing and resume |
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
| fixtures/mock_data.py | Shared fixtures | Synthetic §4 API responses for the Step 1 server |
| ../web/src/App.test.tsx | Frontend | F-17 navigation and text escaping |
| e2e/test_cli.py | §17.10 | Installed CLI against a temporary local spec |
| ../web/e2e/shell.spec.ts | §17.10 | Browser to Vite to mock server, navigation |

Run `make check` for fast tests and `make e2e` for the smoke workflows. The full
demo, engine and evaluation workflows belong to later steps.
