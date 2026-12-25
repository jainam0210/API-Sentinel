# API Sentinel independent review, Step 6

Merged from [`REVIEW-claude.md`](docs/review/REVIEW-claude.md) (C- IDs) and
[`REVIEW-codex.md`](docs/review/REVIEW-codex.md) (X- IDs). Both reviewed `step6/review` at `a2fa1df`.
**Reproduced** means the reviewer ran it and saw the failure. **Read** means it comes from reading code or committed files.
Merging did not re-test anything.

C-01 and C-04 have one root cause and are merged. No finding from one review duplicates one from the other.
Those that touch the same code or topic but fail differently stay separate and link to each other.

## Findings

Step 8 fixed 30 findings. Jainam deferred R-28 and R-31 to Step 7, which fixed the reporting (D-log-80)
and made the final run from commit `a57ee7f`. **FIXED** names the test that
covers the failure scenario, under `tests/` unless it says `web/`. The sections below describe the
code as reviewed, before the fixes. R-33 and R-34 were found in Step 7 and fixed after
the final benchmark, which was not repeated. R-35 and R-36 come from the documentation audit in Step 9
(`.handoff/audit-step9.md`, not committed). None of these four belongs to the 32 findings of the Step 6 review.

| ID | Severity | Source | Finding | Evidence | Status |
|---|---|---|---|---|---|
| R-01 | High | X-01 | A page change passes the ownership check | Reproduced | FIXED: `integration/engine/test_ownership.py::test_an_existing_row_that_becomes_visible_is_never_deleted`, `integration/engine/test_ownership.py::test_a_matching_id_in_a_nested_object_is_not_ownership` |
| R-02 | High | X-02 | A partial declared link authorizes the wrong parent | Reproduced | FIXED: `integration/engine/test_ownership.py::test_a_declared_link_grants_only_the_complete_key` |
| R-03 | High | X-03 | Performance-only runs send writes | Reproduced | FIXED: `integration/engine/test_ownership.py::test_a_performance_only_run_sends_no_writes` |
| R-04 | High | X-04 | Malformed user YAML reaches stderr verbatim | Reproduced | FIXED: `integration/cli/test_step8_inputs.py::test_a_bad_case_file_is_an_input_error_that_quotes_nothing` |
| R-05 | High | X-05 | The CLI grants loopback privileges before resolution | Reproduced | FIXED: `integration/cli/test_step8_inputs.py::test_localhost_that_resolves_elsewhere_is_refused`, `integration/cli/test_step8_inputs.py::test_every_loopback_address_gets_the_local_defaults` |
| R-06 | High | C-01, C-04 | Redaction rewrites stored specs and hides breaking diff changes | Reproduced | FIXED: `integration/test_secret_names.py::test_secret_named_path_component_and_enum_agree_in_cli_and_worker`, `unit/diff/test_oasdiff.py::test_narrowed_enum_is_breaking_whatever_the_property_is_called` |
| R-07 | High | X-09 | Executable exports lose sequence ownership | Reproduced | FIXED: `integration/cli/test_step8_inputs.py::test_exports_never_run_one_step_of_a_sequence` |
| R-08 | High | X-06 | Corpus replay splits one sequence into several lifetimes | Reproduced | FIXED: `integration/engine/test_replay_fidelity.py::test_a_mixed_corpus_replays_each_sequence_once`, `unit/analysis/test_regression.py::test_corpus_rebuilds_each_sequence_once_and_in_step_order` |
| R-09 | High | C-02 | A target that dies or hangs mid-run passes CI | Reproduced | FIXED: `integration/cli/test_step8_gates.py::test_a_target_that_exits_mid_run_is_an_environment_failure`, `integration/cli/test_step8_gates.py::test_an_operation_that_never_answers_is_an_environment_failure` |
| R-10 | High | X-11 | Performance gates can pass without evidence or fail on infrastructure | Reproduced | FIXED: `integration/cli/test_step8_gates.py::test_a_threshold_without_samples_does_not_pass`, `integration/cli/test_step8_gates.py::test_a_timeout_is_not_a_latency_regression` |
| R-11 | High | C-03 | Failure groups do not follow the cause | Reproduced | FIXED: `unit/engine/test_violations.py::test_two_hundred_responses_with_three_causes_make_three_groups`, `unit/engine/test_violations.py::test_data_used_as_an_object_key_does_not_split_a_group` |
| R-12 | Medium | C-10 | Some encodings of a credential survive redaction | Reproduced | FIXED: `unit/security/test_redact.py::test_an_escaped_echo_of_a_credential_is_masked` |
| R-13 | Medium | X-08 | Different violations receive the same reproduction verdict | Reproduced | FIXED: `integration/engine/test_replay_fidelity.py::test_a_replay_confirms_only_the_same_violation`, `integration/engine/test_replay_fidelity.py::test_the_replay_command_fails_only_for_the_recorded_violation` |
| R-14 | Medium | X-16 | Replay comparison links live evidence to a historical failure | Read | FIXED: `integration/server/test_step5_api.py::test_comparison_findings_carry_both_sides_of_the_evidence` |
| R-15 | Medium | C-05 | Baseline comparison does not say what it failed to compare | Reproduced | FIXED: `unit/analysis/test_regression.py::test_a_comparison_counts_what_it_could_not_compare`, `integration/cli/test_step8_lane_data.py::test_a_run_uses_the_seed_of_its_baseline` |
| R-16 | Medium | C-06 | Unchanged APIs fail the regression policy, and the summary does not say why | Reproduced | FIXED: `unit/analysis/test_regression.py::test_a_configured_volatile_path_is_ignored_completely`, `unit/analysis/test_regression.py::test_keys_that_are_data_are_compared_as_one`, `integration/cli/test_step8_lane_data.py::test_the_summary_prints_every_kind_of_change` |
| R-17 | Medium | C-07 | Latency changes can come from sampling alone | Reproduced (synthetic) | FIXED: `unit/analysis/test_regression.py::test_latency_is_compared_over_matched_requests_only` |
| R-18 | Medium | X-07 | A verification read shifts replay step numbers | Reproduced | FIXED: `integration/engine/test_replay_fidelity.py::test_a_verification_read_keeps_its_step_number` |
| R-19 | Medium | X-10 | Missing bodies and JSON scalars change during replay | Reproduced | FIXED: `integration/engine/test_replay_fidelity.py::test_replay_and_exports_send_the_recorded_bytes`, `integration/engine/test_replay_fidelity.py::test_adding_a_body_is_never_a_reduction` |
| R-20 | Medium | X-12 | Rate-limited workers keep sending after the first failed connection | Reproduced | FIXED: `integration/cli/test_step8_gates.py::test_a_waiting_worker_sends_nothing_after_the_first_failed_connection` |
| R-21 | Medium | X-13 | Ordinary budget stops disappear from the summary | Reproduced | FIXED: `integration/cli/test_step8_gates.py::test_a_budget_stop_names_the_work_not_done`, `integration/cli/test_step8_gates.py::test_a_budget_that_ends_before_the_deletes_says_so` |
| R-22 | Medium | X-14 | CLI error codes change at the engine boundary | Reproduced | FIXED: `integration/cli/test_step8_errors.py::test_a_correctable_setting_is_a_usage_error`, `integration/cli/test_step8_errors.py::test_replay_failures_keep_their_meaning` |
| R-23 | Medium | X-15 | Referenced API keys reverse the preflight warning | Reproduced | FIXED: `integration/cli/test_step8_errors.py::test_a_referenced_scheme_is_judged_like_the_one_it_names` |
| R-24 | Medium | C-08 | Starting the server interrupts a live CLI run | Reproduced | FIXED: `unit/store/test_ownership.py::test_startup_leaves_a_run_whose_process_is_alive`, `unit/store/test_ownership.py::test_an_interrupted_run_says_why` |
| R-25 | Medium | C-09 | Finishing a large run locks out other writers | Reproduced; slot leak read | FIXED: `unit/store/test_ownership.py::test_another_writer_succeeds_while_a_run_is_summarized`, `unit/server/test_supervisor.py::test_a_locked_database_does_not_keep_the_worker_slot` |
| R-26 | Medium | C-11 | `unsupported_validation` cannot occur | Read | FIXED: `unit/analysis/test_classification_grouping.py::test_an_unsupported_construct_only_excuses_the_checks_it_affects`, `integration/cli/test_step8_lane_data.py::test_a_check_on_an_unsupported_construct_is_not_a_violation` |
| R-27 | Medium | C-12 | The compatibility matrix is claimed but does not exist | Read | FIXED: `unit/spec/test_compatibility.py::test_the_published_matrix_is_current` |
| R-28 | Medium | C-13 | "Same budget" is a ceiling, and spend differs by more than three times | Read from raw files | FIXED: `demo/test_bench_final.py::test_recall_at_the_common_count_matches_a_hand_calculation`, `demo/test_bench_final.py::test_every_recall_is_printed_beside_its_request_counts`; run `final-20261225T130509Z` (`bench/results/raw/final-20261225T130509Z.evidence.tar.zst`), [docs/BENCHMARK_RESULTS.md](docs/BENCHMARK_RESULTS.md) |
| R-29 | Low | C-14 | A web page can trigger cleanup on a tokenless loopback server | Reproduced | FIXED: `integration/server/test_origin.py::test_a_foreign_origin_cannot_change_state` |
| R-30 | Low | C-15 | Two safety rules are untested | Reproduced | FIXED: `security/test_refs.py::test_depth_counts_a_chain_that_was_already_measured`, `unit/store/test_ownership.py::test_a_minimized_case_outside_the_corpus_survives_retention` |
| R-31 | Low | C-16 | Committed benchmark evidence does not meet the stated rule | Read | FIXED: old runs archived, `demo/test_bench_final.py::test_publishable_results_are_refused_from_a_dirty_tree`; run `final-20261225T130509Z` (`bench/results/raw/final-20261225T130509Z.evidence.tar.zst`), [docs/BENCHMARK_RESULTS.md](docs/BENCHMARK_RESULTS.md) |
| R-32 | Low | X-17 | The run URL fallback can break unnoticed | Reproduced | FIXED: `web/src/fe2.test.tsx`, "R-32: runs that carry only their target configuration are still told apart by URL" |
| R-33 | High | Step 7 | Replay reports a recurring acceptance failure as "did not recur" | Read from raw files and code | FIXED: `integration/cli/test_replay_recurrence.py::test_a_recurring_acceptance_failure_is_recognised_everywhere`, `integration/cli/test_replay_recurrence.py::test_every_check_replays_to_the_same_identity`, `integration/cli/test_replay_recurrence.py::test_a_user_case_answered_with_a_redirect_is_not_a_refusal`, `integration/cli/test_replay_recurrence.py::test_a_check_that_the_replay_did_not_run_is_not_reported_as_repaired`; benchmark not rerun (D-log-82) |
| R-34 | Medium | Step 7 | A request body that is not UTF-8 is stored with replacement characters | Read from raw files and code | FIXED: `integration/cli/test_raw_bodies.py::test_a_minimized_undecodable_body_is_stored_exported_and_replayed_exactly`, `unit/engine/test_body_encoding.py::test_every_kind_of_body_survives_storage_replay_and_curl`, `unit/engine/test_body_encoding.py::test_credentials_are_masked_inside_raw_bodies`, `unit/engine/test_body_encoding.py::test_a_large_raw_body_is_truncated_after_encoding`, `unit/engine/test_body_encoding.py::test_raw_bodies_are_measured_in_bytes_sent`, `unit/engine/test_body_encoding.py::test_a_row_stored_before_the_encoding_flag_still_loads`; benchmark not rerun (D-log-83) |
| R-35 | Medium | Step 9 docs audit | A comparison does not say which paths it ignored as volatile | Read | FIXED in `4506f86`: `unit/analysis/test_regression.py::test_each_volatile_path_says_where_it_came_from_and_what_it_hid`, `unit/analysis/test_regression.py::test_a_configured_object_counts_each_change_under_it`, `unit/analysis/test_regression.py::test_a_change_that_is_reported_anyway_is_not_counted_as_hidden`, `unit/reports/test_exports.py::test_reports_show_every_volatile_path_with_its_source_and_hidden_changes`, `unit/reports/test_exports.py::test_an_older_comparison_reports_its_volatile_paths_as_unknown`, `integration/cli/test_step8_lane_data.py::test_compare_summarises_volatile_paths_and_lists_them_with_json`, `integration/cli/test_step8_lane_data.py::test_a_comparison_stored_before_the_change_still_loads`, `web/src/fe2.test.tsx`, "R-35: lists what was ignored as volatile, by source, with the hidden changes" (D-log-85) |
| R-36 | Low | Step 9 docs audit | The held-out guard misses the committed evidence archive | Read | FIXED in `578405a`: `demo/test_bench_final.py::test_earlier_held_out_evidence_refuses_a_second_run`, `demo/test_bench_final.py::test_a_second_held_out_run_is_recorded_with_its_reason`, `demo/test_bench_final.py::test_a_second_held_out_run_needs_a_reason`, `demo/test_bench_final.py::test_a_dry_run_is_not_blocked_by_held_out_evidence` (D-log-86) |

