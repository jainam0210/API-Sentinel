import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, setSessionToken, value } from '../api/client'
import type { Data } from '../api/client'
import { Empty, ErrorText, Field, formData, Page, Panel, QueryState } from '../components/dashboard'
import { Button } from '../components/ui/button'

type StorageSettings = Data['StorageSettings']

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
  return <Panel title="Run retention"><form onSubmit={event => {
    const form = formData(event)
    save.mutate({ ...settings, retention_runs: Number(form.get('retention')) })
  }}>
    <div className="fields">
      <Field label="Runs with full case history" info="retentionRuns" hint="Older runs retain summaries, failures, and replay corpus.">
        <input key={settings.retention_runs} name="retention" type="number" min={1} required defaultValue={settings.retention_runs} />
      </Field>
    </div>
    <Button type="submit" skin="primary" disabled={save.isPending}>{save.isPending ? 'Saving…' : 'Save settings'}</Button>
    {save.isSuccess && <p role="status">Server reported retention of {save.data.retention_runs} runs.</p>}
    <ErrorText error={save.error} />
  </form></Panel>
}

function Execution({ settings }: { settings: Data['Settings'] }) {
  const save = useSaveSettings()
  return <Panel title="Execution"><form onSubmit={event => {
    const form = formData(event)
    save.mutate({ ...settings, max_concurrent_runs: Number(form.get('concurrent')) })
  }}>
    <div className="fields">
      <Field label="Maximum concurrent runs" info="maxConcurrentRuns" hint="Further runs wait in the queue.">
        <input key={settings.max_concurrent_runs} name="concurrent" type="number" min={1} max={2}
          required defaultValue={settings.max_concurrent_runs} />
      </Field>
    </div>
    <Button type="submit" skin="primary" disabled={save.isPending}>{save.isPending ? 'Saving…' : 'Save execution settings'}</Button>
    {save.isSuccess && <p role="status">Server reported a concurrency limit of {save.data.max_concurrent_runs}.</p>}
    <ErrorText error={save.error} />
  </form></Panel>
}

function Storage({ directory }: { directory?: string }) {
  const client = useQueryClient()
  const cleanup = useMutation({
    mutationFn: async () => value(await api.POST('/api/v1/settings/gc')),
    onSuccess: () => { void client.invalidateQueries() },
  })
  return <Panel title="Data storage">
    <dl className="details"><dt>Data directory</dt><dd>{directory ? <code>{directory}</code> : 'Unavailable from this server'}</dd></dl>
    <Button disabled={!directory || cleanup.isPending} onClick={() => cleanup.mutate()}>Run garbage collection</Button>
    {cleanup.isSuccess && <p role="status">Removed {cleanup.data.cases_removed} case records.</p>}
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
          <Storage directory={settings.data_dir} /></>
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
