# Test map

See [the product brief](../docs/BRIEF.md) §17 and SPEC §§5, 9 and 10.

| File | Brief §17 family | Scope |
|---|---|---|
| unit/test_contracts.py | Unit | §4 contracts, F-14 auth references, F-16 limits and production guard |
| unit/test_cli.py | Unit | F-02 and F-19 validation, inspection and input errors |
| integration/test_routes.py | API contracts | Versioned OpenAPI paths and schemas, bearer enforcement, redacted validation errors |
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
| unit/analysis/test_classification_grouping.py | Unit | F-08–F-11 classification table, capture records, fingerprint normalization and reproducibility labels |
| unit/analysis/test_regression.py | Unit | F-12 corpus, comparison, volatility, environment exclusion and latency |
| unit/analysis/test_coverage_perf.py | Unit | F-15 and F-18 quantiles, rates, p99 cutoff, parameters, statuses and links |
| unit/diff/test_oasdiff.py | Unit and binary integration | F-13 pinned oasdiff commands, severity, direction, fragments and CI policy |
| unit/reports/test_exports.py | Unit and local fixture integration | F-11 and F-21 redaction for each format, literal cURL arguments, HTML escaping and executable pytest checks |
| unit/store/test_repository.py | Persistence integration | §6 and F-10 migration from 0001, history, concurrent grouping, retention, record bounds and settings |
| unit/server/test_supervisor.py | Unit | D8/F-16 capacity, cancellation, signal escalation, exit and restart recovery |
| integration/server/test_live_api.py | API integration | F-01/F-03 lifecycle/explorer, F-11/F-12 replay, F-13/F-21 exports, F-16 SSE resume and settings |
| integration/cli/test_engine_commands.py | CLI integration | F-19 precedence, authorization, policy exits, reports, replay, comparison, persistence and performance options |
| fixtures/mock_data.py | Shared fixtures | Synthetic §4 contracts for tests and API responses for the Step 1 server |
| ../web/src/App.test.tsx | Frontend | F-17 navigation and text escaping |
| e2e/test_cli.py | §17.10 | Installed CLI against a temporary local spec |
| ../web/e2e/shell.spec.ts | §17.10 | Browser to Vite to API, fresh project creation, import and navigation |

Run `make check` for fast tests and `make e2e` for the smoke workflows. Playwright uses a disposable SQLite database and seeds its own records.

## Lane B audit regression tests

| Acceptance | Test |
|---|---|
| §9.5 / F-21 capture and export boundaries | `integration/cli/test_engine_commands.py::test_full_run_canary_covers_sqlite_logs_sse_and_every_export` scans the main DB, WAL, logs, SSE, all eight run renderers, all three failure exporters, `run.corpus.json` and `regression.json`. It injects raw data again after capture to exercise the file writers. |
| F-03 explorer and selection | `integration/server/test_live_api.py::test_project_version_target_config_and_run_history` checks method, path, schemas, inherited and overridden security, and persisted selection. |
| F-08 conflicting evidence | `unit/analysis/test_classification_grouping.py` tests explicitly invalid 5xx input and suppresses negative acceptance on positive cases. |
| F-11 cURL and pytest | `integration/cli/test_engine_commands.py::test_include_secrets_resolves_current_env_for_confirmed_curl_stdout_only` covers interactive and explicit confirmation, destination rejection, env rotation and absence of the literal and shell-quoted credential from files. `unit/reports/test_exports.py` executes supported pytest assertions and checks explicit skip reasons. |
| F-12 corpus and latency | `unit/analysis/test_regression.py` exercises unusable baseline pairs, volatile value/type/presence distinctions, 19 versus 20 samples, and a large median shift with p ≥ 0.01. `integration/server/test_live_api.py::test_api_regression_options_control_replay_corpus_retention_and_latency` checks API forwarding and `integration/cli/test_engine_commands.py::test_cli_regression_options_forward_to_corpus_and_offline_latency` exercises CLI flags, environment and offline archives. |
| F-13 pinned diff and CLI policy | `unit/diff/test_oasdiff.py` runs both commands, checks directional consequences and both source schemas, and covers breaking, warn-only and unchanged exits. Install with `scripts/install_oasdiff.sh` before `make check`. Missing or incorrect oasdiff fails the suite. |
| F-15 / F-19 thresholds and exits | `integration/cli/test_engine_commands.py` checks persisted and in-memory performance failures, explicit overrides of invalid env values, and normal entry-point exits 0–4. The measured path is covered in integration/test_round1.py. |
| F-18 / F-21 counts and metadata | `unit/reports/test_exports.py` covers exact/range/default precedence, per-operation and run totals in Markdown, HTML and JSON, versions and limitations in all report formats and failure exports, and CSV formula escaping. |

For offline comparison, export JSON from each run into a separate directory.
Keep `run.json` with its matching `run.corpus.json`. Run
`api-sentinel compare baseline/run.json current/run.json` from the parent
directory. A missing or mismatched corpus is an input error.

## Step 2M integration