## High

### R-01 (X-01) A page change passes the ownership check

`src/api_sentinel/engine/phases/stateful.py:179–184,424–462,545–552` · `docs/DESIGN_DECISIONS.md:536–547`

**Failure scenario:** I made the local Items fixture return an existing row on upsert and move it onto the visible page. The engine deleted that row. A complete HTTP response can still be a partial collection. The recursive search also accepts matching IDs in unrelated nested objects. D-log-27 overstates what the two reads establish.

**Fix:** Require evidence specific to the created resource, such as a run-unique value verified on readback. Treat incomplete or ambiguous listings as unconfirmed. Test the page change and a nested ID collision with zero deletes.

### R-02 (X-02) A partial declared link authorizes the wrong parent

`src/api_sentinel/engine/phases/stateful.py:165–175,375–391,475–479,523–527`

**Failure scenario:** For a nested item, the ownership key includes the account and item. The fallback accepts any nonempty subset of matching link parameters. In a direct check, a link mapping only the item admitted a delete under a different account. A generated delete can therefore pass even when its full key is absent from the sequence. Accepted deletes also leave the key in `owned`.

**Fix:** Resolve the entire path tuple from the link and matching source parameters, reject unresolved parts, and compare the complete key. Retire ownership and the corresponding link grant on removal. Test two accounts with the same item ID and a repeated delete.

