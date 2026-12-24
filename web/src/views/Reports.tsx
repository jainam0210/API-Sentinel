import { useMutation } from '@tanstack/react-query'
import { Link, useSearchParams } from 'react-router-dom'
import { Download } from 'lucide-react'
import { api, download, runPath, useRun, useRuns, value } from '../api/client'
import type { Data } from '../api/client'
import { Badge, Empty, ErrorText, Field, Metrics, Page, Panel, QueryState } from '../components/dashboard'
import { PlaceholderNotes } from '../components/groups'
import { runOption, runTarget, runUrl } from '../components/runs'
import { Button } from '../components/ui/button'

const formats: [Data['Export']['format'], string][] = [
  ['json', 'JSON'], ['md', 'Markdown'], ['html', 'HTML'], ['junit', 'JUnit XML'],
  ['sarif', 'SARIF 2.1.0'], ['csv', 'CSV'], ['curl', 'cURL'], ['pytest', 'pytest'],
]

function ReportExports({ id }: { id: string }) {
  const run = useRun(id)
  const exportRun = useMutation({
    mutationFn: async (format: Data['Export']['format']) => {
      const file = value(await api.GET('/api/v1/reports/{run_id}/export', { params: { ...runPath(id), query: { format } } }))
      download(id, file)
      return file
    },
  })
  return <QueryState query={run} loading="report details"
    missing={{ message: 'Report run not found.', to: '/reports', label: 'Back to reports' }}>{run.data ? <>
    <Metrics items={[[ 'Target', <>{runTarget(run.data)}<small className="metric-note">{runUrl(run.data)}</small></> ], [ 'Run status', <Badge value={run.data.status} /> ],
      [ 'Cases', run.data.cases ], [ 'Failure observations', run.data.failures ]]} />
    <Panel title="Export formats" action={<Link to={`/runs/${encodeURIComponent(id)}`}>View results</Link>}>
      <div className="format-grid">{formats.map(([format, label]) => <Button key={format} onClick={() => exportRun.mutate(format)}
        disabled={exportRun.isPending}><Download size={16} /> {label}</Button>)}</div>
      {exportRun.isPending && <p role="status">Preparing export…</p>}
      {exportRun.isSuccess && <p role="status">Report downloaded.</p>}
      {exportRun.data && <PlaceholderNotes file={exportRun.data} />}
      <ErrorText error={exportRun.error} />
    </Panel>
  </> : <Empty>No details are available for this run. Choose a run to export.</Empty>}</QueryState>
}

export function Reports() {
  const runs = useRuns()
  const [params, setParams] = useSearchParams()
  const id = params.get('run') ?? ''
  return <>
    <Page title="Reports" description="Download a run report for review or CI." />
    <Panel title="Select a run">
      <QueryState query={runs} loading="report runs">
        {runs.data?.length ? <Field label="Run"><select value={id} onChange={event => setParams(event.target.value ? { run: event.target.value } : {})}>
          <option value="">Choose a run</option>
          {runs.data.map(run => <option value={run.id} key={run.id}>{runOption(run)}</option>)}
        </select></Field> : <Empty>No runs are available to export.</Empty>}
      </QueryState>
    </Panel>
    {id && <ReportExports key={id} id={id} />}
  </>
}
