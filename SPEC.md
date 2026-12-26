# API Sentinel — Implementation Specification (SPEC.md)

Status: binding spec for all coding agents. Version: spec-v1 (2026-12-18).
Owner: Jainam. Implementers: Codex (primary), Claude Code (independent review only).

API Sentinel is a local-first API reliability platform. Given an OpenAPI spec and an authorized target,
it generates and runs positive, negative, boundary, property-based and stateful tests. It validates
contracts, classifies and groups failures, minimizes and replays them, compares runs and spec versions,
measures latency and exports reports. It has a web dashboard, a CLI and CI integration. All three
share **one engine**.

Mature libraries do the heavy lifting: Schemathesis and Hypothesis for generation, shrinking and
state machines; oasdiff for spec diffing. Our original work is the orchestration, failure
normalization and grouping, the regression engine, coverage, persistence, reporting, security
controls, UI and the evaluation harness. Docs must keep this split explicit (see §14).

---

## 0. Non-negotiable rules

1. Agents never change git state. See the footer of each prompt. Never work on `main`.
2. No `Co-authored-by` trailers and no "Generated with" lines anywhere. No LICENSE file. README says "License: not yet chosen".
3. Never cut scope silently. Every feature ID in §5 ends as DONE, or as DEFERRED with a reason in `docs/DESIGN_DECISIONS.md` that Jainam approves.
4. Never fabricate numbers. Every metric in docs comes from a committed command plus a raw output file under `bench/results/raw/`.
5. No placeholders that pretend to work. Stubs are allowed only before `contracts-v1` and must raise `NotImplementedError`.
6. No paid services and no LLM dependency. The core works offline against local targets.
7. Secrets never reach the DB, logs, reports, cURL exports or git (§9.5).
8. Keep `.handoff/<step>-progress.md` (gitignored) updated after each item.

---

## 1. Phase 0 decisions (binding; copy into docs/DESIGN_DECISIONS.md in Step 1)

| # | Decision | Choice | Why |
|---|---|---|---|
| D1 | Shape | Modular monolith: one Python package, one FastAPI server, one React SPA. No brokers or microservices. | Speed; Pulse covers distributed execution. |
| D2 | Python | 3.12, managed with `uv`, `pyproject.toml` with pinned versions and `uv.lock`. | Reproducibility. |
| D3 | Generation engine | **Schemathesis 4.x** through its Python API (pin the exact version after the Step 1 spike). Hypothesis is pinned to the version Schemathesis resolves. | Mature, active, covers positive/negative/coverage/stateful. |
| D4 | How we drive it | Our orchestrator owns the loop. Per operation it calls the Schemathesis strategy APIs inside our own Hypothesis `@given` test with explicit `settings(seed, max_examples, database=None, deadline=None)`, sends through **our** safe transport and runs checks. Stateful runs use `schema.as_state_machine()` subclassed with our hooks. If the spike shows a needed capability (for example the deterministic coverage phase) is only reachable via the engine or CLI, use `schemathesis.engine` in-process or the CLI with structured reports as a fallback **for that phase only**, and record it in D-log. | We need per-case capture, original-vs-minimized, cancellation, rate limits and persistence, which a black-box CLI call cannot give. |
| D5 | Spec validation | `openapi-spec-validator` (2.0 / 3.0 / 3.1) plus our safe-ref pre-pass (§9.4). Load the validated, ref-checked dict into Schemathesis with `from_dict`. | Honest errors; SSRF-safe refs. |
| D6 | Spec diff | **oasdiff** Go binary, pinned version, installed by `scripts/install_oasdiff.sh` (checksum verified) and in the Dockerfile. Invoked as a subprocess with JSON output. We add a normalized model, direction-aware explanations, severity mapping and CI thresholds. | Do not reimplement OpenAPI compatibility. |
| D7 | Persistence | SQLite (WAL) + SQLAlchemy 2.x + Alembic. One DB file at `~/.local/share/api-sentinel/sentinel.db` (override `API_SENTINEL_DB`). No Postgres. | Local-first. |
| D8 | Run execution | Each run executes in a **separate worker process** (`python -m api_sentinel.worker <run_id>`) started by the server or in-process by the CLI. The worker writes events to the DB. The server streams them over **SSE**. Cancellation is cooperative (DB flag checked between cases), then SIGTERM after 5 s, then SIGKILL. At most 1 concurrent run by default (configurable to 2). | Clean cancellation, memory isolation, shared engine for CLI and UI. |
| D9 | Concurrency | Property-based, negative, boundary and stateful phases run sequentially. That keeps them deterministic per seed and lets Hypothesis shrink. Controlled concurrency (asyncio + httpx with a semaphore) is used in **performance mode** and in **regression replay**. A global token-bucket rate limit applies to every phase. | Reproducibility first; documented trade-off. |
| D10 | CLI | Typer. Entry point `api-sentinel`. | Spec. |
| D11 | Frontend | React + TypeScript + Vite, pnpm, TanStack Query, React Router, Tailwind + shadcn/ui, Recharts. API types generated with `openapi-typescript` from the backend OpenAPI and committed to `web/src/api/schema.d.ts`. No `dangerouslySetInnerHTML`. | Speed and safety. |
| D12 | Live updates | SSE (`text/event-stream`) with `Last-Event-ID` resume from the DB event table. | Simpler than WebSockets; resumable. |
| D13 | Reports | JSON (canonical), Markdown, HTML (Jinja2 autoescape, inline CSS, no JS), JUnit XML, SARIF 2.1.0, CSV (latency and coverage tables), cURL, pytest regression file. | F-21 lists what a report contains. |
| D14 | Auth | Bearer, API key (header, query or cookie), Basic, custom headers, OAuth2 **client-credentials** with token refresh on expiry or 401. No interactive OAuth flows. | Practical scope. |
| D15 | Spec support | OpenAPI 3.0 and 3.1 fully targeted. Swagger 2.0 for ingestion, exploration and testing where Schemathesis supports it. Diff support for 2.0 is whatever oasdiff supports, as measured. Publish a measured matrix in README. | Honesty. |
| D16 | Server exposure | Binds 127.0.0.1 by default. Binding elsewhere requires `API_SENTINEL_TOKEN`, sent as a Bearer token by the SPA. CORS is off except the Vite dev origin. | §9.6. |
| D17 | AI | None in core. No LLM code paths in this version. | The core works offline with no paid API, and AI never decides whether a check passed. |