### R-03 (X-03) Performance-only runs send writes

`src/api_sentinel/engine/orchestrator.py:199–207,233–259,636–644` · `src/api_sentinel/contracts/config.py:198–208`

**Failure scenario:** The safe-method filter runs after the independent authentication probes. With only performance enabled, credentials configured and a secured POST that accepted anonymous access, I counted **four POSTs** on loopback. The initial probe failed its check and reproduction repeated it three times. The same path can send DELETE. The existing performance test disables the default auth check.

**Fix:** Restrict probes to operations eligible for the requested phases. Keep all performance-only target traffic read-only, including replays. Assert the complete method trace with default checks, credentials and secured writes.

### R-04 (X-04) Malformed user YAML reaches stderr verbatim

`src/api_sentinel/cli/main.py:218–222,468–475` · `src/api_sentinel/engine/phases/generate.py:28–35`

**Failure scenario:** I put a synthetic configured credential on a malformed case line and checked subprocess output in memory. The canary appeared in the CLI traceback and the process exited 1. PyYAML errors escape the input handler, so the parser's source excerpt bypasses redaction.

**Fix:** Catch `yaml.YAMLError` around both parsing passes. Raise a safe configuration error with line and column only, suppress the exception chain and return 2. Scan both streams for a canary on malformed input.

