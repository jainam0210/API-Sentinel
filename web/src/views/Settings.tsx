import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, setSessionToken, value } from '../api/client'
import type { Data } from '../api/client'
import { Empty, ErrorText, Field, formData, Page, Panel, QueryState, Table } from '../components/dashboard'
import { Button } from '../components/ui/button'
import { placeIn, splitErrors } from '../serverErrors'

type StorageSettings = Data['StorageSettings']

/** Bytes in the largest unit that keeps the number at 1 or more. */
export function fileSize(bytes: number) {
  const units = ['B', 'KiB', 'MiB', 'GiB', 'TiB']
  let unit = 0
  let size = bytes
  while (size >= 1024 && unit < units.length - 1) { size /= 1024; unit++ }
  return `${unit ? size.toFixed(1) : size} ${units[unit]}`
}

const placeSetting = placeIn(['retention_runs', 'max_concurrent_runs'])

function useSaveSettings() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: async (body: Data['Settings']) => value(await api.PUT('/api/v1/settings', { body })),
    onSuccess: updated => {
      client.setQueryData<StorageSettings>(['settings'], previous => ({ ...previous, ...updated }))
      void client.invalidateQueries({ queryKey: ['settings'] })
    },
  })
}

function Retention({ settings }: { settings: Data['Settings'] }) {
  const save = useSaveSettings()
  const refused = splitErrors(save.error, placeSetting)
  return <Panel title="Run retention"><form onSubmit={event => {
    const form = formData(event)
    save.mutate({ ...settings, retention_runs: Number(form.get('retention')) })
  }}>
    <div className="fields">
      <Field label="Runs with full case history" info="retentionRuns" hint="Counted per project: each project keeps its own newest runs. Older runs retain summaries, failures, and replay corpus."
        error={refused.fields.retention_runs}>
        <input key={settings.retention_runs} name="retention" type="number" min={1} required defaultValue={settings.retention_runs} />
      </Field>
    </div>
    <Button type="submit" skin="primary" disabled={save.isPending}>{save.isPending ? 'Saving…' : 'Save settings'}</Button>
    {save.isSuccess && <p role="status">Server reported retention of {save.data.retention_runs} runs.</p>}
    <ErrorText error={refused.form} />
  </form></Panel>
}

function Execution({ settings }: { settings: Data['Settings'] }) {
  const save = useSaveSettings()
  const refused = splitErrors(save.error, placeSetting)
  return <Panel title="Execution"><form onSubmit={event => {
    const form = formData(event)
    save.mutate({ ...settings, max_concurrent_runs: Number(form.get('concurrent')) })
  }}>
    <div className="fields">
      <Field label="Maximum concurrent runs" info="maxConcurrentRuns" hint="Further runs wait in the queue."
        error={refused.fields.max_concurrent_runs}>
        <input key={settings.max_concurrent_runs} name="concurrent" type="number" min={1} max={2}
          required defaultValue={settings.max_concurrent_runs} />
      </Field>
    </div>
    <Button type="submit" skin="primary" disabled={save.isPending}>{save.isPending ? 'Saving…' : 'Save execution settings'}</Button>
    {save.isSuccess && <p role="status">Server reported a concurrency limit of {save.data.max_concurrent_runs}.</p>}
    <ErrorText error={refused.form} />
  </form></Panel>
}

const count = (value: number, word: string) => `${value} ${word}${value === 1 ? '' : 's'}`

function CleanupResult({ result }: { result: Data['Cleanup'] }) {
  const projects = result.projects ?? []
  return <div className="cleanup-result">
    <p role="status">Removed {result.cases_removed} case records.</p>
    {result.retention_runs != null && <p>Retention is per project: the newest {count(result.retention_runs, 'finished run')} of
      each project {result.retention_runs === 1 ? 'keeps' : 'keep'} every case record. Older runs keep only protected cases, which are failures and the replay corpus.</p>}
    {!!projects.length && <Table label="Cleanup by project" headings={['Project', 'Runs checked', 'Kept in full', 'Protected cases in older runs', 'Case records removed']}>
      {projects.map(item => <tr key={item.project_id}><th scope="row">{item.project_name}</th><td>{item.runs_checked}</td>
        <td>{item.runs_kept_in_full}</td><td>{item.protected_cases}</td><td>{item.cases_removed}</td></tr>)}
    </Table>}
  </div>
}

function Storage({ directory, database, size }: { directory?: string; database?: string | null; size?: number | null }) {
  const client = useQueryClient()
  const cleanup = useMutation({
    mutationFn: async () => value(await api.POST('/api/v1/settings/gc')),
    onSuccess: () => { void client.invalidateQueries() },
  })
  return <Panel title="Data storage">
    <dl className="details"><dt>{database ? 'Database file' : 'Data directory'}</dt>
      <dd>{database || directory ? <code>{database || directory}</code> : 'Unavailable from this server'}</dd>
      {size != null && <><dt>Database size</dt><dd>{fileSize(size)}</dd></>}</dl>
    <Button disabled={!directory || cleanup.isPending} onClick={() => cleanup.mutate()}>Run garbage collection</Button>
    {cleanup.isSuccess && <CleanupResult result={cleanup.data} />}
    <ErrorText error={cleanup.error} />
  </Panel>
}

export function Settings() {
  const client = useQueryClient()
  const [tokenStatus, setTokenStatus] = useState('')
  const query = useQuery({
    queryKey: ['settings'],
    queryFn: async ({ signal }): Promise<StorageSettings | null> => {
      const result = await api.GET('/api/v1/settings', { signal })
      return result.response.ok && result.data === undefined ? null : value(result)
    },
  })
  const settings = query.data
  return <>
    <Page title="Settings" description="Manage server access, run retention, execution, and local data storage." />
    <QueryState query={query} loading="settings"
      missing={{ message: 'Server settings not found.', to: '/projects', label: 'Back to projects' }}>
      {settings?.retention_runs != null && settings.max_concurrent_runs != null
        ? <><Retention settings={{ retention_runs: settings.retention_runs, max_concurrent_runs: settings.max_concurrent_runs }} />
          <Execution settings={{ retention_runs: settings.retention_runs, max_concurrent_runs: settings.max_concurrent_runs }} />
          <Storage directory={settings.data_dir} database={settings.database_path} size={settings.database_size_bytes} /></>
        : <Empty>This server returned no settings. You can still manage the session token below.</Empty>}
    </QueryState>
    <Panel title="Server access"><form onSubmit={event => {
      const form = event.currentTarget
      const data = formData(event)
      const token = String(data.get('token') ?? '').trim()
      setSessionToken(token)
      form.reset()
      setTokenStatus(token ? 'Server token set for this tab.' : 'Server token cleared.')
      void client.resetQueries()
    }}>
      <Field label="Server bearer token" info="serverToken" hint="Required when the server is exposed beyond loopback. Kept in memory for this tab.">
        <input name="token" type="password" autoComplete="off" />
      </Field>
      <Button type="submit">Apply token</Button> <Button onClick={() => {
        setSessionToken(''); setTokenStatus('Server token cleared.'); void client.resetQueries()
      }}>Clear token</Button>
      {tokenStatus && <p role="status">{tokenStatus}</p>}
    </form></Panel>
  </>
}