| Brief §8.16 and §19 | SPA route | Acceptance evidence |
|---|---|---|
| Project overview | /projects, /runs, /failures | App.test.tsx project confirmation, named authorization and scoped run history. Specs, versions and targets are on Projects. Projects includes recent runs and failures. History and failures also have project filters. shell.spec.ts imports real content. |
| API explorer | /explorer | App.test.tsx selected POST schema and scope, Markdown injection, shell.spec.ts live description. integration/server/test_live_api.py covers methods, auth and responses. |
| Test configuration | /runs/new | App.test.tsx reference-only auth, saved limits, seed, strategy, stateful warning, production policy and operation selection. |
| Live execution | /runs/:runId/live | App.test.tsx SSE resume, status, progress counters, operation, elapsed time, failure notices and cancellation. integration/test_round1.py checks stored event order after resume. |
| Results | /runs/:runId | App.test.tsx endpoint summary, groups, categories, chart median and p95, observed status ratio and previous-run link. Latency is summarized by quantiles. |
| Failure inspector | /failures/:failureId, /failures/groups/:groupId | App.test.tsx original and minimized bodies, highlighted JSON, safe rendering, classification, replay, downloads and scoped history. |
| Regression comparison | /regressions | App.test.tsx previous run selection and categories. unit/analysis/test_regression.py checks new, resolved, persistent, behaviour, status and latency deltas. |
| Specification comparison | /diffs | App.test.tsx version order, severity ordering and explanations. unit/diff/test_oasdiff.py checks additions, removals and schema changes. |
| Reports and Settings | /reports, /settings | App.test.tsx downloads, retention, session token, unavailable storage and typed cleanup. integration/test_round1.py covers rendered output and the live directory. |
| Navigation, readability and errors | All 13 routes | App.test.tsx shared loading, empty, missing and retry cases. e2e/shell.spec.ts covers keyboard navigation. e2e/dashboard.spec.ts covers injection and optional desktop screenshots. |

Paths in the table refer to web/src/App.test.tsx, web/e2e and Python tests under tests/.
The browser checks cover the desktop layout. Manual accessibility and narrow-screen review remain separate from route assertions.

- F-02, F-05, F-09–F-12, F-14–F-16, F-19 and F-21 use integration/test_round1.py. It runs the installed CLI, in-memory session transfer, real subprocess, SSE, all eight run formats, failure downloads, replay and performance threshold. The credential test includes a reference-shaped value, SQLite and WAL, logs, corpus, regression JSON and confirmed stdout.
- F-11 uses integration/engine/test_run.py::test_minimized_capture_replays for strict reduction, retained trigger and three matching replays.
- F-07 uses e2e/test_bookstore_flow.py for linked execution. F-16 memory acceptance is listed under Step 3A below. bench/results/archive/pre-step7/step2m-worker-rss.json is a historical trial of the health operation only.
- F-01, F-02 and F-16 use integration/test_round1.py::test_live_import_admission_and_killed_worker_recovery for URL denial and explicit origin permission, two simultaneous submissions, cancellation and recovery of partial data after process death. integration/server/test_live_api.py::test_typed_gc_preserves_summary_and_corpus verifies actual pruning and idempotence.
- F-04–F-06, F-11, F-14, F-16, F-17, F-19 and F-21 use e2e/test_bookstore_flow.py::test_bookstore_cli and web/e2e/shell.spec.ts. Both exercise the defective bookstore with seed 42, authenticated requests, three strategies, policy failures, exports, replay and cancellation. The browser also compares the two saved runs.

## Step 2M audit regressions

The paths below are relative to tests/. Live fixtures bind to random
loopback ports. Capture raw output in private temporary files.

| Feature | Acceptance evidence | Fault that must fail |
|---|---|---|
| F-01, F-02, F-16 | integration/test_round1.py, live import and recovery test. URL denial, opt-in and refresh, deletion of a refreshed version, project, target and saved config operations, queue cancellation and recovery | Bypass URL policy or lose retained cases |
| F-07, F-18 | integration/engine/test_run.py, test_resource_lifecycle. Same-origin reset, confirmed CRUD, user link, failed read, cancellation, exhausted request allowance, verified shorter sequence, stored worker failure replay | Skip pending deletes or reuse stale identifiers |
| F-09, F-14, F-16, F-17, F-21 | integration/test_round1.py, test_real_credential_boundaries. Real CLI, reference-shaped session, worker OAuth refresh, persistence and output probes, WAL, logs, SSE, all formats, sidecars and regression. Frames include progress after classification and validate typed optional fields | Replace either redactor with identity independently, skip refresh, or accept invalid payload types |
| F-11, F-21 | integration/engine/test_run.py, test_minimized_capture_replays and unit/reports/test_exports.py, test_incomplete_size. Three strict reductions, matching event and export, retained trigger, three replays, absent, null and truncated bodies | Count keys or assign metrics to missing bodies |
| F-12 | integration/test_round1.py, test_two_target_replay. Two real HTTP origins, out-of-order completion, matched changes, two baseline observations, count and deadline omissions | Serialize all reads or discard the comparison on timeout |
| F-15, F-19 | integration/test_round1.py, test_measured_threshold. Both threshold spellings, four passing samples, observed overlap and throughput, persisted failure ID, invalid key before traffic | Ignore the method/path spelling |
| F-16 | integration/test_round1.py, test_stopped_worker_escalation. A stopped Linux worker cannot handle SIGTERM and the supervisor reaps it | Omit escalation to SIGKILL |
| F-20 | e2e/test_bookstore_flow.py, test_demo_ci runs in make check. Runs the composite shell step for both variants and checks policy exits, JSON, JUnit, SARIF and breaking diff | Ignore the policy exit |

Remaining release evidence includes hosted Actions uploads and measured benchmarks from a committed revision including
multi-seed performance and grouping.
Desktop route assertions and local workflow commands do not establish
those results.

## Step 3A acceptance

Paths are relative to tests/. Each fault was observed failing in a temporary copy.

