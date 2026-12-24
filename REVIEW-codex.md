# API Sentinel independent review · Step 6

Reviewed `step6/review` at `a2fa1df`, including the Step 5 changes since `round-2` and the engine and CLI changes from `round-1` to `round-2`. Python paths below are relative to `src/api_sentinel/`. I ran the probes and mutations in temporary `git archive` copies. The first five findings affect data safety, authorization or confidentiality.

## Findings

### X-01 · High · A page change passes the ownership check

`engine/phases/stateful.py:179–184,424–462,545–552` · `docs/DESIGN_DECISIONS.md:536–547`

I made the local Items fixture return an existing row on upsert and move it onto the visible page. The engine deleted that row. A complete HTTP response can still be a partial collection. The recursive search also accepts matching IDs in unrelated nested objects. D-log-27 overstates what the two reads establish.

**Fix** Require evidence specific to the created resource, such as a run-unique value verified on readback. Treat incomplete or ambiguous listings as unconfirmed. Test the page change and a nested ID collision with zero deletes.

### X-02 · High · A partial declared link authorizes the wrong parent

`engine/phases/stateful.py:165–175,375–391,475–479,523–527`

For a nested item, the ownership key includes the account and item. The fallback accepts any nonempty subset of matching link parameters. In a direct check, a link mapping only the item admitted a delete under a different account. A generated delete can therefore pass even when its full key is absent from the sequence. Accepted deletes also leave the key in `owned`.

**Fix** Resolve the entire path tuple from the link and matching source parameters, reject unresolved parts, and compare the complete key. Retire ownership and the corresponding link grant on removal. Test two accounts with the same item ID and a repeated delete.

### X-03 · High · Performance-only runs send writes

`engine/orchestrator.py:199–207,233–259,636–644` · `contracts/config.py:198–208`

The safe-method filter runs after the independent authentication probes. With only performance enabled, credentials configured and a secured POST that accepted anonymous access, I counted **four POSTs** on loopback. The initial probe failed its check and reproduction repeated it three times. The same path can send DELETE. The existing performance test disables the default auth check.

**Fix** Restrict probes to operations eligible for the requested phases. Keep all performance-only target traffic read-only, including replays. Assert the complete method trace with default checks, credentials and secured writes.

### X-04 · High · Malformed user YAML reaches stderr verbatim

`cli/main.py:218–222,468–475` · `engine/phases/generate.py:28–35`

I put a synthetic configured credential on a malformed case line and checked subprocess output in memory. The canary appeared in the CLI traceback and the process exited 1. PyYAML errors escape the input handler, so the parser's source excerpt bypasses redaction.

**Fix** Catch `yaml.YAMLError` around both parsing passes. Raise a safe configuration error with line and column only, suppress the exception chain and return 2. Scan both streams for a canary on malformed input.

### X-05 · High · The CLI grants loopback privileges before resolution

`cli/configuration.py:18,108–130` · `security/targets.py:87–97`

The CLI exempts the spelling `localhost` and fills in the caller and timestamp even without approval. With a mocked non-loopback answer, `authorize` accepted the pin and the default write methods. No remote connection was made. Conversely, another loopback literal such as `127.0.0.2` requires approval and misses the I-28 defaults.

**Fix** Keep explicit approval separate from auto-filled metadata. Require the actual pin for an implicit local target to be loopback. Recognize loopback literals by address and test both cases without a second DNS lookup.

### X-06 · High · Corpus replay splits one sequence into several lifetimes

`engine/phases/stateful.py:442,499–505` · `analysis/regression.py:71–75` · `engine/orchestrator.py:554–588`

Inferred ownership adds unstamped listing reads between stamped steps. Corpus selection preserves this order, but replay groups only adjacent equal sequence IDs. I observed 13 sequence IDs split into 26 blocks. Each block tears down its resources and loses its ID bindings. Replaying the fixture corpus failed in `Rebinder.apply` because a required fresh ID was unavailable. A later read can also address the recorded ID.

**Fix** Keep ownership reads as auxiliary evidence outside the replay corpus and rebuild each sequence once in step order. Preserve the mapping to original cases for comparison. Test the entire mixed corpus through the adapter, including fresh IDs and cleanup.