### R-05 (X-05) The CLI grants loopback privileges before resolution

`src/api_sentinel/cli/configuration.py:18,108–130` · `src/api_sentinel/security/targets.py:87–97`

**Failure scenario:** The CLI exempts the spelling `localhost` and fills in the caller and timestamp even without approval. With a mocked non-loopback answer, `authorize` accepted the pin and the default write methods. No remote connection was made. Conversely, another loopback literal such as `127.0.0.2` requires approval and misses the I-28 defaults.

**Fix:** Keep explicit approval separate from auto-filled metadata. Require the actual pin for an implicit local target to be loopback. Recognize loopback literals by address and test both cases without a second DNS lookup.

### R-06 (C-01, C-04) Redaction rewrites stored specs and hides breaking diff changes

`src/api_sentinel/store/spec_data.py:46` (applied by `store/types.py:50,114`), `src/api_sentinel/diff/oasdiff_runner.py:68`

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
- Both sides of a spec diff get the same masking before oasdiff runs. Narrowing a request enum
  from `[a, b]` to `[a]` is reported `breaking` for a property named `kind`. The same change on
  `token_type` reports **no changes**, so `diff --fail-on breaking` passes.

So the dashboard and the CLI disagree, and the dashboard reports false confirmed violations.

**Fix:** walk the document by OpenAPI structure. Mask only value-bearing fields (`example`,
`examples`, `default`), never paths, component names, `$ref`, `type`, `enum` or `const`. Known
credential values are already masked by `clean_text`. Add a test that a secret-named path, component
and enum give the same result through the CLI and the worker. For the diff, an alternative is to compare the unmasked documents in the private temporary directory and redact only the report.

### R-07 (X-09) Executable exports lose sequence ownership

`src/api_sentinel/reports/reproduction.py:129–169,258–260` · `src/api_sentinel/reports/pytest_export.py:45–63,124–135` · `src/api_sentinel/cli/main.py:532–537`

**Failure scenario:** The CLI refuses a standalone sequence step, but both cURL and pytest emitted a runnable DELETE with the recorded ID for a synthetic stateful status failure. Running either later could delete a different row after ID reuse. Neither script creates a fresh resource or checks ownership.

**Fix:** Reject or explicitly skip isolated sequence steps in executable exports, including bulk exports. Direct the user to the stored sequence command. Test that no runnable stale write survives either renderer.

### R-08 (X-06) Corpus replay splits one sequence into several lifetimes

`src/api_sentinel/engine/phases/stateful.py:442,499–505` · `src/api_sentinel/analysis/regression.py:71–75` · `src/api_sentinel/engine/orchestrator.py:554–588`

**Failure scenario:** Inferred ownership adds unstamped listing reads between stamped steps. Corpus selection preserves this order, but replay groups only adjacent equal sequence IDs. I observed 13 sequence IDs split into 26 blocks. Each block tears down its resources and loses its ID bindings. Replaying the fixture corpus failed in `Rebinder.apply` because a required fresh ID was unavailable. A later read can also address the recorded ID.

