import { useId, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Link, useSearchParams } from 'react-router-dom'
import { ArrowUpRight, Folder, Plus } from 'lucide-react'
import { api, specPath, useProjects, useRuns, useSpecs, useTargets, useVersions, value } from '../api/client'
import type { Data } from '../api/client'
import { Badge, Confirm, Dialog, Empty, ErrorText, Field, formData, InfoTip, list, methods, Page, Panel, QueryState, readOnlyMethods, stamp, Table } from '../components/dashboard'
import { fullUrl, runName, runStrategies, runUrl } from '../components/runs'
import { useFailures } from './Failures'
import { Button } from '../components/ui/button'
import { placeIn, splitErrors, useFocusRefused } from '../serverErrors'

function ProjectEditor({ project, close, saved }: { project?: Data['Project']; close: () => void; saved: (id: string) => void }) {
  const cache = useQueryClient()
  const mutation = useMutation({
    mutationFn: async (name: string) => project
      ? value(await api.PATCH('/api/v1/projects/{project_id}', { params: { path: { project_id: project.id } }, body: { name } }))
      : value(await api.POST('/api/v1/projects', { body: { name } })),
    onSuccess: item => { void cache.invalidateQueries({ queryKey: ['projects'] }); saved(item.id); close() },
  })
  const refused = splitErrors(mutation.error, placeIn(['name']))
  return <Dialog title={project ? 'Rename project' : 'New project'} close={close}>
    <form onSubmit={event => mutation.mutate(String(formData(event).get('name')).trim())}>
      <Field label="Project name" error={refused.fields.name}><input name="name" required defaultValue={project?.name} /></Field>
      <ErrorText error={refused.form} />
      <div className="dialog-actions"><Button skin="primary" type="submit" disabled={mutation.isPending}>
        {mutation.isPending ? 'Saving…' : project ? 'Save name' : 'Create project'}
      </Button></div>
    </form>
  </Dialog>
}

function SpecImport({ project, spec, close }: { project: string; spec?: Data['Specification']; close: () => void }) {
  const [source, setSource] = useState<Data['SpecImport']['source_kind']>('file')
  const upload = useRef<HTMLInputElement>(null)
  const cache = useQueryClient()
  const mutation = useMutation({
    mutationFn: async ({ form, file }: { form: FormData; file?: File }) => {
      if (file && file.size > 5 * 1024 * 1024) throw new Error('Choose a spec file up to 5 MiB.')
      const body = {
        project_id: project, name: spec?.name ?? String(form.get('name')).trim(), label: String(form.get('label')).trim(),
        source_kind: source, source: source === 'file' ? await file?.text() ?? '' : String(form.get('source') ?? ''),
      }
      if (!body.source.trim()) throw new Error('Provide an OpenAPI specification.')
      return spec
        ? value(await api.POST('/api/v1/specs/{spec_id}/versions', { params: specPath(spec.id), body }))
        : value(await api.POST('/api/v1/specs/import', { body }))
    },
    onSuccess: item => {
      void cache.invalidateQueries({ queryKey: ['specs', project] })
      void cache.invalidateQueries({ queryKey: ['versions', item.spec_id] })
      close()
    },
  })
  const refused = splitErrors(mutation.error, placeIn(['name', 'label', 'source']))
  return <Dialog title={spec ? `Add version to ${spec.name}` : 'Import specification'} close={close}>
    <form onSubmit={event => mutation.mutate({ form: formData(event), file: upload.current?.files?.[0] })}>
      <div className="fields">
        {!spec && <Field label="Specification name" error={refused.fields.name}><input name="name" required /></Field>}
        <Field label="Version label" error={refused.fields.label}><input name="label" required placeholder={spec ? 'v2' : 'v1'} /></Field>
        <Field label="Import source"><select value={source} onChange={event => setSource(event.target.value as typeof source)}>
          <option value="file">File</option><option value="url">URL</option><option value="paste">Paste</option>
        </select></Field>
      </div>
      {source === 'file' && <Field label="OpenAPI file" hint="YAML or JSON, up to 5 MiB." error={refused.fields.source}><input ref={upload} type="file" accept=".yaml,.yml,.json" aria-required="true" /></Field>}
      {source === 'url' && <Field label="Spec URL" error={refused.fields.source}><input type="url" name="source" placeholder="https://example.com/openapi.yaml" required /></Field>}
      {source === 'paste' && <Field label="OpenAPI document" error={refused.fields.source}><textarea name="source" rows={8} required spellCheck={false} /></Field>}
      <ErrorText error={refused.form} />
      <div className="dialog-actions"><Button skin="primary" type="submit" disabled={mutation.isPending}>
        {mutation.isPending ? 'Importing…' : 'Import version'}
      </Button></div>
    </form>
  </Dialog>
}

