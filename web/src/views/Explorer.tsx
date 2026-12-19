import { useState } from 'react'
import { useQueries, useQuery } from '@tanstack/react-query'
import { Link, useSearchParams } from 'react-router-dom'
import { ArrowRight } from 'lucide-react'
import Markdown from 'react-markdown'
import { api, specPath, useSpecs, useVersions, value } from '../api/client'
import type { Data } from '../api/client'
import { ProjectSelect, SpecSelect, VersionSelect } from '../components/selectors'
import { Badge, Code, coverageLabel, Empty, Field, list, methods, Metrics, Page, Panel, QueryState } from '../components/dashboard'
import { Button } from '../components/ui/button'

type Mode = 'whole' | 'operation' | 'tag' | 'method'

function Description({ children }: { children: string }) {
  return <div className="markdown"><Markdown skipHtml urlTransform={url => {
    if (url.startsWith('#')) return url
    try {
      const parsed = new URL(url)
      return ['https:', 'http:', 'mailto:'].includes(parsed.protocol) ? parsed.href : undefined
    } catch {
      return undefined
    }
  }} components={{ img: ({ alt }) => <span>{alt}</span> }}>{children}</Markdown></div>
}

function OperationDetail({ operation }: { operation: Data['Operation'] }) {
  // The scaffold's Operation omits the OpenAPI description field.
  const { description } = operation as Data['Operation'] & { description?: string }
  const statuses = Object.keys(operation.responses)
  return <Panel title={operation.summary || operation.operation_id} action={<Badge value={operation.method} />}>
    <p className="endpoint"><code>{operation.path}</code></p>
    {description && <Description>{description}</Description>}
    <dl className="details">
      <dt>Operation ID</dt><dd><code>{operation.operation_id}</code></dd>
      <dt>Tags</dt><dd>{list(operation.tags)}</dd>
      <dt>Documented statuses</dt><dd>{list(statuses)}</dd>
    </dl>
    <Metrics items={[[coverageLabel, `${new Intl.NumberFormat(undefined, { style: 'percent' }).format(operation.coverage)}`],
      ['Historical failures', operation.failure_count]]} />
    <div className="schema-sections">
      <details open><summary>Parameters</summary>{operation.parameters.length ? <Code value={operation.parameters} /> : <p>No parameters documented.</p>}</details>
      <details open><summary>Request schema</summary>{Object.keys(operation.request).length ? <Code value={operation.request} /> : <p>No request body documented.</p>}</details>
      <details open><summary>Response schemas</summary>{statuses.length ? statuses.map(status => <div key={status}>
        <h3>{status}</h3><Code value={operation.responses[status]} />
      </div>) : <p>No responses documented.</p>}</details>
      <details open><summary>Authentication</summary>{operation.security.length ? <Code value={operation.security} /> : <p>No authentication required.</p>}</details>
      {Object.keys(operation.links).length > 0 && <details><summary>Documented links</summary><Code value={operation.links} /></details>}
      {operation.unsupported.length > 0 && <details open><summary>Unsupported constructs</summary><ul>
        {operation.unsupported.map(item => <li key={item}>{item}</li>)}
      </ul></details>}
    </div>
  </Panel>
}