**Fix:** Keep ownership reads as auxiliary evidence outside the replay corpus and rebuild each sequence once in step order. Preserve the mapping to original cases for comparison. Test the entire mixed corpus through the adapter, including fresh IDs and cleanup.

### R-09 (C-02) A target that dies or hangs mid-run passes CI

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

**Related:** R-10

### R-10 (X-11) Performance gates can pass without evidence or fail on infrastructure

`src/api_sentinel/analysis/perf_stats.py:58–66,134–151` · `src/api_sentinel/engine/transport.py:254–261` · `src/api_sentinel/cli/output.py:146–161`

**Failure scenario:** I reproduced both outcomes. With a one-request budget and two safe operations, a threshold on the unsampled operation silently passed with exit 0. With only a timeout and a low p95 limit, the run created a performance regression and returned 1 instead of 3. Real timeout checks have name `environment` and message `timeout`, so the timeout counter also missed the timed-out request.

**Fix:** Count the transport's actual timeout representation. Exclude environment results from latency verdicts, surface every unevaluated threshold and return an explicit incomplete/environment outcome when a requested gate lacks usable samples. Test through the real sink and CLI.

**Related:** R-09

### R-11 (C-03) Failure groups do not follow the cause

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

**Related:** R-13

### R-33 (Step 7) Replay reports a recurring acceptance failure as "did not recur"

`src/api_sentinel/engine/checks.py:173` · `src/api_sentinel/engine/phases/generate.py:117`

**Failure scenario:** a generated case fails `positive_data_acceptance` or
`negative_data_rejection`. The original failure carries the check name as its message. The replay fails
the same check with an empty message. The comparison includes the message, so it never matches. In the
final benchmark run, 93 failure groups were labelled `not_reproduced`, and `api-sentinel replay`
exited 0 with "did not recur" for 12 minimized cases that had failed the same check again.

**Fix:** record the same message on both paths. Test the reproduction label and the `replay` exit code
for both checks.

## Medium

### R-12 (C-10) Some encodings of a credential survive redaction

`src/api_sentinel/engine/auth.py:48`, `src/api_sentinel/security/redact.py:85`

Masking covers the literal value and its uppercase percent-encoded forms.

**Failure scenario:** a target echoed a canary API key containing special characters. The raw, JSON
and standard percent-encoded forms were masked. The HTML-escaped form (typical of an error page)
and the lowercase percent-encoded form remained in `run.corpus.json`. Keys made only of letters,
digits, `-`, `.` and `_` are unaffected.

**Fix:** add `html.escape` variants and match percent-escapes case-insensitively. Extend the canary
test with a key containing `& < / +` echoed in each form.

### R-13 (X-08) Different violations receive the same reproduction verdict

`src/api_sentinel/engine/phases/generate.py:140–151` · `src/api_sentinel/cli/execution.py:291–310` · `src/api_sentinel/cli/main.py:566–571`

**Failure scenario:** Shrinking checks the first failure's identity. The sink then matches each check by name alone for minimization and reproduction. I supplied a schema violation on one field and three replays failing exclusively on another field. The sink labelled the first violation deterministic. A secondary failure can also inherit an unrelated shrink, and standalone replay can exit 1 for the wrong defect.

**Fix:** Apply the same normalized identity to each original check, minimized result and replay. Test changed schema paths, status classes and multi-check cases, preserving the existing incomplete-attempt label.

**Related:** R-11

### R-14 (X-16) Replay comparison links live evidence to a historical failure

`src/api_sentinel/server/services.py:199–209,230–236` · `src/api_sentinel/analysis/regression.py:295–335` · `web/src/views/Comparisons.tsx:49–55,80`

**Failure scenario:** By inspection, the first live baseline observation takes the stored case ID. The comparison then attaches the historical failure and can overwrite the new finding's category and explanation. Only the current side loses its ID. If a historically failing request now passes on the baseline but fails differently on the candidate, the UI can offer a baseline failure link and describe the old defect beside the new evidence.

**Fix:** Keep source IDs for matching separate from observed evidence. Mark both live sides as replayed and attach failure links only to observations that were actually stored. Test a changed baseline with a different candidate failure.

**Related:** R-15

### R-15 (C-05) Baseline comparison does not say what it failed to compare

`src/api_sentinel/analysis/regression.py:365-366` and `379-385`

Baseline cases with no matching request are skipped, as are pairs where either side has no
response. Neither is counted.

