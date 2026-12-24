import { useEffect, useReducer, useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Link, useParams } from 'react-router-dom'
import { Radio, Square } from 'lucide-react'
import { api, runPath, useRun, value } from '../api/client'
import type { Data } from '../api/client'
import { isTerminal, readEvents, terminalStatus } from '../api/events'
import { Badge, Confirm, Empty, ErrorText, Metrics, Page, Panel, QueryState, stamp, words } from '../components/dashboard'
import { RunFacts, runName, runUrl, RunWarnings } from '../components/runs'
import { Button } from '../components/ui/button'
import { activeRun } from './Runs'

type Activity = {
  cases: number; failures: number; passed?: number; total?: number; uniqueGroups?: number
  operation?: string; phase?: string; started?: string; elapsed?: number
  last?: Data['Event']; notices: Data['Event'][]
}

function number(value: unknown): number | undefined {
  return typeof value === 'number' && Number.isFinite(value) && value >= 0 ? value : undefined
}
function string(value: unknown): string | undefined {
  return typeof value === 'string' ? value : undefined
}
function update(state: Activity, event: Data['Event']): Activity {
  const data = event.payload
  return {
    cases: number(data.cases) ?? state.cases + Number(event.type === 'case_done'),
    failures: number(data.failures) ?? state.failures + Number(event.type === 'failure'),
    passed: number(data.passed) ?? state.passed,
    total: number(data.total_cases) ?? state.total,
    uniqueGroups: number(data.unique_groups) ?? state.uniqueGroups,
    operation: string(data.operation_id) ?? state.operation,
    phase: string(data.phase) ?? state.phase,
    started: event.type === 'run_started' ? event.ts : state.started,
    elapsed: number(data.elapsed_seconds) ?? state.elapsed,
    last: event,
    notices: event.type === 'failure' ? [...state.notices.slice(-2), event] : state.notices,
  }
}