Every later decision goes in `docs/DESIGN_DECISIONS.md` as `D-log-NN` with alternatives and trade-off.

---

## 2. Repository layout

GitHub repository and root directory: **`API-Sentinel`**. The Python package is `api_sentinel`
(importable name), the distribution and CLI are `api-sentinel`, and the Docker image is `api-sentinel`.
Those names stay lowercase because the tooling requires it.

```
API-Sentinel/
  SPEC.md  CLAUDE.md  AGENTS.md  README.md  Makefile  pyproject.toml  uv.lock  .gitignore
  Dockerfile  docker-compose.yml  .env.example
  src/api_sentinel/
    contracts/      # pydantic models shared by everything (RunConfig, Event, Failure, Report...)  [contracts-v1]
    spec/           # loader.py safe_refs.py validate.py registry.py compat.py
    engine/         # orchestrator.py transport.py checks.py capture.py invariants.py replay.py
                    # phases/{examples,positive,negative,boundary,stateful,performance}.py  events.py auth.py
    analysis/       # classify.py fingerprint.py grouping.py normalize.py regression.py coverage.py perf_stats.py flaky.py
    diff/           # oasdiff_runner.py model.py explain.py policy.py
    security/       # redact.py targets.py fetch.py
    store/          # models.py repo.py retention.py  migrations/ (alembic)
    reports/        # json.py markdown.py html.py junit.py sarif.py csv.py curl.py pytest_export.py templates/
    server/         # app.py routes/*.py sse.py runs.py (worker supervisor)
    worker.py
    cli/            # main.py and commands
  web/              # Vite React app
  demo/             # demo APIs + defect manifests + spec-diff ground truth   (lane D, written blind)
  bench/            # harness, manual_baseline/, configs/, results/raw/
  tests/            # unit/ integration/ e2e/ security/ ; web tests live in web/
  examples/         # sentinel.toml, github-actions workflow, invariants example
  scripts/          # install_oasdiff.sh, dev.sh, bench.sh, gen_client.sh
  .github/workflows/ ci.yml  sentinel-demo.yml
  .github/actions/api-sentinel/action.yml   # reusable composite action
  docs/ ARCHITECTURE.md DESIGN_DECISIONS.md LEARNING_GUIDE.md TECHNICAL_QA.md BENCHMARK_RESULTS.md COMPATIBILITY.md
```

`.gitignore` includes `.handoff/`, `.venv/`, `node_modules/`, `web/dist/`, `test-results/`,
`playwright-report/`, `*.db`, `.env`, `bench/results/tmp/`, `.hypothesis/`.

---

## 3. Architecture and data flow

