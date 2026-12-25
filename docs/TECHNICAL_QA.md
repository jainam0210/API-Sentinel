# Technical Q&A

Questions and answers about API Sentinel, grounded in the code and the measured results. Each answer says
whose work it describes:

- **[Library]**: a capability of a dependency.
- **[Ours]**: this project's code.
- **[Both]**: this project's code around a library.

Code references look like `engine/orchestrator.py:run`, relative to `src/api_sentinel/` unless they start
with another top-level folder. All figures come from [BENCHMARK_RESULTS.md](BENCHMARK_RESULTS.md).

- [Motivation](#motivation)
- [Architecture](#architecture)
- [Technology choices](#technology-choices)
- [Testing strategies](#testing-strategies)
- [Stateful testing](#stateful-testing)
- [Algorithms and data structures](#algorithms-and-data-structures)
- [Concurrency and rate limiting](#concurrency-and-rate-limiting)
- [Security](#security)
- [Failure handling](#failure-handling)
- [Performance](#performance)
- [Benchmarking](#benchmarking)
- [CI/CD](#cicd)
- [Trade-offs, limitations and improvements](#trade-offs-limitations-and-improvements)
- [What went wrong and how it was caught](#what-went-wrong-and-how-it-was-caught)

## Motivation

### 1. What does API Sentinel do? [Both]

It checks a running API against its OpenAPI document. It generates valid, invalid, boundary and multi-step
requests, checks every response, and turns the failures into a short list of grouped, classified and
replayable findings. It also compares two runs, and two versions of a specification.

### 2. Schemathesis already does property-based API testing. Why build this? [Both]

Schemathesis is the base, not a rival. It supplies generation, negative and coverage modes, shrinking, the
state machine, link inference and built-in checks. This project adds what happens around a run: history across
runs, failure groups, replay with reproducibility labels, regression with volatile-field detection,
deterministic classification, safety controls, a dashboard and an evaluation harness. The attribution table in
the [README](../README.md#attribution) lists both sides.

### 3. Who would use it? [Ours]

A developer who has an OpenAPI document and wants to know where the API disagrees with it, and a team that
wants the same check in CI. It runs locally, without a paid service or an AI model.

## Architecture

### 4. Describe the architecture in one minute. [Ours]

It is a modular monolith. The CLI runs the engine in its own process. The FastAPI server starts one worker
process for each run, and the worker calls the same `engine/orchestrator.py:run`. The engine sends results to
a sink, which keeps them in memory or writes them to SQLite. The browser follows a run through server-sent
events read from the database.

### 5. Why does each run get its own process? [Ours]

A run can last minutes and executes a lot of generation code. In a separate process it cannot block the
server, its memory is returned when it ends, and it can be stopped by force. The supervisor first asks through
a database flag, sends SIGTERM after 5 seconds and SIGKILL 1 second later
(`server/runs.py:Supervisor.monitor`).

### 6. How do the CLI and the dashboard avoid behaving differently? [Ours]

They share the engine, the sink and the classification code: `cli/execution.py:Sink` and
`cli/execution.py:Capture`. The review still found one difference: the stored specification had been altered
by redaction, so a worker tested a different document from the CLI. See question 50.

### 7. Why server-sent events and not WebSockets? [Ours]

Progress flows one way, from the server to the browser. SSE is ordinary HTTP and has a standard way to resume:
the client sends `Last-Event-ID`. Events are rows with a sequence number, so resuming is a query for later rows
(`server/sse.py:stream`). The client uses `fetch` instead of `EventSource`, because `EventSource` cannot send
an `Authorization` header.

## Technology choices

### 8. Why SQLite? [Ours]

The tool is local first. SQLite needs no server and keeps everything in one file. The cost is one writer at a
time. WAL mode, a 5 second busy timeout and short write transactions make that workable. A shared, multi-user
deployment would need another database.

### 9. Why drive Schemathesis through its Python API and not its CLI? [Both]

The project needs to see each case: to capture the first failing request and the shrunk one, to cancel between
requests, to apply its own rate limit and to send through its own transport. A subprocess with a final report
cannot offer that. The price is that some of the APIs used are low level, and one attribute, `_transitions`, is
private. So versions are pinned, and must be retested on an upgrade.

### 10. Why wrap oasdiff instead of writing a diff? [Both]

The rules for OpenAPI compatibility are large and subtle, and oasdiff already implements them. This project
pins the version, verifies the download by checksum, normalizes the output, explains who is affected and adds a
CI threshold. The limits are inherited too. For example, the pinned version does not report a narrowed request
enum in a Swagger 2.0 document ([COMPATIBILITY.md](COMPATIBILITY.md)).

### 11. Why is there no AI in the product? [Ours]

The findings should be reproducible and explainable. The same evidence always gives the same classification,
from rules that can be read in `analysis/classify.py:classify`. It also keeps the tool usable offline.

## Testing strategies

### 12. Which kinds of input does it generate? [Both]

Specification examples, schema-valid cases, schema-invalid cases, boundary values, the user's own cases and
linked sequences. Schemathesis generates nearly all of them. The project chooses the order, the budget and the
seed, and adds a few string values to the boundary phase (`engine/phases/generate.py:boundary`).

### 13. What is property-based testing, and what is the property here? [Library]

You state a rule that must hold for every input, and the library searches for a counterexample. The rule here
is that every response is documented and matches its schema, that valid input is accepted and that invalid
input is refused. Hypothesis does the searching.

### 14. How does shrinking work, and what did you add? [Both]

Hypothesis tries simpler inputs and keeps those that still fail. This project adds two conditions. The smaller
case must fail in the same way, meaning the same check, status class, schema location and normalized message
(`engine/phases/generate.py:identity`), and it must really be smaller (`engine/capture.py:shrunk`). Otherwise
shrinking can end on a different bug.

### 15. How are runs made repeatable? [Both]

The seed is stored with each run and passed to Hypothesis, and the example database is off. Phases run one
after another. The same seed, versions and specification give the same generated inputs. Two things can still
differ: the target's own state, and stateful sequences that depend on identifiers the server assigns.

### 16. How do you decide that valid input was wrongly rejected? [Both]

For generated cases, the verdict comes from the library, which knows how the input was made. It accepts
refusals such as 404, because a random identifier may not exist. One exception is added: a 401 fails when the
user's own configured credentials satisfy the operation (`engine/checks.py:check`).

### 17. What do the reproducibility labels mean? [Ours]

After a failure the case is sent three more times. Three repeats give `deterministic`, some give `flaky`, none
gives `not_reproduced`. Without three answers the label is `not_attempted`. The replays run against the same
live API, so state changed by the first run can affect the label. The benchmark showed this with LBR-06, which
was found in every stateful run and never labelled deterministic.

## Stateful testing

### 18. How does stateful testing work here? [Both]

Schemathesis builds a state machine from OpenAPI links and chooses the next call. The project overrides how a
call is sent, so that each step uses the same transport, budget and checks. It also tracks what each sequence
created (`engine/phases/stateful.py:Sequence`).

### 19. How do you prove that the run owns a row before deleting it? [Ours]

A declared link is trusted if it resolves every path parameter. For an inferred link the project needs
evidence. It writes a random value into text fields of the new record, and lists the collection before and
after. It accepts ownership only if one new row has the identifier, shows the random value, and no earlier row
has disappeared from the page (`engine/phases/stateful.py:appeared`).

### 20. What happens when ownership cannot be proved? [Ours]

Nothing is deleted. The resource is counted as unconfirmed and reported. The reasoning is about which mistake
can be undone: leftover test data can be removed later, but a user's deleted record cannot be restored.

### 21. Is cleanup guaranteed? [Ours]

No. Requests and time are reserved for it before a create, and it also runs after a cancellation. A killed
process, an unreachable target or a delete that fails can still leave data. The documentation recommends a
disposable environment.

### 22. Does it shrink failing sequences? [Ours]

Not in general. Only the confirmed create-read-update-delete scenario tries one shorter sequence, and the phase
reports `supported` only if that one fails too. Otherwise it says `not achieved`.

## Algorithms and data structures

### 23. How does the failure fingerprint work? [Ours]

It is a hash of six parts: operation, category, check, status class, normalized schema path and normalized
message. Numbers, dates, UUIDs, email addresses and quoted text in the message become placeholders, and list
positions become `*` (`analysis/fingerprint.py:fingerprint`). The store has a unique constraint on project and
fingerprint, so two workers cannot create the same group twice.

### 24. Why the status class and not the exact status? [Ours]

A server that answers 500 or 502 for the same crash should give one group. The cost is that two different
problems in one class can share a group if everything else matches.

### 25. How is a latency change detected? [Ours]

By three conditions together: at least 20 matched pairs of the same request, a median that grew by the
threshold, 25% by default, and a two-sided Mann-Whitney p-value below 0.01. The size condition stops tiny but
significant differences. The test stops large differences caused by chance.

### 26. Explain the Mann-Whitney implementation. [Ours]

`analysis/regression.py:mann_whitney` ranks all values from both runs together, gives ties their average rank,
and computes the U statistic. With 20 or more samples U is close to normal, so it uses that approximation with
corrections for ties and continuity. It takes O(n log n) time for the sort. Ranks are used because latency is
skewed, and one very slow request should not decide the result.

### 27. How are volatile fields detected? [Ours]

There are three sources, and the result records which one applied: paths that the user configured, values that
differ between two replays of the baseline, and names or values that look like timestamps, UUIDs, identifiers
or tokens (`analysis/regression.py:volatile_paths`). Only configured paths are ignored completely. For the
others, a change of type is still reported.

### 28. Which data structures matter most? [Ours]

- A dictionary from request key to a `deque` pairs repeated requests in order during comparison.
- `Sequence` keeps an `owned` set and a `pending` dictionary, keyed by the delete operation and its complete
  path parameters.
- The supervisor keeps a `deque` of waiting runs and a dictionary of active workers.
- The operation index is a dictionary by operation ID. Schemas stay as references, so a recursive schema does
  not expand forever.

### 29. How are object keys that are really data handled? [Ours]

A map such as `{"3f2b...": {...}}` has identifiers for keys. `analysis/response_keys.py:dynamic_keys` reads the
response schema to find such objects, and their keys are written as `*`. Without that, one defect created a new
group for every identifier.

## Concurrency and rate limiting

### 30. Where is concurrency used? [Ours]

Only in performance mode and in the replay of a comparison corpus. Fuzzing and stateful phases are sequential,
because a repeatable order matters more there than speed, and shrinking needs one case at a time. Writes and
sequence steps stay sequential in replay too.

### 31. How does the rate limiter work? [Ours]

`engine/budget.py:Budget.acquire` is a token bucket with capacity one. Under a lock, it waits until the next
permitted send time, then moves that time forward by one interval. Capacity one means that no burst is
possible. Requests for OAuth tokens count too. The wait is cut into 50 ms pieces so that cancellation is
noticed.

### 32. Why does `StopRun` derive from `BaseException`? [Both]

Hypothesis treats an ordinary exception as a failing example and starts to shrink it. A cancelled run would
then send more requests. `StopRun` passes through. Hypothesis can still replace it with an error of its own, so
the budget also remembers why it stopped.

### 33. How do several writers share SQLite? [Ours]

Each write is a short transaction. Finishing a run used to hold the lock while it computed a summary. Now the
summary is computed in a read transaction. The write transaction checks that nothing changed and stores it, or
computes it again (`store/repo.py:Repository.finish_run`).

## Security

### 34. The tool sends attacks to a URL. How do you stop misuse? [Ours]

Any target outside loopback needs a named and timed confirmation of authorization. Methods and operations are
allowlisted. A production target accepts only GET, HEAD and OPTIONS at up to 2 requests per second, unless one
run stores an explicit override, which is shown prominently. Nothing can enforce that a person tells the truth,
so this is a guard against accidents and a record of responsibility.

### 35. How do you prevent SSRF and DNS rebinding? [Ours]

The host name is resolved once, the address is checked, and every socket connects to that numeric address while
TLS still verifies the name. A second DNS answer cannot redirect the run. Link-local, metadata, multicast and
reserved addresses are refused, private ones need permission, and redirects are not followed
(`security/targets.py:Pins.pin`, `security/fetch.py:exchange`). Remote `$ref` values are blocked by default.

### 36. How are credentials protected? [Ours]

A configuration holds a reference such as `env:BOOK_KEY`, never the value. Database triggers refuse anything
else, even from another client. While a run is active, the redactor knows the real values and masks them
wherever they appear, including URL, HTML and JSON escaped forms (`security/redact.py:clean_text`). Fields with
secret-like names are masked as well. The one deliberate exception is the `--include-secrets` cURL export,
which asks first.

### 37. Why must a secret have at least eight characters? [Ours]

A value such as `42` appears inside dates, counts and identifiers. Masking it would damage the record, and not
masking it would leak it. Refusing it is honest. User names and OAuth client IDs are treated as identifiers, so
they have no minimum.

### 38. Users can write invariants. How is that not `eval`? [Both]

The expression is parsed, and only a short list of syntax nodes is allowed: comparisons, boolean logic, literal
values, attribute access and `len`. Names are limited to `request` and `response`, length and node count are
bounded, and evaluation has a 25 ms limit (`engine/invariants.py:parse`). The `simpleeval` library evaluates
the remaining tree. Plugins are different: they are trusted Python files.

### 39. A web page could call a server on localhost. What stops it? [Ours]

CORS only stops the page from reading the answer. The request would still arrive. So the server refuses any
write whose `Origin` is not its own address or the development server (`server/app.py:trusted_origin`). Outside
loopback, every API call also needs a token.

## Failure handling

### 40. What if the target goes down during a run? [Ours]

The run exits 3, which means incomplete. This is decided before the findings are considered
(`cli/output.py:exit_code`). It applies if the target stops answering, if one operation never answered, or if
every request to an operation was throttled. The summary names the last request that was answered.

### 41. What if a worker or the server crashes? [Ours]

The supervisor marks a run `interrupted` if its worker ended without a final state. If the server itself died,
the next start looks for abandoned runs. Each run stores its owner's PID and process start time, so a reused PID
is not mistaken for the old process (`store/owner.py:gone`).

## Performance

### 42. How fast is it, and what does it cost? [Both]

On the dev API, 2,000 requests at a limit of 200 per second took 10.55 ± 0.10 s, against 2.69 ± 0.06 s for a raw
httpx loop. The difference includes waiting for the rate limit, and the benchmark does not separate the two.
Saving to SQLite added 8.21 ± 1.52 s, about 4 ms per request. Worker memory peaked at 207.1 ± 0.3 MB.

### 43. Why do you say that it is not a load test? [Ours]

It is capped at 200 requests per second and 32 concurrent requests, and uses safe methods only. It can say that
an operation is slower than a threshold or than an earlier run. It cannot say how many users an API supports.
Every performance result carries the label "controlled measurement, not a load test".

## Benchmarking

### 44. What is the headline result? [Both]

On the held-out API, all phases combined found 5 of 8 seeded defects in every one of five seeds: recall
0.625 ± 0.000, with 1,668 ± 92 requests. The best single approach, stateful, found 4.2 ± 0.4. With eight defects,
one defect is 0.125, so this is a coarse measurement of one small API.

### 45. What is the difference between the dev and held-out sets? [Ours]

The engine was developed against the bookstore, so its scores are tuned: 0.614 ± 0.039 of 14 defects. The library
API was reserved. It ran once, from a clean commit, and a script refuses a second run. Only the held-out figure
says anything about an API that the project had not been adjusted to.

### 46. Why report recall at a common request count? [Ours]

The budget was a ceiling, and approaches finished early. On held-out, random testing used 2,000 requests and
boundary testing 822. So recall is also computed after the same number of requests for each approach. The lead
of the combined run then almost disappears: 0.525 against 0.500. That is less flattering, and it is the fairer
comparison.

### 47. How do you know that there were no false positives? [Ours]

The honest answer is "none found by sampling". The 130 unmarked groups were given proposed labels by a script.
Rows of each label were sampled and checked, and the owner accepted them: 70 specification ambiguities, 45 real
violations that nobody had seeded, and 15 consequences of a seeded defect. They were not reviewed one by one.

### 48. What did it miss? [Ours]

On held-out, LBR-05, LBR-07 and LBR-08 were never credited. LBR-08 is a latency defect, which discovery does not
look for. LBR-07 was reported in all ten stateful and combined runs, but on a different response from the one
that carries the marker, and the rule fixed before the run gives no credit for that. On dev, the manual suite
was the only approach that found the broken pagination, BKS-09.

## CI/CD

### 49. How does it work as a CI gate? [Ours]

A composite action, `.github/actions/api-sentinel/action.yml`, runs the CLI and compares its exit code with the
expected one. `--fail-on` chooses the policies: server errors, contract, regression, performance, stateful and
invariants. The demo workflow has a job against a defective API that must exit 1, so a gate that stopped working
would fail the build. The upload of SARIF to GitHub code scanning needs a public repository and is skipped while
the repository is private.

## What went wrong and how it was caught

### 50. Redaction rewrote specifications and hid breaking changes. [Ours]

The redactor masked everything under a key that looked secret. For a value that is right. For a specification it
destroyed the contract: a path called `/auth/token` lost its operation. Worse, both sides of a diff were masked
before the comparison, so narrowing an enum on `token_type` reported no change and `diff --fail-on breaking`
passed. The independent review found it by comparing the CLI with a saved run (R-06). Now only `example`,
`examples` and `default` values are masked, and the diff compares unmasked documents and redacts the report
(`security/spec_data.py:spec_data`).

**Lesson:** a safety feature can break correctness without any error.

### 51. A secret leaked because it looked like a reference. [Ours]

References such as `env:NAME` are safe to store, so the redactor let them through. A synthetic probe in the
cross-lane audit used a credential whose *value* had that shape, and it reached SQLite. The exemption now
applies only to validated authentication settings, never to captured data. An end-to-end test uses such a value
as its canary. A later audit then removed one redaction layer at a time and saw that this test still passed,
because another layer covered for it. So each boundary got a test of its own.

**Lesson:** trust where a value came from, not what it looks like.

### 52. The tool could delete rows that it did not create. [Ours]

The first ownership proof was that an identifier was missing before a create and present after it. The review
built an API whose create updated an existing row and moved it onto the visible page of the listing. The proof
held, and the engine deleted a row that was already there (R-01). A link that named only the item, and not its
account, also allowed a delete under a different account (R-02). Ownership now needs a random value that only this
run sent, and the complete path (`engine/phases/stateful.py:appeared`).

**Lesson:** for destructive actions, absence of evidence must mean no.

### 53. The CLI skipped every write and exited 0. [Ours]

Against the defective demo on loopback, the CLI used read-only defaults. It never sent a create, update or
delete, listed no limitation and exited 0. It looked like a pass. This came from using the product by hand, not
from a test ([ISSUES.md](../ISSUES.md), I-28). Loopback targets now allow writes by default, and everything a run
cannot test is listed before it starts and in its report (`analysis/preflight.py:assess`).

**Lesson:** a green result must say what it did not check.

### 54. The benchmark found a bug in replay. [Ours]

In the final benchmark, `api-sentinel replay` said "did not recur" for 12 minimized cases, although the raw files
showed the same check failing again. The replay path left a check's message empty, and the comparison includes the
message (R-33). In that run 93 groups had been labelled `not_reproduced` for the two affected checks. The bug was
fixed, the benchmark was not repeated, and the report says that its figures describe the tool before the fix.

**Lesson:** keep the raw evidence, and compare the tool's conclusion with it.

### 55. Detections dropped after a fix. [Ours]

The correct API was producing false findings, and fixing that lowered the number of defects found on dev.
Restoring the old behaviour would have restored the score. Instead, five copies of the code, each with one group
of changes reverted, ran over the same seeds, and each lost finding was replayed against the correct and the
defective API. Some losses had been false credits, because the correct API failed the same request, and stayed
lost. Others were real. Delete fuzzing had been removing every seeded row before later reads
([D-log-36](DESIGN_DECISIONS.md#d-log-36--input-acceptance-verdicts-follow-what-was-sent)).

**Lesson:** a lower score can be the more accurate one.

### 56. The blind boundary was broken. [Ours]

The demo API marks each defective response with a header that only the benchmark harness should read. During the
work above, those headers were read in dev output, and that is how one lost detection was noticed. The dev numbers
were then informed by the answers. The breach is recorded in D-log-36, and the dev figures are published as tuned.
The held-out set and the ground truth were not read. A held-out API had been reserved from the start for this
reason: when one boundary fails, there is still a result that the failure did not touch.

**Lesson:** record the breach, and keep a second line of defence.

### 57. Two reviewers found different bugs. [Ours]

Two AI models, Claude Code and Codex, reviewed the same commit separately. The merged list had 32 findings, 11 of
them high severity, and no finding from one review duplicated one from the other ([REVIEW.md](../REVIEW.md)).
Most were reproduced by running code. Each fix names a test that covers the failure.

**Lesson:** independent reviews complement each other. The empty overlap also suggests that more bugs remain.

### 58. A target that died during a run passed CI. [Ours]

Exit 3 originally required that nothing had ever answered. In one reproduction the API exited after five
requests, 55 of 60 cases failed to connect, and the run exited 0 (R-09). An input that crashes the server is the
most serious thing the tool can find, and the build stayed green. The run is now incomplete whenever the target
stops answering (`cli/output.py:outages`).

**Lesson:** test the exit code for the worst outcome first.

### 59. Request bodies lost their bytes. [Ours]

A generated body that was not valid UTF-8 was stored with replacement characters. The original bytes were gone,
so a replay sent something else and got a different answer. It showed up as one minimized benchmark case that
failed all three replays (R-34). Such bodies are now stored as base64 with a flag, after masking
(`engine/capture.py:recorded_body`).

**Lesson:** evidence must be stored in a form that can be sent again.

## Trade-offs, limitations and improvements

### 60. Which trade-off would you defend most strongly? [Ours]

Leaving test data behind instead of deleting without proof. It makes the tool look untidy on APIs without a
readable listing or a text field, and it is still the right side to err on.

### 61. What are the main limitations? [Both]

- The evaluation covers two small demo APIs on one machine.
- Reproducibility labels can be wrong for stateful defects, because replays share the live API's state.
- General sequence shrinking is missing.
- XML bodies, callbacks and webhooks are not fully checked.
- The verified oasdiff binary is for Linux on amd64 only.
- Saving a run is slow, at about 4 ms per request.
- Accessibility is checked by keyboard navigation and automated axe rules only.

### 62. What would you do next? [Ours]

- Batch the database writes for cases, since persistence is the largest measured cost.
- Evaluate more held-out APIs, preferably real ones with known historical bugs.
- Reset the target between reproduction attempts where a reset operation exists, to make labels reliable.
- Shrink sequences in general.
- Record a defect marker on every affected response, so that benchmark credit follows the cause.

### 63. How did you use AI to build this, and how did you control it? [Ours]

AI assistants wrote code under a written specification. The owner made the decisions, approved deferrals and was
the only one to commit and merge. The controls were numbered decision records, separate lanes with a blind
boundary between the engine and the demo's defects, an independent review by a second model, and a rule that an
important test must be seen to fail on faulty code. The stories above show that these controls were needed, and
that one of them was broken once.
