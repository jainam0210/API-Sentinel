# Step 4 hands-on issues

Found by using the product by hand in Step 4. All 32 were fixed in Step 5. `[bug]`, `[ux]`, `[ui]`, `[docs]` and
`[test]` give the kind. Each entry keeps its original wording, followed by its status, its decision and its main tests.
[tests/README.md](tests/README.md) lists every test.

- I-01 [bug] `api-sentinel test` against an unreachable target (nothing on :8081) hangs silently instead of exiting 3 · CLI/engine · fail within the request timeout, exit 3, "target unreachable: <url>"
  - **Fixed in Step 5.** D-log-59, corrected by D-log-74. Tests: `tests/integration/cli/test_step5_cli.py::test_an_unreachable_target_stops_at_the_first_connection`.
- I-02 [ux] `api-sentinel test` prints nothing while running, so a slow run looks hung · CLI · progress on stderr (operation, cases done, failures)
  - **Fixed in Step 5.** Tests: `tests/integration/cli/test_step5_cli.py::test_progress_reports_phase_operation_and_counts_on_stderr`.
- I-03 [ux] Most options in `test --help` have no description; allowed values for --auth, --strategies, --format not shown · CLI help · one-line description, allowed values, example for every option
  - **Fixed in Step 5.** Tests: `tests/integration/cli/test_step5_cli.py::test_every_argument_and_option_has_help_with_an_example`.
- I-04 [ux] CLI --auth accepts only bearer:env:VAR; API key/basic/headers need TOML and nothing points to examples/bookstore.toml · CLI · support more kinds on the CLI or point help/error to the example config
  - **Fixed in Step 5.** Tests: `tests/integration/cli/test_step5_cli.py::test_auth_accepts_api_key_and_basic`.
- I-05 [ux] README did not explain make dev vs docker compose, demo APIs or CLI usage (quick fix added) · README.md · verify every example runs as written
  - **Fixed in Step 5.** Tests: `tests/e2e/test_readme.py`.
- I-06 [ux] Test Runs list shows raw run IDs only · Runs view · show project, spec version, strategies and a readable name/time
  - **Fixed in Step 5.** D-log-57. Tests: `tests/integration/cli/test_step5_cli.py::test_runs_carry_a_label_target_url_strategies_and_spec_label`, `web/src/fe2.test.tsx`, `web/e2e/fe2.spec.ts`.
- I-07 [ux] Target column shows "127.0.0.1" without port; runs against :8081 and :8082 look identical · Runs view and everywhere a target is shown · show full base URL incl. port
  - **Fixed in Step 5.** D-log-57. Tests: `tests/integration/cli/test_step5_cli.py::test_runs_carry_a_label_target_url_strategies_and_spec_label`, `web/src/fe2.test.tsx`, `web/e2e/fe2.spec.ts`.
- I-08 [ui] Add a dark / light mode toggle (remember the choice; follow system default) · whole dashboard · toggle in the header or Settings
  - **Fixed in Step 5.** D-log-63. Tests: `web/src/fe1.test.tsx`, `web/e2e/fe1.spec.ts`.
- I-09 [ux] "Authorized by" field has no hint of what to enter · Add target dialog · placeholder/help text "Your name — the person who confirms you may test this API"
  - **Fixed in Step 5.** D-log-63. Tests: `web/src/fe1.test.tsx`, `web/e2e/fe1.spec.ts`.
- I-10 [ux] Allowed methods default to GET/HEAD/OPTIONS even for Local targets, so a first run silently skips all write operations and stateful tests · Add target dialog · for Local/Test targets default to all methods except TRACE, keep safe-only default for Staging/Production, and warn on the run page when strategies need methods the target doesn't allow
  - **Fixed in Step 5.** D-log-58 and D-log-63. Tests: `tests/integration/server/test_step5_api.py::test_server_defaults_follow_the_environment`, `web/src/fe1.test.tsx`, `web/e2e/fe1.spec.ts`, `web/e2e/fe2.spec.ts`, `web/src/fe2.test.tsx`.
- I-11 [ux] No help on form fields: add an (i) info icon to every field in Add target, Run configuration (selection, budgets and limits, authentication) and Settings, with a tooltip saying what the field means, accepted format, a valid example and the default · whole dashboard · tooltip reachable by keyboard focus and mouse hover
  - **Fixed in Step 5.** D-log-63. Tests: `web/src/fe1.test.tsx`, `web/e2e/fe1.spec.ts`.
