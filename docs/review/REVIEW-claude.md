# Step 6 independent review (Claude Code)

Branch `step6/review`, revision a2fa1df, reviewed 2026-12-23/24. Nothing in the repository was
changed except this file. Reproductions used throwaway local APIs, disposable databases and
copies of the source outside the repository.

Each finding states its evidence:

- **Reproduced**: I ran it and saw the failure.
- **Read**: found by reading the code, not executed.

| ID | Severity | Area | Evidence |
|---|---|---|---|
| C-01 | High | Stored specs corrupted by redaction | Reproduced |
| C-02 | High | Target crash or timeouts mid-run exit 0 | Reproduced |
| C-03 | High | Grouping merges different causes and splits one cause | Reproduced |
| C-04 | High | Diff misses breaking enum changes on secret-like names | Reproduced |
| C-05 | Medium | Baseline comparison silently drops unmatched cases and timeouts | Reproduced |
| C-06 | Medium | Dynamic object keys fail the regression policy, with an all-zero summary | Reproduced |
| C-07 | Medium | Latency comparison is biased by corpus sampling | Reproduced (synthetic) |
| C-08 | Medium | Starting the server interrupts a live CLI run | Reproduced |
| C-09 | Medium | Finishing a large run locks out other writers | Reproduced; slot leak read |
| C-10 | Medium | HTML-escaped or lowercase-percent credentials survive redaction | Reproduced |
| C-11 | Medium | `unsupported_validation` is never produced | Read |
| C-12 | Medium | Compatibility matrix is claimed but absent | Read |
| C-13 | Medium | Discovery approaches spend very different budgets | Read from raw files |
| C-14 | Low | Cross-origin page can trigger cleanup on loopback | Reproduced |
| C-15 | Low | Two safety rules can be removed without a test failing | Reproduced |
| C-16 | Low | Committed benchmark evidence fails the project's own publication rule | Read |

## High

### C-01 Redaction rewrites parts of the stored specification
`src/api_sentinel/store/spec_data.py:46` (applied by `store/types.py:50,114`)

Any mapping key matching the secret-name pattern has its whole subtree masked. Only the containers
in `_DECLARATIONS` (line 8) are exempt, and `paths` and `components.responses` are not. A path
such as `/auth/token` or `/password-reset`, or a component response such as `TokenMissing`, loses
its operation ID, schemas and `$ref`s. Under `properties`, a field such as `token_type` has its
enum values replaced by the mask.

**Failure scenario**

- A spec with `/auth/token` imports without complaint. Running the saved version through the real
  worker ends in `error` with 0 cases. The CLI tests the same spec normally.
- A correct API returning a `token_type` allowed by its enum gets `response_schema_violation`,
  classified `confirmed_contract_violation`, in a worker run. The CLI reports 0 failures.

So the dashboard and the CLI disagree, and the dashboard reports false confirmed violations.

**Fix:** walk the document by OpenAPI structure. Mask only value-bearing fields (`example`,
`examples`, `default`), never paths, component names, `$ref`, `type`, `enum` or `const`. Known
credential values are already masked by `clean_text`. Add a test that a secret-named path, component
and enum give the same result through the CLI and the worker.

### C-02 A target that dies or hangs mid-run passes CI
`src/api_sentinel/cli/output.py:148-170`

Exit 3 needs every failure to be environmental **and** every case to have no response, 429 or 503.
One earlier success defeats that, and environment failures then match no policy.

**Failure scenario:** both runs used the default `--fail-on`.

- The API exited after 5 requests: 55 of 60 cases were `connection_error`, exit **0**.
- One of two operations always timed out: 30 of 60 cases were `timeout`, exit **0**, even with
  `--baseline` from a healthy run.

An input that crashes the server is the most serious thing this tool can find, and CI stays green.

**Fix:** return 3 when an operation has no answered case, or when the target stops answering after
having answered. Name the last request sent before the outage in the summary. Test both scenarios.

### C-03 Failure groups do not follow the cause
`src/api_sentinel/engine/checks.py:65-67`, `src/api_sentinel/analysis/fingerprint.py:24-34`

The only detail kept from a schema failure is the instance path. A missing required property is
reported against its parent, so the property name is lost. A dynamic object key is kept as is.

**Failure scenario**

- `GET /item` sometimes omits `name` and sometimes `isbn`. Both defects share one group, so fixing
  one leaves the group open and the second is hidden.
- `GET /map` returns objects keyed by UUID with one wrong value type. That one defect gave a new
  group per observation: 13 observations, 13 groups.

The F-10 acceptance test calls `fingerprint()` with hand-written paths, so it cannot see either.

**Fix:** record the JSON Schema path, the failing keyword and, for `required`, the missing property.
Normalize keys matched by `additionalProperties` or `patternProperties` to `*`. Drive the
acceptance test through `check()` with real responses.