```
spec source (file | URL | paste)
  -> security.fetch (SSRF-safe) -> spec.safe_refs (ref policy) -> spec.validate (openapi-spec-validator)
  -> spec.registry (Operation registry: params, bodies, responses, auth, links, constraints, unsupported list)
  -> store (Specification + SpecVersion, sha256 of canonical JSON)
RunConfig (target, auth ref, strategies, budgets, limits, selection, invariants, seed)
  -> worker -> engine.orchestrator
       phases: examples -> positive -> negative -> boundary -> stateful -> performance   (each optional)
       each case: build -> transport.send (rate limit, timeout, size cap, no redirects, target pinning, auth)
                 -> checks (Schemathesis checks + our invariants) -> capture (record case, response, timing)
       on failure: Hypothesis shrinks -> capture keeps FIRST failing case and FINAL minimal case
                 -> replay minimal case 3x -> flaky.label
  -> analysis.classify -> analysis.fingerprint -> grouping -> store
  -> events (progress, failures) -> SSE -> UI
post-run: coverage, perf_stats, report generation
compare: analysis.regression (replay corpus of run A against target B, normalized behaviour signatures)
diff: diff.oasdiff_runner -> diff.model -> diff.explain -> diff.policy (CI threshold)
```

The CLI calls the same `engine.orchestrator.run(config, sink)`. The sink is either the DB (server and
CLI with `--save`) or an in-memory collector that writes JSON reports (CLI default for CI).

---

## 4. Contracts (Step 1 freezes these as `contracts-v1`)

Pydantic v2 models in `src/api_sentinel/contracts/`. Minimum fields:

- `Target`: name, base_url, env_kind (`local|test|staging|production`), authorized_by, authorized_at, allow_private_network (bool), allowed_methods, extra_allowed_hosts (for OAuth token URL only).
- `AuthConfig`: kind (`none|bearer|api_key|basic|headers|oauth2_cc`). Values are **references only**: `env:VAR_NAME` or `session:<id>` (held in server memory, never persisted). Plus location and name for api_key, token_url and scopes for oauth2_cc.
- `Selection`: operation_ids, tags, methods, path_glob, exclude.
- `Limits`: max_examples_per_op, max_requests_total, max_run_seconds, request_timeout_s, rate_limit_rps, concurrency (perf and replay only), max_request_bytes, max_response_bytes (default 1 MiB; store ≤ 64 KiB per body), max_stateful_steps.
- `Strategies`: examples, positive, negative, boundary, stateful, performance (each bool + options).
- `Checks`: enabled check names; `invariants` (list of `InvariantSpec`, §5 F-05); `ignore_volatile` JSONPaths.
- `RunConfig`: project_id, spec_version_id, target, auth, selection, strategies, limits, checks, seed (int, required; generated and stored if omitted), engine_versions (filled at run).
- `CaseRecord`: id, run_id, operation_id, phase, kind (`positive|negative|boundary|stateful|user|performance|replay`), request (method, url path template, path/query/header/cookie params, body, content_type, all redacted), response (status, headers, body_truncated, size, content_type), elapsed_ms, checks (list of name → pass|fail|skip + message), sequence_id and step_index (stateful).
- `Failure`: id, run_id, group_id, category (§5 F-09), classification (`confirmed_contract_violation|potential_implementation_defect|spec_ambiguity|unsupported_validation|environment`), explanation (deterministic text, generated from rules), check_name, operation_id, original_case_id, minimized_case_id, minimization (`succeeded|not_applicable|failed|not_attempted`), reproducibility (`deterministic|flaky|not_reproduced`), seed, fingerprint.
- `FailureGroup`: id, project_id, fingerprint, first_seen_run, last_seen_run, occurrences, representative_failure_id, status (`open|resolved`).
- `Event`: run_id, seq, ts, type (`run_started|phase_started|case_done|failure|progress|phase_done|run_done|run_cancelled|run_error`), payload.
- `RunSummary`, `CoverageReport`, `PerfSummary`, `RegressionReport`, `SpecDiffReport`: see §5.

Server REST API under `/api/v1`. All routes exist at contracts-v1 with mock responses from
`tests/fixtures/mock_data.py`: projects, specs (import, list, versions, operations), targets, runs (create,
get, cancel, events SSE, cases, failures, coverage, perf), failures (get, replay, export curl|pytest|json),
groups, compare (create, get), diffs (create, get), reports (export by format), settings.
TypeScript types are generated from this OpenAPI.

---

## 5. Features and acceptance criteria

"AC" means acceptance criteria. Each AC needs at least one automated test.

**F-01 Project management.** CRUD projects. Multiple specs per project, each with versions (label such as `v1`, sha256, source, imported_at). Targets per project. Saved run configs. Run history. Delete a project or run (cascade, with confirmation in the UI). Refresh a spec from its source as a new version.
AC: create, import two versions, run, delete version and run; history retained correctly.

**F-02 Spec ingestion.** Sources: file upload (YAML/JSON), URL (through the SSRF-safe fetcher), paste. Validate with clear, located errors (JSON pointer and message). Extract into the operation registry: API metadata, server URLs, endpoints and methods, path and query parameters, headers, cookies, request bodies and content types, response schemas and expected status codes, authentication schemes, required and optional fields, schema references and constraints, composition, examples and links between operations. List unsupported constructs per operation, such as XML bodies, `callbacks`, `webhooks` and unsupported formats.
AC: tests for valid YAML and JSON in 2.0/3.0/3.1, malformed, missing fields, internal refs, file refs inside the spec dir, rejected refs (outside dir, remote without allowlist, too deep, too large), recursive refs.

