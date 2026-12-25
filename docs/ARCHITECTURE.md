# Architecture

API Sentinel is a modular monolith: one Python package, one FastAPI server and one React app. The
command line and the server's worker processes run the same engine. This document describes the code
as it is. The reasons behind it are in [DESIGN_DECISIONS.md](DESIGN_DECISIONS.md).

Code references look like `engine/orchestrator.py:run`. Paths are relative to `src/api_sentinel/`
unless they start with another top-level folder, such as `web/` or `tests/`.

## Overview

```mermaid
flowchart TB
    subgraph entry[Entry points]
        CLI["CLI<br/>cli/main.py"]
        SPA["Dashboard<br/>web/src"]
    end

    subgraph server[Server process]
        API["FastAPI routes<br/>server/app.py, server/routes/live.py"]
        SSE["Event stream<br/>server/sse.py"]
        SUP["Supervisor<br/>server/runs.py"]
    end

    WORKER["Worker process<br/>worker.py"]

    subgraph core[Shared engine]
        SPEC["Ingestion<br/>spec/, security/"]
        ORCH["Orchestrator<br/>engine/orchestrator.py"]
        PHASES["Phases<br/>engine/phases/"]
        TRANS["Transport<br/>engine/transport.py"]
    end

    LIB["Schemathesis and Hypothesis"]
    OAS["oasdiff binary"]
    ANALYSIS["Classification, grouping,<br/>coverage, regression<br/>analysis/"]
    DIFF["Spec diff<br/>diff/"]
    STORE[("SQLite<br/>store/")]
    REPORTS["Reports<br/>reports/"]
    TARGET["Target API"]

    SPA -->|HTTP| API
    SPA -->|fetch stream| SSE
    API --> SUP
    SUP -->|"spawns, one per run"| WORKER
    CLI -->|in process| ORCH
    WORKER --> ORCH
    SPEC --> ORCH
    ORCH --> PHASES
    PHASES -->|generate and shrink| LIB
    PHASES --> TRANS
    TRANS -->|pinned address, rate limited| TARGET
    ORCH -->|cases and failures| ANALYSIS
    ANALYSIS --> STORE
    ANALYSIS --> REPORTS
    STORE --> SSE
    STORE --> REPORTS
    API --> DIFF
    CLI --> DIFF
    DIFF --> OAS
```

One run flows through these stages:

1. The specification is loaded, its references are confined, and its operations are indexed.
2. The configuration is validated and the target's address is resolved once and pinned.
3. The orchestrator runs each enabled phase. A phase asks Schemathesis for inputs.
4. Every test request goes through one transport, which applies credentials, limits and the checks that fit the
   response, and returns a redacted `CaseRecord`.
5. Failed checks from the positive and negative phases are shrunk. Eligible failures are sent up to three more
   times, as far as the budget allows. All are classified and grouped.
6. A sink receives cases, failures and events. It keeps them in memory for the CLI, or in SQLite.
7. Reports, coverage and the exit code are computed from what the sink holds.

## Packages

| Package | Responsibility |
| --- | --- |
| `contracts/` | Pydantic models shared by every layer: configuration, results and API bodies. Unknown fields are refused. |
| `spec/` | Safe reference bundling, validation and the operation index. |
| `security/` | Target policy, address pinning, the HTTP exchange, redaction and the credential length rule. |
| `engine/` | The run loop, phases, transport, checks, budget, authentication, invariants and plugins. |
| `analysis/` | Classification, fingerprints, grouping, coverage, regression, performance statistics and preflight warnings. |
| `diff/` | The oasdiff subprocess, a normalized change model, explanations and the CI policy. |
| `store/` | SQLAlchemy models, Alembic migrations, the repository, retention and run ownership. |
| `reports/` | Eight report formats, and cURL, pytest and JSON exports of single failures. |
| `server/` | Routes, services, worker supervision, SSE and access control. |
| `cli/` | Commands, configuration precedence, the in-memory sink, output and exit codes. |

All SQLAlchemy models, queries and migrations are in `store/`. The server also catches SQLAlchemy's
`OperationalError`, to handle a busy database. Routes in `server/routes/live.py` stay thin and call
`server/services.py` or the repository.

## Specification ingestion and safe references

Ingestion has three stages. `spec/validate.py:load` does the first two and returns the validated document. It
accepts a path, uploaded bytes, pasted text or a URL. The engine and the store then call the third.