function LiveActivity({ run }: { run: Data['RunSummary'] }) {
  const [activity, dispatch] = useReducer(update, { cases: 0, failures: 0, notices: [] })
  const [connection, setConnection] = useState<string>()
  const [confirm, setConfirm] = useState(false)
  const [cancelRequested, setCancelRequested] = useState(false)
  const [now, setNow] = useState(() => Date.now())
  const client = useQueryClient()
  const runId = run.id
  const last = activity.last
  let status = run.status
  if (activeRun(status)) {
    if (last && isTerminal(last)) status = last.payload.status === 'interrupted' ? 'interrupted' : terminalStatus[last.type]
    else if (activity.started) status = 'running'
  }
  const active = activeRun(status)
  useEffect(() => {
    const controller = new AbortController()
    const runQuery = ['run', runId]
    const stillRunning = () => activeRun(client.getQueryData<Data['RunSummary']>(runQuery)?.status ?? 'queued')
    let seq = 0
    let attempt = 0
    let reconnect: ReturnType<typeof setTimeout>
    async function connect() {
      let problem = ''
      try {
        for await (const event of readEvents(runId, seq, controller.signal)) {
          seq = event.seq
          attempt = 0
          setConnection('')
          dispatch(event)
          if (isTerminal(event)) {
            if (stillRunning()) {
              void client.invalidateQueries({ queryKey: runQuery })
              void client.invalidateQueries({ queryKey: ['runs'] })
            }
            return
          }
        }
      } catch (error) {
        problem = error instanceof Error ? error.message : 'Connection lost.'
      }
      if (controller.signal.aborted) return
      if (!stillRunning()) {
        setConnection(problem)
        return
      }
      setConnection(`${problem || 'Event stream disconnected.'} Reconnecting…`)
      void client.invalidateQueries({ queryKey: runQuery })
      reconnect = setTimeout(connect, Math.min(750 * 2 ** attempt++, 10000))
    }
    void connect()
    return () => { controller.abort(); clearTimeout(reconnect) }
  }, [client, runId])
  useEffect(() => {
    if (!active) return
    const timer = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(timer)
  }, [active])
  const cancel = useMutation({
    mutationFn: async () => value(await api.POST('/api/v1/runs/{run_id}/cancel', { params: runPath(runId) })),
    onSuccess: updated => {
      setConfirm(false)
      setCancelRequested(true)
      client.setQueryData(['run', runId], updated)
      void client.invalidateQueries({ queryKey: ['runs'] })
    },
  })
  const start = run.started_at ?? activity.started
  const ended = run.finished_at ?? (!active ? last?.ts : undefined)
  const elapsed = activity.elapsed ?? (start && (ended || active)
    ? Math.max(0, Math.floor(((ended ? Date.parse(ended) : now) - Date.parse(start)) / 1000)) : undefined)
  const cases = Math.max(run.cases, activity.cases)
  const failures = Math.max(run.failures, activity.failures)
  const path = `/runs/${encodeURIComponent(runId)}`
  return <>
    <Page title="Live run" description={`${runName(run)} · ${runUrl(run)}`} back={{ to: '/runs', text: 'Test Runs' }}
      actions={<><Button asChild><Link to={path}>View results</Link></Button>
        {active && <Button onClick={() => { cancel.reset(); setConfirm(true) }} disabled={cancelRequested}><Square size={15} /> Cancel run</Button>}</>} />
    {run.config.allow_unsafe_production && <p className="notice danger">Unsafe production override enabled for this run.</p>}
    {!!run.warnings?.length && <RunWarnings warnings={run.warnings} />}
    <Metrics items={[[ 'Cases', cases ], [ 'Passed', activity.passed ?? run.passed ?? '—' ], [ 'Failures', failures ],
      [ 'Unique groups', Math.max(run.unique_groups, activity.uniqueGroups ?? 0) ], [ 'Elapsed', elapsed === undefined ? '—' : `${elapsed} s` ]]} />
    <Panel title="Run progress" action={<Badge value={status} />}>
      <div className="line"><span className="actions"><Radio size={18} />{activity.phase ? words(activity.phase) : active ? 'Waiting for phase updates' : 'Run ended'}</span>
        {activity.total && <span>{cases} / {activity.total} cases</span>}</div>
      {activity.total ? <progress aria-label="Cases completed" max={activity.total} value={Math.min(cases, activity.total)} /> : null}
      <dl className="details"><RunFacts run={run} /><dt>Run ID</dt><dd><code>{runId}</code></dd><dt>Current operation</dt><dd><code>{activity.operation ?? '—'}</code></dd>
        <dt>Started</dt><dd>{stamp(start)}</dd><dt>Most recent event</dt><dd>{last ? words(last.type) : '—'}</dd></dl>
      {connection && <p className="notice warn" role="status">{connection}</p>}
      {active && cancelRequested && <p role="status">Cancellation requested.</p>}
      {status === 'error' && <ErrorText error={new Error(string(last?.payload.message) ?? 'The run ended with an error.')} />}
      {!last && connection === undefined && <Empty>{active ? 'Waiting for the first live event.' : 'Loading run events…'}</Empty>}
      {!last && connection === '' && <Empty>No live events are available for this run.</Empty>}
    </Panel>
    <div className="toasts" aria-live="polite" aria-relevant="additions">
      {activity.notices.map(event => <div className="toast" key={event.seq}><div><strong>Failure observed</strong>
        <p>{string(event.payload.message) ?? string(event.payload.operation_id) ?? 'A case reported a failure.'}</p></div>
        {typeof event.payload.failure_id === 'string' && <Link to={`/failures/${encodeURIComponent(event.payload.failure_id)}`}>Inspect</Link>}
      </div>)}
    </div>
    {active && confirm && <Confirm title="Cancel this run?" label="Cancel run" close={() => setConfirm(false)}
      pending={cancel.isPending} error={cancel.error} submit={() => cancel.mutate()}>The worker will be asked to stop.</Confirm>}
  </>
}

export function LiveRun() {
  const { runId = '' } = useParams()
  const run = useRun(runId)
  if (run.data && !run.isError) return <LiveActivity key={runId} run={run.data} />
  return <><Page title="Live run" back={{ to: '/runs', text: 'Test Runs' }} />
    <QueryState query={run} loading="run" missing={{ message: 'Run not found.', to: '/runs', label: 'Back to test runs' }}>
      <Empty>Run unavailable.</Empty>
    </QueryState></>
}