**F-03 Endpoint explorer.** API and UI list operations grouped by tag, showing method, path, summary, params, request and response schemas, documented statuses, auth, coverage so far and historical failure count. Selection by operation, tag, method or whole spec feeds into RunConfig.

**F-04 Generation strategies.**
- `examples`: spec examples.
- `positive`: schema-valid fuzzing.
- `negative`: schema-violating fuzzing.
- `boundary`: Schemathesis coverage phase if reachable (D4), else our deterministic generator for min/max, ±1, min/max lengths, empty arrays and strings, enum and non-enum values, wrong types, missing required fields, null, additional properties, unicode, bad date/uuid formats and wrong content type.
- `user`: user-defined cases from YAML.
Each case is labelled with its kind. A documented 4xx on a negative case is a **pass**.
AC: unit tests prove positive cases validate against the schema, negative cases do not, boundary values hit the stated edges, and the same seed gives the same case sequence (hash of the first N cases equal across two runs).

**F-05 Property checks and invariants.** Built-in checks: no 5xx on valid input; status documented; content-type documented; response schema conformance; required fields present; negative data rejected; positive data accepted; auth enforced (request without credentials on a secured operation gets 401/403). Use the Schemathesis check implementations where they exist; wrap them for capture. **User invariants** are declarative YAML:
```yaml
invariants:
  - name: list_total_matches_items
    operation: GET /books
    assert: "response.body.total >= len(response.body.items)"
  - name: created_echoes_title
    operation: POST /books
    assert: "response.status != 201 or response.body.title == request.body.title"
```
Evaluate these with a **safe expression evaluator**: `simpleeval` with a whitelist of names and functions, no attribute access to dunders and a time limit. Never use `eval`. Advanced users can add Python checks through a documented plugin entry point loaded only from a local path given on the CLI.
AC: each built-in check has a passing and a failing fixture; invariant evaluator rejects `__import__`, attribute escapes and long-running expressions.

**F-06 Boundary and negative.** Covered by F-04 and F-05, plus the oversized-array cap and malformed-request safety: no payload over `max_request_bytes`, and no slowloris or protocol abuse.

**F-07 Stateful testing.** Relationships come from three sources, each labelled in the UI and reports:
(a) OpenAPI links, marked `explicit`.
(b) Schemathesis automatic inference, marked `inferred` or heuristic.
(c) User-defined links in YAML, marked `user`:
```yaml
links:
  - from: POST /books -> 201
    to: GET /books/{bookId}
    map: { path.bookId: "$response.body#/id" }
```
Runs use `as_state_machine()` with our hooks for transport, capture, cancellation, step limits and auth refresh. Built-in **CRUD lifecycle scenario** runs only when the user or the spec confirms the resource group: create → get → update → get (verify update) → delete → get (expect documented 404/410). Cleanup: track created resources by their delete link and issue deletes in teardown when a delete operation exists. Also support an optional `reset_url` (POST) for test environments. Record sequences and replay a sequence by ID. Report "stateful minimization: supported / not achieved" honestly.
AC: tests for ID propagation, lifecycle verification, sequence failure capture, replay of a stored sequence, cleanup called on failure, and stateful disabled on `production` targets.

**F-08 Contract validation.** Detect unexpected or undocumented status codes and responses, missing required response fields, wrong field types, invalid enum values, invalid response structures, unexpected nulls, wrong content types, response schema violations, violations of documented headers, and requests accepted or rejected against the documented expectations. Classification rules (deterministic, in `analysis/classify.py`, table-tested):
- 5xx on a valid or boundary-valid request → `potential_implementation_defect`.
- Response violates the documented schema → `confirmed_contract_violation`. The explanation states that either the implementation or the spec may be wrong.
- Undocumented status where the spec documents no responses for that class (for example no 4xx at all) → `spec_ambiguity`.
- Negative input accepted with 2xx → `confirmed_contract_violation` (category invalid input acceptance).
- Unsupported construct prevented validation → `unsupported_validation`.
- Connection error, DNS failure, TLS failure, timeout without response, or 429/503 with Retry-After → `environment`. These never count as API defects.

**F-09 Failure categories and records.** Categories: unexpected_server_error, response_schema_violation, undocumented_status, undocumented_content_type, invalid_input_accepted, valid_input_rejected, auth_enforcement, stateful_inconsistency, invariant_violation, timeout, connection_error, performance_regression, spec_error, environment_error. Each failure retains, redacted: endpoint, HTTP method, test category, request parameters, request body, relevant request headers, response status, relevant response body, response headers, error details, reproduction seed, timestamp, specification version, test configuration and execution duration.

