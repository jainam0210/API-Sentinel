import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, apiFetch, setSessionToken, value } from '../api/client'
import type { Data } from '../api/client'
import { Confirm, ErrorText, Field, formData, Page, Panel, QueryState } from '../components/dashboard'
import { Button } from '../components/ui/button'

type StorageSettings = Data['Settings'] & { data_dir?: string }

function Retention({ settings }: { settings: StorageSettings }) {
  const client = useQueryClient()
  const save = useMutation({
    mutationFn: async (body: Data['Settings']) => value(await api.PUT('/api/v1/settings', { body })),
    onSuccess: updated => {
      client.setQueryData<StorageSettings>(['settings'], previous => ({ ...previous, ...updated }))
      void client.invalidateQueries({ queryKey: ['settings'] })
    },
  })
  return <Panel title="Run retention"><form onSubmit={event => {
    const form = formData(event)
    save.mutate({ retention_runs: Number(form.get('retention')), max_concurrent_runs: Number(form.get('concurrent')) })
  }}>
    <div className="fields">
      <Field label="Runs with full case history" hint="Older runs retain summaries, failures, and replay corpus.">
        <input key={settings.retention_runs} name="retention" type="number" min={1} required defaultValue={settings.retention_runs} />
      </Field>
      <Field label="Maximum concurrent runs"><input key={settings.max_concurrent_runs} name="concurrent" type="number" min={1} max={2}
        required defaultValue={settings.max_concurrent_runs} /></Field>
    </div>
    <Button type="submit" skin="primary" disabled={save.isPending}>{save.isPending ? 'Saving…' : 'Save settings'}</Button>
    {save.isSuccess && <p role="status">Server reported retention of {save.data.retention_runs} runs and a concurrency limit of {save.data.max_concurrent_runs}.</p>}
    <ErrorText error={save.error} />
  </form></Panel>
}

function Storage({ directory }: { directory?: string }) {
  const [confirm, setConfirm] = useState(false)
  const gc = useMutation({
    mutationFn: async () => {
      // Provisional integration until the backend publishes a GC route in OpenAPI.
      const response = await apiFetch(new Request(new URL('/api/v1/settings/gc', window.location.origin), { method: 'POST' }))
      if ([404, 405, 501].includes(response.status)) throw new Error('Garbage collection is unavailable on this server.')
      if (!response.ok) throw new Error(`Cleanup failed (HTTP ${response.status}).`)
    },
    onSuccess: () => setConfirm(false),
  })
  return <Panel title="Data storage">
    <dl className="details"><dt>Data directory</dt><dd>{directory ? <code>{directory}</code> : 'Unavailable from this server'}</dd></dl>
    <Button onClick={() => { gc.reset(); setConfirm(true) }}>Run garbage collection</Button>
    {gc.isSuccess && <p role="status">Garbage collection complete.</p>}
    {confirm && <Confirm title="Clean up retained case data?" label="Run garbage collection" close={() => setConfirm(false)}
      pending={gc.isPending} error={gc.error} submit={() => gc.mutate()}>The server applies its configured run retention policy.</Confirm>}
  </Panel>
}

export function Settings() {
  const client = useQueryClient()
  const [tokenStatus, setTokenStatus] = useState('')
  const query = useQuery({
    queryKey: ['settings'],
    queryFn: async ({ signal }): Promise<StorageSettings> => value(await api.GET('/api/v1/settings', { signal })),
  })
  return <>
    <Page title="Settings" description="Manage server access, run retention, and local data storage." />
    <QueryState query={query} loading="settings">{query.data && <>
      <Retention settings={query.data} /><Storage directory={query.data.data_dir} />
    </>}</QueryState>
    <Panel title="Server access"><form onSubmit={event => {
      const form = event.currentTarget
      const data = formData(event)
      const token = String(data.get('token') ?? '').trim()
      setSessionToken(token)
      form.reset()
      setTokenStatus(token ? 'Server token set for this tab.' : 'Server token cleared.')
      void client.resetQueries()
    }}>
      <Field label="Server bearer token" hint="Required when the server is exposed beyond loopback. Kept in memory for this tab.">
        <input name="token" type="password" autoComplete="off" />
      </Field>
      <Button type="submit">Apply token</Button> <Button onClick={() => {
        setSessionToken(''); setTokenStatus('Server token cleared.'); void client.resetQueries()
      }}>Clear token</Button>
      {tokenStatus && <p role="status">{tokenStatus}</p>}
    </form></Panel>
  </>
}
