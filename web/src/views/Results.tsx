import { useRef } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { api, runPath, value } from '../api/client'
import type { Data } from '../api/client'
import { Badge, coverageLabel, Empty, list, Metrics, Page, Panel, QueryState, stamp, Table, words } from '../components/dashboard'
import { explorerLink } from '../components/selectors'
import { Button } from '../components/ui/button'
import { activeRun } from './Runs'
import { FailureTable } from './Failures'

type CoverageData = Data['CoverageReport']

function Coverage({ report }: { report: CoverageData }) {
  return <Panel title="Coverage">
    <p className="coverage-label">{coverageLabel}</p>
    <p><strong>{report.operations_tested} / {report.operations_total}</strong> operations tested</p>
    {report.operations.length ? <Table headings={['Operation', 'Positive', 'Negative', 'Parameters exercised', 'Observed statuses', 'Documented statuses', 'Links exercised']}>
      {report.operations.map(row => <tr key={row.operation_id}>
        <td><code>{row.operation_id}</code></td><td>{row.positive}</td><td>{row.negative}</td>
        <td>{list(row.parameters_exercised)}</td><td>{list(row.observed_statuses)}</td>
        <td>{list(row.documented_statuses)}{row.documented_statuses_observed !== undefined
          && <small>{row.documented_statuses_observed} / {row.documented_statuses.length} observed</small>}</td>
        <td>{list(row.links_exercised)}</td>
      </tr>)}
    </Table> : <Empty>No operation coverage recorded.</Empty>}
  </Panel>
}

function Latency({ operations }: { operations: Data['OperationPerf'][] }) {
  const samples = operations.filter(op => op.n > 0)
  return <Panel title="Latency by operation">{samples.length ? <>
    <div className="chart" role="group" aria-label="Latency chart comparing median and p95 in milliseconds">
      <ResponsiveContainer width="100%" height={Math.min(420, Math.max(180, 44 * samples.length + 70))}>
        <BarChart data={samples} layout="vertical" margin={{ left: 8, right: 16 }}>
          <CartesianGrid strokeDasharray="3 3" horizontal={false} />
          <XAxis type="number" unit=" ms" />
          <YAxis type="category" dataKey="operation_id" width={126} interval={0} />
          <Legend />
          <Tooltip isAnimationActive={false} formatter={value => `${value} ms`} />
          <Bar dataKey="median_ms" name="Median" fill="#17816c" isAnimationActive={false} />
          <Bar dataKey="p95_ms" name="P95" fill="#406fb1" isAnimationActive={false} />
        </BarChart>
      </ResponsiveContainer>
    </div>
    <Table headings={['Operation', 'Samples', 'Min', 'Max', 'Mean', 'Median', 'P95', 'P99', 'Errors', 'Timeouts', 'Req/s']} label="Latency measurements">
      {samples.map(op => <tr key={op.operation_id}><td><code>{op.operation_id}</code></td><td>{op.n}</td>
        {[op.min_ms, op.max_ms, op.mean_ms, op.median_ms, op.p95_ms].map((ms, index) => <td key={index}>{ms.toFixed(1)} ms</td>)}
        <td>{op.p99_ms === null ? 'n/a (n<100)' : `${op.p99_ms.toFixed(1)} ms`}</td>
        <td>{(op.error_rate * 100).toFixed(1)}%</td><td>{(op.timeout_rate * 100).toFixed(1)}%</td>
        <td>{op.requests_per_second == null ? 'n/a' : op.requests_per_second.toFixed(2)}</td></tr>)}
    </Table>
  </> : <Empty>No latency samples recorded.</Empty>}</Panel>
}

const cleanupTitles: [string, string][] = [
  ['created', 'created'], ['deleted', 'deletes accepted'], ['removed', 'confirmed removed'],
  ['still_present', 'accepted but still present'], ['unverified', 'removal not verified'],
  ['teardown', 'of them at teardown'], ['unconfirmed', 'unconfirmed leftovers'],
  ['unidentified', 'unidentified'], ['failed', 'failed deletes'], ['refused', 'refused deletes'],
]

