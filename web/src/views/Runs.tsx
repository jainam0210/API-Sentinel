import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { Plus } from 'lucide-react'
import { api, projectQuery, runPath, useRuns, value } from '../api/client'
import type { Data } from '../api/client'
import { Badge, Confirm, Empty, list, Page, Panel, QueryState, stamp, Table } from '../components/dashboard'
import { runName, runStrategies, runTarget, runUrl } from '../components/runs'
import { ProjectSelect } from '../components/selectors'
import { Button } from '../components/ui/button'

export const activeRun = (status: Data['RunSummary']['status']) => status === 'queued' || status === 'running'

function SavedConfigs({ project }: { project: string }) {
  const client = useQueryClient()
  const [deleting, setDeleting] = useState<Data['SavedConfig']>()
  const query = useQuery({
    queryKey: ['configs', project],
    queryFn: async ({ signal }) => value(await api.GET('/api/v1/configs', { params: projectQuery(project), signal })),
  })
  const remove = useMutation({
    mutationFn: async (id: string) => value(await api.DELETE('/api/v1/configs/{config_id}', { params: { path: { config_id: id } } })),
    onSuccess: () => { void client.invalidateQueries({ queryKey: ['configs'] }); setDeleting(undefined) },
  })
  return <Panel title="Saved configurations"><QueryState query={query} loading="saved configurations">
    {query.data?.length ? query.data.map(config => <div key={config.id} className="line row">
      <Link to={'/runs/new?' + new URLSearchParams({ project, config: config.id })}>{config.name}</Link>
      <Button skin="subtle" onClick={() => { remove.reset(); setDeleting(config) }}>Delete</Button>
    </div>) : <Empty>No saved configurations for this project.</Empty>}
    {deleting && <Confirm title={`Delete configuration ${deleting.name}?`} close={() => setDeleting(undefined)}
      submit={() => remove.mutate(deleting.id)} pending={remove.isPending} error={remove.error}>Remove this saved configuration.</Confirm>}
  </QueryState></Panel>
}

export function Runs() {
  const [project, setProject] = useState('')
  const [deleting, setDeleting] = useState<Data['RunSummary']>()
  const query = useRuns(project)
  const client = useQueryClient()
  const remove = useMutation({
    mutationFn: async (id: string) => value(await api.DELETE('/api/v1/runs/{run_id}', { params: runPath(id) })),
    onSuccess: () => { void client.invalidateQueries({ queryKey: ['runs'] }); setDeleting(undefined) },
  })
  return <>
    <Page title="Test Runs" description="View run history or configure a new test run." actions={<Button asChild skin="primary">
      <Link to={project ? '/runs/new?project=' + encodeURIComponent(project) : '/runs/new'}><Plus size={18} /> New run</Link></Button>} />
    <Panel title="Run history">
      <div className="fields"><ProjectSelect id={project} change={setProject} /></div>
      <QueryState query={query} loading="runs">
        {query.data?.length ? <Table headings={['Run', 'Target', 'Spec version', 'Strategies', 'Status', 'Cases', 'Failures', 'Started', 'Actions']}>
          {query.data.map(run => <tr key={run.id}>
            <td><Link to={`/runs/${encodeURIComponent(run.id)}${activeRun(run.status) ? '/live' : ''}`}>{runName(run)}</Link><small className="run-id">Run {run.id}</small></td>
            <td>{runTarget(run)}<small><code>{runUrl(run)}</code></small><small>{run.config.target.env_kind}</small>{run.config.allow_unsafe_production && <strong className="notice danger">Unsafe production override</strong>}</td>
            <td>{run.spec_label ?? '—'}</td><td>{list(runStrategies(run))}</td>
            <td><Badge value={run.status} /></td><td>{run.cases}</td><td>{run.failures}</td><td>{stamp(run.started_at)}</td>
            <td>{!activeRun(run.status) && <Button skin="subtle" aria-label={`Delete run ${runName(run)}`}
              onClick={() => { remove.reset(); setDeleting(run) }}>Delete</Button>}</td>
          </tr>)}
        </Table> : <Empty>No test runs yet.</Empty>}
      </QueryState>
    </Panel>
    {project && <SavedConfigs project={project} />}
    {deleting && <Confirm title={`Delete run ${runName(deleting)}?`} close={() => setDeleting(undefined)}
      submit={() => remove.mutate(deleting.id)} pending={remove.isPending} error={remove.error}>This removes saved run {deleting.id} and its associated results.</Confirm>}
  </>
}