1. **Bundle.** `spec/safe_refs.py:bundle` reads the document and every file it references, and
   rewrites each `$ref` to a fragment inside one document. Extra files go under `x-sentinel-files`.
   Files must resolve inside the specification's own directory after symlinks are followed. Remote
   references are blocked unless their host is allowed explicitly. The limits are 5 MiB in total,
   500 distinct references and a depth of 50. YAML aliases, `$dynamicRef`, `$recursiveRef`, `$id` and
   `externalValue` are refused.
2. **Validate.** `spec/validate.py:checked` accepts Swagger 2.0 and OpenAPI 3.0 and 3.1, and calls
   `openapi-spec-validator`. Errors are reported as a JSON pointer and a keyword.
3. **Index.** `spec/registry.py:index` builds one `Operation` for each method and path, with its
   parameters, responses, security and links. It flags constructs that cannot be fully checked, such
   as XML bodies, unknown string formats, callbacks and webhooks.

Because every reference is local after bundling, no library ever opens a file or a URL named by a
specification. `servers` entries are never used as a target. What is supported per version is
measured in [COMPATIBILITY.md](COMPATIBILITY.md).

## The engine

`engine/orchestrator.py:run` resolves credentials and opens a redaction scope. `_execute` loads the
stored document again as untrusted data, indexes it, authorizes the target and builds the transport.
`Execution.execute` then runs the phases in this order:

| Phase | Input source |
| --- | --- |
| `examples` | Examples in the specification, plus anonymous probes. |
| `positive` | Schema-valid cases from Schemathesis, with shrinking. |
| `negative` | Schema-invalid cases from Schemathesis, with shrinking. |
| `boundary` | Schemathesis coverage cases, plus extra string values. |
| `user` | Cases from the user's YAML file, including any `DELETE`. |
| `deletes` | The fuzzing strategies again, for `DELETE` operations only. |
| `stateful` | Linked sequences, or one confirmed create-read-update-delete scenario. |
| `performance` | Concurrent requests to safe methods. |

An anonymous probe checks that a secured operation refuses a request without credentials. It is planned when
credentials are configured, the authentication check is on, the operation always requires security and the selection
includes it. It runs even if the `examples` strategy is off. A run that only measures performance probes safe methods
only. The target's allowed methods and the budget still apply.

Generated deletes run after the other fuzzing phases, so they cannot remove rows that those cases read. Each keeps the
phase name of the strategy that produced it. These deletes are not checked for ownership. They can remove any record
whose identifier they hit.

`engine/phases/generate.py:property_cases` wraps a strategy in a Hypothesis test with an explicit
seed, no example database and no deadline. Phases run one after another. Only performance mode and
corpus replay send requests concurrently.

### Budget and cancellation

`engine/budget.py:Budget` holds every limit: total requests, run time, and a token bucket with
capacity one for the request rate. `Budget.acquire` is called for every request, including OAuth
token requests. `Budget.poll` checks for cancellation and time between requests. A stop raises
`StopRun`, which derives from `BaseException` so that Hypothesis does not treat it as a failing
example and try to shrink it. The stateful phase reserves requests and time for its own cleanup.

### Transport

`engine/transport.py:Transport.send` sends every test request. OAuth token requests are separate: `engine/auth.py`
sends them through the same exchange and budget.

- It refuses operations outside the selection or the target's allowed methods.
- It removes headers that control HTTP framing.
- It applies credentials, unless the request is an anonymous probe.
- It asks the budget for permission, then calls `security/fetch.py:exchange`.
- After a 401 with an OAuth token, it can refresh the token and send once more.
- It runs the applicable checks of `engine/checks.py:check` on the final response, then masks and bounds the request
  and response.

The result is a `CaseRecord` with one `CheckResult` for each check. A failed schema check has one for each distinct
normalized violation, up to 20. If the first connection ever attempted fails, the run stops with "target
unreachable".

### Checks