| Feature | Acceptance evidence | Fault that must fail |
|---|---|---|
| F-07 | integration/engine/test_stateful.py. test_inferred_links_clean_up requires deletes from teardown itself. test_existing_resource_is_never_deleted returns a row that predates the run with 200 and 201. Failed and dropped deletes, lost connections, missing listing, user link maps, stop reasons and production refusal have their own tests | Skip teardown, accept a path match as ownership, permit unowned generated deletes, stop at the first failed delete, or mask a budget stop |
| F-07 | integration/engine/test_stateful.py::test_stopped_stored_replay_cleans_up. Every request limit from 1 to 13, with inferred and declared links | Skip replay teardown or its reservation |
| F-07, F-11 | integration/engine/test_stateful.py, sequence, stored sequence, unshrunk, minimized and incomplete replay tests. Three answered attempts, fresh identifiers, all three labels, no label evidence after zero, one or two attempts | Reuse stale identifiers, replay twice, keep partial attempts, or drop the shared measurement |
| F-15 | integration/engine/test_stateful.py, performance tests. Duration stop, measured rate within 1.1 times the limit, safe methods, label and ceilings | Double the rate, include writes, or lose the duration stop |
| F-16 | e2e/test_bookstore_flow.py::test_demo_worker_rss (slow). At least 2,000 cases over all phases through the real worker. Peak is the kernel VmHWM value. The docstring has the command that records a trial after every assertion passes. `API_SENTINEL_RSS_REQUESTS` below 2,050 is for the benchmark dry run and records `acceptance: false` | Hold 700 MB in the worker |

## Step 3 lane B

| Acceptance | Test |
|---|---|
| F-12 stored comparison and corpus replay | `integration/test_round1.py::test_two_target_replay` compares two saved runs from the installed CLI, checks both local target request counts for replay, and reads the persisted reports through the API. `unit/analysis/test_regression.py` checks that volatility suppresses scalar differences while preserving type and presence changes. |
| F-20 workflow policy and configuration | `e2e/test_bookstore_flow.py::test_demo_ci` executes the composite shell step against both fixture variants and checks configurable strategies, policy exits and artifacts. `test_workflow_configuration` rejects duplicate YAML keys, checks the SARIF guard and example inputs, and executes the breaking diff job command. |
| F-21 report evidence and safety | `integration/server/test_live_api.py::test_failure_analysis_exports_replay_comparison_and_sse` checks that JSON, Markdown and script-free HTML exports include relevant comparisons and spec changes. `integration/cli/test_engine_commands.py::test_cli_runs_policies_precedence_reports_and_compare` checks baseline evidence in run files and confirms the enriched JSON is still comparable. `unit/reports/test_exports.py` checks metadata, redaction and escaping. |
| Retention and GC | `integration/test_round1.py::test_installed_gc_preserves_failure_corpus_and_summaries` runs the installed command on a disposable SQLite database and checks actual pruning, repeat cleanup, preserved findings and unchanged summaries. `integration/server/test_live_api.py::test_typed_gc_preserves_summary_and_corpus` checks the API cleanup route. |

## Step 3 lane C

[e2e/README.md](e2e/README.md) maps each browser acceptance row to
`web/e2e/bookstore.spec.ts`, `shell.spec.ts` and `dashboard.spec.ts`. Every
browser test starts its own API, database and Vite proxy (`web/e2e/fixtures.ts`).

## Step 3 lane D

| Requirements | Test |
|---|---|
| §§7–8 bookstore defects and markers | `demo/test_bookstore.py` |
| §§7–8 held-out library and every defect witness | `demo/test_library.py` |
| §8 request budget, representative joins, seed summaries, schema-valid draws, manual-baseline adapter | `demo/test_benchmark_harness.py` |
| §7 / F-13 labelled spec pairs, importer-compatible YAML | `demo/test_spec_pairs.py` |
| §8 raw evidence and all six scenario drivers | `make bench-smoke` |

## Step 3M integration

| Requirement | Test |
|---|---|
| Confirmed CRUD creates send a JSON body and Content-Type through the real CLI | `e2e/test_bookstore_flow.py::test_cli_confirmed_lifecycle` |
| Engine failures name the exception class without credentials or a traceback | `integration/cli/test_engine_commands.py::test_engine_failure_names_the_exception_without_leaking` |
| F-11 labels in CLI reports and stored worker rows, including `not_attempted` | `integration/cli/test_replay_labels.py` |
| Replay by sequence ID through API and CLI with fresh IDs and cleanup | `integration/server/test_live_api.py::test_sequence_replay_by_id_over_api_and_cli` |
| Throughput over the performance phase; passed count after `gc` | `integration/cli/test_reporting.py`, `unit/analysis/test_coverage_perf.py` |
| Phase cleanup, reproduction, minimization, link source and label in every report format | `unit/reports/test_exports.py::test_run_formats_show_phase_evidence` |
| The same evidence in the dashboard, and the stored passed count in the live view | `web/src/App.test.tsx` |
| Smoke: acceptance verdicts follow what was sent, survive replay, and repeat malformed content types | `integration/engine/test_acceptance.py` |
| Smoke: the confirmed lifecycle on a correct API reports nothing | `e2e/test_bookstore_flow.py::test_cli_confirmed_lifecycle` |
| Smoke: the server serves the built dashboard and leaves the API unchanged | `integration/server/test_web.py` |

## Step 3M round 2

