import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useSearchParams } from 'react-router-dom'
import { ArrowRight, GitCompareArrows } from 'lucide-react'
import { api, projectQuery, useRuns, useVersions, value } from '../api/client'
import type { Data } from '../api/client'
import { Badge, Code, Empty, ErrorText, Field, InfoTip, list, Page, Panel, QueryState } from '../components/dashboard'
import { endpointOf } from '../components/groups'
import { newestFirst, runName, runOption, runUrl } from '../components/runs'
import { ProjectSelect, SpecSelect } from '../components/selectors'
import { Button } from '../components/ui/button'
import { activeRun } from './Runs'

const changeSections = [
  ['newly_failing', 'New failures'], ['resolved', 'Resolved'], ['persistent', 'Persistent failures'],
  ['behaviour_changed', 'Behaviour changes'], ['status_changed', 'Status changes'], ['latency_changed', 'Latency changes'],
] as const

/** Always opened. Other sections start closed when they are long, so they do not bury these. */
const failing = new Set<string>(['newly_failing', 'resolved', 'persistent'])

type Evidence = Data['Evidence']

const evidenceRows: [string, (side: Evidence) => string][] = [
  ['Status', side => side.status == null ? 'No response' : String(side.status)],
  ['Content type', side => side.content_type ?? '—'],
  ['Failing schema path', side => side.schema_path || '—'],
  ['Latency', side => side.elapsed_ms == null ? '—' : `${side.elapsed_ms.toFixed(1)} ms`],
]

/** What changed for a finding that no longer fails, such as 500 → 201. */
function changeOf(before: Evidence, after: Evidence) {
  const parts = evidenceRows.slice(0, 3).filter(([, show]) => show(before) !== show(after))
    .map(([title, show]) => title === 'Status' ? `${show(before)} → ${show(after)}` : `${title.toLowerCase()} ${show(before)} → ${show(after)}`)
  return parts.join('; ') || 'the same status and content type, and the failed check now passes'
}

function EvidenceTable({ change }: { change: Data['Change'] }) {
  const sides = [change.baseline, change.current]
  if (!sides.some(Boolean)) return null
  return <table className="evidence">
    <caption className="sr-only">Evidence for {endpointOf(change)}</caption>
    <thead><tr><td /><th scope="col">Baseline</th><th scope="col">Current</th></tr></thead>
    <tbody>
      {evidenceRows.map(([title, show]) => {
        const [before, after] = sides.map(side => side ? show(side) : 'Not recorded')
        return <tr key={title} className={title !== 'Latency' && before !== after ? 'changed' : undefined}>
          <th scope="row">{title}</th><td>{before}</td><td>{after}</td></tr>
      })}
      <tr><th scope="row">Captured case</th>{sides.map((side, index) => <td key={index}>
        {!side ? 'Not recorded' : side.case_id ? <code>{side.case_id}</code> : 'replayed'}
        {side?.failure_id && <Link className="block" to={`/failures/${encodeURIComponent(side.failure_id)}`}>
          Open {index ? 'current' : 'baseline'} failure</Link>}</td>)}</tr>
    </tbody>
  </table>
}

function Finding({ change, resolved }: { change: Data['Change']; resolved: boolean }) {
  return <li className="row finding">
    <div className="line"><strong><code>{endpointOf(change)}</code></strong>
      {change.category && <Badge value={change.category} />}</div>
    <small><code>{change.operation_id}</code></small>
    {change.explanation && <p>{change.explanation}</p>}
    {resolved && change.baseline && change.current && <p><strong>What changed:</strong> {changeOf(change.baseline, change.current)}</p>}
    <EvidenceTable change={change} />
    {change.fields && Object.keys(change.fields).length > 0 && <Code value={change.fields} />}
  </li>
}

type Volatile = Data['VolatilePath']

const volatileSources = [
  ['configured', 'volatileConfigured'], ['detected', 'volatileDetected'], ['heuristic', 'volatileHeuristic'],
] as const

