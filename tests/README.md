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
| fixtures/mock_data.py | Shared fixtures | Synthetic §4 API responses for the Step 1 server |
| ../web/src/App.test.tsx | Frontend | F-17 navigation and text escaping |
| e2e/test_cli.py | §17.10 | Installed CLI against a temporary local spec |
| ../web/e2e/shell.spec.ts | §17.10 | Browser to Vite to mock server, navigation |

Run `make check` for fast tests and `make e2e` for the smoke workflows. The full
demo, engine and evaluation workflows belong to later steps.