| Requirement | Test |
|---|---|
| F-09 times on case records and failures, from the send to storage, reports and migration 0003 | `integration/engine/test_cleanup.py::test_lifecycle_soft_delete_fails_only_the_stateful_policy`, `unit/store/test_repository.py`, `unit/reports/test_exports.py`, `web/src/App.test.tsx` |
| F-11 sizes of path, query, header and body, per part and total, without secrets | `unit/reports/test_exports.py::test_size_counts_each_part_without_secret_values`, `integration/engine/test_run.py`, `web/src/App.test.tsx` |
| `stateful` and `invariant` fail-on policies, in the default set | `integration/engine/test_cleanup.py` (the two lifecycle and invariant exit-code tests) |
| Dashboard files load without the token; every `/api` route requires it | `integration/server/test_web.py` |
| Compose override passes credential names only and is ignored by git | `unit/test_compose.py` |
| Accepted deletes are read back: confirmed removed, still present or not verified | `integration/engine/test_cleanup.py`, `integration/engine/test_run.py::test_resource_lifecycle` |
| Generated deletes run after every reading phase, for every valid identifier; user delete cases stay in the user phase | `integration/engine/test_cleanup.py::test_generated_deletes_wait_for_every_reading_phase`, `::test_a_delete_failing_on_a_later_identifier_is_found`, `::test_user_delete_cases_run_in_the_user_phase` |
| A linked resource that answers 404 after its 201 create is a finding | `integration/engine/test_cleanup.py::test_created_resource_that_cannot_be_read_is_reported` |
| Replay does not judge input whose recorded refusal was only that nothing was there | `integration/engine/test_cleanup.py::test_replay_judges_input_only_if_its_refusal_was_about_the_input` |
| A stored group's representative is the latest run's first observation | `unit/store/test_repository.py::test_group_representative_is_the_latest_runs_first_observation` |

## Step 3M audit

| Requirement | Test |
|---|---|
| F-11 a smaller query or path is retained with an unchanged body, with three replays | `integration/engine/test_run.py::test_shrink_outside_the_body_is_retained` |
| F-11 the shrunk case fails the way the original did | `integration/engine/test_run.py::test_shrinking_never_moves_to_a_different_violation` |
| F-11 only a strictly smaller input counts, and masked values do not | `unit/reports/test_exports.py::test_only_a_strictly_smaller_input_counts_as_shrunk` |
| F-21 run JSON and corpus load, and captures stay masked, with a credential that is a number or occurs in every time | `integration/cli/test_overlapping_credential.py` |
| D-log-54 secrets under eight characters are refused by CLI commands and API endpoints without echoing them | `integration/cli/test_credential_length.py`, `unit/engine/test_auth.py::test_the_engine_requires_eight_characters`, `integration/engine/test_run.py::test_short_credentials_send_nothing`, `integration/server/test_live_api.py::test_sequence_replay_by_id_over_api_and_cli` |
| D-log-54 a short basic username, OAuth client ID or `secret = false` header is accepted and unmasked; the password, secret, token, key and Authorization header, with the encoded pair, appear in no CLI, API, export or database output | `integration/cli/test_identifier_redaction.py`, `unit/engine/test_auth.py::test_only_identifiers_may_be_short_and_only_they_are_unmasked`, `::test_the_encoded_pair_is_masked_before_anything_is_sent` |
| D-log-54 header secrecy: default, refused names and kinds, report masking | `unit/security/test_auth_config.py` |
| D-log-54 the database accepts the flag for custom headers only | `integration/test_migrations.py::test_only_custom_headers_may_state_secrecy_in_the_database` |
| D-log-54 the dashboard saves and reopens identifier headers | `web/src/App.test.tsx` |
| D-log-52 benchmark run directories are ignored and evidence files are not | `unit/test_ignore_rules.py` |
| F-21 only untrusted values are masked in records and configuration | `security/test_short_credential_records.py` |
| Exports written with `withheld_deletes` still load | `unit/reports/test_exports.py::test_a_phase_from_an_older_export_still_loads` |
| D-log numbers are unique | `unit/test_design_log.py` |
| F-02 unsupported constructs per operation, and data that is not a construct | `unit/spec/test_ingest.py::test_unsupported_construct_matrix` |
| F-02 reference, depth, alias and size errors are located | `unit/spec/test_ingest.py::test_reference_errors_are_located`, `::test_depth_alias_and_size_errors_are_located`, `::test_errors_in_referenced_files_name_both_places` |
| F-12 identical runs keep the same corpus | `unit/analysis/test_regression.py::test_corpus_keeps_the_same_repeats_whatever_their_ids_are` |
| F-16 the real CLI ends normally when its request budget runs out, also inside sequences | `e2e/test_bookstore_flow.py::test_cli_finishes_within_the_request_budget` |
| F-17 WCAG 2.1 A and AA rules and no sideways scrolling, every view at three widths | `web/e2e/accessibility.spec.ts` |
| F-17 keyboard reaches the skip link, navigation and dialogs; focus returns | `web/e2e/accessibility.spec.ts` |

## Step 5 hands-on issues (backend)

Identifiers are those of `ISSUES.md`. `cli` is
`integration/cli/test_step5_cli.py` and `api` is
`integration/server/test_step5_api.py`.