function SpecVersions({ spec }: { spec: Data['Specification'] }) {
  const [adding, setAdding] = useState(false)
  const [removing, setRemoving] = useState<Data['SpecVersion']>()
  const versions = useVersions(spec.id)
  const cache = useQueryClient()
  const refresh = useMutation({
    mutationFn: async () => value(await api.POST('/api/v1/specs/{spec_id}/refresh', { params: specPath(spec.id) })),
    onSuccess: () => cache.invalidateQueries({ queryKey: ['versions', spec.id] }),
  })
  const remove = useMutation({
    mutationFn: async (id: string) => value(await api.DELETE('/api/v1/specs/{spec_id}/versions/{version_id}', {
      params: { path: { spec_id: spec.id, version_id: id } },
    })),
    onSuccess: () => { void cache.invalidateQueries({ queryKey: ['versions', spec.id] }); setRemoving(undefined) },
  })
  return <div className="subsection">
    <div className="line"><h3>{spec.name}</h3><div className="actions">
      <Button onClick={() => refresh.mutate()} disabled={refresh.isPending || !versions.data?.length}
        >{refresh.isPending ? 'Refreshing…' : 'Refresh source'}</Button>
      <Button onClick={() => setAdding(true)}><Plus size={15} /> Add version</Button>
    </div></div>
    <ErrorText error={refresh.error} />
    {refresh.isSuccess && <p role="status">Specification source refreshed.</p>}
    <QueryState query={versions} loading="versions">
      {versions.data?.length ? <Table headings={['Version', 'Source', 'Imported', 'Actions']}>
        {versions.data.map(version => <tr key={version.id}>
          <td><strong>{version.label}</strong><small>OpenAPI {version.openapi_version}</small>
            {version.unsupported?.length ? <small>Unsupported · {list(version.unsupported)}</small> : null}
            <details><summary>SHA-256</summary><code className="wrap">{version.sha256}</code></details></td>
          <td>{version.source_kind}<small className="wrap">{version.source_ref}</small></td>
          <td>{stamp(version.imported_at)}</td>
          <td><div className="actions"><Link to={'/explorer?' + new URLSearchParams({
            project: spec.project_id, spec: spec.id, version: version.id,
          })}>Explore <ArrowUpRight size={13} aria-hidden="true" /></Link>
            <Button skin="subtle" aria-label={`Delete version ${version.label}`} onClick={() => {
              remove.reset(); setRemoving(version)
            }}>Delete</Button></div></td>
        </tr>)}
      </Table> : <Empty>No versions imported.</Empty>}
    </QueryState>
    {adding && <SpecImport project={spec.project_id} spec={spec} close={() => setAdding(false)} />}
    {removing && <Confirm title={`Delete version ${removing.label}?`} close={() => setRemoving(undefined)}
      submit={() => remove.mutate(removing.id)} pending={remove.isPending} error={remove.error}>
      This removes the selected specification version.
    </Confirm>}
  </div>
}

type Environment = Data['Target']['env_kind']
type Method = (typeof methods)[number]

/** Local and Test targets may receive every method but TRACE; Staging and Production only read. */
export function defaultMethods(environment: Environment): Method[] {
  return environment === 'local' || environment === 'test' ? methods.filter(method => method !== 'TRACE') : [...readOnlyMethods]
}