function phaseFacts(phase: Data['PhaseSummary']): [string, string][] {
  const facts: [string, string][] = []
  if (phase.label) facts.push(['Label', phase.label])
  if (phase.stopped) facts.push(['Stopped early', phase.stopped])
  if (phase.skipped_reason) facts.push(['Not run', phase.skipped_reason])
  if (phase.lifecycle) facts.push(['Lifecycle', phase.lifecycle])
  if (phase.skipped) facts.push(['Skipped cases', String(phase.skipped)])
  if (phase.requests != null) facts.push(['Measurement', `${phase.requests} requests in ${phase.duration_seconds?.toFixed(2)} s`
    + ` at ${phase.requests_per_second?.toFixed(2)} req/s, concurrency ${phase.concurrency}`])
  const replayed = phase.reproduction
  if (replayed && Object.values(replayed).some(Boolean)) {
    facts.push(['Reproduction', `${replayed.complete ?? 0} measured with three replays, ${replayed.incomplete ?? 0} incomplete`])
  }
  const cleanup = phase.cleanup
  if (cleanup && Object.keys(cleanup).length) {
    facts.push(['Cleanup', cleanupTitles.map(([key, title]) => `${title} ${cleanup[key] ?? 0}`).join(', ')])
  }
  if (phase.stateful_minimization) facts.push(['Stateful minimization', phase.stateful_minimization])
  return facts
}

function Phases({ phases }: { phases: Data['PhaseSummary'][] }) {
  const reported = phases.map(phase => ({ name: phase.phase, facts: phaseFacts(phase) })).filter(phase => phase.facts.length)
  return <Panel title="Engine phases">{reported.length ? reported.map(({ name, facts }) => <section key={name} aria-label={`${name} phase`}>
    <h3 className="sentence-case">{words(name)}</h3>
    <dl className="details">{facts.flatMap(([title, fact]) => [<dt key={title}>{title}</dt>, <dd key={`${title} value`}>{fact}</dd>])}</dl>
  </section>) : <Empty>No phase had anything to report.</Empty>}</Panel>
}

const plural = (count: number, word: string) => `${count} ${word}${count === 1 ? '' : 's'}`

