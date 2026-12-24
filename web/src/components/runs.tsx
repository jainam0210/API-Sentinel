import { Link } from 'react-router-dom'
import type { Data } from '../api/client'
import { Badge, list, stamp, words } from './dashboard'

type Run = Data['RunSummary']

/** The URL with its port written out, as the server writes it for runs. */
export function fullUrl(url: string) {
  try {
    const { protocol, hostname, port, pathname } = new URL(url)
    return `${protocol}//${hostname}:${port || (protocol === 'https:' ? 443 : 80)}${pathname.replace(/\/+$/, '')}`
  } catch {
    return url
  }
}

export const runUrl = (run: Run) => run.base_url ?? fullUrl(run.config.target.base_url)
export const runTarget = (run: Run) => run.target_name ?? run.config.target.name
export const runStrategies = (run: Run) => run.strategies
  ?? Object.entries(run.config.strategies).filter(([, strategy]) => strategy.enabled).map(([name]) => name)

/** What people call a run: its label, otherwise its target and start time. */
export const runName = (run: Run) => run.label || `${runTarget(run)} · ${run.started_at ? stamp(run.started_at) : 'not started'}`

/** One line for a picker: label, target, base URL, strategies, failures and time. */
export const runOption = (run: Run) => [
  ...run.label ? [run.label] : [], runTarget(run), runUrl(run), runStrategies(run).join(', ') || 'no strategies',
  `${run.failures} ${run.failures === 1 ? 'failure' : 'failures'}`, run.started_at ? stamp(run.started_at) : 'not started',
].join(' · ')

/** Newest first. A run that has not started is the newest. */
export const newestFirst = (runs: readonly Run[]) => [...runs].sort((a, b) =>
  (b.started_at ? Date.parse(b.started_at) : Infinity) - (a.started_at ? Date.parse(a.started_at) : Infinity) || 0)

/** A link that names the run when it is known, with its ID as secondary text. */
export function RunLink({ id, runs }: { id: string; runs?: readonly Run[] }) {
  const run = runs?.find(item => item.id === id)
  const link = <Link to={`/runs/${encodeURIComponent(id)}`}>{run ? runName(run) : `Run ${id}`}</Link>
  return run ? <>{link}<small className="block wrap">{runUrl(run)}</small><small className="block wrap">Run {id}</small></> : link
}

/** The rows that identify a run, for a details list. */
export function RunFacts({ run }: { run: Run }) {
  return <>
    {run.label && <><dt>Label</dt><dd>{run.label}</dd></>}
    <dt>Target</dt><dd>{runTarget(run)} <Badge value={run.config.target.env_kind} /></dd>
    <dt>Base URL</dt><dd><code>{runUrl(run)}</code></dd>
    <dt>Strategies</dt><dd className="sentence-case">{list(runStrategies(run))}</dd>
    <dt>Spec version</dt><dd>{run.spec_label ?? '—'}</dd>
  </>
}

/** Limits known before a run. They never stop it from starting. */
export function RunWarnings({ warnings }: { warnings: readonly Data['RunWarning'][] }) {
  return <ul className="plain-list warning-list" aria-label="Run warnings">
    {warnings.map((warning, index) => <li key={index} className="notice warn"><div>
      <strong className="sentence-case">{words(warning.code)}</strong>
      <p>{warning.message}</p>
      {!!warning.operation_ids?.length && <p><small>Operations: {warning.operation_ids.map((id, item) => <span key={id}>
        {item ? ', ' : ''}<code>{id}</code></span>)}</small></p>}
    </div></li>)}
  </ul>
}