function TargetEditor({ project, target, close }: { project: string; target?: Data['SavedTarget']; close: () => void }) {
  const [confirmed, setConfirmed] = useState(false)
  const ids = useId()
  const [environment, setEnvironment] = useState<Environment>(target?.env_kind ?? 'local')
  const [allowed, setAllowed] = useState<Method[]>(() => target
    ? methods.filter(method => target.allowed_methods.includes(method)) : defaultMethods('local'))
  const client = useQueryClient()
  const mutation = useMutation({
    mutationFn: async (body: Data['TargetInput']) => target
      ? value(await api.PUT('/api/v1/targets/{target_id}', { params: { path: { target_id: target.id } }, body }))
      : value(await api.POST('/api/v1/targets', { body })),
    onSuccess: () => { void client.invalidateQueries({ queryKey: ['targets', project] }); close() },
  })
  const editor = useRef<HTMLFormElement>(null)
  const { fields: refused, form: formError } = splitErrors(mutation.error, placeIn([
    'name', 'base_url', 'env_kind', 'authorized_by', 'allowed_methods', 'extra_allowed_hosts',
  ]))
  useFocusRefused(editor, mutation.error)
  function submit(event: FormEvent<HTMLFormElement>) {
    const form = formData(event)
    if (!confirmed) return
    mutation.mutate({
      project_id: project, name: String(form.get('name')).trim(), base_url: String(form.get('origin')),
      env_kind: environment,
      authorized_by: String(form.get('authorized')).trim(), authorized_at: new Date().toISOString(),
      allow_private_network: form.has('private'), allowed_methods: methods.filter(method => allowed.includes(method)),
      extra_allowed_hosts: String(form.get('oauth')).split(/[,\s]+/).filter(Boolean),
    })
  }
  return <Dialog title={target ? 'Edit target' : 'Add target'} close={close}>
    <form ref={editor} onSubmit={submit} onChange={() => { if (mutation.isError) mutation.reset() }}>
      <div className="fields">
        <Field label="Target name" info="targetName" error={refused.name}><input name="name" required defaultValue={target?.name} /></Field>
        <Field label="Base URL" info="baseUrl" error={refused.base_url}><input name="origin" type="url" required placeholder="http://127.0.0.1:8000" defaultValue={target?.base_url} /></Field>
        <Field label="Environment" info="environment" error={refused.env_kind}><select name="environment" value={environment} onChange={event => {
          const next = event.target.value as Environment
          setEnvironment(next)
          setAllowed(defaultMethods(next))
        }}>
          <option value="local">Local</option><option value="test">Test</option>
          <option value="staging">Staging</option><option value="production">Production</option>
        </select></Field>
        <Field label="Authorized by" info="authorizedBy" hint="Your name — the person who confirms you may test this API" error={refused.authorized_by}>
          <input name="authorized" required placeholder="Your name" autoComplete="name" defaultValue={target?.authorized_by} />
        </Field>
      </div>
      <fieldset className="checkbox-group" aria-labelledby={`${ids}-methods`} aria-describedby={`${ids}-defaults`}>
        <legend className="legend-row has-tip"><span id={`${ids}-methods`}>Allowed methods</span>
          <InfoTip topic="allowedMethods" label="Allowed methods" /></legend>
        {methods.map(method => <label key={method}>
          <input type="checkbox" name="method" value={method} checked={allowed.includes(method)} onChange={event => setAllowed(
            event.target.checked ? [...allowed, method] : allowed.filter(item => item !== method))} /> {method}
        </label>)}
        <small id={`${ids}-defaults`} className="method-defaults">Changing the environment selects its defaults: Local and Test allow all methods except TRACE; Staging and Production allow GET, HEAD and OPTIONS.</small>
        {refused.allowed_methods && <small className="field-error">{refused.allowed_methods}</small>}
      </fieldset>
      <Field label="Allowed OAuth hosts" info="oauthHosts" hint="Separate hostnames with commas." error={refused.extra_allowed_hosts}><input name="oauth" defaultValue={target?.extra_allowed_hosts.join(', ')} /></Field>
      <div className="check has-tip"><label><input type="checkbox" name="private" defaultChecked={target?.allow_private_network} /> Allow private network addresses</label>
        <InfoTip topic="privateNetwork" label="Allow private network addresses" /></div>
      <div className="check has-tip"><label><input type="checkbox" required checked={confirmed} onChange={event => setConfirmed(event.target.checked)} />
        I confirm I am authorized to test this target.</label>
        <InfoTip topic="authorizationConfirmed" label="the authorization confirmation" /></div>
      <ErrorText error={formError} />
      <div className="dialog-actions"><Button skin="primary" type="submit" disabled={!confirmed || mutation.isPending}>
        {mutation.isPending ? 'Saving…' : 'Save target'}
      </Button></div>
    </form>
  </Dialog>
}