function ResultDetails({ report }: { report: Data['Report'] }) {
  const { run, failures, groups, coverage, performance } = report
  const [params, setParams] = useSearchParams()
  const allCategories = useRef<HTMLButtonElement>(null)
  const endpoints = new Set([
    ...coverage.operations.map(op => op.operation_id), ...performance.operations.map(op => op.operation_id),
    ...failures.map(failure => failure.operation_id),
  ])
  const perfByOperation = new Map(performance.operations.map(operation => [operation.operation_id, operation]))
  const endpointFailures = new Map<string, number>()
  const categories = new Map<string, number>()
  for (const failure of failures) {
    endpointFailures.set(failure.operation_id, (endpointFailures.get(failure.operation_id) ?? 0) + 1)
    categories.set(failure.category, (categories.get(failure.category) ?? 0) + 1)
  }
  // The chosen category lives in the address, so a filtered view can be shared and reloaded.
  const requested = params.get('category') ?? ''
  const category = categories.has(requested) ? requested : ''
  const shownFailures = category ? failures.filter(failure => failure.category === category) : failures
  const shownGroupIds = new Set(shownFailures.map(failure => failure.group_id))
  const shownGroups = category ? groups.filter(group => shownGroupIds.has(group.id)) : groups
  const filter = (next: string) => setParams(previous => {
    const updated = new URLSearchParams(previous)
    if (next) updated.set('category', next)
    else updated.delete('category')
    return updated
  }, { replace: true })
  return <>
    {activeRun(run.status) && <p className="notice info">This run is active. Results may be partial.</p>}
    {run.config.allow_unsafe_production && <p className="notice danger">Unsafe production override enabled for this run.</p>}
    <Metrics items={[[ 'Status', <Badge value={run.status} /> ], [ 'Cases', run.cases ], [ 'Passed', run.passed ?? '—' ],
      [ 'Failure observations', run.failures ], [ 'Unique failure groups', run.unique_groups ]]} />
    <Panel title="Run summary">
      <dl className="details"><dt>Target</dt><dd>{run.config.target.name} <Badge value={run.config.target.env_kind} /></dd>
        <dt>Seed</dt><dd>{run.config.seed ?? '—'}</dd><dt>Started</dt><dd>{stamp(run.started_at)}</dd>
        <dt>Finished</dt><dd>{stamp(run.finished_at)}</dd><dt>Spec SHA-256</dt><dd><code>{run.spec_sha256}</code></dd></dl>
      {!!report.limitations.length && <details><summary>Limitations</summary><ul>{report.limitations.map(item => <li key={item}>{item}</li>)}</ul></details>}
    </Panel>
    <Panel title="Per-endpoint results">{endpoints.size ? <Table headings={['Operation', 'Latency samples', 'Failures', 'Median latency']}>
      {[...endpoints].map(id => {
        const perf = perfByOperation.get(id)
        return <tr key={id}><td><Link to={explorerLink(run.config.project_id, run.config.spec_version_id, id)}><code>{id}</code></Link></td>
          <td>{perf?.n ?? '—'}</td><td>{endpointFailures.get(id) ?? 0}</td>
          <td>{perf ? `${perf.median_ms.toFixed(1)} ms` : '—'}</td></tr>
      })}
    </Table> : <Empty>No endpoint results recorded.</Empty>}</Panel>
    <div className="two-column">
      <Panel title="Failure categories">{categories.size ? <>
        <p className="muted">Choose a category to show only its failure groups and observations.</p>
        <ul className="plain-list filter-list" aria-label="Filter by failure category">
          <li><button ref={allCategories} type="button" className="filter-button" aria-pressed={!category} onClick={() => filter('')}>
            <span>All categories</span><strong>{failures.length}</strong></button></li>
          {[...categories].sort((a, b) => b[1] - a[1]).map(([name, count]) => <li key={name}>
            <button type="button" className="filter-button" aria-pressed={category === name} onClick={() => filter(category === name ? '' : name)}>
              <span className="sentence-case">{words(name)}</span><strong>{count}</strong></button>
          </li>)}</ul></> : <Empty>No failure observations.</Empty>}</Panel>
      <Panel title="Unique failure groups">{shownGroups.length ? <ul className="plain-list">
        {shownGroups.map(group => <li key={group.id} className="line row">
          <Link to={`/failures/groups/${encodeURIComponent(group.id)}`}>Group {group.id}</Link>
          <span>{group.occurrences} {group.occurrences === 1 ? 'occurrence' : 'occurrences'} <Badge value={group.status} /></span>
        </li>)}</ul> : <Empty>No failure groups.</Empty>}</Panel>
    </div>
    {category && <div className="filter-status notice info" role="status">
      <span>Showing {plural(shownGroups.length, 'failure group')} and {plural(shownFailures.length, 'failure observation')} in <strong className="sentence-case">{words(category)}</strong>.</span>
      {/* This button disappears with the filter, so focus moves to the list. */}
      <Button onClick={() => { filter(''); allCategories.current?.focus() }}>Show all categories</Button>
    </div>}
    <Panel title="Failure observations in this run">
      <FailureTable failures={shownFailures} related={failures} showRun={false} />
    </Panel>
    <Phases phases={report.phases ?? []} />
    <Latency operations={performance.operations} />
    <Coverage report={coverage} />
  </>
}

export function Results() {
  const { runId = '' } = useParams()
  const query = useQuery({
    queryKey: ['report', runId],
    queryFn: async ({ signal }) => value(await api.GET('/api/v1/reports/{run_id}', { params: runPath(runId), signal })),
  })
  const run = query.isError ? undefined : query.data?.run
  return <>
    <Page title="Run results" description={`Run ${runId}`} back={{ to: '/runs', text: 'Test Runs' }} actions={run && <>
      <Button asChild><Link to={`/runs/${encodeURIComponent(runId)}/live`}>Live view</Link></Button>
      <Button asChild><Link to={'/regressions?' + new URLSearchParams({ project: run.config.project_id, current: runId })}>Compare run</Link></Button>
      <Button asChild skin="primary"><Link to={'/reports?' + new URLSearchParams({ run: runId })}>Export report</Link></Button>
    </>} />
    <QueryState query={query} loading="run results" missing={{ message: 'Run not found.', to: '/runs', label: 'Back to test runs' }}>
      {query.data ? <ResultDetails report={query.data} /> : <Empty>No results available.</Empty>}
    </QueryState>
  </>
}