### C-04 The spec diff misses breaking changes on secret-like property names
`src/api_sentinel/diff/oasdiff_runner.py:68`

Both sides pass through `spec_data` before oasdiff runs, so C-01 removes the difference.

**Failure scenario:** narrowing a request enum from `[a, b]` to `[a]` is reported `breaking` for a
property named `kind`. The same change on `token_type` reports **no changes**, so
`diff --fail-on breaking` passes.

**Fix:** as C-01. Alternatively diff the unmasked documents in the private temporary directory and
redact only the report.

## Medium

### C-05 Baseline comparison does not say what it failed to compare
`src/api_sentinel/analysis/regression.py:365-366` and `379-385`

Baseline cases with no matching request are skipped, as are pairs where either side has no
response. Neither is counted.

**Failure scenario:** `--baseline` without the same `--seed` generates different requests. With
seeds 1 and 2, 27 of 75 baseline corpus cases matched the second run's corpus. (The comparison uses
the full second run, so its exact match count may be higher.) The report gives no hint of the
missing coverage. In the C-02 timeout run it printed zero in every column.

**Fix:** add `unmatched` and `no_response` counts to `RegressionReport`, show them, and warn or fail
below a threshold. Default the seed to the baseline's seed. Treat answered-then-timeout as a change.

### C-06 Unchanged APIs fail the regression policy, and the summary does not say why
`src/api_sentinel/analysis/regression.py:402-406`, `src/api_sentinel/cli/output.py:165,215-218`

`field_diff` ignores volatile paths, including user-configured ones, for type and presence changes.
D-log-15 documents that, but SPEC F-12 says volatile paths are removed before comparison.

**Failure scenario:** the same healthy API was run twice (seeds 1 and 2). `/map` has UUID keys, so
18 `behaviour_changed` entries appeared and the run exited **1**. The CLI printed "0 newly failing,
0 resolved, 0 persistent, 0 status changes, 0 latency changes", because `behaviour_changed` is
missing from that line.

**Fix:** print the behaviour count. Honour configured volatile paths for presence and type, and
normalize dynamic keys as in C-03.

### C-07 Latency changes can come from sampling alone
`src/api_sentinel/analysis/regression.py:44-52`, `408-425`

A saved corpus keeps every failing case but at most 25 passing cases per operation. `--baseline`
compares that with every case in the new run, pooling all phases.

**Failure scenario:** in a synthetic test, both sides had 60 fast failures and 400 slower passes
from the same distributions. Archived corpus against full run gave a "significant" change (median
2.8 ms to 20.4 ms, p < 1e-15). Full against full gave none. This fails the `perf` policy.

**Fix:** compare latency only over matched request pairs, or store per-operation samples from the
full run beside the corpus.

### C-08 Starting the server interrupts a live CLI run
`src/api_sentinel/server/app.py:73`, `src/api_sentinel/store/repo.py:504`

`interrupt_active()` marks every active run interrupted without checking who owns it.

**Failure scenario:** `test --save` was running, then `serve` started on the same database. The CLI
run ended `interrupted` after 95 cases with exit 4 and no reason. Both use one database by default.

**Fix:** store an owner (PID with start time, or a heartbeat) and interrupt only runs whose owner is
gone. Name the cause in the CLI message.

### C-09 Finishing a large run locks out other writers
`src/api_sentinel/store/repo.py:495,1052`, `src/api_sentinel/store/database.py:21,30`

Finalization loads and summarizes all cases inside one write transaction. Other writers wait at
most 5 s.

**Failure scenario:** `finish_run` took 4.4 s for 10,000 cases and 5.9 s for 15,000, both under the
allowed request limit. In the second trial another run's event write failed with "database is
locked".

By reading only: `server/runs.py:142-146` suppresses `Missing` alone. If `finish_run` raises this
error there, `workers.pop` is skipped, the slot is never freed and queued runs stall.

**Fix:** compute the summary in a read transaction and write only the result. Move `workers.pop`
and `drain` into a `finally`. `retention.collect` (`store/retention.py:17`) also cleans every
project in one transaction; commit per project.

### C-10 Some encodings of a credential survive redaction
`src/api_sentinel/engine/auth.py:48`, `src/api_sentinel/security/redact.py:85`

Masking covers the literal value and its uppercase percent-encoded forms.

**Failure scenario:** a target echoed a canary API key containing special characters. The raw, JSON
and standard percent-encoded forms were masked. The HTML-escaped form (typical of an error page)
and the lowercase percent-encoded form remained in `run.corpus.json`. Keys made only of letters,
digits, `-`, `.` and `_` are unaffected.

**Fix:** add `html.escape` variants and match percent-escapes case-insensitively. Extend the canary
test with a key containing `& < / +` echoed in each form.