function ProjectDetails({ project, cleared }: { project: Data['Project']; cleared: () => void }) {
  const [editing, setEditing] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const [importing, setImporting] = useState(false)
  const [targetEdit, setTargetEdit] = useState<Data['SavedTarget'] | 'new'>()
  const [targetDelete, setTargetDelete] = useState<Data['SavedTarget']>()
  const runs = useRuns(project.id)
  const failures = useFailures(project.id)
  const specs = useSpecs(project.id)
  const targets = useTargets(project.id)
  const cache = useQueryClient()
  const remove = useMutation({
    mutationFn: async () => value(await api.DELETE('/api/v1/projects/{project_id}', { params: { path: { project_id: project.id } } })),
    onSuccess: () => {
      setDeleting(false)
      void cache.invalidateQueries()
      cleared()
    },
  })
  const removeTarget = useMutation({
    mutationFn: async (id: string) => value(await api.DELETE('/api/v1/targets/{target_id}', { params: { path: { target_id: id } } })),
    onSuccess: () => { void cache.invalidateQueries({ queryKey: ['targets', project.id] }); setTargetDelete(undefined) },
  })
  return <div className="stack">
    <div className="project-heading line"><div><h2>{project.name}</h2><small>Created {stamp(project.created_at)}</small></div>
      <div className="actions"><Button onClick={() => setEditing(true)}>Rename</Button>
        <Button skin="subtle" onClick={() => { remove.reset(); setDeleting(true) }}>Delete project</Button></div></div>
    <Panel title="Specifications" action={<Button onClick={() => setImporting(true)}><Plus size={16} /> Import spec</Button>}>
      <QueryState query={specs} loading="specifications">
        {specs.data?.length ? specs.data.map(spec => <SpecVersions key={spec.id} spec={spec} />)
          : <Empty>Import an OpenAPI document to browse its operations.</Empty>}
      </QueryState>
    </Panel>
    <Panel title="Targets" action={<Button onClick={() => setTargetEdit('new')}><Plus size={16} /> Add target</Button>}>
      <QueryState query={targets} loading="targets">
        {targets.data?.length ? targets.data.map(target => <div className="target-row" key={target.id}>
          <div><div className="actions"><strong>{target.name}</strong><Badge value={target.env_kind} /></div>
            <code className="wrap">{fullUrl(target.base_url)}</code><small>Authorized by {target.authorized_by} · {stamp(target.authorized_at)}</small>
            <small>Allowed methods · {list(target.allowed_methods)}</small></div>
          <div className="actions"><Button onClick={() => setTargetEdit(target)}>Edit</Button>
            <Button skin="subtle" aria-label={`Delete target ${target.name}`} onClick={() => {
              removeTarget.reset(); setTargetDelete(target)
            }}>Delete</Button></div>
        </div>) : <Empty>Add an authorized target to configure a run.</Empty>}
      </QueryState>
    </Panel>
    <div className="two-column">
      <Panel title="Recent runs"><QueryState query={runs} loading="project runs">
        {runs.data?.length ? runs.data.slice(0, 4).map(run => <div className="line row" key={run.id}>
          <div className="wrap"><Link to={`/runs/${run.id}`}>{runName(run)}</Link>
            <small className="block">{runUrl(run)} · {list(runStrategies(run))} · Spec {run.spec_label ?? '—'}</small></div><Badge value={run.status} />
        </div>) : <Empty>No runs in this project.</Empty>}
      </QueryState></Panel>
      <Panel title="Recent failures"><QueryState query={failures} loading="project failures">
        {failures.data?.length ? failures.data.slice(0, 4).map(item => <div className="line row" key={item.id}>
          <Link to={`/failures/${item.id}`}>{item.operation_id}</Link><Badge value={item.category} />
        </div>) : <Empty>No failures in this project.</Empty>}
      </QueryState></Panel>
    </div>
    {editing && <ProjectEditor project={project} close={() => setEditing(false)} saved={() => {}} />}
    {deleting && <Confirm title={`Delete project ${project.name}?`} close={() => setDeleting(false)}
      submit={() => remove.mutate()} pending={remove.isPending} error={remove.error}>
      The project and its associated data will be removed.
    </Confirm>}
    {targetDelete && <Confirm title={`Delete target ${targetDelete.name}?`} close={() => setTargetDelete(undefined)}
      submit={() => removeTarget.mutate(targetDelete.id)} pending={removeTarget.isPending} error={removeTarget.error}>
      This removes the saved target from the project.
    </Confirm>}
    {importing && <SpecImport project={project.id} close={() => setImporting(false)} />}
    {targetEdit && <TargetEditor project={project.id} target={targetEdit === 'new' ? undefined : targetEdit} close={() => setTargetEdit(undefined)} />}
  </div>
}

export function Projects() {
  const projects = useProjects()
  const [params, setParams] = useSearchParams()
  const [creating, setCreating] = useState(false)
  const project = projects.data?.find(item => item.id === params.get('project')) ?? projects.data?.[0]
  return <>
    <Page title="Projects" description="Manage OpenAPI specifications and authorized test targets."
      actions={<Button skin="primary" onClick={() => setCreating(true)}><Plus size={18} /> New project</Button>} />
    <QueryState query={projects} loading="projects"
      missing={{ message: 'Projects not found.', to: '/settings', label: 'Go to server settings' }}>
      {project ? <div className="layout-projects">
        <Panel title="Workspace projects"><nav className="item-list" aria-label="Projects">
          {projects.data?.map(item => <Link key={item.id} to={'?project=' + encodeURIComponent(item.id)}
            aria-current={project.id === item.id ? 'true' : undefined}><Folder size={17} aria-hidden="true" />{item.name}</Link>)}
        </nav></Panel>
        <ProjectDetails key={project.id} project={project} cleared={() => setParams({})} />
      </div> : <Empty>No projects yet. Create a project to import a specification.</Empty>}
    </QueryState>
    {creating && <ProjectEditor close={() => setCreating(false)} saved={id => setParams({ project: id })} />}
  </>
}