| Issue | Acceptance evidence |
|---|---|
| I-28 loopback writes, skipped and excluded operations listed, production read-only | `cli::test_loopback_urls_send_writes_by_default`, `::test_skipped_and_unauthorised_operations_are_limitations`, `::test_explicit_operation_exclusions_are_listed_with_a_reason`, `::test_every_selection_rule_names_itself`, `::test_a_production_loopback_target_stays_read_only`; results page: `fe2`, "I-28" |
| I-01 unreachable target exits 3 with its URL | `cli::test_an_unreachable_target_stops_at_the_first_connection`, `::test_an_unresolvable_host_is_unreachable`, `::test_a_connection_that_hangs_up_does_not_stop_the_run` |
| I-02 progress on stderr | `cli::test_progress_reports_phase_operation_and_counts_on_stderr`, `::test_progress_paces_lines_and_counts_failures` |
| I-03 help with examples for every argument and option | `cli::test_every_argument_and_option_has_help_with_an_example` |
| I-04 `--auth` forms and safe errors | `cli::test_auth_accepts_api_key_and_basic`, `::test_an_unsupported_auth_value_points_to_the_examples_without_echoing` |
| I-05 README commands run as written | `e2e/test_readme.py` |
| I-06, I-07 run labels and run-list details | `cli::test_runs_carry_a_label_target_url_strategies_and_spec_label`, `::test_base_urls_always_show_the_port`, `::test_the_run_snapshot_copies_masked_values_into_the_listed_fields`, `integration/test_migrations.py::test_a_run_label_is_accepted_by_the_database_from_revision_0005` |
| I-10, I-14 environment defaults and warnings | `api::test_server_defaults_follow_the_environment`, `::test_explicit_methods_and_rates_are_kept`, `::test_validation_warns_without_refusing_and_the_run_keeps_the_warnings`, `cli::test_the_cli_warns_before_the_run`, `::test_a_remote_url_is_only_written_to_once_classified` |
| I-12 reference messages without echo | `api::test_a_bad_credential_reference_says_how_to_write_it_without_echoing`, `::test_other_invalid_requests_stay_generic`, `cli::test_the_cli_says_how_to_write_a_reference` |
| I-13 security schemes and API key names | `api::test_versions_and_operations_name_their_security_schemes`, `::test_an_api_key_needs_a_name` |
| I-15 minimization reasons | `cli::test_minimization_reasons`, `::test_bodyless_requests_with_path_or_query_get_a_shrink_reason`, `::test_every_failure_says_why_it_was_or_was_not_minimised` |
| I-17, I-19 described groups and per-run counts | `api::test_failure_groups_describe_themselves_and_count_this_run`, `::test_a_group_summary_prefers_the_checks_own_words` |
| I-20 cURL placeholders | `api::test_curl_exports_say_what_each_variable_holds` |
| I-22 comparison evidence | `api::test_comparison_findings_carry_both_sides_of_the_evidence`, `::test_archived_reports_compare_with_the_same_evidence`, `::test_evidence_names_the_failing_schema_path` |
| I-23 database path and size | `api::test_settings_report_the_database_file_and_its_size` |
| I-25, I-32 per-project cleanup and `--project` | `api::test_cleanup_is_reported_per_project`, `::test_cleanup_counts_each_project_on_its_own`, `::test_saved_runs_go_to_the_named_project_and_say_so` |
| I-26 shared database | `unit/test_compose.py::test_readme_shows_how_docker_can_use_the_database_on_the_host`; checked by hand in a container on 2026-12-24 |
| I-27 accessibility claims stay within what is checked | `unit/test_design_log.py`, the I-27 test |
| I-29 uncovered security | `cli::test_uncovered_security_is_warned_before_the_run_and_listed`, `::test_security_declared_for_the_whole_document_is_counted` |
| I-30 summary and `--json` | `cli::test_the_default_output_is_a_short_summary`, `::test_the_summary_lists_skipped_operations`, `::test_json_prints_the_whole_report_and_nothing_else`, `::test_one_other_format_is_still_printed_and_json_refuses_secrets`, `::test_the_summary_tells_groups_from_observations` |
| I-31 target names | `cli::test_cli_targets_are_named_after_the_full_base_url`, `::test_saved_runs_show_the_target_with_its_port` |

## Step 5 hands-on issues (dashboard)

`fe1` and `fe2` are `web/src/fe1.test.tsx` and `web/src/fe2.test.tsx`. The browser
workflows are `web/e2e/fe1.spec.ts` and `web/e2e/fe2.spec.ts`, which also run the
automated accessibility and width checks on the changed views in both themes.

| Issue | Unit test | Browser workflow |
|---|---|---|
| I-06, I-07 run names, URLs with port, strategies, spec version, run label | `fe2`, "I-06 and I-07" | `fe2.spec.ts`, labelled runs |
| I-08 dark and light mode | `fe1`, "I-08" | `fe1.spec.ts`, theme |
| I-09 authorized by hint | `fe1`, "I-09" | `fe1.spec.ts`, field help |
| I-10 method defaults | `fe1`, "I-10" | `fe1.spec.ts`; `fe2.spec.ts` compares the form with the server defaults |
| I-10, I-14 starting rate, check before the run, stored warnings | `fe2`, "I-10 and I-14" | `fe2.spec.ts`, labelled runs |
| I-11 field help | `fe1`, "I-11" | `fe1.spec.ts`, field help |
| I-12 reference format while typing | `fe1`, "I-12 and I-13" | `fe1.spec.ts`, field help |
| I-12 server messages beside their field | `fe2`, "I-12" | `fe2.spec.ts`, target form |
| I-13 required key name; name and location from the specification | `fe1`, "I-12 and I-13"; `fe2`, "I-13" | `fe1.spec.ts`; `fe2.spec.ts` |
| I-15 minimization reason | `fe2`, "I-15" | `fe2.spec.ts`, labelled runs |
| I-16 failures from the same request | `fe1`, "I-16" | `fe1.spec.ts`, field help |
| I-17, I-19 described groups, order and both counts | `fe2`, "I-17 and I-19" | `fe2.spec.ts`, labelled runs |
| I-18 category filter | `fe1`, "I-18" | `fe1.spec.ts`, field help |
| I-20 cURL placeholder note | `fe2`, "I-20" | `fe2.spec.ts`, labelled runs |
| I-21 run pickers | `fe2`, "I-21" | `fe2.spec.ts`, labelled runs |
| I-22 evidence on both sides, replayed responses | `fe2`, "I-22" | `fe2.spec.ts`, labelled runs |
| I-23 database file and size | `fe2`, "I-23, I-25 and I-32" | `fe2.spec.ts`, labelled runs |
| I-24 Execution section | `fe1`, "I-24" | `fe1.spec.ts`, field help |
| I-25, I-32 cleanup per project | `fe2`, "I-23, I-25 and I-32" | `fe2.spec.ts`, labelled runs |

## Step 10 acceptance walkthrough issues