`engine/checks.py:check` calls Schemathesis's built-in checks one at a time and adds what they leave
out. Not every check applies to every response. A probe gets only the authentication check, a 429 or 503 with
`Retry-After` counts as an environment problem, and a body that was cut short is not compared with its schema.
`violations` names where the schema failed and which keyword failed, such as
`/items/0/isbn (required)`, using the library's own validator. The authentication check is done
here, because the library's version may send requests outside our limits. The project also corrects some verdicts on
accepted and refused input, for example when credentials repaired a broken request. User invariants are parsed by
`engine/invariants.py:parse`, which allows a short list of syntax nodes. `engine/invariants.py:evaluate` checks a
deadline of 25 ms between steps. Plugins given with `--plugin` are local Python files that the user trusts.

## Stateful testing and cleanup ownership

`engine/phases/stateful.py:stateful` subclasses the Schemathesis state machine. Schemathesis builds the machine from
OpenAPI links, both declared and inferred, and Hypothesis chooses the next step. This project sends the requests,
tracks what was created and cleans up. It also has one scripted create-read-update-delete scenario, whose order is
fixed.

The rules below apply to stateful sequences only. Generated deletes in the other phases and deletes in user cases are
not checked for ownership.

`engine/phases/stateful.py:Sequence` runs one ordered sequence. A generated `DELETE` is sent only if
the sequence owns that exact resource, or if a declared link names it. Otherwise it is refused and
counted.

Ownership after a `POST` depends on the kind of link:

- **Declared or user link.** The link is a statement about the API and is trusted, if every path
  parameter resolves.
- **Inferred link.** Proof is required. `Sequence.mark` puts a random value into plain text fields of
  the body. The collection is listed before and after the create. `appeared` accepts the resource
  only if exactly one new row has the identifier, that row shows the random value, and every earlier
  row is still listed.

If this proof fails, the sequence does not delete the record. Leftover test data can be removed later. Deleted user
data cannot be restored. One gap remains (D-log-73): a create that updates an existing record can pass the proof, if the
record was not in the first listing and was matched on something other than text.

A created record is tracked only if a link leads to a `DELETE` operation that the run may use. The run counts three
kinds of loose ends: `unidentified`, when the response has no usable identifier; `unconfirmed`, when the ownership
proof failed; and `unverified`, when a delete could not be read back.

`Sequence.cleanup` tries to delete tracked records when a sequence ends, also after cancellation.
`Sequence.confirm_removed` then reads the record, if the run may use a `GET` on the same path that needs nothing more
than the path. A 404 or 410 confirms the delete. A 2xx becomes a `stateful_inconsistency` finding. A killed process, an
unreachable target or a refused delete can still leave data behind.

## Minimization and replay

Hypothesis shrinks cases in the positive and negative phases. `property_cases` keeps the first
failing case and the final one. A smaller case counts only if it has the same identity as the first
failure (`engine/phases/generate.py:identity`): the check, the status class, the schema location and
the normalized message. `engine/capture.py:shrunk` also requires that it is strictly smaller.

`engine/orchestrator.py:Execution.reproduce` then sends the case up to three more times. A repeat counts if the same
violation fails again. Three repeats give `deterministic`, one or two give `flaky`, and none gives `not_reproduced`.
Fewer than three answers, for example because the budget ran out, give `not_attempted`. Performance requests,
environment problems and requests with a truncated body are not repeated.

Within a run, a complete measurement is reused for later failures that match it in operation, phase, exact status and
failed checks. A minimized case is always measured itself.

Replay rebuilds a case from its record with `engine/orchestrator.py:restore`. Generation metadata is not stored, so the
recorded checks say whether the input was meant to be invalid. `engine/capture.py:recorded_body` keeps bodies that JSON
or plain text cannot reproduce as exact text or base64. `engine/capture.py:bounded` then masks them and drops a body
over 64 KiB in its stored form. A masked body is not sent as the original bytes, and a dropped one cannot be replayed.
A step of a sequence is replayed with its whole sequence, and `Rebinder` in `engine/phases/stateful.py` replaces old
identifiers with fresh ones.

General sequence shrinking is not implemented. The scripted scenario has one special case. If its fourth step, the read
after the update, is inconsistent, it is run again without the first read. The shorter sequence is used only if its third
step, the same read, is inconsistent too.

## Classification and grouping

`analysis/classify.py:classify` maps a failed check and its evidence to a category, a classification
and an explanation. It is a set of ordered rules with no model or score. The classifications are:

| Classification | Meaning |
| --- | --- |
| `confirmed_contract_violation` | The response contradicts the specification. |
| `potential_implementation_defect` | Likely a defect, but the specification does not prove it, such as a 5xx. |
| `spec_ambiguity` | The specification does not say enough to judge. |
| `unsupported_validation` | The check depends on a construct that is not fully checked. |
| `environment` | A timeout, a lost connection or a temporary refusal. |

`analysis/fingerprint.py:fingerprint` hashes the operation, category, check, status class,
normalized schema path and normalized message. Numbers, quoted text, UUIDs, dates and email
addresses in messages become placeholders, and list positions become `*`. The hash is SHA-1, used as
a key and not for security.

`store/groups.py:save_grouped` finds or creates the group for a fingerprint inside a write
transaction. Groups belong to a project, so they span runs.

## Regression and volatile fields

`analysis/regression.py:compare` pairs requests from two runs by operation, step and the recorded request, which is
already masked. It reports new, resolved and persistent failures, status changes, behaviour changes and latency changes,
and counts the baseline requests it could not compare. A comparison of stored runs uses the cases that retention has
kept. A comparison of report files uses their `run.corpus.json`, which holds a selection of the cases.

A body is compared by shape first (`skeleton`), then by scalar value. `volatile_paths` finds values
that change by themselves:

- **configured**: the user listed the path, and it is ignored completely;
- **detected**: two replays of the baseline gave different values. This needs a comparison with replay;
- **heuristic**: the field name or value looks like a timestamp, a UUID, an identifier or a token.

A configured path hides changes of value, type and presence. Detected and heuristic paths hide changes of value only.
They are not looked for in negative, failed, truncated or missing responses, or in 5xx ones.

`RegressionReport.volatile_paths` lists each ignored path with its source and the value, type and presence changes it
hid. A change counts as hidden only if the comparison would have reported it without that path. List positions and keys
that are data are written as `*`, so one row covers a whole list. The JSON, Markdown and HTML reports and the
dashboard show the list. A comparison stored before the field existed has null there, shown as "unknown".

Keys that the response schema describes as data, such as
identifiers used as map keys, are compared as `*` (`analysis/response_keys.py:dynamic_keys`).

A latency change needs at least 20 matched and answered pairs for one operation, a median increase of 25% by default,
and a two-sided Mann-Whitney p-value below 0.01 (`mann_whitney`). The pairs of an operation can come from different
requests.

`analysis/regression.py:corpus` chooses what to keep for later replay: every failing case, and a seeded sample of
passing cases, 25 per operation by default. For replay it adds all steps of each chosen sequence, so there can be more.
Ownership reads and resets are left out.

## Specification diff

`diff/oasdiff_runner.py:run` writes both documents to a private temporary directory and runs the
pinned oasdiff. It checks that the version is 1.46.0, then runs `changelog` and `breaking`. External references and fetching are
off. oasdiff decides what changed and how severe it is.

`diff/model.py:normalize` maps each change to a contract and finds the old and new fragments.
`diff/explain.py:explain` says who is affected: a request change can break what clients send, and a
response change can break what they read. `diff/policy.py:fails` says whether a change reaches the chosen severity, and
the CLI turns that into exit code 1.

oasdiff gets both documents without further masking, because masking both sides could hide a change. The report is built
from masked copies. Stored versions were already masked by structure when they were imported, so a changed default value
of a secret field can be missing from a comparison in the dashboard.

## Persistence and retention

SQLite runs in WAL mode with foreign keys on and a 5 second busy timeout
(`store/database.py:database`). The default file is `~/.local/share/api-sentinel/sentinel.db`, and
`API_SENTINEL_DB` overrides it. Opening the repository applies the Alembic migrations.

- `store/models.py` defines the tables. Specifications are compressed.
- `store/types.py` redacts and validates values as they are bound to a statement.
- Database triggers in `store/migrations/guards_0001.py` and later revisions accept only references as
  credentials in stored configurations, also from clients that do not use this code.
- `store/capture.py:safe_case` masks each case and caps a stored body at 64 KiB.

`Repository.finish_run` computes the summary in a read transaction, then takes the write lock and
checks that nothing changed. This usually keeps the write transaction short. If the run keeps changing, the last
attempt computes the summary under the write lock.

`store/retention.py:collect` applies one stored count to each project. The newest finished runs, 20 by default, stay in
full. Older
runs keep their summary, failures and replay corpus, and lose other cases, performance samples and
progress events.