**F-10 Grouping (original algorithm).** Fingerprint = sha1 of
(operation_id, category, check_name, status class, schema violation path with array indices replaced by `*`, normalized message template).
Normalization replaces numbers, UUIDs, quoted values, emails and timestamps with placeholders. Group failures across runs within a project, so groups have first_seen and last_seen. Report counts as "N unique failure groups (M observations)".
AC: 200 synthetic observations of 3 underlying causes produce 3 groups; different schema paths do not merge.

**F-11 Minimization and reproduction.** Capture the **first** failing case seen by Hypothesis and the **final shrunk** case. Report size metrics for both: JSON byte length, node count and string length sum. Replay the minimized case 3 times and label it deterministic, flaky or not reproduced. Exports: cURL (credentials replaced by `$API_SENTINEL_TOKEN`-style placeholders unless `--include-secrets` is passed and confirmed), JSON test case, and a standalone pytest file that replays the request with httpx and asserts the check. `api-sentinel replay failure.json` re-runs it.
AC: a planted bug triggered by one empty field inside a large object minimizes to a smaller body. The test asserts a strict size reduction and that the trigger field is retained. Exports never contain secrets (scan test).

**F-12 Regression (original algorithm).** Compare run A (baseline) with run B, or replay run A's **replay corpus** against target B. The corpus is every failing case plus up to `corpus_per_op` (default 25) passing cases per operation, seeded-sampled.
Behaviour signature per case = (status, content-type, normalized response skeleton = types and key sets with volatile paths removed, check outcomes).
Volatile path detection: user JSONPaths, plus auto-detection that replays each corpus case twice against the baseline and marks differing leaf paths volatile. Built-in heuristics for timestamp, uuid, request-id and token-like fields; these are labelled heuristic. A user-configured path is ignored completely (value, type and presence). A detected or heuristic path is ignored for its value only. Object keys matched by `additionalProperties` or `patternProperties` are data and are compared as `*`.
Outputs: newly_failing, resolved, persistent, behaviour_changed (with field-level diff), status_changed, and latency_changed per operation. Latency uses a Mann–Whitney U test at p<0.01 over the requests that both runs sent and answered, with at least 20 samples per side and a configurable relative threshold (default +25 % median). Below the sample minimum, report "insufficient samples".
AC: tests for each output class; volatile fields such as timestamp and id do not produce regressions; a 300 ms latency injection is detected at the default settings.

**F-13 Spec diff and breaking changes.** Run oasdiff (`breaking` and `changelog`, JSON). Map its levels (ERR/WARN/INFO) to our severity (breaking / potentially_breaking / non_breaking). Attach affected operation, old and new schema fragments (pulled from both specs by pointer) and a **direction-aware explanation**: whether the change affects requests (client → server) or responses (server → client), and why it breaks or doesn't. Policy flags for CI: `--fail-on breaking|potentially_breaking`. Output human summary and machine JSON. Docs state that classification comes from oasdiff; our contribution is the model, explanations, UI, CI policy and evaluation.

**F-14 Authentication.** As in D14. Plus a documented-auth check (F-05), credential redaction everywhere and token refresh. The target allowlist covers the OAuth token URL explicitly.

**F-15 Performance.** Every case records elapsed_ms (time to full body). Per operation report n, min, max, mean, median, p95, and p99 only when n ≥ 100 (otherwise shown as "n/a (n<100)"), plus error rate and timeout rate. **Performance mode**: explicit duration, concurrency (max 32) and rate (max 200 rps). It uses only safe methods by default, sends schema-valid examples, records requests per second and is labelled "controlled measurement, not a load test". Thresholds come from config (for example `p95_ms: {"GET /books": 200}`) and violations become `performance_regression` failures. Historical comparison goes through F-12.

**F-16 Execution engine.** Controls: test budgets, endpoint and strategy selection, reproducible seeds, request timeouts, run time limits, rate limiting, bounded concurrency, cancellation, progress reporting, failure collection, result persistence, graceful interruption and network failure handling. Infrastructure errors are classified as environment errors. A run row stores the full RunConfig JSON, spec sha256, engine and library versions, seed, host OS and Python version. Interrupted runs (worker died) are marked `interrupted` on server start, and partial results are kept.
AC: tests for timeout, cancellation mid-phase, rate limit (measured rps ≤ limit × 1.1 over 3 s), concurrency cap, budget stop, progress events monotonic, network failure classification, resume of SSE from Last-Event-ID, and a **memory budget**: 2,000 cases against the demo with peak worker RSS under 600 MB (measured with psutil in the test).