| Issue | Test | Fault that must fail |
|---|---|---|
| I-33 an Authorization export reads `API_SENTINEL_AUTHORIZATION` | `unit/reports/test_exports.py::test_an_authorization_export_reads_its_own_variable`; `api::test_curl_exports_say_what_each_variable_holds` | Restore the old name |
| I-33 no export names a variable the tool reads | `unit/reports/test_exports.py::test_no_export_names_a_variable_the_tool_reads` | Remove the suffix |
| I-33 the reserved list matches the reads in the code | `unit/reports/test_exports.py::test_every_variable_the_tool_reads_is_reserved` | Read a new `API_SENTINEL_*` variable |
| I-34 a TOML header line is refused with the line to write | `web/src/fe1.test.tsx`, "I-34: a TOML header line" | Drop the TOML message |
| I-34 the help and tooltip show a secret and an identifier header | `web/src/fe1.test.tsx`, "I-34: the header references help" | Restore the one-header example |
| I-35 the dashboard refuses a header or key named like a record field | `web/src/fe1.test.tsx`, "I-35" | Accept the name |
| I-35 the server refuses it with 422 | `api::test_a_credential_header_named_like_a_record_field_is_refused`, `api::test_a_query_or_cookie_key_named_like_a_record_field_is_refused` | Accept the name |
| I-35 a stored run with such a header still loads | `api::test_a_stored_run_with_a_reserved_header_still_loads` | Check the name in the configuration contract |
| I-35 the CLI refuses it from TOML and `--auth` before any request | `cli::test_a_reserved_credential_name_is_refused_before_any_request` | Accept the name |
| I-35 the list matches the record contracts, a saved run and the dashboard | `unit/test_record_keys.py`; `cli::test_every_key_a_saved_run_writes_is_reserved` | Drop a name from either list |
| I-36 the field refuses a second `=` and names the line | `web/src/fe1.test.tsx`, "I-36" | Drop the parts after the second `=`, or the line message |
| I-36 the server refuses it in names and references | `api::test_a_header_reference_with_a_second_equals_sign_is_refused` | Accept it, or show the generic message |
| I-36 TOML `[auth.values]` refuses it | `cli::test_a_toml_header_reference_with_a_second_equals_sign_is_refused` | Accept it |
| I-36 an API key header name with `=` is refused in all three places | `web/src/fe1.test.tsx`, "I-36: an API key"; `api` and `cli::test_an_api_key_header_name_with_an_equals_sign_is_refused` | Accept it |
| I-36 a stored run with such a key name still loads | `api::test_a_stored_run_with_such_a_key_name_still_loads` | Check the name in the configuration contract |

## Step 8 review findings (lane DATA)

| Finding | Test |
|---|---|
| R-06 structural masking; CLI and worker agree; diff of unmasked documents | `integration/test_secret_names.py`; `unit/security/test_spec_data.py`; `unit/diff/test_oasdiff.py`, from `test_narrowed_enum_is_breaking_whatever_the_property_is_called` |
| R-08 whole sequences in step order, ownership reads left out | `unit/analysis/test_regression.py`, "R-08"; `integration/engine/test_stateful.py::test_a_mixed_corpus_replays_each_sequence_with_its_own_resources` |
| R-11 one group per cause, through the real checks | `unit/engine/test_violations.py` |
| R-12 escaped echoes of a credential | `unit/security/test_redact.py` |
| R-14 replay evidence on both sides | `integration/server/test_step5_api.py::test_comparison_findings_carry_both_sides_of_the_evidence`; `fe2`, "I-22" |
| R-15 what was not compared | `unit/analysis/test_regression.py`, "R-15"; `fe2`, "R-15" |
| R-16 configured, detected and dynamic paths | `unit/analysis/test_regression.py`, "R-16" |
| R-17 latency over matched requests | `unit/analysis/test_regression.py`, "R-17" |
| R-24 run ownership and the stated reason | `unit/store/test_ownership.py` |
| R-25 other writers during a summary or cleanup; worker slot | `unit/store/test_ownership.py`, "R-25"; `unit/server/test_supervisor.py::test_a_locked_database_does_not_keep_the_worker_slot` |
| R-26 unsupported constructs | `unit/analysis/test_classification_grouping.py::test_an_unsupported_construct_only_excuses_the_checks_it_affects` |
| R-27 compatibility matrix | `unit/spec/test_compatibility.py` |
| R-29 foreign origins | `integration/server/test_origin.py` |
| R-30 expanded reference depth; minimized case kept | `security/test_refs.py::test_depth_counts_a_chain_that_was_already_measured`; `unit/store/test_ownership.py::test_a_minimized_case_outside_the_corpus_survives_retention` |
| R-32 run URL fallback | `web/src/fe2.test.tsx`, "R-32" |

## Step 8 review findings (lane ENG)

Paths are under `integration/`.