### C-11 `unsupported_validation` cannot occur
`src/api_sentinel/analysis/classify.py:118`, `src/api_sentinel/cli/execution.py:282`

The rule is table-tested, but no caller in `src/` passes `unsupported`.

**Failure scenario:** a check affected by an unsupported construct is reported as an ordinary
contract violation instead of the F-08 category.

**Fix:** pass the operation's unsupported flags. Move the rule below the 5xx rule first, or it will
hide server errors on those operations.

### C-12 The compatibility matrix is claimed but does not exist
`README.md:207`, `docs/DESIGN_DECISIONS.md:103`

Both attribution tables list a "compatibility matrix" as this project's own work. `docs/` holds only
the brief and the decision log, and the README has no matrix. BRIEF line 184 and D15 require one.

**Fix:** publish a matrix generated from tests, or remove the claim until it exists.

### C-13 "Same budget" is a ceiling, and spend differs by more than three times
`bench/bench_io.py:269`

Examples per operation are derived from the budget, so guided approaches stop early. In
`discovery-20261223T064034.598547Z` the requests sent were: random 2,000, property-based 843,
stateful 793, combined 658 and boundary 580.

**Failure scenario:** a recall table read as "at 2,000 requests each" is wrong. Here it understates
the guided approaches, but it is still not an equal-budget comparison. `bench/README.md` does say
"ceiling".

**Fix:** print requests used beside every recall figure, and report recall at a common request
count, or raise the example count until each approach reaches the budget.

## Low

### C-14 A web page can trigger cleanup on a tokenless loopback server
`src/api_sentinel/server/routes/live.py:303`

`POST /api/v1/settings/gc` needs no body, so a cross-origin page can send it without a preflight.
With a foreign `Origin` header the server returned 200. CORS hides the reply but does not stop the
deletion of older case data.

**Fix:** reject state-changing requests whose `Origin` is neither the server nor the dev origin.

### C-15 Two safety rules are untested
- `src/api_sentinel/spec/safe_refs.py:161`: raising the expanded-depth limit from 50 to 5,000
  passed the unit spec, security, server and route suites.
- `src/api_sentinel/store/retention.py:42`: removing the "still referenced by a failure" guard
  passed the store, live API and installed-`gc` tests. The corpus flag probably protects the same
  rows today, which makes the guard a silent backstop.

**Fix:** add a chain of refs that is shallow in each file but over 50 deep when expanded, and a
failure whose minimized case is outside the corpus.

### C-16 Committed benchmark evidence does not meet the stated rule
`bench/README.md:63-79`, `bench/results/raw/*/env.json`

The README says publishable evidence needs `tracked_worktree_dirty: false`. All 14 committed
timestamped runs record `true`, and 12 are smoke runs. The five-seed reproducibility table has no
committed raw output, which the README discloses.

**Fix:** regenerate from a clean commit in Step 7, and remove or clearly archive the current runs.

## Checked and found sound

**Executed**

- The unmodified `tests/unit`, `tests/security` and spec-pair tests: 323 passed. I did not run
  `make check`, `make e2e`, the web tests or any benchmark.
- Mutation checks. Existing tests caught faults in: the environment exclusion and p-value threshold
  in regression, status class and path in the fingerprint, status precedence in coverage,
  link-local blocking, symlink confinement, diff direction, and the SSE resume cursor.
- Target policy refuses 169.254.169.254, its IPv4-compatible form and NAT64 forms.
- Raw, JSON-escaped and standard percent-encoded credentials were masked in the CLI report files.
- A run where nothing ever answers exits 3.

**By reading**

- Transport connects to the pinned numeric address, checks the exact origin, refuses redirects,
  and caps size and total time.
- `$ref` bundling confines real paths, limits bytes, count and depth, allowlists remote hosts and
  ignores spec servers.
- Mann–Whitney tie and continuity handling, the 20-sample minimum, percentile interpolation and the
  p99 cutoff.
- SSE replays by sequence with `Last-Event-ID` and drains to the terminal event. Cancellation
  escalates from request to SIGTERM to SIGKILL.
- Migrations 0002–0005 add nullable or defaulted columns and replace guards per revision. I did not
  review 0001 in detail.
- HTML report autoescaping and CSP, CSV formula escaping and cURL quoting.
- Web: descriptions render with raw HTML skipped and links limited to http, https and mailto;
  captured bodies render as text; the token stays in memory; the live view resumes from the last
  sequence. I read the failure, live and report views closely and the others only in part.
- Benchmark isolation: held-out needs an explicit flag, no held-out run is committed, and smoke runs
  are labelled in `env.json`. Truth joins on the marker header, which `src/` never mentions.
- No demo or ground-truth identifiers in `src/`. Example paths in help text are the only overlap.
- `CLAUDE.md` and `AGENTS.md` are byte-identical.
