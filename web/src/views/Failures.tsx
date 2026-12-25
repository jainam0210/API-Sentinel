import { useMutation, useQuery } from '@tanstack/react-query'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import { Download, RotateCcw } from 'lucide-react'
import { api, download, failurePath, projectQuery, runPath, useGroups, useRun, useRuns, value } from '../api/client'
import type { Data } from '../api/client'
import { Badge, Code, Empty, ErrorText, Metrics, Page, Panel, QueryState, stamp, Table, words } from '../components/dashboard'
import { endpointOf, FailureGroups, GroupChips, PlaceholderNotes } from '../components/groups'
import { RunLink } from '../components/runs'
import { explorerLink, ProjectSelect } from '../components/selectors'
import { Button } from '../components/ui/button'

export function useFailures(project: string, enabled = true) {
  return useQuery({
    queryKey: ['failures', project], enabled,
    queryFn: async ({ signal }) => value(await api.GET('/api/v1/failures', { params: projectQuery(project), signal })),
  })
}

const requestKey = (failure: Data['Failure']) => `${failure.run_id}\u0000${failure.original_case_id}`

/** Other failures observed on the same request: same run and same original case. */
export function sameRequest(failure: Data['Failure'], candidates: readonly Data['Failure'][]) {
  return candidates.filter(item => item.id !== failure.id && requestKey(item) === requestKey(failure))
}

/** Keeps the first-seen order but places failures from one request next to each other. */
export function bySameRequest(failures: readonly Data['Failure'][]) {
  const requests = new Map<string, Data['Failure'][]>()
  for (const failure of failures) requests.set(requestKey(failure), [...requests.get(requestKey(failure)) ?? [], failure])
  return [...requests.values()].flat()
}

function SameRequest({ others }: { others: Data['Failure'][] }) {
  if (!others.length) return null
  return <small>Same request as {others.map((other, index) => <span key={other.id}>{index ? ', ' : ''}
    <Link to={`/failures/${encodeURIComponent(other.id)}`} className="sentence-case">{words(other.category)}</Link>
  </span>)}</small>
}

export function FailureTable({ failures, related = failures, showRun = true }: {
  failures: Data['Failure'][]; related?: readonly Data['Failure'][]; showRun?: boolean
}) {
  const runs = useRuns('', showRun && failures.length > 0)
  return failures.length ? <Table headings={['Operation', 'Category', 'Classification', 'Reproducibility', ...showRun ? ['Run'] : []]}>
    {bySameRequest(failures).map(failure => {
      const others = sameRequest(failure, related)
      return <tr key={failure.id} className={others.length ? 'same-request' : undefined}>
      <td><Link to={`/failures/${encodeURIComponent(failure.id)}`}><code>{failure.operation_id}</code></Link>
        <SameRequest others={others} /></td>
      <td className="sentence-case">{words(failure.category)}</td><td><Badge value={failure.classification} /></td>
      <td><Badge value={failure.reproducibility} /></td>
      {showRun && <td><RunLink id={failure.run_id} runs={runs.data} /></td>}
    </tr>
    })}
  </Table> : <Empty>No failures recorded.</Empty>
}

export function Failures() {
  const [params, setParams] = useSearchParams()
  const project = params.get('project') ?? ''
  const query = useFailures(project)
  const groups = useGroups({ project })
  return <>
    <Page title="Failures" description="Inspect captured failures and trace them to their operation and group." />
    <Panel title="Unique failure groups">
      <div className="fields"><ProjectSelect id={project} change={id => setParams(id ? { project: id } : {})} /></div>
      <QueryState query={groups} loading="failure groups"><FailureGroups groups={groups.data ?? []} /></QueryState>
    </Panel>
    <Panel title="Failure observations">
      <QueryState query={query} loading="failures"><FailureTable failures={query.data ?? []} /></QueryState>
    </Panel>
  </>
}

function CaseCapture({ title, record }: { title: string; record?: Data['CaseRecord'] }) {
  return <Panel title={title} action={record && <Badge value={record.kind} />}>
    {record ? <>
      <div className="line"><code>{record.request.method} {record.request.path_template}</code><small>{record.timestamp && `${new Date(record.timestamp).toLocaleString()} · `}{record.elapsed_ms} ms</small></div>
      <details><summary>Request metadata</summary><Code value={{
        path: record.request.path, query: record.request.query, headers: record.request.headers,
        cookies: record.request.cookies, content_type: record.request.content_type,
      }} /></details>
      <h3>Request body</h3><Code value={record.request.body} body />
      {record.request.body_encoding === 'base64' && <p className="muted">These bytes are not plain text, so they are shown as base64. Replay and exports send the original bytes.</p>}
      {record.request.body_truncated && <p className="notice warn">Request body truncated.</p>}
      <h3>Response</h3>
      {record.response ? <>
        <p><Badge value={`HTTP ${record.response.status}`} tone={record.response.status >= 400 ? 'danger' : 'good'} />
          {' · '}{record.response.size} bytes{record.response.content_type && ` · ${record.response.content_type}`}</p>
        <Code value={record.response.body} body />
        {record.response.body_truncated && <p className="notice warn">Response body truncated.</p>}
        <details><summary>Response headers</summary><Code value={record.response.headers ?? {}} /></details>
      </> : <Empty>No response captured.</Empty>}
      {!!record.checks.length && <details><summary>Checks</summary><ul>{record.checks.map(check => <li key={check.name}>
        <Badge value={check.result} tone={check.result === 'fail' ? 'danger' : check.result === 'pass' ? 'good' : 'neutral'} />
        {' '}{words(check.name)}{check.message && ` · ${check.message}`}
      </li>)}</ul></details>}
    </> : <Empty>No case capture available.</Empty>}
  </Panel>
}