/** How many changes some ignored paths hid, such as "3 changes hidden (2 value, 1 type)". */
function hiddenChanges(paths: Volatile[]) {
  const kinds = (['value', 'type', 'presence'] as const)
    .map(kind => [paths.reduce((sum, path) => sum + path[`${kind}_changes`], 0), kind] as const).filter(([count]) => count)
  const total = kinds.reduce((sum, [count]) => sum + count, 0)
  return `${total} ${total === 1 ? 'change' : 'changes'} hidden${total ? ` (${kinds.map(kind => kind.join(' ')).join(', ')})` : ''}`
}

function VolatilePaths({ paths }: { paths?: Volatile[] | null }) {
  return <details className="comparison-row">
    <summary>Ignored as volatile <span className="badge neutral">{paths ? paths.length : 'unknown'}</span></summary>
    {!paths ? <Empty>Unknown. This comparison was stored before the ignored paths were recorded. Compare the runs again to see them.</Empty>
      : !paths.length ? <Empty>No path was ignored.</Empty>
      : volatileSources.map(([source, topic]) => {
        const found = paths.filter(path => path.source === source)
        return !!found.length && <section key={source} className="volatile-source" aria-label={`${source} volatile paths`}>
          <div className="legend-row has-tip"><Badge value={source} /><InfoTip topic={topic} label={`${source} volatile paths`} />
            <small>{hiddenChanges(found)}</small></div>
          <ul className="plain-list">{found.map(path => <li className="line row" key={path.path}>
            <code className="wrap">{path.path || '(whole body)'}</code><small>{hiddenChanges([path])}</small></li>)}</ul>
        </section>
      })}
  </details>
}

function ComparisonResult({ report }: { report: Data['RegressionReport'] }) {
  const runs = useRuns(report.project_id)
  const side = (title: string, id: string) => {
    const run = runs.data?.find(item => item.id === id)
    return <div><Link to={`/runs/${encodeURIComponent(id)}`}>{title} · {run ? runName(run) : id}</Link>
      {run && <small className="block wrap">{runUrl(run)} · Run {id}</small>}</div>
  }
  return <Panel title="Comparison results" action={<Badge value={report.kind} />}>
    <div className="actions compared-runs">{side('Baseline', report.run_a)}
      <ArrowRight size={15} aria-hidden="true" />{side('Current', report.run_b)}</div>
    {report.kind === 'replay' && <p className="muted">Both sides were replayed for this comparison, so their responses are not stored as cases.</p>}
    {changeSections.map(([key, label]) => <details className="comparison-row" key={key} open={report[key].length > 0 && (failing.has(key) || report[key].length <= 10)}>
      <summary>{label} <span className="badge neutral">{report[key].length}</span></summary>
      {report[key].length ? <ul className="plain-list">{report[key].map((change, index) =>
        <Finding key={`${change.operation_id}/${change.case_id}/${index}`} change={change} resolved={key === 'resolved'} />)}</ul> : <Empty>No changes in this category.</Empty>}
    </details>)}
    <VolatilePaths paths={report.volatile_paths} />
    {report.warnings?.map(warning => <p className="notice warn" key={warning}>{warning}</p>)}
    {!!(report.unmatched || report.no_response) && <p className="notice warn">Not compared: {report.unmatched} baseline requests the current run did not send, {report.no_response} without a usable response.</p>}
    {!!report.replay_omitted && <p className="notice warn">{report.replay_omitted} cases omitted by replay limits.</p>}
    {!!report.insufficient_samples.length && <p className="notice warn">Insufficient latency samples · {list(report.insufficient_samples)}</p>}
  </Panel>
}