| Finding | Test |
|---|---|
| R-01 only a row that shows this run's value is deleted | `engine/test_ownership.py::test_an_existing_row_that_becomes_visible_is_never_deleted`, `::test_a_matching_id_in_a_nested_object_is_not_ownership`, `::test_a_row_without_the_runs_value_is_left_behind`, `::test_a_row_carrying_the_runs_value_is_cleaned_up` |
| R-02 the complete key, and once only | `engine/test_ownership.py::test_a_declared_link_grants_only_the_complete_key` |
| R-03 performance-only runs only read | `engine/test_ownership.py::test_a_performance_only_run_sends_no_writes` |
| R-04 malformed case files quote nothing | `cli/test_step8_inputs.py::test_a_bad_case_file_is_an_input_error_that_quotes_nothing` |
| R-05 loopback is decided by address | `cli/test_step8_inputs.py::test_localhost_that_resolves_elsewhere_is_refused`, `::test_every_loopback_address_gets_the_local_defaults`, `::test_other_hosts_still_need_approval` |
| R-07 sequence steps are never exported as runnable | `cli/test_step8_inputs.py::test_exports_never_run_one_step_of_a_sequence`, `::test_a_failure_outside_a_sequence_is_still_runnable` |
| R-08 a corpus replays each sequence once | `engine/test_replay_fidelity.py::test_a_mixed_corpus_replays_each_sequence_once`, `::test_ownership_reads_name_their_sequence_but_are_not_steps`, `::test_a_stopped_corpus_replay_returns_an_exact_prefix` |
| R-09 a target that exits or hangs mid-run | `cli/test_step8_gates.py::test_a_target_that_exits_mid_run_is_an_environment_failure`, `::test_an_operation_that_never_answers_is_an_environment_failure`, `::test_an_outage_the_target_recovers_from_is_not_one`, `::test_a_request_cut_short_by_the_run_limit_is_not_an_outage` |
| R-10 thresholds need usable samples | `cli/test_step8_gates.py::test_a_threshold_without_samples_does_not_pass`, `::test_a_timeout_is_not_a_latency_regression`, `::test_a_gate_that_lost_many_samples_is_incomplete_but_a_real_breach_fails` |
| R-13 replays confirm the same violation | `engine/test_replay_fidelity.py::test_a_replay_confirms_only_the_same_violation`, `::test_each_check_of_a_shrunk_case_is_matched_on_its_own`, `::test_the_replay_command_fails_only_for_the_recorded_violation` |
| R-18 step numbers survive a verification read | `engine/test_replay_fidelity.py::test_a_verification_read_keeps_its_step_number` |
| R-19 the recorded bytes are sent again | `engine/test_replay_fidelity.py::test_replay_and_exports_send_the_recorded_bytes`, `::test_adding_a_body_is_never_a_reduction` |
| R-20 waiting workers stop | `cli/test_step8_gates.py::test_a_waiting_worker_sends_nothing_after_the_first_failed_connection` |
| R-21 budget stops name the work not done | `cli/test_step8_gates.py::test_a_budget_stop_names_the_work_not_done`, `::test_a_budget_that_ends_before_the_deletes_says_so` |
| R-22 exit codes keep their meaning | `cli/test_step8_errors.py::test_a_correctable_setting_is_a_usage_error`, `::test_an_internal_error_keeps_its_own_code`, `::test_replay_failures_keep_their_meaning`, `::test_a_sequence_replay_against_a_dead_target_exits_3`, `::test_a_corpus_replay_against_a_closed_port_is_unreachable` |
| R-23 referenced security schemes | `cli/test_step8_errors.py::test_a_referenced_scheme_is_judged_like_the_one_it_names` |

## Step 8M integration

| Requirement | Test |
|---|---|
| CLI and engine use the comparison lines, stored reason, dynamic keys and unsupported constructs; a baseline supplies the seed (D-log-79) | `integration/cli/test_step8_lane_data.py` |
| D-log-74 throttling every request to an operation or run exits 3 and names the operations | `integration/cli/test_step8_gates.py::test_a_target_that_throttles_every_request_is_incomplete`, `::test_one_other_answer_is_enough_not_to_be_throttled`, `::test_a_mix_of_throttling_and_silence_is_incomplete_too` |
| D-log-75 stored reports and exports list an unevaluated threshold, also after retention | `integration/cli/test_step8_gates.py::test_the_stored_report_keeps_an_unevaluated_threshold` |
| D-log-76 the server treats all of `127.0.0.0/8` as loopback | `integration/server/test_origin.py::test_every_loopback_address_is_local_without_a_token`, `::test_serve_binds_any_loopback_address_without_a_token` |

## Step 7 benchmark preparation

Each fault was observed failing in a temporary copy. All tests are in `demo/test_bench_final.py`.

| Requirement | Test | Fault that must fail |
|---|---|---|
| R-28 recall at the smallest request count in a seed, checked by hand | `::test_recall_at_the_common_count_matches_a_hand_calculation`, `::test_a_detection_without_a_position_is_not_guessed`, `::test_common_recall_reaches_the_trials_and_the_summary` | Use the largest count, or exclude a detection at the count itself |
| R-28 no recall without its request counts | `::test_every_recall_is_printed_beside_its_request_counts` | |
| A run stopped by time is an error | `::test_a_run_cut_short_by_time_is_an_error` | Accept the run |
| R-31 publishable results need a clean, unchanged worktree | `::test_publishable_results_are_refused_from_a_dirty_tree`, `::test_a_tree_that_changes_during_the_run_is_not_publishable`, `::test_publish_arguments` | Skip either check, or ignore untracked files |
| Final script: order, seeds, index, one held-out run, unset variables | `::test_the_final_script_runs_every_step_once_and_indexes_it` | Allow a second held-out run, or keep the variables |
| Final script: a failed dev step skips the held-out set | `::test_a_failed_dev_suite_keeps_the_held_out_set_unspent` | Continue after the failure |
| Final script: preflight refusals, busy machine, dry run | `::test_the_final_script_stops_before_any_run`, `::test_a_busy_process_stops_the_final_run`, `::test_a_dry_run_is_small_dev_only_and_never_publishable` | Lose the preflight exit code |

## R-33 and R-34, replay fidelity

Each fault was observed failing in a temporary copy.