- I-12 [ux] Key reference accepts "BOOK_KEY" without the required "env:" prefix and gives no inline validation · Run config → Authentication · validate format inline: "Use env:VARIABLE or session:ID"
  - **Fixed in Step 5.** D-log-63. Tests: `tests/integration/server/test_step5_api.py::test_a_bad_credential_reference_says_how_to_write_it_without_echoing`, `web/src/fe1.test.tsx`, `web/e2e/fe1.spec.ts`, `web/src/fe2.test.tsx`, `web/e2e/fe2.spec.ts`.
- I-13 [ux] API key "Key name" is empty with no hint; a missing header name silently sends no key · Run config → Authentication · required field, placeholder "X-API-Key", default from the spec's securitySchemes if present
  - **Fixed in Step 5.** D-log-57. Tests: `tests/integration/server/test_step5_api.py::test_versions_and_operations_name_their_security_schemes`, `web/src/fe1.test.tsx`, `web/src/fe2.test.tsx`, `web/e2e/fe1.spec.ts`, `web/e2e/fe2.spec.ts`.
- I-14 [ux] Default rate limit 2 req/s with 1,000 requests and 300 s duration means a default run cannot finish · Run config → Budgets · default rate limit higher for Local targets (e.g. 20), and warn when total requests ÷ rate exceeds the run duration
  - **Fixed in Step 5.** D-log-58 and D-log-60. Tests: `tests/integration/server/test_step5_api.py::test_server_defaults_follow_the_environment`, `web/src/fe2.test.tsx`, `web/e2e/fe2.spec.ts`.
- I-15 [ux] Failures with minimization "not_attempted" (all getBook failures) show no minimization info or reason · Failure inspector · always show status + reason, e.g. "not attempted: GET with no body / stateful step"
  - **Fixed in Step 5.** D-log-57. Tests: `tests/integration/cli/test_step5_cli.py::test_minimization_reasons`, `web/src/fe2.test.tsx`, `web/e2e/fe2.spec.ts`.
- I-16 [ux] One request (createBook case 0090…) produced two separate failures (unexpected_server_error and undocumented_status) shown as unrelated items · Failures list · link failures from the same request or show them together
  - **Fixed in Step 5.** D-log-63. Tests: `web/src/fe1.test.tsx`, `web/e2e/fe1.spec.ts`.
- I-17 [ux] Unique failure groups are listed by raw ID only · Run results → Unique failure groups (and the Failures page) · each row shows: METHOD /path (e.g. GET /books/{book_id}), category chip (e.g. Response schema violation), classification chip (contract violation / implementation defect / spec ambiguity), a one-line summary from the explanation (e.g. "required field 'isbn' missing", "500 on POST /books"), occurrences, first seen; sorted by severity then occurrences; group ID only as small secondary text or tooltip
  - **Fixed in Step 5.** D-log-57. Tests: `tests/integration/server/test_step5_api.py::test_failure_groups_describe_themselves_and_count_this_run`, `web/src/fe2.test.tsx`, `web/e2e/fe2.spec.ts`.
- I-18 [ux] Failure categories are plain counts; clicking one does nothing · Run results → Failure categories · clicking a category filters the failure groups/failures to that category
  - **Fixed in Step 5.** D-log-63. Tests: `web/src/fe1.test.tsx`, `web/e2e/fe1.spec.ts`.
- I-19 [ux] On a run's results page, failure categories total 14 but failure group occurrences total 17 with no explanation (groups appear to count occurrences across all runs in the project) · Run results · show "in this run" and "across project" counts separately, or label the column clearly
  - **Fixed in Step 5.** D-log-57. Tests: `tests/integration/server/test_step5_api.py::test_failure_groups_describe_themselves_and_count_this_run`, `web/src/fe2.test.tsx`, `web/e2e/fe2.spec.ts`.
- I-20 [ux] Exported cURL uses placeholder API_SENTINEL_X_API_KEY but never says it should hold the value of the run's credential (env:BOOK_KEY) · Failure inspector → Export cURL · show a note above the command: "Set API_SENTINEL_X_API_KEY to the value of BOOK_KEY before running", or name the placeholder after the reference
  - **Fixed in Step 5.** D-log-57. Tests: `tests/integration/server/test_step5_api.py::test_curl_exports_say_what_each_variable_holds`, `web/src/fe2.test.tsx`, `web/e2e/fe2.spec.ts`.
- I-21 [ux] Baseline/current run pickers list raw run IDs only · Regressions → Compare runs · each option shows target name + base URL (e.g. "defective · 127.0.0.1:8081"), strategies, failure count and time; newest first; optional run name/label
  - **Fixed in Step 5.** D-log-57. Tests: `web/src/fe2.test.tsx`, `web/e2e/fe2.spec.ts`.