function RegressionForm({ project, current, onPick }: { project: string; current: string; onPick: (id: string) => void }) {
  const runs = useRuns(project)
  const [base, setBase] = useState('')
  const [next, setNext] = useState(current)
  const history = newestFirst((runs.data ?? []).filter(run => !activeRun(run.status)))
  const selectedRun = history.find(run => run.id === next)
  const prior = selectedRun?.started_at ? history.filter(run => run.id !== selectedRun.id && run.started_at
    && Date.parse(run.started_at) < Date.parse(selectedRun.started_at!))
    .sort((a, b) => Date.parse(b.started_at!) - Date.parse(a.started_at!))[0] : undefined
  const baseline = base || prior?.id || ''
  const client = useQueryClient()
  const compare = useMutation({
    mutationFn: async () => value(await api.POST('/api/v1/compare', {
      body: { project_id: project, run_a: baseline, run_b: next, kind: 'compare' },
    })),
    onSuccess: report => {
      client.setQueryData(['comparison', report.id], report)
      void client.invalidateQueries({ queryKey: ['comparisons', project] })
      onPick(report.id)
    },
  })
  return <QueryState query={runs} loading="comparable runs">
    {history.length < 2 ? <Empty>Complete two runs in this project to compare them.</Empty>
      : <form onSubmit={event => { event.preventDefault(); if (baseline && next && baseline !== next) compare.mutate() }}>
        <div className="fields">
          <Field label="Baseline run"><select required value={baseline} onChange={event => setBase(event.target.value)}>
            <option value="">Choose a baseline</option>
            {history.filter(run => run.id !== next).map(run => <option key={run.id} value={run.id}>{runOption(run)}</option>)}
          </select></Field>
          <Field label="Current run"><select required value={next} onChange={event => {
            setNext(event.target.value)
            if (event.target.value === base) setBase('')
          }}>
            <option value="">Choose a run</option>
            {history.map(run => <option key={run.id} value={run.id}>{runOption(run)}</option>)}
          </select></Field>
        </div>
        <ErrorText error={compare.error} />
        <Button type="submit" skin="primary" disabled={!baseline || !next || baseline === next || compare.isPending}>
          <GitCompareArrows size={16} /> {compare.isPending ? 'Comparing…' : 'Compare runs'}
        </Button>
      </form>}
  </QueryState>
}

export function Regressions() {
  const [params, setParams] = useSearchParams()
  const project = params.get('project') ?? ''
  const current = params.get('current') ?? ''
  const id = params.get('comparison') ?? ''
  const runs = useRuns(project, !!project)
  const named = (id: string) => {
    const run = runs.data?.find(item => item.id === id)
    return run ? runName(run) : `Run ${id}`
  }
  const history = useQuery({
    queryKey: ['comparisons', project], enabled: !!project,
    queryFn: async ({ signal }) => value(await api.GET('/api/v1/compare', { params: projectQuery(project), signal })),
  })
  const comparison = useQuery({
    queryKey: ['comparison', id], enabled: !!id,
    queryFn: async ({ signal }) => value(await api.GET('/api/v1/compare/{comparison_id}', { params: { path: { comparison_id: id } }, signal })),
  })
  function pick(comparison: string) {
    setParams({ project, current, comparison })
  }
  return <>
    <Page title="Regressions" description="Compare a baseline run with a later run to review changes." />
    <Panel title="Compare runs">
      <div className="fields"><ProjectSelect id={project} change={id => setParams(id ? { project: id } : {})} /></div>
      {project ? <RegressionForm key={`${project}/${current}`} project={project} current={current} onPick={pick} />
        : <Empty>Choose a project to compare its runs.</Empty>}
    </Panel>
    {id && <QueryState query={comparison} loading="comparison">
      {comparison.data && <ComparisonResult report={comparison.data} />}
    </QueryState>}
    {project && <Panel title="Comparison history"><QueryState query={history} loading="comparison history">
      {history.data?.length ? <ul className="plain-list">{history.data.map(item => <li className="line row" key={item.id}>
        <Button onClick={() => pick(item.id)}>{named(item.run_a)} → {named(item.run_b)}</Button><Badge value={item.kind} />
      </li>)}</ul> : <Empty>No comparisons saved.</Empty>}
    </QueryState></Panel>}
  </>
}

const severities = ['breaking', 'potentially_breaking', 'non_breaking'] as const
const direction = { request: 'Request · client → server', response: 'Response · server → client', both: 'Requests and responses · client ↔ server' }

function DiffResult({ diff }: { diff: Data['SpecDiffReport'] }) {
  const changes = [...diff.changes].sort((a, b) => severities.indexOf(a.severity) - severities.indexOf(b.severity))
  return <Panel title="Compatibility changes" action={<small>oasdiff {diff.oasdiff_version}</small>}>
    <p><code>{diff.old_version_id}</code> → <code>{diff.new_version_id}</code></p>
    {changes.length ? changes.map((change, index) => <article key={index} className="diff-change">
      <div className="line"><h3><code>{change.operation_id || 'Specification'}</code></h3><Badge value={change.severity} /></div>
      <p className="muted">{direction[change.direction]}</p><p>{change.explanation}</p>
      <div className="two-column"><div><h4>Old fragment</h4><Code value={change.old} /></div>
        <div><h4>New fragment</h4><Code value={change.new} /></div></div>
    </article>) : <Empty>No changes were detected.</Empty>}
  </Panel>
}

