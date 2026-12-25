# Learning guide

This guide explains the ideas behind API Sentinel from first principles, then shows where each one lives
in the code. It assumes that you can read Python and have used a web API. The structure of the system is
in [ARCHITECTURE.md](ARCHITECTURE.md).

Code references look like `engine/orchestrator.py:run`. Paths are relative to `src/api_sentinel/`
unless they start with another top-level folder.

- [Part 1: the ideas](#part-1-the-ideas)
- [Part 2: a reading order](#part-2-a-reading-order)
- [Part 3: what `api-sentinel test` does](#part-3-what-api-sentinel-test-does)

## Part 1: the ideas

### 1. HTTP and REST

HTTP is a request and response protocol. A request has a **method**, a **URL**, **headers** and sometimes
a **body**. A response has a **status code**, headers and sometimes a body.

```http
POST /books HTTP/1.1
Content-Type: application/json

{"title": "A Map of Salt", "author": "Mira Patel", "price_cents": 1750}
```

The first digit of the status gives its class: 2xx succeeded, 3xx redirects, 4xx means the client's
request was wrong, and 5xx means the server failed.

Two properties of methods matter for testing:

- A **safe** method, such as GET, should not change anything.
- An **idempotent** method, such as PUT or DELETE, has the same effect when it is sent twice.

REST models an API as resources with addresses. `/books` is a collection and `/books/7` is one member.
You create with POST, read with GET, change with PATCH or PUT and remove with DELETE.

**Here:** the safe methods are listed once, as `SAFE` in `contracts/config.py`. Production targets and
performance mode use only those. `security/fetch.py:exchange` sends one request over a socket, so it is a
good place to see what HTTP really looks like.

### 2. OpenAPI

An OpenAPI document describes an API in YAML or JSON: its paths, methods, parameters, request bodies,
responses and authentication. A machine can read it.

```yaml
paths:
  /books/{book_id}:
    get:
      operationId: getBook
      responses:
        '200':
          content:
            application/json:
              schema: {$ref: '#/components/schemas/Book'}
        '404': {description: No such book}
```

`$ref` points to a definition elsewhere, so that a schema is written once. An *operation* is one method on
one path.

**Here:** `spec/validate.py:load` reads a document and `spec/registry.py:index` turns it into operations.
References are a security problem as well as a convenience. `$ref: /etc/passwd` or a URL inside your
network would make a naive tool read it. `spec/safe_refs.py:bundle` prevents that.

### 3. JSON Schema

JSON Schema describes the shape of JSON data. OpenAPI uses it for bodies and parameters.

```json
{
  "type": "object",
  "required": ["title", "price_cents"],
  "properties": {
    "title": {"type": "string", "minLength": 1},
    "price_cents": {"type": "integer", "minimum": 0}
  }
}
```

A schema has two uses. It can **validate** a value, and it can **generate** values that fit it, or
deliberately do not. A schema has surprises too. JSON Schema accepts `480.0` as an integer, and an API
that refuses it disagrees with its own document. The benchmark found exactly that.

**Here:** `engine/checks.py:violations` reads validation errors and names the place and the keyword that
failed, for example `/items/0/isbn (required)`.

### 4. API contracts

The document is a promise between the server and its clients. A **contract violation** is a response that
breaks the promise: an undocumented status, a missing field or a wrong media type.

A violation does not say who is wrong. Perhaps the code is wrong, or perhaps the document is out of date.
Both deserve attention, because a client written from the document will break either way. Some findings
prove less. A 500 is almost certainly a bug, even if the document lists it. A document that says nothing
about a case cannot be violated.

**Here:** `analysis/classify.py:classify` keeps those situations apart. Compare
`confirmed_contract_violation`, `potential_implementation_defect` and `spec_ambiguity` in `RULES`.

### 5. Property-based testing and shrinking

An ordinary test checks one example: create this book, expect 201. A **property-based** test states a rule
that should hold for all inputs, and a library looks for a counterexample.

```python
from hypothesis import given, strategies as st

@given(st.lists(st.integers()))
def test_reversing_twice_changes_nothing(items):
    assert list(reversed(list(reversed(items)))) == items
```

For an API, the rule is "every valid request gets a documented response that matches its schema".
Hypothesis supplies the engine, and Schemathesis turns an OpenAPI operation into a Hypothesis strategy.

A random counterexample is often large. **Shrinking** simplifies it while the test still fails. A 40-field
body becomes one field with one bad value, which is much easier to understand. Shrinking has a trap: the
smaller input might fail for a *different* reason.

The generator is random, so a **seed** makes it repeatable. The same seed, versions and specification give
the same inputs. The target can still behave differently, because it has its own state.

**Here:** `engine/phases/generate.py:property_cases` is the whole idea in one function. `identity`, in
the same file, stops shrinking from wandering to another defect.

### 6. Boundary and negative testing

Bugs gather at edges. If a quantity must be 1 to 5, the interesting values are 0, 1, 5 and 6.
**Boundary** testing chooses such values deliberately instead of waiting for chance.

**Negative** testing sends input that the schema forbids and expects a refusal. An API that answers 200 to
a negative quantity has a validation bug. The refusal must also be clean: 400 or 422, not 500.

It is harder than it sounds to know that an input is wrong. If a test breaks the API key header, and the
tool then writes the correct key over it, the request is valid again. A 200 is now the right answer.

**Here:** `engine/phases/generate.py:boundary` uses the Schemathesis coverage phase and adds a few string
values. `engine/transport.py:credentials_repaired` handles the case above.

### 7. State machines and stateful testing

Some bugs need several requests. "A deleted book can still be read" cannot be seen in any single one.

A **state machine** has states and allowed transitions. Here the transitions are API calls, and data flows
between them: POST returns an ID, and GET, PATCH and DELETE use it. OpenAPI **links** declare this flow.
Schemathesis can also infer it from the paths.

Testing with state brings a responsibility. The tool creates and deletes real rows, so it must know which
rows are its own. "The POST returned 201 with ID 7" is not proof. An endpoint that updates an existing row
can return the same thing.

**Here:** `engine/phases/stateful.py:Sequence` runs one sequence. Read `Sequence.mark` and `appeared`
together. They add a random value to a create and then look for exactly one new row that shows it.

### 8. Regression testing

A regression is something that worked before and does not work now. The basic method is to record what the
old version did, send the same requests to the new version, and compare.

The difficulty is noise. Timestamps, generated IDs and tokens differ on every call. Comparing bodies
literally reports a change every time, and people stop reading the report. Ignoring too much hides real
changes. In the benchmark, a literal comparison flagged all 25 unchanged health responses, because each
one contains a fresh UUID. The normalized comparison flagged none.

**Here:** `analysis/regression.py:volatile_paths` decides what is noise, and says why. A volatile field may
change its value, but a change of type is still reported.

### 9. Breaking API changes

A change is breaking if a client that worked before can now fail. The direction of the data decides:

| Change | In a request | In a response |
| --- | --- | --- |
| Remove an allowed value | Breaking: clients may still send it | Usually safe |
| Add an allowed value | Safe | May break a client that does not expect it |
| Make a field required | Breaking: clients may leave it out | Safe |
| Make a field optional | Safe | Breaking: clients may rely on it |

The document can show a breaking change before any code runs, so this check is cheap and belongs in CI.

**Here:** oasdiff finds the changes. `diff/explain.py:direction` and `explain` turn each one into a sentence
about who is affected.

### 10. Deduplicating failures

A tool that sends 1,000 requests can find one bug 300 times. A person needs one entry with a count.

The usual method is a **fingerprint**: remove everything that varies between two cases of the same bug, and
hash the rest. If you remove too little, one bug becomes many groups. If you remove too much, two bugs share
a group, and fixing one hides the other. Both happened in this project
([REVIEW.md](../REVIEW.md), R-11).

**Here:** `analysis/fingerprint.py:fingerprint` is short and worth reading in full. `normalize_message`
replaces numbers, UUIDs and quoted text, and `normalize_path` replaces list positions.

### 11. Measuring performance

An average hides slow requests. **Percentiles** do not: a p95 of 200 ms means that 95% of requests took
200 ms or less. High percentiles need many samples, so a p99 from 20 requests is meaningless.

To say that one version is slower than another, two questions matter. Is the difference large enough to
care about, and could it be chance? Latency is not normally distributed, so the **Mann-Whitney U test** fits
better than a t-test. It compares ranks, so one very slow request has limited influence.

This is **not load testing**. A load test asks how a system behaves under many users, and finds the point
where it breaks. That needs tools such as k6, and an environment where breaking things is acceptable. API
Sentinel sends at most 200 requests per second with at most 32 in flight, and asks only whether an operation
is slower than a limit or than before.

**Here:** `analysis/perf_stats.py:summarize` calculates percentiles, and reports a p99 only from 100 samples.
`analysis/regression.py:mann_whitney` is the statistical test.

### 12. Backend architecture

Three ideas explain most of the server.

- **Layers.** A route translates HTTP, a service carries out a use case, and a repository talks to the
  database. Each can be tested without the one above it.
- **A separate process for long work.** A run can take minutes. In the web process it would compete with
  requests, and a crash would take the server down. A worker process can be cancelled or killed safely.
- **Events instead of polling.** The browser needs progress. **Server-sent events** are a long HTTP response
  that the server keeps writing to. Every event has a number, so a client that reconnects can ask for what it
  missed.

**Here:** follow `server/routes/live.py`, then `server/services.py:Services`, then
`store/repo.py:Repository`. `server/runs.py:Supervisor` owns the processes, and `server/sse.py:stream` sends
the events.

### 13. SQLite and migrations

SQLite is a database in a file, inside your process. It suits a local tool: nothing to install and one file
to copy. Its main limit is one writer at a time. **WAL mode** lets readers continue while someone writes, so
the rule that remains is to keep write transactions short.

A schema changes over time, and users already have data. A **migration** is a small program that moves a
database from one version to the next. Alembic runs the missing ones in order.

**Here:** `store/database.py:database` sets WAL, foreign keys and the busy timeout. The six migrations are in
`store/migrations/versions/`. `store/repo.py:Repository.finish_run` shows how to calculate before taking the
write lock.

### 14. CI/CD

Continuous integration runs the checks on every push, on a clean machine. A command-line tool takes part
through its **exit code**: zero passes and anything else fails the job. So the meaning of each code matters. A
tool that exits 0 because the server was down is worse than no tool, because it says "safe" without looking.

**Here:** `cli/output.py:exit_code` makes the decision. `.github/actions/api-sentinel/action.yml` wraps the
CLI as a composite action. `.github/workflows/sentinel-demo.yml` runs it against a correct demo API, where it
must pass, and against a defective one, where it must fail. Testing the failure is what shows that the gate
works.

## Part 2: a reading order

Read these files in order. Each needs only the ones before it.

| Step | File | What to look for |
| --- | --- | --- |
| 1 | `contracts/config.py` | `RunConfig` is everything a run needs. `RunConfig.safety` holds the production rules. |
| 2 | `contracts/results.py` | `CaseRecord`, `Failure` and `Report` are the nouns used everywhere. |
| 3 | `spec/safe_refs.py` | How `$ref` is confined. |
| 4 | `spec/registry.py` | How a document becomes a list of operations. |
| 5 | `security/targets.py` | Why the address is resolved once and pinned. |
| 6 | `security/fetch.py` | One HTTP exchange with every limit applied. |
| 7 | `engine/budget.py` | A token bucket, cancellation and deadlines in one small class. |
| 8 | `engine/phases/generate.py` | Property-based testing and shrinking. |
| 9 | `engine/checks.py` | What makes a response wrong. |
| 10 | `engine/transport.py` | Where steps 5 to 9 meet. |
| 11 | `engine/orchestrator.py` | The run loop, reproduction and replay. |
| 12 | `analysis/classify.py`, `analysis/fingerprint.py`, `analysis/grouping.py` | From a failed check to a grouped failure. |
| 13 | `analysis/regression.py` | Comparison, volatile fields and the latency test. |
| 14 | `engine/phases/stateful.py` | The hardest file. Start at `Sequence.call`. |
| 15 | `security/redact.py` | How secrets are found, including escaped ones. |
| 16 | `cli/main.py`, `cli/execution.py`, `cli/output.py` | One command from start to exit code. |
| 17 | `store/models.py`, `store/repo.py` | The tables and every query. |
| 18 | `worker.py`, `server/runs.py`, `server/sse.py` | The same run in another process. |
| 19 | `web/src/App.tsx`, `web/src/api/events.ts`, `web/src/views/LiveRun.tsx` | The live view. |

After steps 8 to 10, read `tests/unit/engine/test_generation.py` and `tests/integration/engine/test_run.py`.
They show the engine against small local servers. [`tests/README.md`](../tests/README.md) maps every
requirement to its test.

## Part 3: what `api-sentinel test` does

Take this command, with the demo bookstore running on port 8081:

```sh
api-sentinel test demo/specs/v1.yaml --base-url http://127.0.0.1:8081 \
  --config examples/demo.toml --seed 42 --max-examples 20 \
  --strategies positive,negative,boundary,stateful --report-dir reports/defective
```

**Prepare**

1. The `api-sentinel` script calls the Typer application in `cli/main.py`. Typer parses the options and calls
   `cli/main.py:test`.
2. `cli/configuration.py:read_config` reads the TOML file. `cli/configuration.py:config_for` merges flags,
   environment variables and the file, applies the loopback defaults, and builds a validated
   `contracts/config.py:RunConfig`.
3. `cli/main.py:execute` loads the document with `spec/validate.py:load`, which bundles references through
   `spec/safe_refs.py:bundle` and validates the result.
4. `analysis/preflight.py:assess` compares the configuration with the document. It prints a warning for each
   method or credential that will limit the run, before anything is sent.
5. `cli/execution.py:Sink` is created to hold the results in memory. With `--save` it writes through
   `store/repo.py:Repository` instead.

**Run**

6. `cli/execution.py:run_in_process` calls `cli/execution.py:SharedEngine.run`, which calls
   `engine/orchestrator.py:run`.
7. `engine/auth.py:Credentials` reads `BOOK_KEY` and `BOOK_BEARER` from the environment.
   `security/redact.py:credential_scope` makes their values known to the redactor for the rest of the run.
8. `engine/orchestrator.py:_execute` validates the document again, builds the operation index with
   `spec/registry.py:index`, and calls `security/targets.py:authorize`, which resolves and pins the address.
9. `engine/orchestrator.py:Execution.execute` plans the phases. The configuration has credentials, so the
   `examples` phase runs one anonymous probe for each secured operation, although the command did not ask for
   examples.
10. For each operation in a fuzzing phase, `engine/phases/generate.py:generate` draws cases and passes each to
    `engine/orchestrator.py:Execution.send`.
11. `engine/transport.py:Transport.send` applies credentials, waits for `engine/budget.py:Budget.acquire`,
    sends through `security/fetch.py:exchange`, and judges the answer with `engine/checks.py:check`. It returns
    a masked `CaseRecord`.
12. The `deletes` pass sends generated deletes. Then `engine/phases/stateful.py:stateful` runs linked
    sequences and cleans up after each.

**Handle a failure**

13. When a check fails, Hypothesis shrinks the case, and `engine/orchestrator.py:Execution.capture` receives
    the first and the smallest version.
14. `engine/orchestrator.py:Execution.reproduce` sends it three more times.
15. `cli/execution.py:Capture.findings` calls `analysis/classify.py:classify`, then
    `analysis/grouping.py:failure_record`, which computes the fingerprint and the reproducibility label.

**Report**

16. Back in `cli/execution.py:run_in_process`, failures are grouped by fingerprint, and
    `analysis/coverage.py:summarize` and `analysis/perf_stats.py:summarize` calculate the totals.
17. `cli/output.py:write_reports` writes `run.json` through `reports/render.py:report_export`, and
    `run.corpus.json` with the cases that `analysis/regression.py:corpus` chose for later comparison.
18. `cli/output.py:summary` prints the short result.
19. `cli/output.py:exit_code` returns 1 for the defective bookstore, because it found contract violations.

The dashboard takes the same path from step 6. The request goes to `server/runs.py:Supervisor.submit`, which
starts `worker.py:main` in a new process. That calls the same `engine/orchestrator.py:run` with a sink that
writes to SQLite.

To see the path yourself, run the command with `--max-examples 2` and put a breakpoint in
`engine/transport.py:Transport.send`. Every request in the run passes through it.