const parts = ['path', 'query', 'headers', 'body', 'total'] as const

function measure(size: Data['SizeMetrics'] | 'unavailable', key: keyof Data['SizeMetrics']) {
  return size === 'unavailable' ? '—' : size[key]
}

function Sizes({ before, after }: { before: Data['RequestSize']; after: Data['RequestSize'] }) {
  const total = before.total !== 'unavailable' && after.total !== 'unavailable'
    ? [before.total.json_bytes, after.total.json_bytes] : null
  return <>
    {total ? <Metrics items={[[ 'Original request size', `${total[0]} B` ], [ 'Minimized request size', `${total[1]} B` ],
      [ 'Size reduction', total[0] ? `${((total[0] - total[1]) / total[0] * 100).toFixed(1)}%` : '—' ]]} />
      : <p>The total is unavailable for truncated captures.</p>}
    <Table headings={['Part', 'JSON bytes', 'Nodes', 'String length']} label="Request size by part">
      {parts.map(part => <tr key={part}><th scope="row">{words(part)}</th>
        {(['json_bytes', 'nodes', 'string_length'] as const).map(key =>
          <td key={key}>{measure(before[part], key)} → {measure(after[part], key)}</td>)}
      </tr>)}
    </Table>
    <p><small>Original → minimized. Secret values and cookies are not counted.</small></p>
  </>
}

function Captures({ failure }: { failure: Data['Failure'] }) {
  const cases = useQuery({
    queryKey: ['cases', failure.run_id],
    queryFn: async ({ signal }) => value(await api.GET('/api/v1/runs/{run_id}/cases', { params: runPath(failure.run_id), signal })),
  })
  const original = cases.data?.find(item => item.id === failure.original_case_id)
  const minimized = cases.data?.find(item => item.id === failure.minimized_case_id)
  const before = original?.request.size
  const after = minimized?.request.size
  return <>
    <Panel title="Minimization" action={<Badge value={failure.minimization} />}>
      <p className="minimization"><strong className="sentence-case">{words(failure.minimization)}</strong>: {failure.minimization_reason ?? 'no reason was recorded for this failure'}.</p>
      {before && after ? <Sizes before={before} after={after} />
        : cases.data && <Empty>{original && minimized ? 'These captures were recorded without request sizes.' : 'Size reduction requires both captured cases.'}</Empty>}
    </Panel>
    <QueryState query={cases} loading="case captures">
      <div className="two-column"><CaseCapture title="Original case" record={original} /><CaseCapture title="Minimized case" record={minimized} /></div>
    </QueryState>
  </>
}

function History({ groupId, exclude }: { groupId: string; exclude?: string }) {
  const group = useQuery({
    queryKey: ['group', groupId],
    queryFn: async ({ signal }) => value(await api.GET('/api/v1/groups/{group_id}', { params: { path: { group_id: groupId } }, signal })),
  })
  const failures = useFailures(group.data?.project_id ?? '', !!group.data && !group.isError)
  const runs = useRuns()
  return <QueryState query={group} loading="failure group"
    missing={{ message: 'Failure group not found.', to: '/failures', label: 'Back to failures' }}>
    {group.data ? <>
      <dl className="details">
        <dt>Endpoint</dt><dd><code>{endpointOf(group.data)}</code></dd>
        <dt>Summary</dt><dd>{group.data.summary ?? 'No summary recorded.'}</dd>
        <dt>Finding</dt><dd className="actions"><GroupChips group={group.data} /></dd>
        <dt>Occurrences across the project</dt><dd>{group.data.occurrences}</dd>
        <dt>First seen</dt><dd>{group.data.first_seen && <small className="block">{stamp(group.data.first_seen)}</small>}<RunLink id={group.data.first_seen_run} runs={runs.data} /></dd>
        <dt>Last seen</dt><dd><RunLink id={group.data.last_seen_run} runs={runs.data} /></dd>
      </dl>
      <QueryState query={failures} loading="group history">
        <FailureTable failures={failures.data?.filter(item => item.group_id === groupId && item.id !== exclude) ?? []}
          related={failures.data ?? []} />
      </QueryState>
    </> : <Empty>No group details available.</Empty>}
  </QueryState>
}