**F-17 Dashboard.** Sidebar: Projects, API Explorer, Test Runs, Failures, Regressions, Spec Diff, Reports, Settings. The views show:
- Project overview: imported specs, target environments, API versions, run history and recent failures.
- API explorer: endpoints, methods, request and response schemas and authentication requirements.
- Test configuration: selected operations, strategies, budgets, authentication, concurrency, rate limits and stateful settings.
- Live execution: status, completed, passing and failing counts, current endpoint, elapsed time, failure notices and cancellation.
- Results: summaries, per-endpoint results, failure categories, unique groups, contract violations, latency distributions and coverage.
- Failure inspector: original and minimized requests, response, violation, reproduction instructions, cURL export and related history.
- Regression comparison: new, resolved and persistent failures, behaviour changes and performance changes.
- Spec comparison: added and removed operations, modified schemas, breaking changes and compatibility explanations.

The interface is desktop-oriented, and responsive where practical. It has clear operation navigation, readable bodies, meaningful status indicators, clear failure explanations, reproduction controls, useful charts, efficient comparison views and accessible error messages, with no filler panels. JSON is shown as escaped, syntax-highlighted text. Status chips use consistent colours, every view has empty, loading and error states, and the layout is keyboard-navigable. Workflows connect: from a failure, jump to its operation, group history and replay; from a run, compare with a previous run.

**F-18 Coverage.** Specification coverage per run: operations tested out of total; parameters exercised; documented statuses observed out of documented; links exercised; positive and negative counts per operation. Every place it is displayed carries the label "API specification coverage — not source code coverage".

**F-19 CLI.**
```
api-sentinel validate SPEC
api-sentinel inspect SPEC [--json]
api-sentinel test SPEC --base-url URL [--config sentinel.toml] [--seed N] [--max-examples N]
                  [--strategies positive,negative,boundary,stateful] [--auth bearer:env:TOKEN]
                  [--i-am-authorized] [--report-dir DIR] [--format json,md,html,junit,sarif]
                  [--fail-on server-error,contract,regression,perf] [--baseline run.json] [--save]
api-sentinel diff OLD NEW [--fail-on breaking] [--format md|json]
api-sentinel replay failure.json [--base-url URL]
api-sentinel compare baseline.json current.json
api-sentinel report RUN_ID --format html
api-sentinel serve [--host 127.0.0.1 --port 8765]
api-sentinel perf SPEC --base-url URL --duration 30 --concurrency 4 --rps 50
```
Config precedence: CLI flags > env (`API_SENTINEL_*`) > `sentinel.toml` > defaults. Exit codes: 0 ok; 1 policy failures found; 2 usage or config error; 3 target unreachable or environment error; 4 internal error. `--i-am-authorized` (or `authorized = true` in config) is required for non-loopback targets.

**F-20 CI/CD.** `.github/workflows/ci.yml` runs lint, types, tests, web build and Playwright. `.github/workflows/sentinel-demo.yml`: start the demo API (correct variant), wait for `/health`, run `api-sentinel test` with JUnit and SARIF output, run `api-sentinel diff demo/specs/v1.yaml demo/specs/v2.yaml --fail-on breaking`, upload reports as artifacts and upload SARIF. A second job runs against the defective variant and **asserts exit code 1**. Reusable composite action in `.github/actions/api-sentinel/`. `examples/github-actions.yml` documents usage.

**F-21 Reports.** Formats as in D13. Reports include project information, specification version, target environment, test configuration, execution summary, endpoint coverage, failure classifications, unique failures, reproduction instructions, performance measurements, regression comparisons, breaking specification changes, limitations and engine versions. All reports pass through redaction; a test scans every format for planted secrets.

---

## 6. Data model (SQLAlchemy; Alembic migration 0001 at contracts-v1)

project(id, name, created_at) · spec(id, project_id, name) · spec_version(id, spec_id, label, sha256,
source_kind, source_ref, raw_json (compressed), openapi_version, imported_at, unsupported_json) ·
operation(id, spec_version_id, operation_id, method, path, tags, summary, security_json,
schema_refs_json) · target(id, project_id, name, base_url, env_kind, authorized_by, authorized_at,
allow_private) · auth_ref(id, project_id, kind, config_json /* references only */) ·
run_config(id, project_id, name, config_json) · run(id, project_id, spec_version_id, target_id,
config_json, seed, status, started_at, finished_at, versions_json, env_json, stats_json) ·
event(run_id, seq, ts, type, payload_json) · case_record(id, run_id, operation_id, phase, kind,
request_json, response_json, elapsed_ms, checks_json, sequence_id, step_index, in_corpus) ·
failure(...per §4) · failure_group(...per §4) · perf_sample(run_id, operation_id, elapsed_ms, ok) ·
comparison(id, project_id, run_a, run_b, kind, result_json, created_at) ·
spec_diff(id, project_id, old_version_id, new_version_id, result_json, oasdiff_version, created_at) ·
report(id, run_id, format, path, created_at).