function Registry({ project, spec, version }: { project: string; spec: string; version: string }) {
  const query = useQuery({
    queryKey: ['operations', spec, version],
    queryFn: async ({ signal }) => value(await api.GET('/api/v1/specs/{spec_id}/versions/{version_id}/operations', {
      params: { path: { spec_id: spec, version_id: version } }, signal,
    })),
  })
  const [params, setParams] = useSearchParams()
  const [mode, setMode] = useState<Mode>('whole')
  const [choice, setChoice] = useState('')
  const operations = query.data ?? []
  const requested = params.get('operation')
  const detail = requested ? operations.find(op => op.operation_id === requested) : operations[0]
  const tags = new Map<string, Data['Operation'][]>()
  for (const op of operations) {
    for (const tag of op.tags.length ? op.tags : ['']) {
      const group = tags.get(tag) ?? []
      group.push(op)
      tags.set(tag, group)
    }
  }
  const options = mode === 'operation' ? operations.map(op => [op.operation_id, `${op.method} ${op.path}`])
    : (mode === 'tag' ? [...tags.keys()].filter(Boolean) : methods.filter(method => operations.some(op => op.method === method)))
      .map(option => [option, option])
  const selection = mode === 'whole' ? '' : options.some(([id]) => id === choice) ? choice : options[0]?.[0]
  const destination = new URLSearchParams({ project, spec, version })
  if (selection) destination.set(mode, selection)
  return <QueryState query={query} loading="operations">
    {operations.length ? <div className="registry-layout">
      <div className="stack">
        <Panel title="Operations" action={<span className="badge neutral">{operations.length}</span>}>
          {[...tags].map(([tag, group]) => <details key={tag} open className="tag">
            <summary>{tag || 'Untagged'} <small>{group.length}</small></summary>
            <ul className="item-list">{group.map(op => <li key={op.operation_id}><button type="button"
              aria-current={detail?.operation_id === op.operation_id ? 'true' : undefined}
              onClick={() => { setParams({ project, spec, version, operation: op.operation_id }); if (mode === 'operation') setChoice(op.operation_id) }}>
              <Badge value={op.method} /><code>{op.path}</code>
            </button></li>)}</ul>
          </details>)}
        </Panel>
        <Panel title="Run selection">
          <Field label="Select by"><select value={mode} onChange={event => {
            setMode(event.target.value as Mode)
            setChoice(event.target.value === 'operation' ? detail?.operation_id ?? '' : '')
          }}>
            <option value="whole">Whole specification</option><option value="operation">Operation</option>
            <option value="tag">Tag</option><option value="method">HTTP method</option>
          </select></Field>
          {mode !== 'whole' && (options.length ? <Field label="Selection"><select value={selection} onChange={event => setChoice(event.target.value)}>
            {options.map(([id, label]) => <option key={id} value={id}>{label}</option>)}
          </select></Field> : <Empty>No matching selections.</Empty>)}
          {(mode === 'whole' || selection) && <Button skin="primary" asChild><Link to={'/runs/new?' + destination}>Configure run <ArrowRight size={15} /></Link></Button>}
        </Panel>
      </div>
      {detail ? <OperationDetail operation={detail} /> : <Empty>The requested operation is unavailable in this version.</Empty>}
    </div> : <Empty>No operations were indexed for this version.</Empty>}
  </QueryState>
}

export function Explorer() {
  const [params, setParams] = useSearchParams()
  const project = params.get('project') ?? ''
  const explicitSpec = params.get('spec') ?? ''
  const requestedVersion = params.get('version') ?? ''
  const specs = useSpecs(project)
  const candidates = useQueries({
    queries: !explicitSpec && requestedVersion ? (specs.data ?? []).map(spec => ({
      queryKey: ['versions', spec.id],
      queryFn: async ({ signal }: { signal: AbortSignal }) => value(await api.GET('/api/v1/specs/{spec_id}/versions', {
        params: specPath(spec.id), signal,
      })),
    })) : [],
  })
  const match = requestedVersion ? candidates.find(candidate => candidate.data?.some(item => item.id === requestedVersion)) : undefined
  const spec = explicitSpec || (requestedVersion ? match?.data?.[0]?.spec_id : specs.data?.[0]?.id) || ''
  const versions = useVersions(spec)
  const version = requestedVersion || versions.data?.[0]?.id || ''
  const lookup = candidates.find(candidate => candidate.isError) ?? candidates.find(candidate => candidate.isPending)
  return <>
    <Page title="API Explorer" description="Browse operations, inspect their contracts, and select a scope for testing." />
    <Panel title="Specification"><div className="fields">
      <ProjectSelect id={project} change={id => setParams(id ? { project: id } : {})} />
      <SpecSelect project={project} id={spec} change={id => setParams({ project, spec: id })} />
      <VersionSelect spec={spec} id={version} change={id => setParams({ project, spec, version: id })} />
    </div></Panel>
    {!project ? <Empty>Choose a project to browse its operations.</Empty>
      : spec && version && versions.data?.some(item => item.id === version)
        ? <Registry key={`${spec}/${version}`} project={project} spec={spec} version={version} />
        : lookup && !spec ? <QueryState query={lookup} loading="the requested version">{null}</QueryState>
          : requestedVersion && specs.isSuccess && (!spec || versions.isSuccess)
            ? <Empty>The requested version is unavailable. Choose another specification or version.</Empty> : null}
  </>
}