function DiffForm({ project, spec, onPick }: { project: string; spec: string; onPick: (id: string) => void }) {
  const versions = useVersions(spec)
  const [oldVersion, setOld] = useState('')
  const [newVersion, setNew] = useState('')
  const client = useQueryClient()
  const compare = useMutation({
    mutationFn: async () => value(await api.POST('/api/v1/diffs', {
      body: { project_id: project, old_version_id: oldVersion, new_version_id: newVersion },
    })),
    onSuccess: report => {
      client.setQueryData(['diff', report.id], report)
      void client.invalidateQueries({ queryKey: ['diffs', project] })
      onPick(report.id)
    },
  })
  return <QueryState query={versions} loading="specification versions">
    {(versions.data?.length ?? 0) < 2 ? <Empty>Import two versions of this specification to compare them.</Empty>
      : <form onSubmit={event => { event.preventDefault(); if (oldVersion && newVersion && oldVersion !== newVersion) compare.mutate() }}>
        <div className="fields">
          <Field label="Old version"><select value={oldVersion} required onChange={event => setOld(event.target.value)}>
            <option value="">Choose the old version</option>
            {versions.data?.map(version => <option key={version.id} value={version.id} disabled={version.id === newVersion}>{version.label}</option>)}
          </select></Field>
          <Field label="New version"><select value={newVersion} required onChange={event => setNew(event.target.value)}>
            <option value="">Choose the new version</option>
            {versions.data?.map(version => <option key={version.id} value={version.id} disabled={version.id === oldVersion}>{version.label}</option>)}
          </select></Field>
        </div>
        <ErrorText error={compare.error} />
        <Button type="submit" skin="primary" disabled={!oldVersion || !newVersion || oldVersion === newVersion || compare.isPending}>
          <GitCompareArrows size={16} /> {compare.isPending ? 'Comparing…' : 'Compare versions'}
        </Button>
      </form>}
  </QueryState>
}

export function SpecDiff() {
  const [params, setParams] = useSearchParams()
  const project = params.get('project') ?? ''
  const spec = params.get('spec') ?? ''
  const id = params.get('diff') ?? ''
  const history = useQuery({
    queryKey: ['diffs', project], enabled: !!project,
    queryFn: async ({ signal }) => value(await api.GET('/api/v1/diffs', { params: projectQuery(project), signal })),
  })
  const diff = useQuery({
    queryKey: ['diff', id], enabled: !!id,
    queryFn: async ({ signal }) => value(await api.GET('/api/v1/diffs/{diff_id}', { params: { path: { diff_id: id } }, signal })),
  })
  const pick = (id: string) => setParams({ project, spec, diff: id })
  return <>
    <Page title="Spec Diff" description="Review breaking changes between two OpenAPI versions." />
    <Panel title="Compare versions">
      <div className="fields">
        <ProjectSelect id={project} change={id => setParams(id ? { project: id } : {})} />
        <SpecSelect project={project} id={spec} change={id => setParams({ project, spec: id })} />
      </div>
      {spec ? <DiffForm key={spec} project={project} spec={spec} onPick={pick} /> : <Empty>Choose a specification to compare its versions.</Empty>}
    </Panel>
    {id && <QueryState query={diff} loading="spec diff">{diff.data && <DiffResult diff={diff.data} />}</QueryState>}
    {project && <Panel title="Diff history"><QueryState query={history} loading="diff history">
      {history.data?.length ? <ul className="plain-list">{history.data.map(item => <li className="line row" key={item.id}>
        <Button onClick={() => pick(item.id)}>{item.old_version_id} → {item.new_version_id}</Button>
        <small>{item.changes.length} changes</small>
      </li>)}</ul> : <Empty>No version comparisons saved.</Empty>}
    </QueryState></Panel>}
  </>
}
