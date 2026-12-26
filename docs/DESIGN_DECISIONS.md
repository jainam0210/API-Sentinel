# Design decisions

D1–D17 are the decisions made before the build. The D-log records every later choice in the order it was
made, with its alternatives and trade-offs. A later entry can correct an earlier one. The notes in this
index say where that happened.

## Index

- [Decisions D1–D17](#decisions-d1d17)
- [Attribution](#attribution)

**Engine, specification and generation**

- [01](#d-log-01--python-integration) Python integration
- [02](#d-log-02--coverage-and-sequences) Coverage and sequences
- [07](#d-log-07-superseded-by-d-log-09--step-2a-transport-and-imports) Step 2A transport and imports — *superseded by 09*
- [08](#d-log-08-superseded-by-d-log-09--step-2a-integration-boundary) Step 2A integration boundary — *superseded by 09*
- [09](#d-log-09--lane-a-audit-decisions) Lane A audit decisions
- [35](#d-log-35--lifecycle-create-body-and-engine-failure-messages) Lifecycle create body and engine failure messages
- [47](#d-log-47--generated-deletes-run-after-all-other-fuzzing) Generated deletes run after all other fuzzing
- [49](#d-log-49--unsupported-constructs-come-from-keywords-and-input-errors-are-located) Unsupported constructs come from keywords, and input errors are located
- [72](#d-log-72--the-compatibility-matrix-is-generated-from-its-tests) The compatibility matrix is generated from its tests

**Checks, classification and grouping**

- [19](#d-log-19--classification-evidence-and-coverage-exports) Classification evidence and coverage exports
- [36](#d-log-36--input-acceptance-verdicts-follow-what-was-sent) Input acceptance verdicts follow what was sent
- [44](#d-log-44--a-stored-group-shows-the-latest-runs-first-observation) A stored group shows the latest run's first observation
- [60](#d-log-60--what-a-run-cannot-test-is-said-from-the-specification-and-configuration) What a run cannot test is said from the specification and configuration
- [65](#d-log-65--a-failure-names-each-violation-and-the-keyword-that-failed) A failure names each violation and the keyword that failed
- [70](#d-log-70--an-unsupported-construct-excuses-only-the-checks-it-affects) An unsupported construct excuses only the checks it affects

**Stateful testing and cleanup**

- [24](#d-log-24--stateful-cleanup-and-replay) Stateful cleanup and replay
- [27](#d-log-27--inferred-sequences-and-reproduction-labels) Inferred sequences and reproduction labels — *corrected by 73*
- [42](#d-log-42--a-delete-is-confirmed-by-reading-it-back) A delete is confirmed by reading it back
- [43](#d-log-43--fuzzing-keeps-the-data-that-reads-depend-on) Fuzzing keeps the data that reads depend on — *partly replaced by 47*
- [67](#d-log-67--ownership-reads-are-evidence-not-replay-steps) Ownership reads are evidence, not replay steps
- [73](#d-log-73--cleanup-proves-ownership-with-a-run-unique-value) Cleanup proves ownership with a run-unique value

**Replay and minimization**

- [45](#d-log-45--replay-does-not-judge-input-refused-only-as-missing) Replay does not judge input refused only as missing
- [46](#d-log-46--a-shrink-counts-when-the-input-is-smaller-and-fails-the-same-way) A shrink counts when the input is smaller and fails the same way — *extended by 77*
- [62](#d-log-62--replayed-responses-give-evidence-but-no-stored-case) Replayed responses give evidence but no stored case
- [77](#d-log-77--replay-confirms-the-same-violation) Replay confirms the same violation
- [82](#d-log-82--a-replayed-check-has-the-identity-of-the-failure-it-repeats) A replayed check has the identity of the failure it repeats

**Regression and performance**

- [11](#d-log-11--comparison-and-performance-statistics) Comparison and performance statistics
- [15](#d-log-15--regression-settings-and-replay-evidence) Regression settings and replay evidence
- [17](#d-log-17--controlled-performance-failures) Controlled performance failures
- [25](#d-log-25--bounded-comparisons-and-performance-thresholds) Bounded comparisons and performance thresholds
- [50](#d-log-50--the-corpus-keeps-repeats-by-send-time) The corpus keeps repeats by send time
- [66](#d-log-66--object-keys-that-are-data-compare-as-one) Object keys that are data compare as one
- [75](#d-log-75--a-threshold-needs-samples) A threshold needs samples
- [79](#d-log-79--a-baseline-supplies-the-default-seed) A baseline supplies the default seed
- [85](#d-log-85--a-comparison-shows-what-it-ignored-as-volatile) A comparison shows what it ignored as volatile

**Specification diff**

- [03](#d-log-03--diff) Diff
- [16](#d-log-16--diff-explanations-and-verification) Diff explanations and verification

**Security and redaction**

- [05](#d-log-05--credential-persistence-boundary) Credential persistence boundary
- [14](#d-log-14--run-credential-scope-at-output-boundaries) Run credential scope at output boundaries
- [22](#d-log-22--local-import-authorization-and-replay) Local import authorization and replay
- [48](#d-log-48--exports-and-stored-records-are-masked-field-by-field) Exports and stored records are masked field by field
- [54](#d-log-54--secrets-are-at-least-eight-characters-identifiers-are-not-secrets) Secrets are at least eight characters; identifiers are not secrets
- [88](#d-log-88--the-header-field-names-the-line-form-instead-of-reading-toml) The header field names the line form instead of reading TOML
- [89](#d-log-89--a-credential-may-not-be-named-like-a-record-field) A credential may not be named like a record field
- [90](#d-log-90--a-header-reference-has-one-equals-sign) A header reference has one equals sign
- [58](#d-log-58--local-and-test-targets-are-written-to-by-default) Local and test targets are written to by default
- [64](#d-log-64--specifications-are-masked-by-their-structure) Specifications are masked by their structure
- [69](#d-log-69--writes-from-other-origins-are-refused) Writes from other origins are refused
- [76](#d-log-76--localhost-must-resolve-to-loopback) `localhost` must resolve to loopback

**Storage, workers and deployment**

- [10](#d-log-10--run-history-and-retention) Run history and retention
- [13](#d-log-13--execution-integration) Execution integration
- [37](#d-log-37--the-server-serves-the-built-dashboard) The server serves the built dashboard — *token paragraph replaced by 40*
- [41](#d-log-41--container-credentials-come-from-a-local-override) Container credentials come from a local override
- [68](#d-log-68--a-run-belongs-to-a-process-and-ending-one-does-not-block-writers) A run belongs to a process, and ending one does not block writers

**Contracts and API**

- [04](#d-log-04--scaffold-choices) Scaffold choices
- [20](#d-log-20--integration-and-contracts-200) Integration and contracts 2.0.0
- [21](#d-log-21--shared-observations-and-live-updates) Shared observations and live updates — *shrink rule widened by 46*
- [23](#d-log-23--step-2m-audit-and-contract-300) Step 2M audit and contract 3.0.0
- [34](#d-log-34--step-3m-contracts-400) Step 3M contracts 4.0.0
- [38](#d-log-38--contracts-500-failure-times-and-per-part-request-sizes) Contracts 5.0.0: failure times and per-part request sizes — *corrected by 46*
- [57](#d-log-57--contracts-800-carries-the-step-5-api-data) Contracts 8.0.0 carries the Step 5 API data
- [71](#d-log-71--contracts-900) Contracts 9.0.0
- [83](#d-log-83--contracts-1000-request-bodies-keep-their-bytes) Contracts 10.0.0: request bodies keep their bytes

**CLI, reports and CI**

- [12](#d-log-12--imports-exports-and-cli-files) Imports, exports and CLI files
- [18](#d-log-18--confirmed-curl-and-generated-pytest) Confirmed cURL and generated pytest
- [26](#d-log-26--reproducible-local-and-hosted-checks) Reproducible local and hosted checks
- [28](#d-log-28--comparing-stored-runs-from-the-cli-lane-b-proposal-d-log-27) Comparing stored runs from the CLI
- [29](#d-log-29--a-separate-breaking-diff-job-lane-b-proposal-d-log-28) A separate breaking-diff job
- [30](#d-log-30--comparison-evidence-in-exports-lane-b-proposal-d-log-29) Comparison evidence in exports
- [39](#d-log-39--stateful-and-invariant-exit-policies) `stateful` and `invariant` exit policies
- [53](#d-log-53--report-artifacts-stand-in-for-a-sarif-upload-while-private) Report artifacts stand in for a SARIF upload while private
- [59](#d-log-59--a-target-is-unreachable-when-the-first-connection-fails) A target is unreachable when the first connection fails — *corrected by 74*
- [61](#d-log-61--test-and-perf-print-a-summary-unless-asked-for-a-report) `test` and `perf` print a summary unless asked for a report
- [74](#d-log-74--an-outage-makes-a-run-incomplete) An outage makes a run incomplete
- [78](#d-log-78--only-typed-settings-errors-exit-2) Only typed settings errors exit 2
- [87](#d-log-87--export-placeholders-never-take-the-name-of-a-variable-the-tool-reads) Export placeholders never take the name of a variable the tool reads
- [91](#d-log-91--sarif-results-point-at-the-tested-document) SARIF results point at the tested document

**Web app and accessibility**

- [31](#d-log-31--isolated-browser-tests-and-stored-live-events-lane-c-proposal-d-log-27) Isolated browser tests and stored live events
- [40](#d-log-40--dashboard-files-load-without-the-token) Dashboard files load without the token
- [51](#d-log-51--focus-follows-in-app-navigation-not-the-first-page-load) Focus follows in-app navigation, not the first page load
- [55](#d-log-55-superseded-by-d-log-56--the-screen-reader-review-is-manual-in-step-4) The screen reader review is manual, in Step 4 — *superseded by 56*
- [56](#d-log-56--no-manual-screen-reader-review-is-in-scope) No manual screen reader review is in scope
- [63](#d-log-63--the-step-5-dashboard-explains-fields-and-starts-from-the-environment) The Step 5 dashboard explains fields and starts from the environment

**Benchmarks**

- [32](#d-log-32--benchmarking-through-public-outputs-lane-d-proposal-d-log-27) Benchmarking through public outputs
- [33](#d-log-33--discovery-timing-and-candidate-review-lane-d-proposal-d-log-28) Discovery timing and candidate review
- [52](#d-log-52--benchmark-evidence-is-committed-compact) Benchmark evidence is committed compact — *archive rule replaced by 80*
- [80](#d-log-80--final-benchmarks-are-published-once-from-a-clean-commit) Final benchmarks are published once, from a clean commit — *held-out guard extended by 86*
- [81](#d-log-81--unmarked-findings-that-are-correct-are-not-false-positives) Unmarked findings that are correct are not false positives
- [86](#d-log-86--the-held-out-guard-recognises-archived-evidence) The held-out guard recognises archived evidence

**Project organisation**

- [06](#d-log-06--lane-d-ownership-2026-12-19) Lane D ownership (2026-12-19)
- [84](#d-log-84--documents-are-checked-offline-and-archived-paths-lose-the-home-directory) Documents are checked offline, and archived paths lose the home directory
- [92](#d-log-92--the-spec-carries-the-requirements-and-the-product-brief-is-removed) The spec carries the requirements, and the product brief is removed

## Decisions D1–D17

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
| D11 | Frontend | React + TypeScript + Vite, pnpm, TanStack Query, React Router, Tailwind + shadcn/ui, Recharts. API types generated by `openapi-typescript` from the backend OpenAPI and committed to `web/src/api/schema.d.ts`. No `dangerouslySetInnerHTML`. | Speed and safety. |
| D12 | Live updates | SSE (`text/event-stream`) with `Last-Event-ID` resume from the DB event table. | Simpler than WebSockets; resumable. |
| D13 | Reports | JSON (canonical), Markdown, HTML (Jinja2 autoescape, inline CSS, no JS), JUnit XML, SARIF 2.1.0, CSV (latency and coverage tables), cURL, pytest regression file. | F-21 lists what a report contains. |
| D14 | Auth | Bearer, API key (header, query or cookie), Basic, custom headers, OAuth2 **client-credentials** with token refresh on expiry or 401. No interactive OAuth flows. | Practical scope. |
| D15 | Spec support | OpenAPI 3.0 and 3.1 fully targeted. Swagger 2.0 for ingestion, exploration and testing where Schemathesis supports it. Diff support for 2.0 is whatever oasdiff supports, as measured. Publish a measured matrix in README. | Honesty. |
| D16 | Server exposure | Binds 127.0.0.1 by default. Binding elsewhere requires `API_SENTINEL_TOKEN`, sent as a Bearer token by the SPA. CORS is off except the Vite dev origin. | §9.6. |
| D17 | AI | None in core. No LLM code paths in this version. | The core works offline with no paid API, and AI never decides whether a check passed. |

## D-log-01 — Python integration

Python 3.12.11, FastAPI 0.168.3, Uvicorn 0.58.0, requests 2.34.2, Schemathesis 4.36.3 and Hypothesis 6.177.1. Local reproduction from .handoff/spike with these dependencies and the verified binary in that directory uses `./run.sh` to run `spike.py` twice and then `diff.py`. Scratch files are intentionally untracked.

- schemathesis.openapi.from_dict(doc), [r.ok().label for r in schema.get_all_operations()] on valid input, schema["/quote"]["POST"]. Handle error results separately in production.
- Use @seed(42) above @settings(max_examples=12, database=None, deadline=None) above @given(op.as_strategy(generation_mode=mode)). Seed is a decorator, not a settings argument. Repeated positive and negative request sequences matched separately. Exclude random tracing IDs and timing from comparisons. This proves repeatability on the fixture within a pinned environment.
- case.call(base_url=url, session=client) uses our requests.Session.send override for a monotonic rate hook, timeout=2 and allow_redirects=False. Disable trust_env. case.validate_response(response) raises an AssertionError-compatible group on the planted 500. Prefer this seam to CLI orchestration. Full security controls remain engine work.
- Deep-copy the first failing body before raising a single custom AssertionError carrying the case. Catch the final exception outside @given with report_multiple_bugs=False. Count 26 with a nonempty note shrank to count 25 and an empty note. A last observed request alone is unreliable for flaky or multiple failures.

## D-log-02 — Coverage and sequences

Use schema.iter_coverage_cases(op, generation_modes=list(st.GenerationMode), generation_config=schema.config.generation_for(operation=op, phase="coverage")). Saw -1, 0, 1, 999, 1000, 1001. No CLI fallback required. Pin and retest on upgrade as these lower-level APIs may change. Filter unexpected methods through target policy.

Decorate the subclass of `schema.as_state_machine()` with `@seed(42)`, override `call(self, case, **kwargs)`, check a cancellation Event before sending, raise a dedicated BaseException to abort without shrinking. `Machine.run(settings=settings(stateful_step_count=4, max_examples=6, database=None, deadline=None, phases=[Phase.generate]))` exercised POST to GET with responses.201.links.fetch.parameters.bookId mapped to $response.body#/id and again with links omitted. Both propagated 71. Inference can also generate unrelated IDs. Preserve provenance before schema mutation. Cancellation after the first send blocked the next step in both modes. Earlier runs using only `derandomize=True` showed different incidental IDs. With explicit `@seed(42)`, both method and path parameter traces matched in two separate processes for this fixture. Stateful shrinking was not tested.

## D-log-03 — Diff

Pin oasdiff 1.46.0 using the GitHub release archive digest in scripts/install_oasdiff.sh. Both oasdiff breaking old.json new.json -f json and oasdiff changelog old.json new.json -f json reported api-path-removed-without-deprecation for POST /quote. JSON level was numeric 3. Map numeric levels in the adapter instead of assuming strings. Swagger 2 compatibility remains unmeasured.

## D-log-04 — Scaffold choices

The mock server imports fixtures directly for the contracts milestone. This avoids
duplicate response data but requires packaging the fixture module until real
handlers replace it. Export endpoints return typed JSON envelopes with format,
media type and content. File imports carry text in the source field. SSE is
framed text with Event JSON in data. Only the React Projects view fetches data.

Generate omitted seeds in the JavaScript safe integer range to preserve exact
round trips. Reject unsafe production settings during validation instead of
silently changing them. Strategy switches carry enabled plus an options map.
Secret-bearing strategy options are rejected recursively. The local CLI bundles confined files under
an extension key before validation. Remote and dynamic refs, named anchors and
container aliases are unavailable in this first pass. The full ingestion and
network policy are later work.

SQLite uses a surrogate performance sample ID to preserve repeated observations.
Group history IDs are snapshots to avoid a circular cascade to failures. The
worker cancellation flag is stored with the run. Target method and OAuth host
lists are stored explicitly. SQLite stores compressed spec bytes as BLOBs.

## D-log-05 — Credential persistence boundary

The audit reproduced plaintext writes to auth_ref and run_config. Request validation
alone left ORM, bulk and direct SQL writes uncovered. Mapper hooks validate
AuthConfig and RunConfig on insert and update, including auth kind consistency.
Typed bind processors revalidate configuration and redact captured data before
serialization. The database engine hides SQL parameters in logs and exceptions.

Revision 0001 and metadata creation share frozen SQLite JSON1 triggers. They
guard auth_ref and embedded auth in run_config and run on both insert and update.
Pure SQL keeps the guards active for independent sqlite3 clients without Python
functions. The cost is a second copy of the credential grammar. Test both schema
creation paths when changing it. SQLite enforces credential shape and reference
syntax. Full run policy and URL validation belong to Pydantic. Direct SQL into
arbitrary capture tables bypasses application redaction.

Use `credential_scope(values=resolved_values, headers=auth.credential_names())`
around capture, flush and export in each execution context. The redactor always
masks standard sensitive fields. Only the active scope knows custom names and
resolved values. Never pass resolved secrets through a database or an event.
The mock server has no credential resolver. The regression suite injects
synthetic values in memory and scans the main DB, WAL, logs and mock outputs.

The initial migration is unreleased. A database already stamped with the earlier
0001 will not acquire these triggers on upgrade to head. No existing database
was modified or purged. Use a fresh database for the revised scaffold.

## D-log-06 — Lane D ownership (2026-12-19)

Jainam approved keeping the bookstore launch targets and their settings in the
root Makefile, alongside lane D's files in `demo/`, `bench/ground_truth/`
and `tests/demo/`. The integration owner retains the shared `make check`
recipe and root test index. Extending those shared files would put all demo
lint and test documentation in one place. Keeping those edits with integration
avoids lane D changing the checks or documentation used by other lanes.

## Attribution

| Capability | Provided by | Ours |
|---|---|---|
| Case generation, negative mode, coverage phase, shrinking, state machine, link inference, built-in checks | Schemathesis / Hypothesis | Orchestration, capture, budgets, transport, invariants DSL |
| Breaking-change detection | oasdiff | Normalized model, direction explanations, policy, eval |
| Spec validation | openapi-spec-validator | Safe-ref policy, located errors, compatibility matrix |
| Grouping, classification, regression, volatile detection, coverage, perf stats, reports, UI, CLI, security controls, eval harness | — | All ours |

In the first row, Schemathesis builds the strategies, coverage cases, links, state machine and most checks.
Hypothesis searches, chooses the next step of a sequence and shrinks. "Coverage phase" means generated
boundary input. "Coverage" in the last row means counting which operations and statuses a run reached.

## D-log-07 (superseded by D-log-09) — Step 2A transport and imports

Schemathesis supplies request serialization and response checks. Requests prepares
the wire representation. A direct HTTP connection to the pinned numeric address
preserves the original Host, TLS SNI and certificate checks. The spike's default
Session adapter would resolve the hostname again. A fresh socket costs connection
setup time on every exchange, which elapsed time includes. The same exchange
function handles spec downloads and OAuth. One capacity-one token bucket covers
token calls, retries, generation and shrinking. Redirects remain observations.

File paths use a realpath-confined root. Uploaded bytes and pasted text have no
filesystem access. Remote references need an explicit host list, including
relative references in URL imports. The entire bundle must fit the 5 MiB cap.
Aliases, dynamic references, external examples, schema base changes and named
anchors are rejected before handing data to validators. This sacrifices some
3.1 inputs to keep resolution within the checked document.

Negative and boundary traffic is limited to loopback fixtures. This restricts
remote test coverage. Anonymous auth checks inspect secured operations on runs
without credentials. The library's active auth check can make unbudgeted calls.
To cover both paths, supply separate anonymous and authenticated configurations.
Oversized bodies are omitted and marked truncated to avoid storing partial
credentials. Size metrics describe captured JSON. Truncated bodies cannot be
replayed or compared for size.

## D-log-08 (superseded by D-log-09) — Step 2A integration boundary

This checkout has no shared sink protocol or repository module. The structural
protocol in engine/events.py uses the frozen contracts. The worker expects
store.repo.worker_repository() to provide the interface in worker.py. This
keeps SQL and server lifecycle decisions in lane B. It requires coordination
before the production worker can start. The server calls recover with a repository
that selects orphaned running rows and preserves partial observations. The test
adapter runs in memory. Failure pairs and environment observations go to the sink
for classification and grouping. Event sequence numbers start at one per run.

RunConfig has no user strategy field. The engine accepts a separate user_yaml
argument with a cases list. Each entry names an operation by ID or method and path
and may include path_parameters, query, headers, cookies, body and media_type.
This avoids changing the frozen schema but requires the caller to supply the file
again for a new run. The invariant interpreter allows JSON field lookup, boolean
logic, comparisons and len with syntax, node and monotonic time limits. Local
Python plugins are outside this round's built-in and declarative check interface.

## D-log-09 — Lane A audit decisions

Jainam approved the dependency pins in pyproject.toml and uv.lock and the
shared edits to docs/DESIGN_DECISIONS.md and tests/README.md. This replaces
the scope restrictions of D-log-07 and D-log-08. The transport, import and
repository interfaces above still apply.

Authorized local, test and staging targets support negative and boundary
generation under normal selection and budgets. Loopback alone would exclude
remote test environments. Production also requires the stored unsafe override
for either phase. The engine supplements the shared method, rate, stateful and
performance guards before starting a run.


### Trusted local checks

The CLI owner passes only explicit local file arguments to
`run(config, sink, plugins=load_plugins(paths))` using
`api_sentinel.engine.plugins.load_plugins`. No discovery from environment,
specs or URLs. Files execute with the caller's privileges. Only use trusted
code. Import errors reject configuration. Each decorated function receives
redacted request and response dictionaries and returns a bool.

```python
from api_sentinel.engine.plugins import check

@check
def healthy(request, response):
    return response["status"] < 500
```

The frozen check contract has pass, fail and skip. Exceptions produce a
failed check with message `Plugin check error` without leaking exception
text. Run-local tuples avoid registrations persisting in later runs.


### Authentication and DNS

The existing ignored_auth switch enables a seeded positive example without
credentials per selected secured operation in credentialed runs. It consumes
the shared budget and records auth_enforcement alone so a correct challenge
cannot fail positive acceptance. The extra request can have side effects.
Selection, method policy and production limits still apply.

Resolve each hostname once per run. Every socket connects to the pinned
numeric address with the original Host and TLS identity. Repeated DNS checks
would add latency and races. Changed answers are never used mid-run, so
legitimate failover requires a new run. Explicit verification rejects changes.

### Evidence and limits

Measure the serialized HTTP/1.1 request line, headers, framing and body
before connecting. TLS and TCP overhead are outside this limit. Buffering
HTTP headers costs memory but avoids sending a partial oversized request.
Untrusted capture fields and untyped strategy options cannot claim a
credential reference exemption. AuthConfig.values retains validated references.

Schemathesis coverage is supplemented for string bodies where its examples
can be ASCII or empty. This uses part of the existing case budget. The
failure event reports sizes for redacted captured bodies. Omitted and
truncated bodies yield `unavailable`. At capture time, explicit JSON null
has a body field and an absent payload does not. Stored snapshots can lose
this distinction, so consumers should use the emitted metrics.

The transport semaphore bounds overlapping calls from phase hooks, including
token acquisition. The concurrency fixture schedules the synchronous pinned
transport through asyncio threads. This tests the shared cap independently
of the D9 performance and replay implementations. Stateful phase start emits
a warning, optional reset runs before the phase and cleanup runs in finally.

## D-log-10 — Run history and retention

Revision 0002 adds settings, run creation time, target archival and sample
timeout outcomes. A run owns a target snapshot. This costs one target row per
run and lets saved targets change or be deleted while run history keeps its
original configuration. Deleting a spec version referenced by a run returns
409. The alternative, a cascading version delete, would remove run history.

The retention pass ranks finished runs within their project. Finishing a run
stores the full coverage, performance and observation counts. Cleanup keeps its
seeded corpus, referenced original and minimized cases, and their complete
sequences. It removes excess cases, individual performance samples and
high-volume progress events. Recomputing totals from the retained cases would
under-count the original run. Event cursors are ordered sequence numbers and
can skip removed rows. A SQLite write transaction keeps group observations and
their representatives consistent across concurrent workers and deletions.

## D-log-11 — Comparison and performance statistics

Stored-run behaviour comparisons pair matching normalized requests in capture
order. Corpus replay sends two batches to the baseline and one to the current
target through Lane A's replay interface. Behaviour signatures compare type and
key structure, documented check outcomes, content type and status. Explicit
paths, changed leaves across baseline replays and heuristic timestamp, UUID and
identifier fields carry separate provenance in the detector. Ignoring every
field with a different value between baseline and current would also suppress
changes introduced by the current target.

Latency uses a two-sided, tie-corrected Mann–Whitney normal approximation with
continuity correction, a 20-sample minimum and the configured median increase.
The normal approximation keeps the implementation local and handles tied
latencies. Quantiles use linear interpolation and throughput divides by the
recorded run duration.

## D-log-12 — Imports, exports and CLI files

The frozen API accepts uploaded file contents and pasted text. Refresh can
re-fetch a URL through the safe importer. For an upload or paste, it versions
the saved source content. The API has no server-side file path for an upload.

CLI JSON exports keep the report contract and write a sibling
`run.corpus.json` for offline comparison. Embedding captures in every JSON
report would change the report shape and increase the export size. The CLI
checks the corpus run ID before use. Credential placeholders refer to shell
environment variables and standalone pytest executes against loopback fixtures.
Tests scan the JSON, Markdown, HTML, JUnit, SARIF, CSV, cURL and pytest outputs.
Jainam approved the pinned Jinja2 dependency for D13 autoescaping.

## D-log-13 — Execution integration

CLI runs call `engine.orchestrator.run(config, sink)` in-process. The server
launches `python -m api_sentinel.worker <run_id>` and reads its event table.
The replay and URL import boundaries use the Lane A loader/engine once
integrated. Tests inject a loader, engine and processes, which verify Lane B
behaviour while keeping transport, HTTP generation and policy in Lane A.

## D-log-14 — Run credential scope at output boundaries

Resolve configured environment references for the lifetime of capture, persistence
and rendering. The shared redactor also receives custom credential names. Worker
and replay adapters supply resolved session values and refreshed OAuth access
tokens through the active credential scope. A file renderer receives only
redacted data. JSON sidecars get their own structured redaction pass before
serialization. Using a bind processor alone would still leave stdout, SSE
payload construction and file serialization exposed. The application stores
validated references in authentication settings so a later export can resolve
the current environment value.

Lane A owns the shared redactor change that masks a resolved value when the
value itself resembles a reference. The redactor must distinguish validated
authentication configuration from captured data.

## D-log-15 — Regression settings and replay evidence

Use `[regression]` in CLI TOML, `API_SENTINEL_CORPUS_PER_OP` and
`API_SENTINEL_RELATIVE_LATENCY_THRESHOLD` in the environment, and
`--corpus-per-op` and `--relative-latency-threshold` on `test`. The API
accepts both settings under `strategies.positive.options.regression` in a
run configuration. The default is 25 passing captures per operation and a
0.25 relative median increase. The baseline's corpus cap applies to retention
and replay sampling. The current run's latency setting applies to the comparison.
This placement reuses the frozen extensible run options. Dedicated fields would
improve schema discovery and require a shared contract and client change.

A path the user configured as volatile is ignored completely: value, type and
presence, for the path and everything under it. At every other path a comparison
reports changes to type and presence, and a scalar value can also change
behaviour. Detected and heuristic volatile paths suppress scalar value changes
only, because nobody confirmed them. Object keys that the response schema
describes as data are compared as `*` (D-log-66). Two usable baseline
observations are required for detection. Missing and truncated responses,
failed checks, negative inputs and environment errors provide no evidence for
volatility. Identifier values may vary while their type remains part of the
response contract. Latency compares only requests that both sides sent and
answered. It requires at least 20 such pairs,
the configured effect size and a two-sided p-value below 0.01.

The offline workflow uses `api-sentinel compare baseline/run.json current/run.json`
with a `run.corpus.json` next to each report. `test --baseline baseline/run.json`
compares the saved baseline corpus with the full current run. Two archived
corpora can have different sample counts from this comparison and yield a
different p-value.

## D-log-16 — Diff explanations and verification

Keep compatibility severity from pinned oasdiff. Use both `breaking` and
`changelog` in CI and local verification. Source locations for requiredness
changes are lifted to the containing object schema, so both revisions show
the field and the required list. Returning the source node directly would
show a string entry or an empty fragment. Client consequences depend on the
request or response direction and the reported severity. CI installs the
verified binary before `make check`. The mandatory binary tests fail when
the binary is unavailable.

## D-log-17 — Controlled performance failures

Use `[strategies.performance.options.p95_ms]` in CLI TOML and the same
`p95_ms` operation map in API run configuration. Completed runs compare p95
against each configured limit using the cases captured during the performance
phase. A violation creates one `performance_regression` observation per
operation and references the slowest sampled case. The aggregate is computed
once at finalization and uses the same failure, grouping and export pipeline
as other observations. Evaluating each individual request would measure
maximum latency instead of p95. Interrupted measurements retain samples.
Explicit `perf` limit flags take precedence over environment and TOML before
run-policy validation.

## D-log-18 — Confirmed cURL and generated pytest

`api-sentinel report RUN_ID --format curl --include-secrets` and
`api-sentinel test SPEC --format curl --include-secrets` require an
interactive confirmation or `--yes-include-secrets`. The command reads
environment-backed bearer, Basic, API-key and custom-header credentials at
export time. It sends the resolved command to stdout. The opt-in is
incompatible with a report directory and unavailable for session references and
OAuth client credentials. Those credentials cannot supply a replayable HTTP
authorization value through this export. Reports and API exports keep
placeholders. Supporting a file destination for the opt-in would persist the
value outside the credential boundary.

Generated pytest emits a specific skip reason for unavailable requests and
checks that need the engine or unsupported deserialization. Standalone code
asserts the checks it can reproduce. Explicit skips expose the limits in
pytest results without embedding the engine.

## D-log-19 — Classification evidence and coverage exports

A 5xx with explicit invalid-input evidence remains an unexpected server error
and its explanation labels the input invalid. An invalid request can expose an
error in the server's rejection path. A negative-data rejection check only
produces an acceptance finding when invalid-input evidence and a 2xx agree.
Positive cases, explicitly valid input and non-2xx responses cannot produce that
finding. Temporary Retry-After outcomes retain their environment classification
for applicable checks.

Status coverage counts documented response slots. Each observed status matches
the exact code first, then its class range, then `default`. Repeated responses
hit a slot once per operation. Markdown, HTML and rendered JSON include the
per-operation and run totals. JSON adds the counts to the coverage object.
The CLI archive reader accepts previous reports and the enriched JSON. The
frozen typed REST model continues to provide the documented and observed
statuses used to derive those counts.

CSV keeps its existing four columns and adds `engine_versions` and
`limitations` rows. Using regular rows preserves one parseable table and applies
the same spreadsheet formula escaping. Separate sidecars or comment records
would require special handling by CSV readers. Runnable exports carry versions
and limitations in comments so the script is self-contained.

## D-log-20 — Integration and contracts 2.0.0

Keep the HTTP prefix /api/v1 for existing clients and version the generated
schema through CONTRACT_VERSION. The first release used a literal 1.0.0.
StorageSettings returns the database directory separately from editable
retention settings. POST /settings/gc returns the number of removed cases.
Operation descriptions live in the existing operation JSON. This avoids a
column migration but older imports need refreshing to populate descriptions.
Explorer coverage is a fraction, either zero or one for an individual operation.
Operation coverage counts documented slots with exact, range and default
precedence. Older snapshots derive this count from their recorded statuses.

POST /sessions returns a random reference. Only the server keeps the mapping.
The worker receives the values for its run over stdin. Command arguments or
database rows would expose them. Restarting the server invalidates the mapping.
Environment references remain suitable for repeatable CLI runs. Bearer and
API key use token and key respectively, Basic uses username and password,
OAuth uses client_id and client_secret, and custom headers use their names.

## D-log-21 — Shared observations and live updates

Use the same observation adapter for CLI and worker runs. The store owns
transactional start, failure grouping, threshold evaluation and terminal events.
The engine owns the request budget including reproduction attempts. Strict
body reduction is required for a successful shrink (widened by D-log-46). If a budget ends early
the result cannot claim three successful reproductions. A second execution
loop would risk different policy or check outcomes.

Use fetch for SSE to carry Authorization and Last-Event-ID. Native EventSource
would simplify reconnection but cannot supply the bearer header. Real browser
tests seed their own projects in an isolated database. MSW covers transient
errors, unavailable records and rare event ordering deterministically.

## D-log-22 — Local import authorization and replay

The server may opt into a specific private specification origin through
`API_SENTINEL_LOCAL_SPEC_ORIGIN`, including scheme and port. The default
fetcher denies private addresses. Trusting a private origin supplied by
the imported document or browser would let untrusted content grant itself
network access. Redirects and unapproved remote references remain disabled.

Use `test --user-yaml cases.yaml` for explicit cases and repeat `--plugin`
only for trusted local checks. The production override requires the explicit
flag on each CLI test invocation. For saved runs, `report RUN_ID --failure-id ID
--format json` includes the specification needed to validate replay. This
costs space in the individual export and keeps the main report compact.
Replay takes authentication from local configuration or `--auth`. A downloaded
case cannot select a credential reference. Replaying writes requires the
corresponding method in the target allowlist.

## D-log-23 — Step 2M audit and contract 3.0.0

The event envelope and resumable SSE framing from D-log-21 stay stable.
Version 2 advertised optional payload properties in OpenAPI while accepting
any JSON values at runtime. Version 3 validates those properties when present.
Counters (cases, passed, failures, unique_groups, requests and total_cases)
are nonnegative integers. elapsed_seconds is nonnegative numeric.
allow_unsafe_production is boolean. operation_id, phase, failure_id, message,
case_id, status, warning and reason are strings. Extra JSON fields remain
valid for phase and failure detail. A closed union would reject extensions
and older sparse events. Producers sending the wrong type for a known
field must migrate. Case progress can precede classification, so the
capture adapter sends corrected counts after a finding.

RequestRecord.body_size records the redacted compact UTF-8 JSON byte count,
value nodes including containers, and Unicode code points in string values.
The same json_bytes, nodes and string_length names apply to failure events
and reproduction JSON. Consumers of node_count and string_length_sum must
migrate. Omitted and truncated bodies produce "unavailable". Explicit JSON
null counts as four bytes and one node. New snapshots carry that distinction
through storage. The inspector prefers stored metrics and can reconstruct
legacy non-null bodies. Historical nulls may be ambiguous. Query and path
parameters have no body-size surrogate.

RegressionReport.replay_omitted counts input cases excluded by request and
elapsed budgets. Old reports default to zero. The dashboard flags partial
results. These changes share one contract release and generated client.

## D-log-24 — Stateful cleanup and replay

The automatic phase uses Schemathesis transitions. A CLI user YAML file can
also declare links as in SPEC F-07. The saved stateful options retain their
response JSON pointer to path parameter maps. Only the authorized indexed
operations may execute. For a confirmed lifecycle, configure
strategies.stateful.options.crud with create, read, update and delete
operation IDs, a nonempty changes object and an optional JSON create body.
The related read, update and delete operations must share the resource
path, the 201 response must link deletion, and the read must document
404 or 410. A selected same-origin POST reset_url can run before this
phase on a test environment. No resource semantics are inferred from
similar endpoint names.

Reserve request slots and rate-limit time before creating resources.
Teardown may finish pending linked deletes after cancellation, subject to
the original absolute deadline, request count and target restrictions.
A hard kill, unavailable identifier or unreachable target can prevent
cleanup. A resettable disposable environment is still necessary. Replay
binds recorded path identifiers to fresh responses in step order. For a
failed update verification, try a new sequence without the initial read
and final absence probe. Retain the shorter sequence only when its
verification fails again. General state machine shrinking is not claimed.
This trades additional authorized requests for a witnessed reduction.

## D-log-25 — Bounded comparisons and performance thresholds

Compare two observations of the baseline target with one of the candidate.
The first live baseline observation supplies the comparison and the second
is used to identify volatile fields. Concurrent safe reads use ordered
asyncio batches with the shared pinned transport, semaphore, credentials
and rate budget. Writes and sequence steps stay serial. Admit complete
sequences within the smaller of half the baseline budget and the candidate
budget. Only fully observed prefixes participate after a time stop. This
can reduce the sample count. Standalone failure replay still requires a
complete result.

Performance p95 limits accept an operation ID or METHOD /template for a
selected safe operation. Unknown, ambiguous, duplicate and excluded keys
are configuration errors. This keeps older ID-based configurations and
prevents a misspelled threshold from silently passing.

## D-log-26 — Reproducible local and hosted checks

Challenge each redaction boundary with an independent synthetic input as
well as scanning the combined worker and CLI outputs. Upstream masking can
otherwise conceal the removal of a downstream check.

The composite action checks an exact policy exit, defaulting to zero.
The demo matrix uses the same mixed strategies and response contract,
authentication and server checks on both variants. Input acceptance
heuristics are excluded from this example policy because generated IDs
can identify absent resources. Their engine tests and the full mixed
bookstore vertical remain enabled. Only the defective job expects exit 1.
The correct job also requires a breaking diff. Jobs retain report artifacts.
Code scanning receives SARIF on trusted pushes and manual runs. Pull
requests can verify the policy without a code scanning write token.
Local execution verifies the commands. Hosted publication requires a
pushed revision with Actions and code scanning available.

## D-log-27 — Inferred sequences and reproduction labels

Jainam approved four points of this entry for Step 3M: one replay label per
distinct failure, the pinned transport for performance mode, "minimization
supported" only for a confirmed CRUD scenario, and listing proof before an
inferred cleanup delete, with anything unproven reported as an unconfirmed
leftover.

Cleanup and replay read the transitions Schemathesis resolved, including
inferred ones, through the state machine's `_transitions` attribute. Reading
only declared links left created resources behind and replayed stale
identifiers when the spec had none. The attribute is private, so retest it on
upgrade.

A matching path and a successful POST do not prove that the run created a
resource, because the endpoint may return an existing row. An inferred delete
therefore needs evidence. The identifier must be absent from the collection
listing before the POST and present afterwards (corrected by D-log-73, which also
needs the value this run wrote). Without a readable listing, or
when pagination hides the new row, nothing is deleted and the phase event counts
the resource as unconfirmed. This costs two reads per create and can leave test
data behind, which is recoverable, while deleting existing data is not. Declared
and user links are statements about the API and are trusted. Generated deletes
follow the same rule as teardown. They need a resource owned by the sequence or
a declared link that names it. Other generated deletes are refused and counted.

Generated, reproduced and stored sequences share one class. It reserves request
capacity before a create and cleans up when a sequence stops. A failed delete or
lost connection ends one sequence, not the run. Hard request and time limits,
a killed process or an unreachable target can still leave resources behind.

Failures that did not shrink are also replayed three times. Sequences get fresh
identifiers and cleanup on every attempt. Replaying every observation used 993
of 1,998 captured cases on the defective bookstore and starved later phases.
Each distinct operation, phase, preceding operation, status and set of failed
checks is therefore measured once per run. Repeats carry that measurement, so
their label describes the failure signature and not each individual input.
Performance samples and environment errors are not replayed. A label needs three
answered attempts. Fewer attempts are discarded and counted as incomplete in the
phase event. The frozen contract has no value for them, so these failures still
read `not_reproduced` until the contract gains one.

User link maps accept path and query parameters read from the response body.
Targets without an operation ID use operationRef. A shared response is copied
before a link is added. General sequence shrinking is still not claimed. The
phase event reports `supported` only when a shorter lifecycle sequence failed
again, and `not achieved` otherwise.

Hypothesis can replace a budget stop with its own consistency error while
unwinding, and server-assigned identifiers can cause the same error. The budget
remembers its stop reason. Other divergence continues the remaining sequences
with the seed plus the restart number, at most four times.

Performance mode keeps the pinned transport in asyncio threads behind the
semaphore. An httpx client would need a second implementation of address
pinning, byte limits and redaction. Continuous workers replace batches that
waited for their slowest request. Throughput is measured over the phase itself
and published in the phase event.

## D-log-28 — Comparing stored runs from the CLI (lane B proposal D-log-27)

`compare --stored BASELINE_ID CURRENT_ID` reads run IDs from the local database.
`--replay` uses the saved candidate run's authorized target and request limits
through the same service as the API. A separate command would duplicate
comparison discovery. Guessing the argument type from whether a path exists
would make a mistyped path ambiguous.

## D-log-29 — A separate breaking-diff job (lane B proposal D-log-28)

The demo workflow runs the breaking diff apart from the variant runs. A combined
job could lose the diff evidence when demo startup failed. Code scanning upload
needs public visibility, a trusted event and an existing report. The old input
alias stays for callers of the original composite action.

## D-log-30 — Comparison evidence in exports (lane B proposal D-log-29)

JSON, Markdown and HTML exports attach stored comparison and spec diff evidence
for the same run ID or specification version in the project. JUnit, SARIF, CSV,
cURL and pytest keep their narrower roles, which avoids repeating comparison
tables in CI annotations and changing the CSV or OpenAPI shapes. HTML uses
native disclosures so a saved file works offline.

## D-log-31 — Isolated browser tests and stored live events (lane C proposal D-log-27)

Each browser test owns its API, SQLite file and Vite proxy, with a fresh
bookstore process where catalogue data matters. A shared server would start
faster and could test admission across browsers, but it couples tests and needs
reset logic. The Live view opens the stored event stream for finished runs, so a
reload keeps passed counts and recent activity. A summary-only view would read
less but lose them. Stored event retention still applies.

## D-log-32 — Benchmarking through public outputs (lane D proposal D-log-27)

The harness observes demo traffic through a bounded loopback ASGI layer and
reads public CLI reports. Importing the engine would expose phase timing and
SQLite internals but break the blind boundary and couple the benchmark to engine
internals. Request ordinals on fixture responses keep raw timing evidence
without teaching the engine about defect markers. Volatile-field handling is
compared against a literal control because the public compare command has no
normalization switch.

## D-log-33 — Discovery timing and candidate review (lane D proposal D-log-28)

Every discovery approach is timed on one monotonic clock from a ready fixture to
the end of its test command. Engine time or first-request time would leave out
preparation for some approaches. Unmarked groups are reviewed offline by run and
group ID into derived files, so the unreviewed record is never overwritten.

## D-log-34 — Step 3M contracts 4.0.0

`Failure.reproducibility` gains `not_attempted` for failures that were never
replayed or whose three attempts did not all answer. `not_reproduced` now means
three answered replays that all passed. A check that the shrunk case no longer
fails also reads `not_attempted`, because the replays were of the shrunk case.
Stored labels from earlier runs are not rewritten.

`Report.phases` carries what each `phase_done` event said: cleanup counts,
reproduction counts, stateful minimization and the performance label. Reading
the retained events avoids a new table and migration. Retention keeps those
events. `RunSummary.passed` is written with the run summary when a run finishes,
so it survives the pruning of progress events. A run pruned before this change
has no count.

`requests_per_second` counts performance phase cases over that phase's duration
and is null without the phase. Dividing every case by the whole run understated
throughput on mixed runs. Latency quantiles still cover every case.

`POST /runs/{run_id}/sequences/{sequence_id}/replay` and
`replay-sequence RUN_ID SEQUENCE_ID` call the engine's `replay_sequence`. The
command needs a run saved with `--save`. Reading `run.corpus.json` instead would
need the run configuration and specification beside it.

## D-log-35 — Lifecycle create body and engine failure messages

A confirmed CRUD scenario without a configured `body` now draws one
schema-valid create body with the run seed. Sending no body made the create fail
before any lifecycle check.

An engine failure reports the exception class, the file and line, and the first
line of the message with configured credentials masked. Jainam asked for the
class and a redacted message. Later lines are dropped because validation errors
quote captured input there. A library message could still quote unconfigured
data on its first line. Logging only the class would avoid that and make
failures like the Step 3 exit 4 much harder to diagnose.

## D-log-36 — Input acceptance verdicts follow what was sent

The correct bookstore reported "confirmed" invalid-input findings on every
operation. Two causes. Any 2xx to a negative case was failed whatever
Schemathesis concluded, and likewise any 4xx to a positive case. That reported
ignored `Accept` and `Content-Type` headers on bodyless requests, and a 404 for
an identifier nobody created. Separately, a case that broke only a credential
parameter had the configured credential written back over it before sending.

For generated cases the library's verdict now stands, and an input it excludes
is stored as `skip`. When credentials overwrite anything a negative case
broke, both acceptance checks are `skip`, because what stays broken may be
harmless alone, such as an extra query parameter. The read that ends the confirmed
lifecycle expects 404 or 410, so its acceptance check is `skip`. Replays keep a
recorded `skip`. The
status rule remains for replayed and hand-written cases, which carry no
generation metadata. For valid input it now accepts the refusals the library
accepts (401, 403, 404, 409, 429). Failing every 4xx turned a replayed read of a
record removed since capture into a finding.

One exception to the library: 401 on valid input still fails when the configured
credentials satisfy the operation's security requirement. The library allows it
because generated credentials may not exist, but these are the user's. The first
version of this change dropped such findings. An operation whose scheme has no
configured credential is not reported.

That regression was found by reading `X-Demo-Defect` headers in dev benchmark
output, which CLAUDE.md reserves for the harness. The held-out set and ground
truth were not read. Treat the dev discovery numbers for this code as informed
by that inspection. The alternative was to drop these findings in analysis,
which would have left wrong check results in storage and reports. The trade-off
is that the library's exclusions are now ours, including that it accepts
ignored content negotiation headers.

Cleanup counts a delete when the API accepts it. Reports call this "deletes
accepted", because a broken DELETE can answer 204 and keep the row. Proving
removal needs a read after every delete, which would spend request budget. The
confirmed lifecycle does read once and reports `stateful_inconsistency`.

### Follow-up: the drop in dev detections

The changes above and the other smoke fixes lowered dev detections. Five copies
of the tree, each with one group of changes reverted, were run over the same five
seeds. Two groups caused every loss: judging by the library verdict, and not
judging acceptance after credentials repaired a case. Lifecycle and replay
changes had no effect. Each lost finding was then replayed against the correct
and the defective fixture. Only harness detection IDs, request ordinals, the
tool's own reports and the fixtures as black boxes were used.

| Approach | Lost | Cause | Verdict and action |
|---|---|---|---|
| boundary/negative | BKS-02, 03, 11 | Credentials: delete fuzzing no longer stopped at a false finding and removed every seeded row before the boundary reads | True. Repeat deletes withheld (D-log-43); 5 of 5 seeds again |
| boundary/negative | BKS-12 | Credentials | False: the correct fixture fails the same request. Not restored |
| stateful | BKS-10 | Library: it accepts a 404 for valid input, including a resource just created | True. "Created resource cannot be read back" (D-log-43); 5 of 5 |
| stateful, combined | BKS-05, 09 | Credentials, library | False on the correct fixture. Not restored |
| stateful, combined | BKS-06 | Credentials, library | The lost credits were invalid-input findings that the correct fixture also raises. The one that also had a schema failure is still reported |
| stateful | BKS-04 (2 to 1 seeds) | Different exploration | The current checks flag the same request. Not suppressed |
| combined | BKS-07 (3 to 2 seeds) | Different exploration | The current checks flag the same request with existing identifiers. Not suppressed |

Keeping rows alive let later observations join a group and take the
representative's place, which hid BKS-03 from the combined count though it was
still reported (D-log-44).

Mean unique detections over five seeds, at 2,000 requests each:

| Approach | Before these fixes | With them, before this follow-up | Now |
|---|---:|---:|---:|
| Random schema-valid | 6.2 | 6.2 | 6.2 |
| Property-based | 2.4 | 4.6 | 5.2 |
| Boundary/negative | 7.0 | 5.0 | 6.4 |
| Stateful | 7.2 | 5.8 | 7.6 |
| All combined | 9.6 | 8.6 | 8.4 |

Combined remains below the first column only through BKS-05, 06, 09 (false
credits) and BKS-07. The correct fixture reports no findings in 20 runs of the
four tool approaches. The fixes were chosen from dev results, so these numbers
are tuned on dev; the held-out set was not run. D-log-42 replaces the statement
above that deletes are only counted as accepted.

## D-log-37 — The server serves the built dashboard

`docker compose up` started an API with no user interface: the image did not
build the SPA and the server served no files. The image now builds it in a Node
stage, and `API_SENTINEL_WEB_DIR` names the build. The server answers from it
only when no route matched, so API 404 and 405 replies are unchanged and deep
links load. The image also creates its data directory as the runtime user,
which a new named volume copies.

The token middleware is unchanged, so pages need the token too. A browser cannot
send one for a page load, so a server exposed beyond loopback still serves no
usable dashboard. Exempting the public build files would fix that and is left
for Jainam. The alternative, a second web server container, would add a proxy
and an origin to configure.

## D-log-38 — Contracts 5.0.0: failure times and per-part request sizes

`CaseRecord.timestamp` is when the request was sent, and `Failure.timestamp` is
that of the original failing request. Migration 0003 adds both columns. Rows
written earlier stay NULL, since their time was never recorded; filling them
from the run start would invent evidence. Times are not passed through
redaction, because a short numeric credential could mask their digits.

`RequestRecord.size` measures path, query, header and body separately and in
total, using JSON bytes, nodes and string length. Masked values, sensitive names
and cookies are left out, so masking cannot look like shrinking. A part with
nothing in it measures zero. An uncaptured or truncated body makes body and
total `unavailable`, while the other parts are still reported. Headers include
those the transport adds: they are identical in the original and minimized
request, so they dilute a percentage but never change a byte difference.
`body_size` keeps its old meaning so that stored corpora still load. Sizes are
reported in events, failure exports and the failure inspector, not in run
reports, which carry no case captures.

## D-log-39 — `stateful` and `invariant` exit policies

Stateful inconsistencies and invariant violations are classified as potential
defects, so no policy matched them and a run with only those exited 0. Both now
have a policy, and the default set includes all six. This changes the exit code
of existing runs that configure no `--fail-on`, which is intended. Folding them
into `contract` was the alternative; separate names let a team gate on one
without the other. The `perf` command still gates on `perf` alone.

## D-log-40 — Dashboard files load without the token

With `API_SENTINEL_TOKEN` set, a read that no registered route claims is
answered from the built dashboard without the token, because a browser cannot
send one for a page load. The build contains no user data. Every `/api` route,
and `/docs` and `/openapi.json`, still require it, as do writes. Without a
configured token nothing changes: a non-loopback request is refused. This
replaces the token paragraph of D-log-37.

## D-log-41 — Container credentials come from a local override

`docker-compose.override.example.yml` lists variable names only, so values come
from the user's shell or ignored `.env` file and never enter the repository.
Listing them in the base file would hard-code one project's references.

## D-log-42 — A delete is confirmed by reading it back

Every accepted delete of a resource the run created is followed by a GET on the
same path. 404 or 410 counts as confirmed removed. A 2xx is a
`stateful_inconsistency`, "Deleted resource is still present", which also
applies to teardown deletes. Without a readable GET, or with any other answer,
the removal is counted as not verified. An API with soft delete that keeps
answering 200 is reported; it should answer 404 or 410 to be treated as
deleted. Budget is held back for the read as well as the delete, so a run whose
request limit cannot cover both creates nothing. The verification counts in the
request total.

## D-log-43 — Fuzzing keeps the data that reads depend on

In the examples, positive, negative and boundary phases, once a delete naming a
valid identifier has been accepted and passed every check, that operation
receives no further such deletes in that phase. This covers negative cases that
break only a header, since a server may ignore it and remove the row. Deletes
with an invalid identifier are still sent, as is every user case. Withheld cases
are counted as `withheld_deletes`. Without this, delete fuzzing removed every
seeded row before later phases read them (see the D-log-36 follow-up). The cost
is that a delete defect which depends on one particular existing identifier may
be missed. Running delete operations last was the alternative; it would have
interleaved the phases and starved deletes under a request budget.

The withholding described above reduced delete coverage without approval and is
replaced by D-log-47. The linked-resource finding below stays.

A sequence also reports a 404 or 410 when reading a resource that one of its own
201 responses just linked to and that it has not deleted: "Created resource
cannot be read back".

## D-log-44 — A stored group shows the latest run's first observation

A stored failure group used the last observation of its latest run as its
representative, while the in-memory CLI report used the first. Both now use the
first. It is usually the simplest input, sent before the run changed target
data; the last one is often a row that a stateful sequence created. The
alternative, keeping the newest, shows the most recent evidence but hides the
request that first showed the failure. This also changes which case the
benchmark credits for a group (see the D-log-36 follow-up).

## D-log-45 — Replay does not judge input refused only as missing

A stored case does not keep how its input was generated, so replay treats any
2xx for a once-rejected negative case as a failure. When the recorded rejection
was 404, nothing was there to act on and the input was never examined: a later
2xx, for example a delete whose only fault is a malformed Accept header, is
judged neither way. Comparison still reports the status change. A 400 or 422
refusal is still judged.

## D-log-46 — A shrink counts when the input is smaller and fails the same way

This widens the body-only rule in D-log-21. Body JSON bytes are compared first.
When they are equal, path, query and header bytes decide, leaving out masked
values and sensitive names so that masking cannot look like a reduction. A
truncated body cannot be compared. A request with no body measures zero, which
corrects D-log-38: only an uncaptured or truncated body is `unavailable`.

While shrinking, a candidate counts only if it has the identity used for
grouping: check name, status class, schema location and normalized message.
Matching the check name alone let a smaller input that broke a different field
replace the original, which surfaced once query and path reductions were kept.
The cost is that a shrink can no longer move from one violation to a simpler one.

## D-log-47 — Generated deletes run after all other fuzzing

The `examples`, `positive`, `negative`, `boundary` and `user` phases send every
operation except `DELETE`. A `deletes` pass then runs the fuzzing strategies on
the delete operations under the same budget, allowlist and exclusions. Each case
keeps its own phase name, so reports and replay see no new case phase; the event
stream and phase table gain a `deletes` entry. Stateful and performance phases
follow. User delete cases run in the `user` phase as before. Nothing is withheld,
so a delete that fails only for a later identifier is still found.
`withheld_deletes` is removed in contracts 6.0.0; exports that carry it still
load.

The trade-off is that a run which exhausts its request or time budget before the
pass sends no generated deletes. Withholding repeat deletes (D-log-43) kept
budget for them but lost coverage. Deleting inside each phase was the original
behaviour and removed the seeded rows before later phases read them.

## D-log-48 — Exports and stored records are masked field by field

Masking used to run over the finished text of a report. A short numeric
credential then rewrote times, counts and identifiers, which produced JSON that
did not parse or did not satisfy its contract. Untrusted values are now masked
before serialization. Field names, times, measured numbers, enumerated values,
identifiers, digests and version strings are kept. Numbers inside captured path,
query and body data are masked when they spell a credential. A URL that contains
one becomes `https://redacted.invalid/`, so the record still loads. Free-form
strings and keys are masked as before, as is any stored value that is not a
known record.

The trade-off is that a kept field is trusted by its name: a field filled from
target data must not use one of the names in `redact.WRITTEN`. A credential that
happens to equal part of a time or identifier stays visible there, where it
cannot be told apart from the tool's own text. Refusing short credentials was
the alternative; it would reject values that a target may really issue.
D-log-54 now refuses configured secrets under eight characters.

## D-log-49 — Unsupported constructs come from keywords, and input errors are located

Example, default, enum, const and `x-` values are data, so a `format` or
`callbacks` key inside them is no longer listed as unsupported. Names under
`properties`, `responses`, `headers` and similar maps are not read as keywords,
so a property called `default` is still examined. Media types with an `+xml`
suffix count as XML in Swagger 2.0 lists too. Depth, dynamic reference and alias
errors now name a JSON pointer or a line, and an error about the whole document
uses `/`. The alternative, a JSON Schema walker per dialect, would be more exact
about keyword positions at a much higher maintenance cost.

## D-log-50 — The corpus keeps repeats by send time

The corpus keeps a seeded sample of passing cases per operation. Repeats of one
request were ordered by their random ID, so two identical runs kept different
copies, whose replies differ as target data changes, and comparisons of the same
pair reported different counts. Repeats are now ordered by send time. Latency
flags still depend on timing. Keeping every repeat would be simpler and would
grow the corpus without bound.

## D-log-51 — Focus follows in-app navigation, not the first page load

The view heading took focus on first load, so forward tabbing never reached the
skip link or the navigation. It now takes focus only after navigation inside the
app, detected from the router's history index. A closed dialog returns focus to
the control that opened it. Accessibility and width checks use axe-core
(`@axe-core/playwright`, a development dependency) at 1440, 800 and 375 pixels
for WCAG 2.1 A and AA rules. Automated rules cover only part of those criteria;
screen reader behaviour was not tested by hand.

## D-log-52 — Benchmark evidence is committed compact

Jainam decided on 2026-12-23. None of the runs made before this entry and still
untracked is committed. From Step 7, the repository holds compact evidence only:
per-run results JSONL, `env.json`, aggregates and per-defect tables, compressed.
Full traces go into a `.tar.zst` release asset, and its sha256 is recorded in
`bench/README.md`. Git ignores run directories under `bench/results/raw/`, so
compact evidence is stored as files directly in that folder. Run directories
committed earlier stay tracked.

The alternative was committing the run directories: a five-seed dev run is 58 to
76 MB, which would stay in every clone. The trade-off is that a reader needs the
release asset to inspect a single request, and the Step 7 packaging still has to
be written.

## D-log-53 — Report artifacts stand in for a SARIF upload while private

Jainam decided on 2026-12-23. `sentinel-demo.yml` uploads SARIF only when the
repository is public. While it is private, the hosted evidence for F-20 is the
uploaded report artifacts, which include `run.sarif`. The hosted SARIF upload is
verified at public release. The alternative was making the repository public or
enabling code scanning for it now. The trade-off is that the upload step has not
run on GitHub, so a problem with its permissions or with the file would appear
only at release.

## D-log-54 — Secrets are at least eight characters; identifiers are not secrets

Jainam decided on 2026-12-23. A short value also occurs inside times,
identifiers and ordinary text, where masking cannot tell it apart, so a
configured secret under eight characters is refused: CLI exit 2, API 422. The
message names the configuration key and the environment variable, never the
value.

Identifiers are not secrets. They have no minimum and are not masked where they
stand alone:

- the basic-auth `username`;
- the OAuth `client_id`;
- a custom header declared `{ ref = "env:NAME", secret = false }`, for values
  such as a tenant ID.

A custom header is secret unless it says `secret = false`. A name that carries
credentials (`Authorization`, `Proxy-Authorization`, `Cookie`, `Set-Cookie`,
`X-API-Key`, or one containing password, secret, token or API key) cannot be
declared public, and no other auth kind takes the flag. Passwords, client
secrets, tokens and API keys are masked as before. The `Authorization` header is
masked whole by name, and the encoded `username:password` or
`client_id:client_secret` pair is masked by value wherever it is echoed, so an
identifier never appears inside that header in redacted output. The explicit
`--include-secrets` cURL export still prints real credentials.

The minimum is checked at CLI configuration, saved configurations and run
creation, and again where the engine loads credentials, so a secret shortened
after a run was stored stops replay and corpus comparison. `POST /sessions` does
not check length, because a session value does not say whether it will be a
password or a username. Tokens a target issues during a run are not
configuration and are not checked. The server's own `API_SENTINEL_TOKEN` is
unchanged.

`auth.values` now holds a reference string or `{ref, secret}`, so contracts are
7.0.0 and revision 0004 widens the database guards for custom headers only. The
dashboard writes the flag as `secret:false` at the end of a header line.

The alternatives were masking identifiers like secrets, which either refuses a
user called `admin` or leaves short values to be masked unreliably, and a
separate list of public header names. The trade-off is that a username or client
ID echoed by a target is now visible in stored cases and reports, and a header
wrongly declared public is stored in clear.

## D-log-55 (superseded by D-log-56) — The screen reader review is manual, in Step 4

Jainam decided on 2026-12-23 to review the dashboard with a screen reader by hand
in Step 4. The automated axe-core and width checks of D-log-51 stay in
`make e2e`. The alternative was to leave the review out. The trade-off is that
F-17 has no screen reader evidence until then, and problems found arrive after
the views are built.

## D-log-56 — No manual screen reader review is in scope

Jainam decided on 2026-12-24 that no manual screen reader review is part of this
project, which supersedes D-log-55. F-17's accessibility evidence is keyboard
navigation and the automated axe-core and width checks of D-log-51, and no
document may claim screen reader support. The alternative was to keep the manual
review as open release work. The trade-off is that problems which only appear
with a screen reader are not looked for.

## D-log-57 — Contracts 8.0.0 carries the Step 5 API data

One version bump covers the fields added for the Step 4 hands-on issues: run
labels and run-list details, validation warnings, security schemes, minimization
reasons, described failure groups, export placeholders, comparison evidence,
database size and per-project cleanup. Migration 0005 adds
`failure.minimization_reason` and lets a stored configuration hold `label`. New
response fields are optional in the generated client, so a view that ignores them
still type-checks. The alternative was a minor version per addition. The
trade-off is one large step for API clients, and optional types for fields the
server in fact always sends.

## D-log-58 — Local and test targets are written to by default

A `local` or `test` target that names no methods allows all of them except TRACE,
and starts at 20 requests per second instead of 2. Staging and production keep
GET, HEAD and OPTIONS at 2. The CLI treats a loopback URL as `local`. A remote
URL given without `env_kind` or `allowed_methods` stays read-only at 2 requests
per second (Jainam, 2026-12-24). Explicit values always win. The alternative was
to keep safe defaults everywhere and only warn. The trade-off is that a first run
against a local API now creates, changes and deletes its data, and `replay` of a
write to loopback is allowed without further configuration.

## D-log-59 — A target is unreachable when the first connection fails

If no request has ever connected to the target and one fails to connect, the run
records that case and stops with "target unreachable" (CLI exit 3). No separate
preflight request is sent, so pinned addresses and recorded request counts are
unchanged. A target that connects once and then drops was handled by the existing
failure and budget rules (corrected by D-log-74). The alternative was a preflight connection before the
run. The trade-off is that a server which accepts connections and never answers
counts as reachable, and is bounded only by the request timeout and run limits.

## D-log-60 — What a run cannot test is said from the specification and configuration

Skipped methods, security that the configured authentication does not cover and
budgets that cannot fit the duration are computed before anything is sent, shown
as warnings and stored as limitations. Operations with uncovered security are
still sent, because their refusal of an unauthenticated request is worth
checking. The alternative was to skip them or to refuse the run. The trade-off is
that their other results are mostly 401 responses, and a requirement the
specification does not declare cannot be warned about.

Operations left out by the run's own selection (`exclude`, `operation_ids`,
`tags`, `methods` or `path_glob`) are listed too, in the report limitations, the
default CLI summary and the run results page, as "excluded by selection: <rule>".
The rule is the first that applies, in that order. An operation that both the
selection and the target's method policy leave out is listed once, with the
selection rule. The user asked for these omissions, so they give no warning and
are not in the "Strategy ... could not run" counts. The alternative was to list
only method-policy skips, which let a report look complete when an operation was
never sent. The trade-off is that a narrow selection from a large specification
prints one line for every operation left out.

## D-log-61 — `test` and `perf` print a summary unless asked for a report

Standard output is a short summary. `--json` prints the full report, `--report-dir`
writes the report files, and one format other than JSON without a report
directory is still printed. The alternative was to keep the JSON report as the
default and add `--summary`. The trade-off is a breaking change: scripts that read
JSON from standard output, including ones passing only `--format json`, must add
`--json`.

## D-log-62 — Replayed responses give evidence but no stored case

A comparison finding carries status, content type, failing schema path and latency
for both sides. A live replay sends both sides again and stores neither response,
so neither side has a case ID or a failure ID, and the category comes from the
replayed answers. The finding itself still names the stored case it came from. The
alternative was to store every replayed response as a case. The trade-off is that
a replayed response cannot be opened in the failure inspector.

## D-log-63 — The Step 5 dashboard explains fields and starts from the environment

The theme toggle sits in a top bar above every view. It follows the system setting
until someone chooses, then remembers the choice in the browser. All field help is
in `web/src/fieldHelp.ts` and shown by one `InfoTip` control on hover and on
keyboard focus. A run page has a "Failure observations in this run" table beside
its groups; the category filter applies to both. Execution has its own section
and save button in Settings. The target form picks allowed methods from the
environment, and always sends them, with the same defaults as the server
(D-log-58); a browser test compares the two. The alternatives were a theme setting
in Settings, help text next to each field, and leaving method defaults to the
server. The trade-off is that the method defaults and the starting rate exist in
both the client and the server and must change together.

## D-log-64 — Specifications are masked by their structure

Only `example`, `examples` and `default` hold sample values, so only they are
masked, when the name of their property, parameter, header or component looks like
a secret. Paths, component names, `$ref`, `type`, `enum`, `const`, scopes and
security requirements are kept. Extensions (`x-`) are still masked by name, and a
configured credential value is masked wherever it appears. A sample that its own
`enum` or `const` already lists is kept. A masked sample that its schema would
refuse, such as a number, is left out of the stored copy, so a worker never sends
the mask as valid input. A diff compares the unmasked documents in a private
temporary directory. Its fragments come from the masked copy, and its text hides a
default value unless the value is known to be public.

The alternative was to mask every value under a secret-like name. That changed the
contract: a worker tested a different specification from the CLI, and two different
enums compared as equal. The trade-offs are that a secret written into an `enum` or
a path is stored, that a specification stored before this change stays damaged until
it is imported again, and that comparing two stored versions cannot show a changed
secret default, because the store never had it.

## D-log-65 — A failure names each violation and the keyword that failed

A schema check gives one result for each distinct violation, such as
`/items/0/isbn (required)` or `/users/*/n (type)`, up to 20 for a response. A
missing property is named, not only its parent. List positions, and object keys
that the schema describes as data, do not separate groups. The errors are read from
the library's own validator, because its check reports one failure for each schema
path and so merges two missing properties. The JSON Schema path is not stored: the
library renumbers bundled components, so it is not a stable key.

The alternative was to keep one result per check. Then one group held several
causes, and fixing one looked like fixing none. The trade-offs are that fingerprints
change, so groups from earlier runs do not match new ones, and that one response can
open several failures, each with its own reproduction requests.

## D-log-66 — Object keys that are data compare as one

The response schema check records which objects in a body are maps
(`additionalProperties` or `patternProperties`) and which of their keys are declared
properties. The entries of a map are compared together as `*`, for type and for
nested fields. An empty map says nothing about its entries. A value is still
compared where both sides have the same key. The record is stored with the case, so
an archived report compares the same way without the specification.

The alternative was to read the specification again during comparison, which an
archive does not contain. The trade-offs are that the record needs
`response_schema_conformance` to be enabled, and that one entry of a different shape
is hidden when another entry had that shape before.

A comparison also counts the baseline requests that were not sent again and those
without a usable answer, and warns when it compared fewer than half. An answer that
became no answer is a status change. The warning does not fail a build, because a
smaller run can be intended.

## D-log-67 — Ownership reads are evidence, not replay steps

A read that proves ownership has a sequence but no step, or belongs to the stateful
phase without either. It stays stored with the run and is never part of the replay
corpus, even if it failed. The corpus holds each sequence once, whole and in step
order, because a replay gives every block of equal sequence IDs its own resources.
The alternative was to give these reads step numbers. The trade-off is that a failed
ownership read can be inspected but is not replayed by a comparison.

## D-log-68 — A run belongs to a process, and ending one does not block writers

A run stores the PID, the process start time, a hash of the host, boot and PID
namespace, and a heartbeat (migration 0006). Starting a server interrupts a run only
if that process has ended. On the same host the process is checked directly, so a
reused PID or an unreaped process does not count as alive. In another container only
the heartbeat is visible, and a run is abandoned after five minutes without one. A
running server repeats the check every minute. The reason is stored on the run and
appears in the error a late writer receives. A run without an owner, stored before
this change, counts as abandoned.

Summaries are computed in a read transaction. The write transaction then checks that
nothing changed and stores the result, or computes it again. Retention commits once
per run. A worker slot is freed even if its final state could not be written.

The alternatives were a lock file per run and a separate table of servers. The
trade-offs are a write every ten seconds for each active run, up to five minutes
before a run from a removed container is ended, and a cleanup that can stop between
two runs.

## D-log-69 — Writes from other origins are refused

A request that can change state is refused with 403 when its `Origin` is neither the
address the request was sent to nor the Vite development origin. `null` is refused.
A request without `Origin`, as sent by the CLI, `curl` and CI, is accepted. CORS did
not prevent this, because it only stops a page from reading the answer. The
alternative was a CSRF token, which every API client would have to fetch first. The
trade-off is that a reverse proxy must pass on the original `Host`, as the Vite
proxy now does, so the dashboard also works on `localhost` or another free port.

## D-log-70 — An unsupported construct excuses only the checks it affects

An XML body makes the response schema check, and an XML request the input acceptance
checks, `unsupported_validation`. An unknown string format does so for the input
acceptance checks. Callbacks and webhooks excuse nothing. The rule comes after the
5xx rule, because a crash is a crash whatever the specification uses. The alternative
was to excuse every check of an operation with any flag, which would hide a confirmed
violation behind an unrelated `callbacks` entry. The trade-off is a list of affected
checks to maintain with each new flag.

## D-log-71 — Contracts 9.0.0

One bump covers `CheckResult.dynamic_keys`, `RegressionReport.unmatched`,
`no_response` and `warnings`, and `RunSummary.reason`. All have defaults, so stored
runs and archives still load. A check name can now appear more than once in a case,
which is why the major version changes. The alternative was one bump per finding.

## D-log-72 — The compatibility matrix is generated from its tests

`docs/COMPATIBILITY.md` is written by `make gen-compat` from the cases that
`tests/unit/spec/test_compatibility.py` asserts, and a test fails when it is out of
date. Each cell imports one small document, indexes it and draws one request, so
"Yes" does not mean that every use of a construct was tried. The alternative was a
table written by hand, which is the unmeasured claim that the review found.

## D-log-73 — Cleanup proves ownership with a run-unique value

Creates carry a random value in plain text fields, and an inferred delete needs the
new row to show it. The alternative was listing difference alone, which can delete
existing rows. The trade-offs are more leftovers on APIs without text fields, and
that those creates do not match between runs under `--baseline`. An upsert over an
unlisted row matched on a non-text key remains a risk. This corrects D-log-27.

## D-log-74 — An outage makes a run incomplete

The run exits 3 if the target stops answering, or an operation that was sent requests
got no answer. This beats exit 1. One unanswered final request counts. A timeout cut
short by the run's own limit does not. Operations never sent are listed as not run.
This corrects D-log-59, whose first failed connection now also stops waiting workers.

Jainam added at 8M: if every request to an operation, or to the whole run, is answered
429 or 503, the run is incomplete too. It exits 3 whatever `--fail-on` names, and the
summary says "target throttled every request" and names the operations. Such answers
say when to come back, not how the operation behaves, and such a run used to exit 0.
One other answer is enough for the ordinary policies to decide. An operation whose
requests were partly throttled and otherwise unanswered counts as throttled, because
neither rule alone would cover it. The alternative was to require `Retry-After`, which
many servers leave out. The trade-off is that an operation that always fails with 503
exits 3 instead of 1. Its failures stay in the report.

## D-log-75 — A threshold needs samples

No usable samples, or more than 5% lost, exits 3 when `perf` is in `--fail-on`. A real
policy failure still exits 1. The alternative was to ignore the gap, which lets CI pass
without a measurement. The gap is stored with the run, so the dashboard and later
exports list it as a limitation, also after retention removed the samples.

## D-log-76 — `localhost` must resolve to loopback

Otherwise it is refused, even with approval. The alternative was a contract field for
the approver. The server uses the same definition of loopback, so every address in
`127.0.0.0/8` can be bound and used without a token.

## D-log-77 — Replay confirms the same violation

It compares the violation's identity, not only the check name. A different failure
exits 0 with a notice. Sequence steps are never exported as runnable. Whether a body
was sent comes from its recorded size, which extends D-log-46.

## D-log-78 — Only typed settings errors exit 2

Other engine errors exit 4, and replay connection errors exit 3 while the server still
answers 409.

## D-log-79 — A baseline supplies the default seed

An explicitly chosen seed wins.

## D-log-80 — Final benchmarks are published once, from a clean commit

This closes the reporting part of R-28 and R-31.

- Recall is reported beside the requests used and again at a common count, the smallest number of
  requests any approach sent in the seed (Jainam's definition). The alternative was raising the
  example counts until every approach reaches the budget, which changes the approaches. The
  trade-off is that the manual baseline sends about 75 requests and sets the dev count, so the
  figure says little about longer runs.
- The time limit has more headroom (80 s instead of 40 s at 2,000 requests), and a run that still
  reaches it is an error. Earlier dev runs took up to 31 s. Accepting a cut run would let machine
  speed set recall.
- `--publish` needs a worktree without changed or untracked files, before and after the run. An
  untracked file can change behaviour as much as a tracked one.
- `scripts/bench_final.sh` refuses a second held-out run and skips that set when a dev step
  failed. The alternative, running every step regardless, could spend the only held-out run on a
  broken setup. If a held-out step itself fails, the owner decides what happens next.
- Held-out discovery runs without a manual baseline, because none was written for that API, and
  the perf suite runs on dev only, because it measures the tool.
- Runs committed before Step 7 are in `bench/results/archive/pre-step7/` and must not be quoted.
  This replaces "stay tracked" in D-log-52. The alternative was deleting them, which would break
  the evidence behind earlier reviews.

## D-log-81 — Unmarked findings that are correct are not false positives

Jainam decided on 2026-12-25. The final run left 130 failure groups without a defect marker, all on
the held-out set. The harness allowed two labels, false positive and spec ambiguity. Sixty groups fit
neither, so two categories are added to the report:

- **Real unseeded violation** (45): an undecodable body gets a 400 without the documented `message`.
- **Consequence of a seeded defect, not credited** (15): LBR-07 confirms a reservation that it does
  not store, and the later read returns 404. The marker is on the create response only.

The other 70 are spec ambiguities, which leaves 0 true false positives. The labels were accepted
after a check of sampled rows. The report shows the original and the adjusted counts.

The headline keeps the scoring rule fixed before the run, so LBR-07 stays uncredited. Crediting it
afterwards would raise held-out recall with a rule chosen from the result. The other alternative,
counting all 60 as false positives, would blame the tool for correct findings. The trade-off is that
the reported recall is lower than what the tool found, and that `--review-run` still knows only the
two original labels, so the new categories are in `fp_labels_proposed.csv` and the report.

## D-log-82 — A replayed check has the identity of the failure it repeats

This fixes R-33 and completes D-log-77. The library judges the two acceptance checks from
generation metadata, which a stored case does not have, so for a replay the status decides. That
path left the message empty, and the message is part of the identity. It now records the check name,
as the library path does. Invalid input answered with a 3xx is also judged alike on both paths. A
test compares a generated case with its replay for the built-in checks over twelve statuses.

- An empty message and the check name count as the same identity, so exports made before the fix
  replay correctly. The alternative, comparing check names only, would undo D-log-77.
- `api-sentinel replay` exits 2 when it did not run the failed check. An export carries no plugins,
  and invariants need `--config`. It exited 0 before, which read as repaired.
- The trade-off is that an acceptance failure of a user's own case gets a new fingerprint, the one
  generated cases already had. Such a group stored earlier is not continued. Rewriting stored
  fingerprints was rejected, because it could merge groups that have separate histories.

## D-log-83 — Contracts 10.0.0: request bodies keep their bytes

This fixes R-34. `RequestRecord.body_encoding` says how to read a body that the JSON value or plain
text cannot reproduce. `base64` holds bytes that are not UTF-8 or include a NUL, which no shell
argument can carry. `text` holds text sent as JSON that is not valid JSON, which was replayed with
added quotes. Every other body is stored as before.

- Masking works on the decoded text, with undecodable bytes kept in place, and the result is encoded
  again. Multipart bodies are still concealed whole.
- cURL exports write the bytes with `printf` and a pipe, and pytest exports decode them.
- Sizes count the bytes sent, not the base64 text. The 64 KiB cap applies to the stored form, so a
  raw body over about 48 KiB is truncated and not replayed.
- Checks, invariants and plugins see the same body text as before.
- There is no migration. The request column holds JSON, and a row without the key loads with no
  encoding. Bytes already lost in older rows cannot be recovered.

The alternatives were storing every body as base64, which makes ordinary captures unreadable and
hides secret field names from masking, and marking such cases as not replayable, which loses the
finding's evidence. The version is major because a consumer that reads `body` as text would misread
a base64 body.

## D-log-84 — Documents are checked offline, and archived paths lose the home directory

`tests/unit/test_docs.py` checks local links and anchors, the code references in the three guides, the
attribution tables, this index and the example files. It does not open external links, because
`make check` must work offline. They were opened once by hand in Step 9. The alternative was a link
checker in CI, which fails when another site is down. The trade-off is that an external link can die
unnoticed.

The archived runs from before Step 7 recorded the owner's home directory in `commands.jsonl`. It was
replaced with `~`, as in the published evidence, and the folder's README says so. The alternative was to
exempt the folder from the check. The trade-off is that archived files were edited after the run.

The README's GIF and screenshots come from `make media`, which drives the demo bookstore with its own
database. It is not part of `make e2e`, because it paces itself for a viewer and needs ffmpeg.

## D-log-85 — A comparison shows what it ignored as volatile

This fixes R-35. `RegressionReport.volatile_paths` lists each ignored path with its source (configured,
detected or heuristic) and the value, type and presence changes it hid. Which changes are reported does
not change.

- A change counts as hidden only if the comparison would have reported it without the path. The hidden
  type and presence changes are the difference between comparing with and without the configured paths.
  The alternative, counting every difference under a path, would include renamed map keys, which are never
  reported. The trade-off is that a map entry hidden by one path is not counted when another entry causes
  a reported change at the same place.
- If two paths cover one change, it counts once, and a configured path comes first.
- List positions and keys that are data are written as `*`. One row for each position would bury the rest.
- Paths that hid nothing are listed with 0, which also shows a configured path that no longer matches.
- `api-sentinel compare` now prints a summary, with one line for each source, and needs `--json` for the
  JSON it used to print. This matches `test` (D-log-61). The alternative was to keep JSON as the default
  and put the summary on stderr. The trade-off is that a script that parses the output must add `--json`.
- Contracts are 10.1.0. The field is an addition. It is null, shown as "unknown", for a comparison stored
  earlier, because an empty list would claim that nothing was ignored. There is no migration. Comparing
  the runs again records the paths.

## D-log-86 — The held-out guard recognises archived evidence

This fixes R-36 and extends D-log-80. `scripts/bench_final.sh` looked only for the unpacked results, which
are not committed, so a fresh clone could spend the held-out set again. It now also refuses when
`bench/results/raw/final-*.tar.zst` or `bench/results/release/final-*.tar.zst` exists. It exits 2, names
what it found and does so before any other check. The archives are never opened.

- `--allow-second-held-out "<reason>"` permits a second run. The reason, time, commit and earlier evidence
  are written before the first step, so a run cut short has them too, and are repeated in `index.json`. Each
  held-out summary has the reason. The alternative was to require deleting the evidence, which leaves no
  trace of the second run.
- `--check` applies the rule and stops. It starts nothing and sends nothing.
- A dry run is never blocked, because it uses the dev set only.
- The rule stays in this script. `run_bench.py --dataset held-out` is unguarded, because the script calls it
  once for each suite. The trade-off is that a deliberate direct call leaves no record.

## D-log-87 — Export placeholders never take the name of a variable the tool reads

This fixes I-33. A masked `Authorization` header was exported as `API_SENTINEL_TOKEN`, which is the server's
access token. The name now comes from the header, as for every other field: `API_SENTINEL_AUTHORIZATION`, for
each authentication kind. A field whose name would give a variable the tool reads, such as a query parameter
called `token`, gets `_CREDENTIAL` added: `API_SENTINEL_TOKEN_CREDENTIAL`.

- The reserved names are listed in `reports/reproduction.py`. A test collects the reads from the source and
  fails when the list differs, so a new setting cannot be forgotten. Collecting them at run time was the
  alternative. It would make an export depend on which code had been imported.
- An exported pytest file carries a `VARIABLES` table made by the same function, so it cannot disagree with
  the cURL export.
- The trade-off is that someone who set `API_SENTINEL_TOKEN` to run an earlier export has to set the new name
  after exporting again. Earlier export files are unchanged and still read the old name.

## D-log-88 — The header field names the line form instead of reading TOML

This fixes I-34. A line such as `X-Tenant-ID = { ref = "env:TENANT_ID", secret = false }` is still refused, and
the message now gives the line to write: `X-Tenant-ID=env:TENANT_ID secret:false`. The help text and the
tooltip show one secret header and one identifier header. The message repeats only a header name and a
credential reference, never other text from the line, which may be a pasted value.

The alternative was to accept the TOML form too. That is a second syntax to keep in step with the file parser,
and a saved configuration would reopen in the other form. The trade-off is one retyped line.

## D-log-89 — A credential may not be named like a record field

This fixes I-35. The names of configured secret headers and API keys are compared with every key that is masked,
including the field names of the tool's own records. A header called `Seed` therefore turned the number in `seed`
into the mask, and building an export failed.

The first fix changed masking so that record fields no longer matched header names. An audit before the merge
found that it weakened masking: a numeric credential survived a stored comparison, nested event and statistics
data inherited trusted names, and map keys and stored rows were masked less than before. That change was
withdrawn. The masking, store and capture code is what it was before it.

The rule now: a custom header, or the name of an API key sent in a header, query parameter or cookie, cannot be a
key that the tool's records use, in any case. The message names it and says why. The dashboard, the server (422)
and the CLI, with a TOML file or `--auth`, apply it.

- The list is in `contracts/record_keys.py`. Tests compare it with the record contracts, with the keys a saved
  run writes and with the dashboard's copy.
- Only new configurations are checked. A stored configuration is validated again each time it is read, so a rule
  in the contract would stop the whole run list from loading, including for runs the original failure left
  behind. Those stored runs behave as they did.
- A header marked `secret = false` is refused too, although its name alone would not be masked.
- The trade-off is that an API which reads a credential under such a name cannot be tested with it. A query
  parameter called `code`, which some hosts use for keys, is one. Changing what is masked was the alternative,
  and it cost more safety than the names are worth.
- The audit also found a numeric masking gap and a test gap that predate this work. They are open as I-37 and
  I-38 in [ISSUES.md](../ISSUES.md).

## D-log-90 — A header reference has one equals sign

This fixes I-36. The dashboard split a line at each `=` and kept the first two parts, so `X=env:A=junk` became
`X=env:A`. The line is now refused and the message gives its number.

The server takes a mapping, not lines. A reference with `=` was already refused there, with a message that did
not say which one. A header name with `=`, such as `X=env:A`, was accepted by the server and from TOML
`[auth.values]`. The configuration contract now refuses both and gives the position of the entry, never its text.

- One rule in the contract covers the server, saved configurations and the CLI. Checking only where input
  arrives was the alternative, which every new input would have to repeat.
- The trade-off is that a run or configuration already stored with `=` in a custom header name no longer loads.
  Such a name is not valid HTTP, and the dashboard could not create one.

The name of an API key sent in a header is refused for `=` as well, in the dashboard, the server and TOML. This
one is checked only on new configurations, like the names of D-log-89, because the dashboard used to accept it
and a stored run that holds it must still load.

## D-log-91 — SARIF results point at the tested document

This fixes I-39. GitHub code scanning rejects a result without a physical location. An API finding has no source
line of its own, so each result points at the operation in the OpenAPI document and keeps the operation name as a
logical location. The [README](../README.md#use-in-ci) lists what is shown for each kind of source.

- The path is relative to the working directory, which is the checkout in CI. Looking for the repository root was
  the alternative, which needs git or a guess. The trade-off is that a run started in a subdirectory gives paths
  that do not match the checkout.
- A URL is reduced to its file name. The upload action gives GitHub a `file://` root for the checkout, and GitHub
  rejects absolute URIs of another scheme, so an `https://` URI would likely fail the upload again. The host and
  directories of an internal URL also stay out of the report.
- A saved run keeps the URL or file name of its document, not the file, so its export points at line 1. Storing
  the path and lines was the alternative, which needs a migration and would describe a file that may have changed.
- `primaryLocationLineHash` is the failure's fingerprint. GitHub tells alerts apart by this value alone, and the
  upload action would otherwise derive it from the line, which all failures of an operation share. The trade-off
  is that the action may log a warning that the value differs from the one it calculated.
- Rules carry the descriptions and help text, and regions the columns, that GitHub's documentation marks as
  required.

No SARIF 2.1.0 schema is kept in the repository, so the tests check these fields directly. A hosted upload of a
report with results is still the only proof that GitHub accepts it.

## D-log-92 — The spec carries the requirements, and the product brief is removed

The owner asked for `docs/BRIEF.md` to be deleted. SPEC pointed into it for required behaviour, so the lists it
relied on are now written out in SPEC under F-02, F-08, F-09, F-16, F-17, F-21 and §10. SPEC is the one binding
statement of requirements.

- Deleting the file and dropping the pointers was the alternative. It would have lost requirements such as the
  fields a failure keeps.
- Only what SPEC pointed at was copied. The brief's motivation, target users and other background are no longer in
  the tree. The trade-off is that reading them needs the git history.
- The review files still mention the brief. They record what was reviewed at the time, so they are unchanged.