### X-07 · Medium · A verification read shifts replay step numbers

`engine/orchestrator.py:559–565` · `engine/phases/stateful.py:529–531,614–631`

The callback indexes the input by the number of records already emitted. A delete can emit both the delete and the verification GET before the callback runs. Replaying steps `0,1,2,3,4` returned `0,1,2,4,4`. A final delete without a stored verification slot can index past the input.

**Fix** Pass the source record or its index into the callback. Assert the full sequence of operation IDs and indices, including when the original and replay handle deletion differently.

### X-08 · Medium · Different violations receive the same reproduction verdict

`engine/phases/generate.py:140–151` · `cli/execution.py:291–310` · `cli/main.py:566–571`

Shrinking checks the first failure's identity. The sink then matches each check by name alone for minimization and reproduction. I supplied a schema violation on one field and three replays failing exclusively on another field. The sink labelled the first violation deterministic. A secondary failure can also inherit an unrelated shrink, and standalone replay can exit 1 for the wrong defect.

**Fix** Apply the same normalized identity to each original check, minimized result and replay. Test changed schema paths, status classes and multi-check cases, preserving the existing incomplete-attempt label.

### X-09 · High · Executable exports lose sequence ownership

`reports/reproduction.py:129–169,258–260` · `reports/pytest_export.py:45–63,124–135` · `cli/main.py:532–537`

The CLI refuses a standalone sequence step, but both cURL and pytest emitted a runnable DELETE with the recorded ID for a synthetic stateful status failure. Running either later could delete a different row after ID reuse. Neither script creates a fresh resource or checks ownership.

**Fix** Reject or explicitly skip isolated sequence steps in executable exports, including bulk exports. Direct the user to the stored sequence command. Test that no runnable stale write survives either renderer.

### X-10 · Medium · Missing bodies and JSON scalars change during replay

`engine/capture.py:77–94,111–123` · `engine/orchestrator.py:472–476` · `reports/reproduction.py:155–157`

I verified that a captured JSON null measured four bytes but lost its body in engine replay and export. The shrink comparator also counted adding a one-byte number to an absent body as a reduction because it encoded absence as null. The exporter sends JSON strings without their JSON quotes.

**Fix** Carry body presence through storage and use it consistently for measurement, restore and export. Serialize JSON scalars according to media type. Compare actual sent bytes for absent, null, string and plain-text cases.

### X-11 · High · Performance gates can pass without evidence or fail on infrastructure

`analysis/perf_stats.py:58–66,134–151` · `engine/transport.py:254–261` · `cli/output.py:146–161`

I reproduced both outcomes. With a one-request budget and two safe operations, a threshold on the unsampled operation silently passed with exit 0. With only a timeout and a low p95 limit, the run created a performance regression and returned 1 instead of 3. Real timeout checks have name `environment` and message `timeout`, so the timeout counter also missed the timed-out request.

**Fix** Count the transport's actual timeout representation. Exclude environment results from latency verdicts, surface every unevaluated threshold and return an explicit incomplete/environment outcome when a requested gate lacks usable samples. Test through the real sink and CLI.

### X-12 · Medium · Rate-limited workers keep sending after the first failed connection

`engine/budget.py:37–58` · `engine/transport.py:212–218` · `engine/orchestrator.py:165–166,670–677`

With two workers, 2 rps and an immediate simulated connection failure, I observed two attempts. A waiting worker continues to acquire capacity because the shared stop reason is never polled. The coordinator waits for every worker. At low rates this can extend an unreachable run well beyond one request timeout, contrary to I-01 and D-log-59.

**Fix** Signal a terminal connection failure to all workers and check it while waiting for a permit and before sending. Preserve the first failure when collecting outcomes. Test with concurrency greater than one and a second worker still waiting.

### X-13 · Medium · Ordinary budget stops disappear from the summary

`engine/orchestrator.py:260–290,421–426` · `cli/execution.py:188–200` · `cli/output.py:199–203`

