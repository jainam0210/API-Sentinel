import type { Data } from '../api/client'

const date = '2026-12-18T08:30:00Z'
export const hostile = '<script>window.dashboardInjected = true; alert("dashboard XSS")</script>'
export const project: Data['Project'] = { id: 'p', name: 'Bookstore', created_at: date }
export const spec: Data['Specification'] = { id: 's', name: 'Catalog API', project_id: 'p' }
export const version: Data['SpecVersion'] = {
  id: 'v', spec_id: 's', label: 'v1.4', sha256: 'a'.repeat(64), source_kind: 'file', source_ref: 'catalog.yaml',
  openapi_version: '3.1.0', imported_at: date,
}
export const nextVersion: Data['SpecVersion'] = { ...version, id: 'v2', label: 'v2.0', sha256: 'b'.repeat(64) }
export const operation: Data['Operation'] & { description: string } = {
  operation_id: 'listBooks', method: 'GET', path: '/books', tags: ['Catalog'], summary: 'List books',
  description: 'Returns a **paginated catalog**. [Read the reference](https://example.test/catalog).',
  parameters: [{ name: 'limit', in: 'query', schema: { type: 'integer', maximum: 100 } }],
  request: {}, responses: {
    '200': { description: 'Available books', content: { 'application/json': { schema: { type: 'array' } } } },
    '400': { description: 'Invalid page size' },
  },
  security: [{ catalogKey: [] }], links: {}, unsupported: [], coverage: 0.75, failure_count: 3,
}
export const createOperation: Data['Operation'] = {
  ...operation, operation_id: 'createBook', method: 'POST', summary: 'Create a book', tags: ['Catalog', 'Writing'],
  request: { content: { 'application/json': { schema: { type: 'object' } } } },
  responses: { '201': { description: 'Created' } }, coverage: 0.5, failure_count: 0,
}
export const target: Data['SavedTarget'] = {
  id: 't', project_id: 'p', name: 'Catalog staging', env_kind: 'staging', base_url: 'https://catalog.example.test',
  authorized_by: 'QA Team', authorized_at: date, allow_private_network: false,
  extra_allowed_hosts: [], allowed_methods: ['GET', 'HEAD', 'OPTIONS', 'POST'],
}
export const production: Data['SavedTarget'] = {
  ...target, id: 'prod', name: 'Catalog production', env_kind: 'production', allowed_methods: ['GET', 'HEAD', 'OPTIONS'],
  base_url: 'https://catalog-prod.example.test',
}
const { id: discardedId, project_id: discardedProject, ...targetSnapshot } = target
void discardedId; void discardedProject
export const config: Data['RunConfig'] = {
  project_id: 'p', spec_version_id: 'v', target: targetSnapshot,
  auth: { kind: 'none', values: {}, scopes: [] },
  selection: { operation_ids: [], tags: [], methods: [], path_glob: '*', exclude: [] },
  strategies: {
    examples: { enabled: true, options: {} }, positive: { enabled: true, options: {} },
    negative: { enabled: false, options: {} }, boundary: { enabled: false, options: {} },
    stateful: { enabled: false, options: {} }, performance: { enabled: false, options: {} },
  },
  limits: {
    max_examples_per_op: 50, max_requests_total: 1000, max_run_seconds: 300,
    request_timeout_s: 10, rate_limit_rps: 2, concurrency: 1, max_request_bytes: 1048576,
    max_response_bytes: 1048576, max_stateful_steps: 10,
  },
  checks: { enabled: [], invariants: [], ignore_volatile: [] }, engine_versions: {}, seed: 42, allow_unsafe_production: false,
}
export const run: Data['RunSummary'] = {
  id: 'r', config, spec_sha256: version.sha256, environment: {}, status: 'completed',
  started_at: date, finished_at: '2026-12-18T08:31:14Z', cases: 48, failures: 3, unique_groups: 2,
  target_name: 'Catalog staging', base_url: 'https://catalog.example.test:443', strategies: ['examples', 'positive'], spec_label: 'v1.4',
  label: null, warnings: [],
}
export const baseline: Data['RunSummary'] = {
  ...run, id: 'base', started_at: '2026-12-17T08:30:00Z', finished_at: '2026-12-17T08:31:14Z', cases: 42, failures: 1, unique_groups: 1,
}
export const live: Data['RunSummary'] = {
  ...run, id: 'live', started_at: '2026-12-18T09:30:00Z', finished_at: null, status: 'running', cases: 0, failures: 0, unique_groups: 0,
}
export const failure: Data['Failure'] = {
  id: 'f', run_id: 'r', group_id: 'g', category: 'response_schema_violation', classification: 'confirmed_contract_violation',
  explanation: 'The response omitted the documented total field. The implementation or the specification may need updating.',
  check_name: 'response_schema_conformance', operation_id: 'listBooks', original_case_id: 'original',
  minimized_case_id: 'small', minimization: 'succeeded', reproducibility: 'deterministic', seed: 42, fingerprint: 'a'.repeat(40),
  timestamp: '2026-12-18T08:30:05Z', minimization_reason: 'a smaller request fails the same way',
}
const pastFailure: Data['Failure'] = { ...failure, id: 'previous', run_id: 'base' }
export const group: Data['FailureGroup'] = {
  id: 'g', project_id: 'p', fingerprint: failure.fingerprint, first_seen_run: 'base', last_seen_run: 'r',
  occurrences: 3, representative_failure_id: 'f', status: 'open',
  operation_id: 'listBooks', method: 'GET', path: '/books', category: 'response_schema_violation',
  classification: 'confirmed_contract_violation', summary: "required field 'total' missing (status 200)",
  first_seen: '2026-12-17T08:30:00Z', occurrences_in_run: null,
}
/** The groups of run r, as GET /groups?run_id=r returns them. */
export const runGroups: Data['FailureGroup'][] = [{ ...group, occurrences_in_run: 2 }, {
  ...group, id: 'g2', occurrences: 1, occurrences_in_run: 1, operation_id: 'createBook', method: 'POST',
  category: 'undocumented_status', classification: 'spec_ambiguity', summary: 'Status 422 is not documented (status 422)',
}]
const part = (json_bytes: number, nodes: number, string_length: number) => ({ json_bytes, nodes, string_length })
const size = (query: number, body: ReturnType<typeof part>): Data['RequestSize'] => ({
  path: part(0, 0, 0), query: part(query, 2, 0), headers: part(0, 0, 0), body,
  total: part(query + body.json_bytes, 2 + body.nodes, body.string_length),
})
export const original: Data['CaseRecord'] = {
  id: 'original', run_id: 'r', operation_id: 'listBooks', phase: 'positive', kind: 'positive',
  request: { method: 'GET', path_template: '/books', query: { limit: 100 }, body: { filter: 'science fiction', sort: 'published_date' }, body_truncated: false,
    size: size(13, part(51, 3, 29)) },
  response: { status: 200, size: 49, body: { items: [{ id: 42, title: 'The Left Hand of Darkness' }] }, body_truncated: false, content_type: 'application/json' },
  elapsed_ms: 48, checks: [{ name: 'response_schema_conformance', result: 'fail', message: 'Missing required field total.' }],
}
export const minimized: Data['CaseRecord'] = {
  ...original, id: 'small', request: { ...original.request, body: { filter: '' }, size: size(13, part(13, 2, 0)) },
  response: { status: 200, size: 12, body: { items: [] }, body_truncated: false, content_type: 'application/json' },
}
export const report: Data['Report'] & { coverage: Data['CoverageReport'] & {
  operations: (Data['OperationCoverage'] & { documented_statuses_observed: number })[]
} } = {
  run, failures: [failure, { ...failure, id: 'f2' }, {
    ...failure, id: 'f3', group_id: 'g2', operation_id: 'createBook', category: 'undocumented_status',
  }], groups: runGroups,
  coverage: { run_id: run.id, label: 'API specification coverage — not source code coverage', operations_tested: 2, operations_total: 2,
    operations: [
      { operation_id: 'listBooks', positive: 20, negative: 6, parameters_exercised: ['query.limit'],
        documented_statuses: ['200', '400'], observed_statuses: [200, 400], documented_statuses_observed: 2, links_exercised: [] },
      { operation_id: 'createBook', positive: 18, negative: 4, parameters_exercised: [],
        documented_statuses: ['201', '400'], observed_statuses: [201, 422], documented_statuses_observed: 1, links_exercised: ['getCreated'] },
    ] },
  performance: { run_id: run.id, operations: [
    { operation_id: 'listBooks', n: 26, min_ms: 11, max_ms: 92, mean_ms: 26, median_ms: 24,
      p95_ms: 68, p99_ms: null, error_rate: 0.08, timeout_rate: 0, requests_per_second: 1.5 },
    { operation_id: 'createBook', n: 22, min_ms: 21, max_ms: 119, mean_ms: 47, median_ms: 41,
      p95_ms: 92, p99_ms: null, error_rate: 0.04, timeout_rate: 0, requests_per_second: 1.3 },
  ] },
  limitations: ['Synthetic fixture data.'],
}
const change = { operation_id: 'listBooks', case_id: 'small' }
export const comparison: Data['RegressionReport'] = {
  id: 'cmp', project_id: 'p', run_a: 'base', run_b: 'r', kind: 'compare', newly_failing: [change],
  resolved: [{ operation_id: 'createBook', case_id: 'fixed' }], persistent: [change],
  behaviour_changed: [{ ...change, fields: { total: { old: 'integer', new: null } } }],
  status_changed: [],
  latency_changed: [{ ...change, fields: { baseline_median_ms: 24, current_median_ms: 42 } }],
  insufficient_samples: ['createBook'], unmatched: 0, no_response: 0,
  replay_omitted: 0,
}
export const diff: Data['SpecDiffReport'] = {
  id: 'd', project_id: 'p', old_version_id: 'v', new_version_id: 'v2', oasdiff_version: '1.46.0',
  changes: [
    { operation_id: 'createBook', severity: 'non_breaking', direction: 'response',
      explanation: 'The response documents a new optional publisher field.', old: null, new: { publisher: { type: 'string' } } },
    { operation_id: 'listBooks', severity: 'breaking', direction: 'request',
      explanation: 'The maximum page size dropped. Clients that requested up to 100 items must now request 50 or fewer.',
      old: { name: 'limit', maximum: 100 }, new: { name: 'limit', maximum: 50 } },
  ],
}
export const settings = { retention_runs: 20, max_concurrent_runs: 1, data_dir: '/home/user/.local/share/api-sentinel' }
export const exportResponse: Data['Export'] = { format: 'json', media_type: 'application/json', content: '{"ok":true}' }
export const event = (seq: number, type: Data['Event']['type'], payload: Data['Event']['payload'] = {}): Data['Event'] => ({
  run_id: live.id, seq, type, payload, ts: live.started_at!,
})
export const frame = (item: Data['Event'], eol = '\n') =>
  [`id: ${item.seq}`, `event: ${item.type}`, `data: ${JSON.stringify(item)}`, '', ''].join(eol)

export const fixtureResponses: Record<string, object> = {
  '/projects': [project], '/specs': [spec], '/specs/s/versions': [version, nextVersion],
  '/specs/s/versions/v/operations': [operation, createOperation],
  '/specs/s/versions/v2/operations': [operation, createOperation],
  '/targets': [target, production], '/configs': [{ id: 'cfg', name: 'Catalog smoke check', config }],
  '/runs': [run, baseline], '/runs/r': run, '/runs/base': baseline, '/runs/live': live,
  '/runs/r/cases': [original, minimized], '/failures': [failure, pastFailure], '/failures/f': failure,
  '/groups': runGroups, '/groups/g': group, '/compare': [comparison], '/compare/cmp': comparison,
  '/diffs': [diff], '/diffs/d': diff, '/reports/r': report, '/settings': settings,
}
