import { useMutation, useQuery } from '@tanstack/react-query'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import { Download, RotateCcw } from 'lucide-react'
import { api, download, failurePath, projectQuery, runPath, useRun, value } from '../api/client'
import type { Data } from '../api/client'
import { Badge, Code, Empty, ErrorText, Metrics, Page, Panel, QueryState, Table, words } from '../components/dashboard'
import { explorerLink, ProjectSelect } from '../components/selectors'
import { Button } from '../components/ui/button'

export function useFailures(project: string, enabled = true) {
  return useQuery({
    queryKey: ['failures', project], enabled,
    queryFn: async ({ signal }) => value(await api.GET('/api/v1/failures', { params: projectQuery(project), signal })),
  })
}

function FailureTable({ failures }: { failures: Data['Failure'][] }) {
  return failures.length ? <Table headings={['Operation', 'Category', 'Classification', 'Reproducibility', 'Run']}>
    {failures.map(failure => <tr key={failure.id}>
      <td><Link to={`/failures/${encodeURIComponent(failure.id)}`}><code>{failure.operation_id}</code></Link></td>
      <td className="sentence-case">{words(failure.category)}</td><td><Badge value={failure.classification} /></td>
      <td><Badge value={failure.reproducibility} /></td>
      <td><Link to={`/runs/${encodeURIComponent(failure.run_id)}`}>Run {failure.run_id}</Link></td>
    </tr>)}
  </Table> : <Empty>No failures recorded.</Empty>
}

export function Failures() {
  const [params, setParams] = useSearchParams()
  const project = params.get('project') ?? ''
  const query = useFailures(project)
  return <>
    <Page title="Failures" description="Inspect captured failures and trace them to their operation and group." />
    <Panel title="Failure observations">
      <div className="fields"><ProjectSelect id={project} change={id => setParams(id ? { project: id } : {})} /></div>
      <QueryState query={query} loading="failures"><FailureTable failures={query.data ?? []} /></QueryState>
    </Panel>
  </>
}

function CaseCapture({ title, record }: { title: string; record?: Data['CaseRecord'] }) {
  return <Panel title={title} action={record && <Badge value={record.kind} />}>
    {record ? <>
      <div className="line"><code>{record.request.method} {record.request.path_template}</code><small>{record.elapsed_ms} ms</small></div>
      <details><summary>Request metadata</summary><Code value={{
        path: record.request.path, query: record.request.query, headers: record.request.headers,
        cookies: record.request.cookies, content_type: record.request.content_type,
      }} /></details>
      <h3>Request body</h3><Code value={record.request.body} body />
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

function bodyMetrics(request?: Data['RequestRecord']) {
  const size = request?.body_size
  if (size === 'unavailable' || request?.body_truncated) return null
  if (size) return { bytes: size.json_bytes, nodes: size.nodes, stringLength: size.string_length }
  const body = request?.body
  const metrics = { bytes: 0, nodes: 0, stringLength: 0 }
  if (body == null) return null
  metrics.bytes = new TextEncoder().encode(JSON.stringify(body)).length
  const pending = [body]
  while (pending.length) {
    const value = pending.pop()
    metrics.nodes++
    if (typeof value === 'string') metrics.stringLength += [...value].length
    if (value && typeof value === 'object') pending.push(...Object.values(value))
  }
  return metrics
}

function Captures({ failure }: { failure: Data['Failure'] }) {
  const cases = useQuery({
    queryKey: ['cases', failure.run_id],
    queryFn: async ({ signal }) => value(await api.GET('/api/v1/runs/{run_id}/cases', { params: runPath(failure.run_id), signal })),
  })
  const original = cases.data?.find(item => item.id === failure.original_case_id)
  const minimized = cases.data?.find(item => item.id === failure.minimized_case_id)
  const before = bodyMetrics(original?.request)
  const after = bodyMetrics(minimized?.request)
  const complete = before && after
  return <QueryState query={cases} loading="case captures">
    <Panel title="Minimization" action={<Badge value={failure.minimization} />}>
      {complete ? <>
        <Metrics items={[[ 'Original request JSON', `${before.bytes} B` ], [ 'Minimized request JSON', `${after.bytes} B` ],
          [ 'Size reduction', before.bytes ? `${((before.bytes - after.bytes) / before.bytes * 100).toFixed(1)}%` : '—' ]]} />
        <p>Nodes {before.nodes} → {after.nodes} · String length {before.stringLength} → {after.stringLength} characters</p>
      </> : <Empty>{original?.request.body_truncated || minimized?.request.body_truncated
        ? 'Size reduction is unavailable for truncated captures.' : original && minimized ? 'Size reduction requires captured request bodies.' : 'Size reduction requires both captured cases.'}</Empty>}
    </Panel>
    <div className="two-column"><CaseCapture title="Original case" record={original} /><CaseCapture title="Minimized case" record={minimized} /></div>
  </QueryState>
}

function History({ groupId, exclude }: { groupId: string; exclude?: string }) {
  const group = useQuery({
    queryKey: ['group', groupId],
    queryFn: async ({ signal }) => value(await api.GET('/api/v1/groups/{group_id}', { params: { path: { group_id: groupId } }, signal })),
  })
  const failures = useFailures(group.data?.project_id ?? '', !!group.data && !group.isError)
  return <QueryState query={group} loading="failure group"
    missing={{ message: 'Failure group not found.', to: '/failures', label: 'Back to failures' }}>
    {group.data ? <>
      <dl className="details">
        <dt>Status</dt><dd><Badge value={group.data.status} /></dd><dt>Occurrences</dt><dd>{group.data.occurrences}</dd>
        <dt>First seen</dt><dd><Link to={`/runs/${encodeURIComponent(group.data.first_seen_run)}`}>Run {group.data.first_seen_run}</Link></dd>
        <dt>Last seen</dt><dd><Link to={`/runs/${encodeURIComponent(group.data.last_seen_run)}`}>Run {group.data.last_seen_run}</Link></dd>
      </dl>
      <QueryState query={failures} loading="group history">
        <FailureTable failures={failures.data?.filter(item => item.group_id === groupId && item.id !== exclude) ?? []} />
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

function FailureDetail({ failure }: { failure: Data['Failure'] }) {
  const run = useRun(failure.run_id)
  const replay = useMutation({
    mutationFn: async () => value(await api.POST('/api/v1/failures/{failure_id}/replay', { params: failurePath(failure.id) })),
  })
  const exportCase = useMutation({
    mutationFn: async (format: 'curl' | 'pytest' | 'json') => download(failure.id, value(await api.GET('/api/v1/failures/{failure_id}/export', {
      params: { ...failurePath(failure.id), query: { format } },
    }))),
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
      <ErrorText error={replay.error} />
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
