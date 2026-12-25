// Credential names that are refused. The same names as
// src/api_sentinel/contracts/record_keys.py, which a Python test compares with this list.
export const recordKeys = new Set(`
allow_private_network allow_unsafe_production allowed_methods api-sentinel assert assertion auth
authorization_scheme authorized_at authorized_by base_url baseline behaviour_changed body
body_encoding body_size body_truncated boundary case case_id cases category changes check_name
checks classification cleanup code complete concurrency config content_type coverage created
current declared deleted direction documented_statuses documented_statuses_observed
duration_seconds dynamic_keys elapsed_ms enabled engine_versions env_kind environment error_rate
examples exclude expectation explanation extra_allowed_hosts failed failure failure_id failures
fields fingerprint finished_at first_seen first_seen_run group_id groups headers hypothesis id
ignore_volatile incomplete insufficient_samples invariants json_bytes kind label last_seen_run
latency_changed lifecycle limitations limits link_hits links_exercised location
max_examples_per_op max_ms max_request_bytes max_requests_total max_response_bytes
max_run_seconds max_stateful_steps mean_ms median_ms message method methods min_ms minimization
minimization_reason minimized_case_id minimized_size n name negative new new_version_id
newly_failing no_response nodes oasdiff_version observed_statuses occurrences occurrences_in_run
old old_version_id openapi-spec-validator operation operation_id operation_ids operations
operations_tested operations_total options original_case_id original_size os p95_ms p99_ms
parameters_exercised passed path path_glob path_template payload performance persistent phase
phases positive presence_changes project_id pruned python query rate_limit_rps reason ref
refused removed replay_omitted representative_failure_id reproducibility reproduction request
request_timeout_s requests requests_per_second resolved response restarts result run run_a run_b
run_id schema_path schemathesis scopes seed selection seq sequence_id severity size skipped
skipped_reason source spec_label spec_sha256 spec_version_id specification started_at stateful
stateful_minimization status status_changed step_index still_present stopped strategies
string_length summary tags target target_name teardown tested_operations timeout_rate timestamp
total ts type type_changes unconfirmed unevaluated_thresholds unidentified unique_groups
unmatched unverified value_changes values volatile_paths warning warnings
`.trim().split(/\s+/))

const places = { header: ['Header', 'header'], query: ['Query parameter', 'parameter'], cookie: ['Cookie', 'cookie'] }

/** Why a credential of this name is refused, or nothing when it is accepted. */
export const nameRefusal = (name: string, place: keyof typeof places = 'header') => {
  if (!recordKeys.has(name.toLowerCase())) return undefined
  const [label, noun] = places[place]
  return `${label} ${name} cannot carry a credential: API Sentinel's records use a field of that name, and masking the ${noun} would mask the field too`
}