Retention: keep full case records for the last N runs per project (default 20). Older runs keep
failures, groups, corpus and summaries only. Bodies are capped at 64 KiB with a truncation flag.
`api-sentinel gc` and a Settings button trigger cleanup.

---

## 7. Demo APIs, defects and ground truth (lane D, written blind)

Lane D must not read `src/api_sentinel/`. Engine lanes must not read `demo/**/manifest*.yaml`,
`demo/**/defects*.py` or `bench/ground_truth/`.

- `demo/bookstore/` (dev set): a FastAPI app with users, books, orders, pagination, API-key and Bearer auth, links in the spec, and a `/health` endpoint. Variants are selected by `DEMO_VARIANT=correct|defective|v2`. Defects are toggled by a registry. Serve the spec as a **hand-maintained** YAML (`demo/specs/v1.yaml`), not FastAPI's generated one.
- `demo/library/` (**held-out** set): a second, different-domain API with its own defects. It is used only in Step 7 final evaluation and never for tuning.
- At least **14 defects in the dev set** and **8 in the held-out set**, covering every one of these categories (boundary 5xx, missing field, wrong type, invalid input accepted, inconsistent update, wrong delete behaviour, wrong documented status, auth inconsistency, broken pagination, stateful inconsistency, wrong content type, latency regression, breaking spec change).
- Each defective code path sets the response header `X-Demo-Defect: <ID>` when it executes, unless `DEMO_MARKERS=off`. Only the benchmark harness reads this header. It is the ground-truth join key. The engine must never special-case it (grep test).
- `manifest.yaml` per API: id, description, endpoint, expected and defective behaviour, trigger conditions, expected detection mechanism (positive|negative|boundary|stateful|regression|perf|diff).
- `demo/spec_pairs/`: at least 30 labelled spec pairs, each with `old.yaml`, `new.yaml` and `label.yaml` (breaking or not, direction, rationale). Mix obvious, direction-sensitive and ambiguous cases.
- Third-party target: Swagger Petstore v3 run locally in Docker (`swaggerapi/petstore3`, pinned digest). Only ever against localhost.

---

## 8. Evaluation and benchmarks (harness in Step 2/3, final runs in Step 7)

`bench/run_bench.py --suite {discovery,minimization,stateful,regression,diff,perf} --seeds 1..5`
writes raw JSONL to `bench/results/raw/<suite>-<timestamp>/` along with `env.json` (CPU, RAM, OS,
Python, package versions, git sha).