**Failure scenario:** `--baseline` without the same `--seed` generates different requests. With
seeds 1 and 2, 27 of 75 baseline corpus cases matched the second run's corpus. (The comparison uses
the full second run, so its exact match count may be higher.) The report gives no hint of the
missing coverage. In the R-09 timeout run it printed zero in every column.

**Fix:** add `unmatched` and `no_response` counts to `RegressionReport`, show them, and warn or fail
below a threshold. Default the seed to the baseline's seed. Treat answered-then-timeout as a change.

**Related:** R-14

### R-16 (C-06) Unchanged APIs fail the regression policy, and the summary does not say why

`src/api_sentinel/analysis/regression.py:402-406`, `src/api_sentinel/cli/output.py:165,215-218`

`field_diff` ignores volatile paths, including user-configured ones, for type and presence changes.
D-log-15 documents that, but SPEC F-12 says volatile paths are removed before comparison.

**Failure scenario:** the same healthy API was run twice (seeds 1 and 2). `/map` has UUID keys, so
18 `behaviour_changed` entries appeared and the run exited **1**. The CLI printed "0 newly failing,
0 resolved, 0 persistent, 0 status changes, 0 latency changes", because `behaviour_changed` is
missing from that line.

**Fix:** print the behaviour count. Honour configured volatile paths for presence and type, and
normalize dynamic keys as in R-11.

### R-17 (C-07) Latency changes can come from sampling alone

`src/api_sentinel/analysis/regression.py:44-52`, `408-425`

A saved corpus keeps every failing case but at most 25 passing cases per operation. `--baseline`
compares that with every case in the new run, pooling all phases.

**Failure scenario:** in a synthetic test, both sides had 60 fast failures and 400 slower passes
from the same distributions. Archived corpus against full run gave a "significant" change (median
2.8 ms to 20.4 ms, p < 1e-15). Full against full gave none. This fails the `perf` policy.

**Fix:** compare latency only over matched request pairs, or store per-operation samples from the
full run beside the corpus.

### R-18 (X-07) A verification read shifts replay step numbers

`src/api_sentinel/engine/orchestrator.py:559–565` · `src/api_sentinel/engine/phases/stateful.py:529–531,614–631`

**Failure scenario:** The callback indexes the input by the number of records already emitted. A delete can emit both the delete and the verification GET before the callback runs. Replaying steps `0,1,2,3,4` returned `0,1,2,4,4`. A final delete without a stored verification slot can index past the input.

**Fix:** Pass the source record or its index into the callback. Assert the full sequence of operation IDs and indices, including when the original and replay handle deletion differently.

### R-19 (X-10) Missing bodies and JSON scalars change during replay

`src/api_sentinel/engine/capture.py:77–94,111–123` · `src/api_sentinel/engine/orchestrator.py:472–476` · `src/api_sentinel/reports/reproduction.py:155–157`

**Failure scenario:** I verified that a captured JSON null measured four bytes but lost its body in engine replay and export. The shrink comparator also counted adding a one-byte number to an absent body as a reduction because it encoded absence as null. The exporter sends JSON strings without their JSON quotes.

**Fix:** Carry body presence through storage and use it consistently for measurement, restore and export. Serialize JSON scalars according to media type. Compare actual sent bytes for absent, null, string and plain-text cases.

### R-20 (X-12) Rate-limited workers keep sending after the first failed connection

`src/api_sentinel/engine/budget.py:37–58` · `src/api_sentinel/engine/transport.py:212–218` · `src/api_sentinel/engine/orchestrator.py:165–166,670–677`

**Failure scenario:** With two workers, 2 rps and an immediate simulated connection failure, I observed two attempts. A waiting worker continues to acquire capacity because the shared stop reason is never polled. The coordinator waits for every worker. At low rates this can extend an unreachable run well beyond one request timeout, contrary to I-01 and D-log-59.

**Fix:** Signal a terminal connection failure to all workers and check it while waiting for a permit and before sending. Preserve the first failure when collecting outcomes. Test with concurrency greater than one and a second worker still waiting.

### R-21 (X-13) Ordinary budget stops disappear from the summary

`src/api_sentinel/engine/orchestrator.py:260–290,421–426` · `src/api_sentinel/cli/execution.py:188–200` · `src/api_sentinel/cli/output.py:199–203`

**Failure scenario:** A one-request positive run exhausted its budget, returned completed and had no stopped phase. The early-stop event only covers the special phase hooks. The CLI derives its stop notice from phase summaries, so later operations and the deferred DELETE pass can be absent with no explanation. Static selection warnings cannot detect this.

**Fix:** Finalize every started phase on a budget stop and persist the reason and unstarted work. Check both saved and in-memory summaries on a budget that runs out before the DELETE pass.

### R-22 (X-14) CLI error codes change at the engine boundary