A one-request positive run exhausted its budget, returned completed and had no stopped phase. The early-stop event only covers the special phase hooks. The CLI derives its stop notice from phase summaries, so later operations and the deferred DELETE pass can be absent with no explanation. Static selection warnings cannot detect this.

**Fix** Finalize every started phase on a budget stop and persist the reason and unstarted work. Check both saved and in-memory summaries on a budget that runs out before the DELETE pass.

### X-14 · Medium · CLI error codes change at the engine boundary

`cli/execution.py:59–79,90–97,363–371` · `cli/main.py:549–563,594–599` · `README.md:56–59`

I got exit 4 for a missing environment credential and for selecting only POST with the performance strategy. Both are correctable configuration errors. In the opposite direction, replay wraps DNS errors in `Conflict`, which the CLI handles as usage error 2.

**Fix** Preserve typed input, environment and internal failures through the adapters. Use exit 2 for invalid settings and 3 for replay connection or resolution failures. Exercise real commands alongside mocked exit-code tests.

### X-15 · Medium · Referenced API keys reverse the preflight warning

`spec/registry.py:107–120,181–183` · `analysis/preflight.py:34–42,55–70` · `engine/transport.py:52–58`

With a validated local reference to an API-key scheme, Bearer received no warning and the correct API key received one. The dashboard's declared schemes resolve references, but preflight and transport consume the raw map and default unknown entries to Authorization. This also affects the interpretation of 401 responses.

**Fix** Share one resolved scheme map between the form, preflight, probes and acceptance checks. Test both matching and mismatched credentials against an alias.

### X-16 · Medium · Replay comparison links live evidence to a historical failure

`server/services.py:199–209,230–236` · `analysis/regression.py:295–335` · `web/src/views/Comparisons.tsx:49–55,80`

By inspection, the first live baseline observation takes the stored case ID. The comparison then attaches the historical failure and can overwrite the new finding's category and explanation. Only the current side loses its ID. If a historically failing request now passes on the baseline but fails differently on the candidate, the UI can offer a baseline failure link and describe the old defect beside the new evidence.

**Fix** Keep source IDs for matching separate from observed evidence. Mark both live sides as replayed and attach failure links only to observations that were actually stored. Test a changed baseline with a different candidate failure.

### X-17 · Low · The run URL fallback can break unnoticed

`web/src/components/runs.tsx:17` · `web/src/fe2.test.tsx:31–37,49–68`

Replacing the fallback URL with a fixed invalid label left all 37 FE2 tests green. The listing fixtures always supply the convenience field. Testing the URL formatter directly misses a view that fails to use it when the field is absent.

**Fix** Render two runs with only the nested target URLs and assert that the picker and list distinguish their ports.

## Checked and found sound

- **Baseline.** A clean archive passed `make check` with 663 Python tests and 121 web tests, including the build and generated-client drift check. I reused installed dependencies. I did not run the separate Playwright or slow suites.
- **Connection path.** `security/fetch.py:74–105` checks the origin and connects to the pinned numeric address while retaining the host for HTTP and TLS. The socket-level test in `tests/integration/engine/test_run.py:584` failed when I forced resolution on each send.
- **Cleanup and limits.** The local cancellation probe left no created rows. The existing tests exercise cleanup reservations, failed deletes, readback, rate spacing and concurrency. Removing the pre-create membership check failed both existing-row cases. The configured ceilings are 200 rps, 32 concurrent calls and 7,200 seconds.
- **Minimization.** The positive generator retains the first failure and the final Hypothesis exception. Removing query size from the comparison failed the query shrink test while its path counterpart still passed. Incomplete ordinary replay sets receive `not_attempted`.
- **Policy selection.** The stateful and invariant gates are independent. The regression gate checks new failures and status or behaviour changes. The perf gate handles latency changes and measured threshold failures. The evidence gaps in X-11 and X-13 occur before or during that decision.
- **CLI and dashboard.** Explicit method lists and production restrictions take precedence over local defaults. The normal cURL path uses placeholders, and resolved CLI export requires explicit confirmation. Removing Test write defaults broke two FE1 assertions. Removing submit-time validation broke five FE2 tests, including validation order and the four credential error cases.