- I-22 [ux] Comparison result shows which findings are new / resolved / persistent but not why · Regressions → result · per finding: METHOD /path, category, the explanation text, and baseline vs current evidence side by side (status code, content type, failing field/schema path, latency); for "resolved" say what changed (e.g. "500 → 201"); link to both failures in the inspector
  - **Fixed in Step 5.** D-log-57 and D-log-62. Tests: `tests/integration/server/test_step5_api.py::test_comparison_findings_carry_both_sides_of_the_evidence`, `web/src/fe2.test.tsx`, `web/e2e/fe2.spec.ts`.
- I-23 [ux] "Data directory /tmp" shows only the folder, not the database file in use · Settings → Data storage · show the full database path (e.g. /tmp/sentinel-handson.db) and its size
  - **Fixed in Step 5.** D-log-57. Tests: `tests/integration/server/test_step5_api.py::test_settings_report_the_database_file_and_its_size`, `web/src/fe2.test.tsx`, `web/e2e/fe2.spec.ts`.
- I-24 [ui] "Maximum concurrent runs" sits under "Run retention" although it is unrelated · Settings · move it to its own "Execution" section
  - **Fixed in Step 5.** D-log-63. Tests: `web/src/fe1.test.tsx`, `web/e2e/fe1.spec.ts`.
- I-25 [ux] GC reports "Removed 0 case records" with no reason (verified: GC itself works — it removed exactly 707 non-corpus cases once an older run in the same project was eligible) · Settings / api-sentinel gc · explain the result, e.g. "8 runs checked: newest 1 per project kept in full; older runs have only protected cases (failures + replay corpus)"
  - **Fixed in Step 5.** D-log-57. Tests: `tests/integration/server/test_step5_api.py::test_cleanup_is_reported_per_project`, `web/src/fe2.test.tsx`, `web/e2e/fe2.spec.ts`.
- I-26 [ux] Docker and `make dev` use separate databases with no explanation · README / Settings · document it and show how to share one database (mount the host data folder or set API_SENTINEL_DB)
  - **Fixed in Step 5.** Tests: `tests/unit/test_compose.py::test_readme_shows_how_docker_can_use_the_database_on_the_host`.
- I-27 [docs] Remove the manual screen-reader review commitment from D-log-55; docs must not claim screen-reader support · docs/DESIGN_DECISIONS.md, README, guides · describe only keyboard navigation and the automated axe checks
  - **Fixed in Step 5.** D-log-56. Tests: `tests/unit/test_design_log.py`.
- I-28 [bug] CLI `test` on a loopback URL creates a target allowing only GET/HEAD/OPTIONS, silently skips every write operation (createBook, updateBook, deleteBook, createOrder, reset got 0 cases), reports "limitations": [] and exits 0 against the defective API · CLI target defaults / run summary · loopback targets default to all methods except TRACE; any operation skipped by method policy is listed in limitations with the reason; if a requested strategy could not run on N operations, say so in the summary
  - **Fixed in Step 5.** D-log-58 and D-log-60. Tests: `tests/integration/cli/test_step5_cli.py::test_loopback_urls_send_writes_by_default`.
- I-29 [ux] Operations whose security scheme isn't covered by the configured auth (getOrder, getUser need Bearer; only an API key was given) only ever get 401 and nothing warns · CLI and run config · warn before the run: "2 operations require Bearer auth, which is not configured", and list it in limitations
  - **Fixed in Step 5.** D-log-60. Tests: `tests/integration/cli/test_step5_cli.py::test_uncovered_security_is_warned_before_the_run_and_listed`.
- I-30 [ux] `api-sentinel test` prints the entire JSON report to stdout · CLI · print a short summary (cases, failures by category, groups, skipped operations, report paths); full JSON only in --report-dir or with --json
  - **Fixed in Step 5.** D-log-61. Tests: `tests/integration/cli/test_step5_cli.py::test_the_default_output_is_a_short_summary`.
- I-31 [ux] CLI-created target is named "127.0.0.1" (no port) with allow_private_network false although the URL is loopback · CLI target creation · name it after the full base URL incl. port; loopback is local by definition
  - **Fixed in Step 5.** D-log-58. Tests: `tests/integration/cli/test_step5_cli.py::test_cli_targets_are_named_after_the_full_base_url`.