`src/api_sentinel/cli/execution.py:59–79,90–97,363–371` · `src/api_sentinel/cli/main.py:549–563,594–599` · `README.md:56–59`

**Failure scenario:** I got exit 4 for a missing environment credential and for selecting only POST with the performance strategy. Both are correctable configuration errors. In the opposite direction, replay wraps DNS errors in `Conflict`, which the CLI handles as usage error 2.

**Fix:** Preserve typed input, environment and internal failures through the adapters. Use exit 2 for invalid settings and 3 for replay connection or resolution failures. Exercise real commands alongside mocked exit-code tests.

### R-23 (X-15) Referenced API keys reverse the preflight warning

`src/api_sentinel/spec/registry.py:107–120,181–183` · `src/api_sentinel/analysis/preflight.py:34–42,55–70` · `src/api_sentinel/engine/transport.py:52–58`

**Failure scenario:** With a validated local reference to an API-key scheme, Bearer received no warning and the correct API key received one. The dashboard's declared schemes resolve references, but preflight and transport consume the raw map and default unknown entries to Authorization. This also affects the interpretation of 401 responses.

**Fix:** Share one resolved scheme map between the form, preflight, probes and acceptance checks. Test both matching and mismatched credentials against an alias.

### R-24 (C-08) Starting the server interrupts a live CLI run

`src/api_sentinel/server/app.py:73`, `src/api_sentinel/store/repo.py:504`

`interrupt_active()` marks every active run interrupted without checking who owns it.

**Failure scenario:** `test --save` was running, then `serve` started on the same database. The CLI
run ended `interrupted` after 95 cases with exit 4 and no reason. Both use one database by default.

**Fix:** store an owner (PID with start time, or a heartbeat) and interrupt only runs whose owner is
gone. Name the cause in the CLI message.

### R-25 (C-09) Finishing a large run locks out other writers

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

### R-26 (C-11) `unsupported_validation` cannot occur

`src/api_sentinel/analysis/classify.py:118`, `src/api_sentinel/cli/execution.py:282`

The rule is table-tested, but no caller in `src/` passes `unsupported`.

**Failure scenario:** a check affected by an unsupported construct is reported as an ordinary
contract violation instead of the F-08 category.

**Fix:** pass the operation's unsupported flags. Move the rule below the 5xx rule first, or it will
hide server errors on those operations.

### R-27 (C-12) The compatibility matrix is claimed but does not exist

`README.md:207`, `docs/DESIGN_DECISIONS.md:103`

**Failure scenario:** a reader relies on support that was never measured. Both attribution tables list a "compatibility matrix" as this project's own work. `docs/` holds only
the brief and the decision log, and the README has no matrix. BRIEF line 184 and D15 require one.

**Fix:** publish a matrix generated from tests, or remove the claim until it exists.

### R-28 (C-13) "Same budget" is a ceiling, and spend differs by more than three times

`bench/bench_io.py:269`

Examples per operation are derived from the budget, so guided approaches stop early. In
`discovery-20261223T064034.598547Z` the requests sent were: random 2,000, property-based 843,
stateful 793, combined 658 and boundary 580.

**Failure scenario:** a recall table read as "at 2,000 requests each" is wrong. Here it understates
the guided approaches, but it is still not an equal-budget comparison. `bench/README.md` does say
"ceiling".

**Fix:** print requests used beside every recall figure, and report recall at a common request
count, or raise the example count until each approach reaches the budget.

### R-34 (Step 7) A request body that is not UTF-8 is stored with replacement characters

`src/api_sentinel/engine/capture.py:59`

**Failure scenario:** a generated body that is not valid UTF-8 is decoded with `errors="replace"`
before storage. The original bytes are lost, so the minimized case cannot be replayed byte for byte.
In the final benchmark run, all three replays of one minimized `createReservation` case got a
different 400 and did not reproduce the failure.

**Fix:** store such a body in a form that keeps its bytes, such as base64 with a flag, after
redaction. Otherwise mark the case as not replayable.

### R-35 (Step 9 docs audit) A comparison does not say which paths it ignored as volatile

`src/api_sentinel/analysis/regression.py:174,516` · `src/api_sentinel/contracts/results.py:359`

**Failure scenario:** a path under `ignore_volatile` covers a field that changes from integer to string.
The change is hidden, and nothing in the comparison says so. `volatile_paths` labels each path as
configured, detected or heuristic, but the labels were dropped after use. A reader could not tell an
unchanged API from one whose changes were ignored, or a user's rule from a guess by name.

**Fix:** store each path with its source and the number of value, type and presence changes it hid. Show
them in the reports, in `compare` and in the dashboard. Show older comparisons as unknown.

## Low

### R-29 (C-14) A web page can trigger cleanup on a tokenless loopback server

