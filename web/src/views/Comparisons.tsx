import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useSearchParams } from 'react-router-dom'
import { ArrowRight, GitCompareArrows } from 'lucide-react'
import { api, projectQuery, useRuns, useVersions, value } from '../api/client'
import type { Data } from '../api/client'
import { Badge, Code, Empty, ErrorText, Field, list, Page, Panel, QueryState, stamp } from '../components/dashboard'
import { ProjectSelect, SpecSelect } from '../components/selectors'
import { Button } from '../components/ui/button'
import { activeRun } from './Runs'

const changeSections = [
  ['newly_failing', 'New failures'], ['resolved', 'Resolved'], ['persistent', 'Persistent failures'],
  ['behaviour_changed', 'Behaviour changes'], ['status_changed', 'Status changes'], ['latency_changed', 'Latency changes'],
] as const

function ComparisonResult({ report }: { report: Data['RegressionReport'] }) {
  return <Panel title="Comparison results" action={<Badge value={report.kind} />}>
    <p className="actions"><Link to={`/runs/${encodeURIComponent(report.run_a)}`}>Baseline {report.run_a}</Link>
      <ArrowRight size={15} aria-hidden="true" /><Link to={`/runs/${encodeURIComponent(report.run_b)}`}>Current {report.run_b}</Link></p>
    {changeSections.map(([key, label]) => <details className="comparison-row" key={key} open={report[key].length > 0}>
      <summary>{label} <span className="badge neutral">{report[key].length}</span></summary>
      {report[key].length ? <ul className="plain-list">{report[key].map((change, index) => <li className="row" key={`${change.operation_id}/${change.case_id}/${index}`}>
        <div className="line"><code>{change.operation_id}</code><small>Case {change.case_id}</small></div>
        {change.fields && Object.keys(change.fields).length > 0 && <Code value={change.fields} />}
      </li>)}</ul> : <Empty>No changes in this category.</Empty>}
    </details>)}
    {!!report.replay_omitted && <p className="notice warn">{report.replay_omitted} cases omitted by replay limits.</p>}
    {!!report.insufficient_samples.length && <p className="notice warn">Insufficient latency samples · {list(report.insufficient_samples)}</p>}
  </Panel>
}

function RegressionForm({ project, current, onPick }: { project: string; current: string; onPick: (id: string) => void }) {
  const runs = useRuns(project)
  const [base, setBase] = useState('')
  const [next, setNext] = useState(current)
  const history = (runs.data ?? []).filter(run => !activeRun(run.status))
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
            {history.filter(run => run.id !== next).map(run => <option key={run.id} value={run.id}>Run {run.id} · {stamp(run.started_at)}</option>)}
          </select></Field>
          <Field label="Current run"><select required value={next} onChange={event => {
            setNext(event.target.value)
            if (event.target.value === base) setBase('')
          }}>
            <option value="">Choose a run</option>
            {history.map(run => <option key={run.id} value={run.id}>Run {run.id} · {stamp(run.started_at)}</option>)}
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
        <Button onClick={() => pick(item.id)}>Run {item.run_a} → {item.run_b}</Button><Badge value={item.kind} />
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