| Requirement | Test | Fault that must fail |
|---|---|---|
| R-33 the label, `replay` and the dashboard replay recognise a recurring acceptance failure, also from an older export | `integration/cli/test_replay_recurrence.py::test_a_recurring_acceptance_failure_is_recognised_everywhere` | Leave the replayed message empty, or compare it with an older capture as is |
| R-33 every built-in check has the same identity when replayed | `integration/cli/test_replay_recurrence.py::test_every_check_replays_to_the_same_identity`, `::test_a_user_case_answered_with_a_redirect_is_not_a_refusal` | Judge a 3xx on one path only |
| R-33 a check that the replay did not run is not reported as repaired | `integration/cli/test_replay_recurrence.py::test_a_check_that_the_replay_did_not_run_is_not_reported_as_repaired` | Exit 0 |
| R-34 a minimized undecodable body is stored, exported and replayed byte for byte | `integration/cli/test_raw_bodies.py::test_a_minimized_undecodable_body_is_stored_exported_and_replayed_exactly` | Store replacement characters, or drop the bytes from either export |
| R-34 malformed JSON, NUL and UTF-16 bodies; masking; cap; sizes; older rows | `unit/engine/test_body_encoding.py` | Store malformed JSON without its flag, or skip masking in storage |

## R-35 and R-36, volatile paths and the held-out guard

Each fault was observed failing in a temporary copy.

| Requirement | Test | Fault that must fail |
|---|---|---|
| R-35 each path has its source and the changes it hid, and a type change at a detected or heuristic path is still reported | `unit/analysis/test_regression.py::test_each_volatile_path_says_where_it_came_from_and_what_it_hid`, `::test_a_configured_object_counts_each_change_under_it`, `::test_a_change_that_is_reported_anyway_is_not_counted_as_hidden` | Do not count value changes, do not count type and presence changes, or let every source hide types |
| R-35 one row for a list or map, and one count for a path with two sources | `unit/analysis/test_regression.py::test_list_positions_and_data_keys_share_one_volatile_path`, `::test_a_path_that_is_configured_and_recognised_counts_once_as_configured` | Do not count value changes |
| R-35 JSON (against its schema), Markdown and HTML reports | `unit/reports/test_exports.py::test_reports_show_every_volatile_path_with_its_source_and_hidden_changes` | |
| R-35 `compare` summary and `--json`, from files and from the database | `integration/cli/test_step8_lane_data.py::test_compare_summarises_volatile_paths_and_lists_them_with_json` | |
| R-35 older comparisons load and show "unknown" | `integration/cli/test_step8_lane_data.py::test_a_comparison_stored_before_the_change_still_loads`, `unit/reports/test_exports.py::test_an_older_comparison_reports_its_volatile_paths_as_unknown` | |
| R-35 dashboard section | `web/src/fe2.test.tsx`, the two tests named R-35 | |
| R-36 any earlier evidence refuses a second run with exit 2, before anything starts | `demo/test_bench_final.py::test_earlier_held_out_evidence_refuses_a_second_run`, `::test_the_guard_check_sends_nothing` | Look only for the unpacked folder |
| R-36 a second run needs a reason and records it | `demo/test_bench_final.py::test_a_second_held_out_run_is_recorded_with_its_reason`, `::test_a_second_held_out_run_needs_a_reason`, `::test_a_suite_summary_shows_that_the_held_out_set_ran_before` | Skip the record |
| R-36 a dry run is not blocked | `demo/test_bench_final.py::test_a_dry_run_is_not_blocked_by_held_out_evidence` | |

## Step 9, documentation

All in `unit/test_docs.py`. Each fault was observed failing in a temporary copy.

| Requirement | Test | Fault that must fail |
|---|---|---|
| Local links and heading anchors resolve | `::test_local_links_and_anchors_exist` | Link to a missing file or a missing heading |
| Code references in the three guides name real files and functions | `::test_code_references_name_real_files_and_functions` | Rename a function in a reference |
| No open work markers in documents | `::test_documents_leave_nothing_to_do` | Add one |
| No personal home directory in any text file | `::test_no_file_names_a_personal_home_directory` | Add one to an archived run |
| CLAUDE.md and AGENTS.md are identical | `::test_agent_instructions_are_identical` | Change one of them |
| The attribution tables match | `::test_attribution_tables_match` | Reword a row in the README |
| The decision index lists every entry once | `::test_every_decision_is_in_the_index_once` | Remove an index line |
| Every example is linked | `::test_every_example_is_linked_from_the_readme_and_the_index` | Add an unlisted example |
| Media is used, and the GIF is under 5 MB | `::test_media_is_used_and_the_recording_is_under_5_mb` | Pad the GIF, or add an unused image |
| Every hands-on issue has a status | `::test_every_hands_on_issue_has_a_status` | Remove a status |

## I-39: SARIF locations

| Requirement | Test | Fault that must fail |
|---|---|---|
| Every result has a file and a line, and names its operation | `unit/reports/test_sarif_locations.py::test_every_result_has_a_location_and_names_its_operation`; `e2e/test_bookstore_flow.py::test_demo_ci` | Remove `locations` |
| The demo document is named from the checkout, at the operation's line | `::test_the_demo_specification_gives_its_path_and_operation_lines`, `::test_json_and_referenced_path_items`; `e2e/test_bookstore_flow.py::test_sarif_on_stdout_and_from_a_saved_run` | Skip the line lookup |
| Outside the working directory or stored: a name only, at line 1 | `::test_a_specification_outside_the_working_directory_gives_only_its_name`, `::test_a_stored_source_gives_a_name_without_its_host`, `::test_an_export_of_a_stored_run_names_the_imported_document` | Keep the full path or URL |
| Failures of one operation stay separate alerts, and rules are described | `::test_failures_on_one_line_stay_separate_alerts`, `::test_every_rule_has_the_text_code_scanning_asks_for` | Drop the fingerprint or the text |
| A credential in the file name is masked | `::test_a_credential_in_the_file_name_is_masked` | Write the name unmasked |