`src/api_sentinel/server/routes/live.py:303`

**Failure scenario:** `POST /api/v1/settings/gc` needs no body, so a cross-origin page can send it without a preflight.
With a foreign `Origin` header the server returned 200. CORS hides the reply but does not stop the
deletion of older case data.

**Fix:** reject state-changing requests whose `Origin` is neither the server nor the dev origin.

### R-30 (C-15) Two safety rules are untested

**Failure scenario:** a later change removes either rule and the suites checked stay green.

- `src/api_sentinel/spec/safe_refs.py:161`: raising the expanded-depth limit from 50 to 5,000
  passed the unit spec, security, server and route suites.
- `src/api_sentinel/store/retention.py:42`: removing the "still referenced by a failure" guard
  passed the store, live API and installed-`gc` tests. The corpus flag probably protects the same
  rows today, which makes the guard a silent backstop.

**Fix:** add a chain of refs that is shallow in each file but over 50 deep when expanded, and a
failure whose minimized case is outside the corpus.

### R-31 (C-16) Committed benchmark evidence does not meet the stated rule

`bench/README.md:63-79`, `bench/results/raw/*/env.json`

**Failure scenario:** figures are published from runs that cannot be tied to a commit.
The README says publishable evidence needs `tracked_worktree_dirty: false`. All 14 committed
timestamped runs record `true`, and 12 are smoke runs. The five-seed reproducibility table has no
committed raw output, which the README discloses.

**Fix:** regenerate from a clean commit in Step 7, and remove or clearly archive the current runs.

### R-32 (X-17) The run URL fallback can break unnoticed

`web/src/components/runs.tsx:17` · `web/src/fe2.test.tsx:31–37,49–68`

**Failure scenario:** Replacing the fallback URL with a fixed invalid label left all 37 FE2 tests green. The listing fixtures always supply the convenience field. Testing the URL formatter directly misses a view that fails to use it when the field is absent.

**Fix:** Render two runs with only the nested target URLs and assert that the picker and list distinguish their ports.

### R-36 (Step 9 docs audit) The held-out guard misses the committed evidence archive

`scripts/bench_final.sh:51`

**Failure scenario:** in a fresh clone, `bench/results/raw/` holds only the packed evidence of the final
run, because run directories are ignored by git. The guard matched `final-*/held-out` directories, found
none, and would have allowed a second held-out run without a warning or a record.

**Fix:** also refuse when the evidence archive exists. Allow a second run only with a stated reason that
is recorded with its results.

## Checked and found sound

These hold only outside the findings above.

### Claude Code review

**Executed**

- The unmodified `tests/unit`, `tests/security` and spec-pair tests: 323 passed. I did not run
  `make check`, `make e2e`, the web tests or any benchmark.
- Mutation checks. Existing tests caught faults in: the environment exclusion and p-value threshold
  in regression, status class and path in the fingerprint, status precedence in coverage,
  link-local blocking, symlink confinement, diff direction, and the SSE resume cursor.
- Target policy refuses 169.254.169.254, its IPv4-compatible form and NAT64 forms.
- Raw, JSON-escaped and standard percent-encoded credentials were masked in the CLI report files.
- A functional run where nothing ever answers exits 3. A failed performance threshold can change that (R-10).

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

### Codex review

- **Baseline.** A clean archive passed `make check` with 663 Python tests and 121 web tests, including the build and generated-client drift check. I reused installed dependencies. I did not run the separate Playwright or slow suites.
- **Connection path.** `src/api_sentinel/security/fetch.py:74–105` checks the origin and connects to the pinned numeric address while retaining the host for HTTP and TLS. The socket-level test in `tests/integration/engine/test_run.py:584` failed when I forced resolution on each send.
- **Cleanup and limits.** The local cancellation probe left no created rows. The existing tests exercise cleanup reservations, failed deletes, readback, rate spacing and concurrency. Removing the pre-create membership check failed both existing-row cases. The configured ceilings are 200 rps, 32 concurrent calls and 7,200 seconds.
- **Minimization.** The positive generator retains the first failure and the final Hypothesis exception. Removing query size from the comparison failed the query shrink test while its path counterpart still passed. Incomplete ordinary replay sets receive `not_attempted`.
- **Policy selection.** The stateful and invariant gates are independent. The regression gate checks new failures and status or behaviour changes. The perf gate handles latency changes and measured threshold failures. The evidence gaps in R-10 and R-21 occur before or during that decision.
- **CLI and dashboard.** Explicit method lists and production restrictions take precedence over local defaults. The normal cURL path uses placeholders, and resolved CLI export requires explicit confirmation. Removing Test write defaults broke two FE1 assertions. Removing submit-time validation broke five FE2 tests, including validation order and the four credential error cases.