## Workers and live events

`server/runs.py:Supervisor` starts one process for each run, `python -m api_sentinel.worker RUN_ID`.
One run is active at a time by default. Session credentials are passed on standard input, never on
the command line.

Cancellation sets a flag in the database, which the engine reads before each request. If the worker
is still running after 5 seconds it receives SIGTERM, and after 1 more second SIGKILL.

Each run records which process owns it (`store/owner.py`): a hash of the host, boot and PID
namespace, the PID and the process start time, plus a heartbeat. When a server starts, it ends runs that have lost their
process. On the same host and in the same namespace it checks the process itself. It cannot see a process in another
container, so it treats such a run as abandoned after five minutes without a heartbeat.

The worker writes numbered events to the database. `server/sse.py:stream` reads them in batches and
sends them as server-sent events. A client that reconnects sends `Last-Event-ID` and receives only
later events, so neither a page reload nor a server restart loses history.

## Command line

`cli/main.py` defines the commands with Typer. `cli/configuration.py:config_for` applies one order of
precedence where a setting has several sources: a flag, then an environment variable, then the TOML file, then the
default. Checks and selection come from the file only, and the production override from its flag only.

The CLI calls `cli/execution.py:run_in_process`, which runs the engine in the same process. `Sink`
keeps results in memory, or writes them through the repository with `--save`. A worker uses the same
`Sink` and `Capture` classes, so a finding is classified by the same code either way.

`cli/output.py:exit_code` decides the exit status of a finished `test` or `perf` run. Usage errors exit before it, and
other commands decide for themselves:

| Code | Meaning |
| --- | --- |
| 0 | No finding matched the `--fail-on` policies. |
| 1 | A finding matched. |
| 2 | Usage or configuration error. |
| 3 | The target was unreachable or stopped answering, or an operation never answered or was throttled completely. Also when nothing matched, but the `perf` policy is on and a threshold could not be evaluated. |
| 4 | Internal error. |

An outage is checked before the findings, because an incomplete run cannot vouch for the target. A threshold without
enough samples is checked after them.

## Web app

`web/src/App.tsx` defines the routes for eight sections: Projects, API Explorer, Test Runs, Failures,
Regressions, Spec Diff, Reports and Settings. `web/src/api/client.ts` is a typed client over
`web/src/api/schema.d.ts`, which `make gen-client` generates from the server's OpenAPI document.
`make check` fails when that file is out of date.

`web/src/api/events.ts:readEvents` reads the event stream with `fetch` instead of `EventSource`,
because `EventSource` cannot send the `Authorization` header.

In development, Vite serves the app and proxies `/api`. In the Docker image, FastAPI serves the built
files from the folder named by `API_SENTINEL_WEB_DIR` (`server/app.py:serve_web`).

## Security boundaries

| Boundary | Control | Code |
| --- | --- | --- |
| Tool to target | Named, timed authorization outside loopback. Method and operation allowlists. Hard limits. | `security/targets.py:authorize`, `contracts/config.py:RunConfig` |
| Production | GET, HEAD and OPTIONS only, at most 2 requests per second, and no negative, boundary, stateful or performance strategy, unless the run stores an explicit override. | `contracts/config.py:RunConfig.safety` |
| Network | One DNS lookup, then every socket connects to that address. Link-local, metadata, multicast and reserved addresses are blocked, and private ones need permission. No redirects or proxies. | `security/targets.py:Pins.pin`, `security/fetch.py:exchange` |
| Specification | Confined files, no remote references by default, size, count and depth limits. | `spec/safe_refs.py:bundle` |
| Credentials | Stored only as `env:` or `session:` references. The secrets they point to need at least 8 characters. | `contracts/config.py:AuthConfig`, `security/credentials.py:require_length` |
| Captured data | Masked by field name and by value, including common escaped spellings, before storage, events and export. | `security/redact.py:redact`, `security/spec_data.py:spec_data` |
| Browser to server | Loopback by default, and a token elsewhere. A write with an `Origin` header must come from the server's own address or the development server. | `server/app.py:create_app`, `server/app.py:trusted_origin` |
| Data to browser | Captured bodies are shown as text. HTML reports are autoescaped. | `web/src/components/dashboard.tsx`, `reports/render.py:report_export` |

Plugins are outside these boundaries. They are Python code that runs with the user's own permissions.