- **Discovery**: approaches (1) manual baseline suite (`bench/manual_baseline/`, written in a separate session from the **correct spec and README only**, with the instruction "the tests a careful developer would write in about an hour"), (2) random schema-valid (positive generation, no shrink, no negative, no coverage phase), (3) property-based (positive + negative with all checks), (4) boundary/negative, (5) stateful, (6) all combined. Equal request budget per approach (default 2,000) and 5 seeds. Metrics: unique seeded defects detected (failure group's representative response carries the marker), recall, false-positive groups (no marker, then hand-labelled true FP vs spec ambiguity), requests and seconds to first detection per defect, total time.
- **Minimization**: original vs minimized size, reduction %, shrink attempts if exposed, minimization time, and replay success rate.
- **Stateful**: independent vs stateful on stateful defects; sequence coverage; reproduction rate; overhead.
- **Regression**: correct vs defective and correct vs latency-injected, with labelled expected changes. Metrics: TP, FN, FP, and volatile-field false alarms with normalization on vs off.
- **Diff**: precision, recall and accuracy on `spec_pairs` labels. Labelled as "oasdiff + our mapping".
- **Perf**: generation throughput, request throughput, orchestration overhead (engine vs raw httpx loop on the same cases), worker peak RSS, persistence overhead, report generation time, perf mode at concurrency 1/4/16.
- Report mean ± std over seeds. The dev and held-out sets are reported separately. Never tune on held-out.

---

## 9. Security

9.1 **Authorization.** A target must exist with `authorized_by` and `authorized_at` (a UI checkbox plus name, or the CLI `--i-am-authorized` flag). Loopback is allowed without the flag.

9.2 **Production.** `env_kind=production` forces GET, HEAD and OPTIONS only, disables stateful and perf mode, and caps the rate at 2 rps. It can be overridden only with an explicit per-run `--allow-unsafe-production`, which shows a red banner and is stored on the run.

9.3 **Destructive controls.** Method allowlist per target; operation include and exclude lists; a warning before stateful testing; cleanup and reset hooks. GET is not assumed safe: operations can be excluded.

9.4 **Network and SSRF** (`security/targets.py`, `security/fetch.py`):
- Requests go only to the exact configured target origin (scheme, host, port). Servers listed inside the spec are shown, never auto-used.
- Redirects are not followed; a redirect is recorded as a response.
- Resolve DNS once per run and pin the IP; refuse if it changes (rebinding).
- Block link-local and metadata addresses (169.254.0.0/16, fd00:ec2::254, metadata.google.internal) always. Block private and loopback ranges unless the target is explicitly local or `allow_private_network`.
- Spec URL import and remote `$ref` use the same fetcher: http/https only, 5 MiB max, 10 s timeout, no redirects to blocked ranges. Remote refs are off by default, with an allowlist of hosts. Local file refs are confined to the spec's directory after realpath; reject depth over 50 and more than 500 distinct refs.

9.5 **Secrets.** Persist only references. One redaction pass runs on every persisted or exported object: auth header names, configured secret values, `Authorization`, `Cookie`, `Set-Cookie`, `X-API-Key` and fields matching `(?i)(password|secret|token|api[_-]?key)`. Tests write a unique canary secret, run a full test, then grep the DB file bytes, logs, reports and exports for it, and the canary must be absent.

9.6 **Server and frontend.** See D16. The SPA renders spec descriptions as Markdown with `react-markdown` without raw HTML and with sanitized links. Response bodies are text only. HTML reports use autoescape and a CSP meta tag. A test injects `<script>` into spec descriptions and response bodies, and the Playwright test asserts no dialog or script execution.

9.7 **Resource limits.** All limits in §4 have safe defaults and hard ceilings: rps ≤ 200, concurrency ≤ 32, max_examples ≤ 10,000, run ≤ 2 h.

---

## 10. Testing (`make check` must be green before any lane reports done)

- `make check`: `ruff check`, `ruff format --check`, `mypy src` (strict for contracts, analysis, security), `pytest -m "not e2e and not slow"`, `pnpm -C web lint typecheck test`.
- `make e2e`: start the demo APIs and the server, then run Playwright through these workflows: create a project, import a spec, configure a run, start and cancel it, review results, inspect a failure, replay it, compare specifications, compare runs and export reports. Also run CLI end-to-end tests against the demo.
- `make bench-smoke`: 1 seed, small budget, under 3 minutes.
- Map every test file to what it covers in `tests/README.md`.
- Tests are deterministic. Use fixed seeds. Use local demo apps started on random ports by fixtures. No network beyond localhost.
- Every High-severity fix or core algorithm gets a test that has been seen failing on broken code (fault check).

---

## 11. Documentation (Step 9; written against the final code)

README, ARCHITECTURE, DESIGN_DECISIONS, LEARNING_GUIDE (first principles plus a reading order of real
files and the execution path of `api-sentinel test`), TECHNICAL_QA (40+ questions, including what
went wrong), BENCHMARK_RESULTS (measured only), COMPATIBILITY (measured spec support matrix),
`tests/README.md`. The README covers install in at most 5 commands, a GIF, the benchmark table, the
limitations and "License: not yet chosen". CLAUDE.md and AGENTS.md are **identical** apart from the title.

---

## 12. Definition of done

All F-01..F-21 are DONE with their ACs tested. `make check` and `make e2e` pass on a fresh clone.
The CI workflows are green, and the defective-variant job fails as designed. Benchmarks have been run
from committed commands with raw outputs present. Docs match the code. The review findings are
closed (FIXED, REJECTED with evidence, or DEFERRED with approval).

## 13. Competitor context (for docs and design only)

Schemathesis is the base, not a rival: it already offers property-based, coverage-phase and stateful
testing with CLI reports. RESTler (Microsoft) does stateful REST fuzzing via producer–consumer inference.
EvoMaster does search-based generation (white-box on the JVM, black-box otherwise). Dredd checks
examples. Pact does consumer-driven contracts. oasdiff and Optic do spec diffing. k6 does load testing.
Postman, Bruno and Insomnia hold manual collections.

**Our differentiation:** persistent multi-run history with cross-run failure groups; replay-corpus
regression with volatile-field detection; original-vs-minimized capture with reproducibility labels;
deterministic, explainable classification that separates spec ambiguity from defects; spec diff and
behavioural regression in one workflow; spec coverage across runs; a ground-truth evaluation harness.

## 14. Attribution table (keep current in DESIGN_DECISIONS and README)

| Capability | Provided by | Ours |
|---|---|---|
| Case generation, negative mode, coverage phase, shrinking, state machine, link inference, built-in checks | Schemathesis / Hypothesis | Orchestration, capture, budgets, transport, invariants DSL |
| Breaking-change detection | oasdiff | Normalized model, direction explanations, policy, eval |
| Spec validation | openapi-spec-validator | Safe-ref policy, located errors, compatibility matrix |
| Grouping, classification, regression, volatile detection, coverage, perf stats, reports, UI, CLI, security controls, eval harness | — | All ours |