- I-32 [ux] Retention is per project but nothing says so; the CLI silently files runs under its own project, so GC "does nothing" from the user's point of view · Settings / CLI / README · say "per project" in Settings and in GC output; let `test --save` choose the project (--project NAME) and print which project it used
  - **Fixed in Step 5.** D-log-57. Tests: `tests/integration/server/test_step5_api.py::test_cleanup_is_reported_per_project`, `web/src/fe2.test.tsx`, `web/e2e/fe2.spec.ts`.

## Step 10 acceptance walkthrough issues

- I-33 [ux] cURL, pytest and other exports name the placeholder variable for the Authorization header API_SENTINEL_TOKEN, the same name as the server's access token, so exporting it and then starting `api-sentinel serve` in that shell turns token authentication on by accident · exports · derive the name from the header like the others (API_SENTINEL_AUTHORIZATION), and never emit a name the tool itself reads
  - **Fixed in Step 10.** D-log-87. Tests: `tests/unit/reports/test_exports.py`, "I-33", `tests/integration/server/test_step5_api.py::test_curl_exports_say_what_each_variable_holds`.
- I-34 [ux] The Header references field does not show how to write an identifier header, and a line in the TOML file syntax from the README is refused without saying what to write instead · Run config → Authentication · two-line example in the help text and tooltip, a message that gives the line form, and one sentence in README "Credentials"
  - **Fixed in Step 10.** D-log-88. Tests: `web/src/fe1.test.tsx`, "I-34".
- I-35 [bug] A custom header named exactly Seed, in any case, breaks building an export; so do other names that match a field of a record, such as Method, Status or Total · custom headers and API keys sent in a header, query parameter or cookie · refuse such a name, naming the header and saying why, and leave masking unchanged
  - **Fixed in Step 10.** D-log-89. Tests: `web/src/fe1.test.tsx`, "I-35", `tests/integration/server/test_step5_api.py::test_a_credential_header_named_like_a_record_field_is_refused`, `tests/integration/cli/test_step5_cli.py::test_a_reserved_credential_name_is_refused_before_any_request`, `tests/unit/test_record_keys.py`.
- I-36 [bug] The Header references field drops everything after a second = without saying so, so X=env:A=junk is accepted as X=env:A · dashboard, server and TOML [auth.values] · refuse the line with a field message that names it, and refuse it in validation too
  - **Fixed in Step 10.** D-log-90. Tests: `web/src/fe1.test.tsx`, "I-36", `tests/integration/server/test_step5_api.py::test_a_header_reference_with_a_second_equals_sign_is_refused`, `tests/integration/cli/test_step5_cli.py::test_a_toml_header_reference_with_a_second_equals_sign_is_refused`. The name of an API key sent in a header is refused too (`test_an_api_key_header_name_with_an_equals_sign_is_refused`, in both files).

## Deferred after the Step 10 audit

The Codex audit of I-35 found these. Both are on `main` too, so neither comes from this branch.

- I-37 [bug] A number that equals a credential is not masked when stored data is compared or written out again, unless a configured header name matches its key. Capture masks it when first recorded, so this needs a number stored before it became the credential, for example before a rotation · stored-run comparisons and their exports · match numbers at every serialization boundary and keep typed counts and measurements
  - **Open, deferred.** Predates this branch. Deferred with the owner's approval: the fix changes masking, which this branch leaves as it was after the audit withdrew its first I-35 fix.
- I-38 [test] No test binds valid request, response and check rows that still hold a credential. The canary writes either reach the row types already cleaned or use invalid records, which exercise only the fallback · `tests/security/test_store.py`, `tests/integration/test_round1.py` and Q51 in `docs/TECHNICAL_QA.md` · bind valid, separately seeded records under credential scope, read them back in a fresh session, and cover events, statistics and comparisons
  - **Open, deferred.** Predates this branch. Deferred with the owner's approval: it tests the same masking boundaries as I-37 and belongs with that work.

## Found by the hosted demo workflow

- I-39 [bug] GitHub code scanning rejects the SARIF report of the defective demo: "locationFromSarifResult: expected at least one location". The correct demo has no results, so it uploaded · `.github/workflows/sentinel-demo.yml`, SARIF export · give every result a physical location in the OpenAPI document, and keep the operation as a logical location
  - **Fixed in `fix/sarif-locations`.** D-log-91. Tests: `tests/unit/reports/test_sarif_locations.py`, `tests/e2e/test_bookstore_flow.py::test_demo_ci`, `::test_sarif_on_stdout_and_from_a_saved_run`. The hosted upload has not been repeated yet.