export function FailureGroup() {
  const { groupId = '' } = useParams()
  return <>
    <Page title="Failure group" description={`Group ${groupId}`} back={{ to: '/failures', text: 'Failures' }} />
    <Panel title="Group history"><History groupId={groupId} /></Panel>
  </>
}

function SameRequestFailures({ failure, project }: { failure: Data['Failure']; project: string }) {
  const failures = useFailures(project)
  const others = sameRequest(failure, failures.data ?? [])
  if (!others.length) return null
  return <section aria-labelledby={`same-${failure.id}`} className="subsection">
    <h3 id={`same-${failure.id}`}>Other failures from this request</h3>
    <p className="muted">The same request also failed these checks.</p>
    <ul className="plain-list">{others.map(other => <li key={other.id} className="line row">
      <Link to={`/failures/${encodeURIComponent(other.id)}`} className="sentence-case">{words(other.category)}</Link>
      <code>{other.check_name}</code>
    </li>)}</ul>
  </section>
}

function FailureDetail({ failure }: { failure: Data['Failure'] }) {
  const run = useRun(failure.run_id)
  const replay = useMutation({
    mutationFn: async () => value(await api.POST('/api/v1/failures/{failure_id}/replay', { params: failurePath(failure.id) })),
  })
  const exportCase = useMutation({
    mutationFn: async (format: 'curl' | 'pytest' | 'json') => {
      const file = value(await api.GET('/api/v1/failures/{failure_id}/export', { params: { ...failurePath(failure.id), query: { format } } }))
      download(failure.id, file)
      return file
    },
  })
  return <>
    <Page title="Failure inspector" description={`${failure.operation_id} · Observation ${failure.id}`} back={{ to: '/failures', text: 'Failures' }}
      actions={<><Button asChild><Link to={`/failures/groups/${encodeURIComponent(failure.group_id)}`}>Group history</Link></Button>
        <Button skin="primary" disabled={replay.isPending} onClick={() => replay.mutate()}>
          <RotateCcw size={16} /> {replay.isPending ? 'Replaying…' : 'Replay case'}
        </Button></>} />
    <Panel title="Classification" action={<Badge value={failure.classification} />}>
      <p>{failure.explanation}</p>
      <dl className="details">
        <dt>Category</dt><dd className="sentence-case">{words(failure.category)}</dd>
        <dt>Check</dt><dd><code>{failure.check_name}</code></dd>
        <dt>Reproducibility</dt><dd><Badge value={failure.reproducibility} /></dd>
        <dt>Seed</dt><dd>{failure.seed}</dd>
        <dt>Observed</dt><dd>{failure.timestamp ? <time dateTime={failure.timestamp}>{new Date(failure.timestamp).toLocaleString()}</time> : 'Not recorded'}</dd>
      </dl>
      <QueryState query={run} loading="operation link" missing={{ message: 'Run not found.', to: '/runs', label: 'Back to test runs' }}>
        {run.data && <Link to={explorerLink(run.data.config.project_id, run.data.config.spec_version_id, failure.operation_id)}>
          View operation in API Explorer</Link>}
      </QueryState>
      <div className="actions export-actions">{([['curl', 'cURL'], ['pytest', 'pytest'], ['json', 'JSON']] as const).map(([format, label]) =>
        <Button key={format} onClick={() => exportCase.mutate(format)} disabled={exportCase.isPending}><Download size={15} /> Export {label}</Button>)}</div>
      <ErrorText error={exportCase.error} />
      {exportCase.isPending && <p role="status">Preparing export…</p>}
      {exportCase.isSuccess && <p role="status">Export downloaded.</p>}
      {exportCase.data?.format === 'curl' && <section aria-labelledby={`curl-${failure.id}`} className="subsection">
        <h3 id={`curl-${failure.id}`}>Exported cURL</h3>
        <PlaceholderNotes file={exportCase.data} />
        <Code value={exportCase.data.content} body />
      </section>}
      <ErrorText error={replay.error} />
      {run.data && <SameRequestFailures failure={failure} project={run.data.config.project_id} />}
    </Panel>
    {replay.data && <CaseCapture title="Replay result" record={replay.data} />}
    <Captures failure={failure} />
    <Panel title="Related history"><History groupId={failure.group_id} exclude={failure.id} /></Panel>
  </>
}

export function FailureInspector() {
  const { failureId = '' } = useParams()
  const query = useQuery({
    queryKey: ['failure', failureId],
    queryFn: async ({ signal }) => value(await api.GET('/api/v1/failures/{failure_id}', { params: failurePath(failureId), signal })),
  })
  if (query.data && !query.isError) return <FailureDetail key={failureId} failure={query.data} />
  return <><Page title="Failure inspector" back={{ to: '/failures', text: 'Failures' }} />
    <QueryState query={query} loading="failure" missing={{ message: 'Failure not found.', to: '/failures', label: 'Back to failures' }}>
      <Empty>No failure available.</Empty>
    </QueryState></>
}
