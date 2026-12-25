import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { Play } from 'lucide-react'
import { api, HttpError, projectQuery, specPath, useTargets, useVersions, value } from '../api/client'
import type { Data, ErrorDetail } from '../api/client'
import { Badge, Empty, ErrorText, Field, formData, list, methods, Page, Panel, QueryState, readOnlyMethods } from '../components/dashboard'
import { fullUrl, RunWarnings } from '../components/runs'
import { ProjectSelect, SpecSelect, VersionSelect } from '../components/selectors'
import { Button } from '../components/ui/button'
import { headerExample, type HelpTopic } from '../fieldHelp'
import { headerNameRefusal } from '../recordKeys'
import { lastPart, splitErrors, useFocusRefused } from '../serverErrors'

const strategies = [
  ['examples', 'Spec examples'], ['positive', 'Positive'], ['negative', 'Negative'], ['boundary', 'Boundary'],
  ['stateful', 'Stateful'], ['performance', 'Performance'],
] as const
const limits = [
  ['max_examples_per_op', 'Examples per operation', 50, 10000, 1],
  ['max_requests_total', 'Total requests', 1000, 1440000, 1],
  ['max_run_seconds', 'Run duration (s)', 300, 7200, 1],
  ['request_timeout_s', 'Request timeout (s)', 10, 120, 'any'],
  ['rate_limit_rps', 'Rate limit (requests/s)', 2, 200, 'any'],
  ['concurrency', 'Performance and replay concurrency', 1, 32, 1],
  ['max_request_bytes', 'Request size limit (bytes)', 1048576, 16777216, 1],
  ['max_response_bytes', 'Response size limit (bytes)', 1048576, 16777216, 1],
  ['max_stateful_steps', 'Stateful steps', 10, 1000, 1],
] as const satisfies readonly [keyof Data['Limits'], string, number, number, number | 'any'][]
/** Requests per second a run starts with, the same as the server uses (D-log-58). */
export const defaultRate = (environment?: Data['Target']['env_kind']) => environment === 'local' || environment === 'test' ? 20 : 2

const checks: Data['Checks'] = {
  enabled: ['not_a_server_error', 'status_code_conformance', 'content_type_conformance', 'response_schema_conformance',
    'response_headers_conformance', 'negative_data_rejection', 'positive_data_acceptance', 'ignored_auth'],
  invariants: [], ignore_volatile: [],
}
const authKinds: [Data['AuthConfig']['kind'], string][] = [
  ['none', 'None'], ['bearer', 'Bearer token'], ['api_key', 'API key'], ['basic', 'Basic'],
  ['headers', 'Custom headers'], ['oauth2_cc', 'OAuth2 client credentials'],
]
const referencePattern = String.raw`(?:env:[A-Za-z_][A-Za-z0-9_]*|session:[A-Za-z0-9_\-]+)`
const isReference = new RegExp(`^${referencePattern}$`)
const csv = (field: FormDataEntryValue | null) => String(field ?? '').split(',').map(item => item.trim()).filter(Boolean)
const authFields = {
  none: [], bearer: [['token', 'Token reference']], api_key: [['key', 'Key reference']],
  basic: [['username', 'Username reference'], ['password', 'Password reference']],
  headers: [], oauth2_cc: [['client_id', 'Client ID reference'], ['client_secret', 'Client secret reference']],
} as const satisfies Record<Data['AuthConfig']['kind'], readonly (readonly [HelpTopic, string])[]>
export const referenceMessage = 'Use env:VARIABLE or session:ID'
export const keyNameMessage = 'Enter the key name, for example X-API-Key.'
export const keyEqualsMessage = 'The API key header name has an extra =. Enter the header name alone, for example X-API-Key'
/** Why the name of an API key sent in a header is refused, or nothing when it is accepted. */
const keyHeaderRefusal = (name: string) => name.includes('=') ? keyEqualsMessage : headerNameRefusal(name)

type AuthValue = Data['AuthConfig']['values'][string]
const referenceOf = (value?: AuthValue) => typeof value === 'object' ? value.ref : value

// A header line is Name=reference, optionally followed by secret:false.
function headerEntry(line: string): [string, AuthValue] {
  const [name = '', rest = '', ...more] = line.split('=').map(part => part.trim())
  // Nothing after a second = is dropped in silence. The whole line is refused.
  if (more.length) return [name, '']
  const [ref = '', flag, ...extra] = rest.split(/\s+/)
  if (!flag) return [name, ref]
  return [name, flag === 'secret:false' && !extra.length ? { ref, secret: false } : '']
}

/** Line numbers of header references that are refused. */
export function invalidHeaderLines(text: string) {
  return text.split('\n').flatMap((line, index) => {
    if (!line.trim()) return []
    const [name, value] = headerEntry(line)
    return name && !headerNameRefusal(name) && isReference.test(referenceOf(value) ?? '') ? [] : [index + 1]
  })
}

// The TOML file writes a header as Name = { ref = "env:X", secret = false }. This field does not.
function tomlLineMessage(line: string, number: number) {
  const table = /^([^=]*)=\s*\{(.*)$/.exec(line)
  if (!table) return undefined
  const [, key = '', body = ''] = table
  const name = key.trim().replace(/^["']|["']$/g, '')
  const ref = /\bref\s*=\s*["']([^"']*)["']/.exec(body)?.[1] ?? ''
  // Only a header name and a reference are repeated. Anything else may be a pasted secret.
  const accepted = `${/^[A-Za-z0-9!#$%&'*+.^_`|~-]+$/.test(name) ? name : 'Name'}=${isReference.test(ref) ? ref : 'env:VARIABLE'}`
    + (/\bsecret\s*=\s*false\b/.test(body) ? ' secret:false' : '')
  return `Line ${number}: that is the TOML file syntax; in this field write the line as ${accepted}`
}

/** What is particular about a refused line, when more can be said than that it needs a reference. */
function lineMessage(line: string, number: number) {
  const toml = tomlLineMessage(line, number)
  if (toml) return toml
  const [name = '', ...parts] = line.split('=')
  if (parts.length > 1) {
    return `Line ${number}: only one = is allowed. Write it as Name=env:VARIABLE or Name=session:ID, then secret:false for an identifier.`
  }
  const reserved = headerNameRefusal(name.trim())
  return reserved && `Line ${number}: ${reserved}`
}

const lineMessages = (text: string) => text.split('\n').flatMap((line, index) => lineMessage(line, index + 1) ?? [])

/** What to correct in the header references, or nothing when every line is accepted. */
function headerError(text: string) {
  const lines = text.split('\n')
  const plain = invalidHeaderLines(text).filter(number => !lineMessage(lines[number - 1] ?? '', number))
  return [
    ...lineMessages(text),
    ...(plain.length ? [`${referenceMessage} after Name= (check line ${plain.join(', ')}).`] : []),
  ].join('\n') || undefined
}

const headerLine = ([name, value]: [string, AuthValue]) =>
  `${name}=${referenceOf(value)}${typeof value === 'object' && !value.secret ? ' secret:false' : ''}`

function authConfig(form: FormData, kind: Data['AuthConfig']['kind']): Data['AuthConfig'] {
  const entries: [string, AuthValue][] = kind === 'headers'
    ? String(form.get('headerRefs') ?? '').split('\n').filter(line => line.trim()).map(headerEntry)
    : authFields[kind].map(([id]) => [id, String(form.get(id) ?? '')])
  const refusedLine = ([key, value]: [string, AuthValue]) =>
    !key || !isReference.test(referenceOf(value) ?? '') || (kind === 'headers' && !!headerNameRefusal(key))
  if (kind !== 'none' && (!entries.length || entries.some(refusedLine))) {
    const specific = kind === 'headers' ? lineMessages(String(form.get('headerRefs') ?? '')).join('\n') : ''
    throw new Error(specific || 'Use env:VARIABLE or session:ID credential references.')
  }
  const auth: Data['AuthConfig'] = { kind, values: Object.fromEntries(entries), scopes: [] }
  if (kind === 'api_key') {
    auth.location = form.get('location') as Data['AuthConfig']['location']
    auth.name = String(form.get('keyName') ?? '').trim()
    // Without a name the key would silently not be sent.
    if (!auth.name) throw new Error(keyNameMessage)
    const refusal = auth.location === 'header' && keyHeaderRefusal(auth.name)
    if (refusal) throw new Error(refusal)
  }
  if (kind === 'oauth2_cc') {
    auth.token_url = String(form.get('tokenUrl'))
    auth.scopes = csv(form.get('scopes'))
  }
  return auth
}

/** The form field a validation detail belongs to. Several rules have no field of their own in the location. */
function placeError(kind: Data['AuthConfig']['kind'], names: readonly string[]) {
  const credentials = kind === 'headers' ? 'headerRefs' : authFields[kind][0]?.[0]
  return (detail: ErrorDetail) => {
    const last = lastPart(detail)
    if (last === 'values') return credentials
    if (last === 'base_url') return 'target'
    if (last === 'name' && detail.loc.at(-2) === 'auth') return 'keyName'
    if (names.includes(last)) return last
    if (last === 'auth') return kind === 'api_key' ? 'keyName' : kind === 'oauth2_cc' && /token URL/.test(detail.msg) ? 'tokenUrl' : credentials
    if (kind === 'oauth2_cc' && detail.msg.startsWith('OAuth host')) return 'tokenUrl'
    return undefined
  }
}

type Refused = Record<string, string>

function ReferenceField({ id, label, initial, refused }: { id: HelpTopic; label: string; initial?: AuthValue; refused?: string }) {
  const [text, setText] = useState(referenceOf(initial) ?? '')
  const [checked, setChecked] = useState(false)
  return <Field label={label} hint="env:VARIABLE or session:ID" info={id}
    error={checked && !isReference.test(text) ? referenceMessage : refused}>
    <input name={id} value={text} onChange={event => setText(event.target.value)} onBlur={() => setChecked(true)}
      onInvalid={() => setChecked(true)} pattern={referencePattern} autoComplete="off" required />
  </Field>
}

const keyLocations = ['header', 'query', 'cookie'] as const

/** The API keys the version declares, those the selected operations use first. */
function useDeclaredKeys(spec: string, version: string, selected: Data['Selection']) {
  const versions = useVersions(spec)
  const keys = versions.data?.find(item => item.id === version)?.security_schemes
    ?.filter(scheme => scheme.type === 'apiKey' && scheme.name) ?? []
  const narrowed = selected.operation_ids.length > 0 || selected.tags.length > 0 || selected.methods.length > 0
  // Only a choice between several keys needs the operations.
  const operations = useQuery({
    queryKey: ['operations', spec, version], enabled: keys.length > 1 && narrowed,
    queryFn: async ({ signal }) => value(await api.GET('/api/v1/specs/{spec_id}/versions/{version_id}/operations', {
      params: { path: { ...specPath(spec).path, version_id: version } }, signal,
    })),
  })
  const used = new Set((operations.data ?? []).filter(item => selected.operation_ids.includes(item.operation_id)
    || item.tags.some(tag => selected.tags.includes(tag)) || (selected.methods as string[]).includes(item.method))
    .flatMap(item => item.security_schemes?.map(scheme => scheme.id) ?? []))
  return [...keys].sort((a, b) => Number(used.has(b.id)) - Number(used.has(a.id)))
}

/** Name and location of an API key. They start from the specification until someone edits them. */
function KeyFields({ initial, declared, refused }: {
  initial?: Data['AuthConfig']; declared: Data['SecurityScheme'][]; refused: Refused
}) {
  const [typed, setTyped] = useState(initial?.name)
  const [chosen, setChosen] = useState(initial?.location)
  const [checked, setChecked] = useState(false)
  const text = typed ?? declared[0]?.name ?? ''
  const location = chosen ?? keyLocations.find(item => item === declared[0]?.location) ?? 'header'
  const refusal = location === 'header' ? keyHeaderRefusal(text.trim()) : undefined
  return <>
    <Field label="Key location" info="keyLocation" error={refused.location}><select name="location" value={location}
      onChange={event => setChosen(keyLocations.find(item => item === event.target.value))}>
      <option value="header">Header</option><option value="query">Query</option><option value="cookie">Cookie</option></select></Field>
    <Field label="Key name" info="keyName" error={checked && !text.trim() ? keyNameMessage : (checked && refusal) || refused.keyName}
      hint={declared.length ? `Declared by the specification: ${declared.map(item => `${item.name} (${item.location ?? 'header'})`).join(', ')}` : undefined}>
      <input name="keyName" required placeholder="X-API-Key" value={text} onChange={event => setTyped(event.target.value)}
        onBlur={() => setChecked(true)} onInvalid={() => setChecked(true)} autoComplete="off" />
    </Field>
  </>
}

function HeaderReferences({ initial, refused }: { initial?: Data['AuthConfig']; refused?: string }) {
  const [text, setText] = useState(() => Object.entries(initial?.values ?? {}).map(headerLine).join('\n'))
  const [checked, setChecked] = useState(false)
  return <Field label="Header references" info="headerRefs"
    hint={`One header per line. End a line with secret:false for an identifier such as a tenant ID. For example:\n${headerExample}`}
    error={(checked && headerError(text)) || refused}>
    <textarea name="headerRefs" required rows={3} spellCheck={false} autoComplete="off" value={text}
      onChange={event => setText(event.target.value)} onBlur={() => setChecked(true)} onInvalid={() => setChecked(true)} />
  </Field>
}

function Authentication({ kind, change, initial, declared, refused }: {
  kind: Data['AuthConfig']['kind']; change: (kind: Data['AuthConfig']['kind']) => void; initial?: Data['AuthConfig']
  declared: Data['SecurityScheme'][]; refused: Refused
}) {
  return <Panel title="Authentication"><div className="fields">
    <Field label="Authentication type" info="authKind"><select value={kind} onChange={event => change(event.target.value as typeof kind)}>
      {authKinds.map(([id, label]) => <option key={id} value={id}>{label}</option>)}
    </select></Field>
    {authFields[kind].map(([id, label]) => <ReferenceField key={id} id={id} label={label} initial={initial?.values[id]} refused={refused[id]} />)}
    {kind === 'api_key' && <KeyFields initial={initial?.kind === 'api_key' ? initial : undefined} declared={declared} refused={refused} />}
    {kind === 'oauth2_cc' && <>
      <Field label="Token URL" info="tokenUrl" error={refused.tokenUrl}><input name="tokenUrl" type="url" required defaultValue={initial?.token_url ?? ''} /></Field>
      <Field label="Scopes" info="scopes" hint="Separate scopes with commas." error={refused.scopes}><input name="scopes" defaultValue={initial?.scopes.join(', ')} /></Field>
    </>}
  </div>
    {kind === 'headers' && <HeaderReferences initial={initial} refused={refused.headerRefs} />}
  </Panel>
}

/** Request parts whose errors are shown on a field of the same name. */
const requestParts = [...limits.map(([id]) => id), 'operation_ids', 'exclude', 'path_glob', 'label', 'seed', 'scopes', 'location']

/** The configuration as it is now, or nothing while a field still needs a valid value. */
function complete(form: HTMLFormElement | null, build: (data: FormData) => Data['RunConfig']) {
  // Reading `validity` keeps the fields quiet; checkValidity() would mark them as refused.
  if (!form || [...form.elements].some(item => 'validity' in item && !(item.validity as ValidityState).valid)) return undefined
  try {
    return build(new FormData(form))
  } catch {
    return undefined
  }
}

const validateRun = async (body: Data['RunConfig'], signal?: AbortSignal) =>
  value(await api.POST('/api/v1/runs/validate', { body, signal }))

function RunEditor({ project, spec, version, selected, saved }: {
  project: string; spec: string; version: string; selected: Data['Selection']; saved?: Data['RunConfig']
}) {
  const [targetId, setTargetId] = useState('')
  const [override, setOverride] = useState(false)
  const [kind, setKind] = useState<Data['AuthConfig']['kind']>(saved?.auth.kind ?? 'none')
  const [enabled, setEnabled] = useState(new Set(strategies.filter(([id]) => saved?.strategies[id].enabled
    ?? (id === 'examples' || id === 'positive')).map(([id]) => id)))
  const [typedRate, setRate] = useState(saved ? String(saved.limits.rate_limit_rps) : undefined)
  const [notice, setNotice] = useState('')
  const targets = useTargets(project)
  const navigate = useNavigate()
  const client = useQueryClient()
  const target = targets.data?.find(item => item.id === targetId)
  const rate = typedRate ?? String(defaultRate(target?.env_kind))
  const declared = useDeclaredKeys(spec, version, selected)
  const form = useRef<HTMLFormElement>(null)
  const [edits, setEdits] = useState(0)
  const [draft, setDraft] = useState<Data['RunConfig']>()
  const restricted = target?.env_kind === 'production' && !override
  const invalidTarget = restricted && target.allowed_methods.some(method => !readOnlyMethods.includes(method))
  const invalidSelection = target && selected.methods.some(method => !target.allowed_methods.includes(method))
  function build(data: FormData): Data['RunConfig'] {
    if (!target) throw new Error('Choose an authorized target.')
    const { id: _targetId, project_id: _projectId, ...snapshot } = target
    void _targetId; void _projectId
    const active = Object.fromEntries(strategies.map(([id]) => [id, {
      enabled: enabled.has(id) && !(restricted && (['performance', 'stateful', 'negative', 'boundary'].includes(id))),
      options: saved?.strategies[id].options ?? {},
    }])) as Data['Strategies']
    if (!Object.values(active).some(strategy => strategy.enabled)) throw new Error('Enable at least one strategy.')
    const runLimits = Object.fromEntries(limits.map(([id]) => [id, Number(data.get(id))])) as Data['Limits']
    if (runLimits.request_timeout_s <= 0 || runLimits.rate_limit_rps <= 0) {
      throw new Error('Request timeout and rate limit must be greater than zero.')
    }
    const label = String(data.get('label') ?? '').trim()
    return {
      ...(label ? { label } : {}), project_id: project, spec_version_id: version, target: snapshot,
      auth: authConfig(data, kind), strategies: active,
      limits: runLimits,
      selection: {
        ...selected, operation_ids: csv(data.get('operationIds')), exclude: csv(data.get('exclude')),
        path_glob: String(data.get('pathGlob')).trim() || '*',
      },
      checks: saved?.checks ?? checks, engine_versions: {},
      allow_unsafe_production: target.env_kind === 'production' && override,
      ...(data.get('seed') ? { seed: Number(data.get('seed')) } : {}),
    }
  }
  // Check the configuration shortly after each change, so its limits show before the run starts.
  const declaredKey = declared[0]?.id
  const buildNow = useRef(build)
  useEffect(() => { buildNow.current = build })
  useEffect(() => {
    const timer = setTimeout(() => setDraft(invalidTarget || invalidSelection
      ? undefined : complete(form.current, data => buildNow.current(data))), 400)
    return () => clearTimeout(timer)
  }, [edits, targetId, override, kind, enabled, declaredKey, invalidTarget, invalidSelection])
  const check = useQuery({
    queryKey: ['run-check', draft], enabled: !!draft, staleTime: 60000, retry: false,
    queryFn: ({ signal }) => validateRun(draft!, signal),
  })
  const mutation = useMutation({
    mutationFn: async ({ data, save }: { data: FormData; save: boolean }) => {
      const body = build(data)
      if (save) {
        const name = String(data.get('configName')).trim()
        if (!name) throw new Error('Enter a name to save the configuration.')
        const config = value(await api.POST('/api/v1/configs', { body: { name, config: body } }))
        return { saved: config.name }
      }
      // The run stores these warnings and shows them on its page, so they never hold it back.
      // A refusal names the fields to correct. Any other failed check leaves the decision to the run itself.
      await client.fetchQuery({
        queryKey: ['run-check', body], staleTime: 60000, retry: false, queryFn: ({ signal }) => validateRun(body, signal),
      }).catch(error => { if (error instanceof HttpError && error.status === 422) throw error })
      const run = value(await api.POST('/api/v1/runs', { body }))
      return { run }
    },
    onSuccess: result => {
      if (result.run) {
        client.setQueryData(['run', result.run.id], result.run)
        void client.invalidateQueries({ queryKey: ['runs'] })
        navigate(`/runs/${encodeURIComponent(result.run.id)}/live`)
      } else {
        void client.invalidateQueries({ queryKey: ['configs'] })
        setNotice(`Saved configuration “${result.saved}”.`)
      }
    },
  })
  function submit(event: FormEvent<HTMLFormElement>) {
    const data = formData(event)
    if (invalidTarget || invalidSelection || mutation.isPending) return
    setNotice('')
    const submitter = (event.nativeEvent as SubmitEvent).submitter
    mutation.mutate({ data, save: submitter instanceof HTMLButtonElement && submitter.value === 'save' })
  }
  const place = placeError(kind, requestParts)
  const { form: formError } = splitErrors(mutation.error, place)
  // The check that runs while someone edits can already say what the server would refuse.
  const foreseen = draft && check.error instanceof HttpError && check.error.status === 422 ? check.error : null
  const { fields: refused } = splitErrors(mutation.error ?? foreseen, place)
  useFocusRefused(form, mutation.error)
  const warnings = draft ? check.data?.warnings : undefined
  return <form ref={form} onSubmit={submit} className="stack" onChange={() => {
    setEdits(count => count + 1)
    if (mutation.isError) mutation.reset()
  }}>
    <Panel title="Target and selection">
      <QueryState query={targets} loading="targets">
        {targets.data?.length ? <Field label="Target" info="runTarget" error={refused.target}><select required value={targetId} onChange={event => {
          setTargetId(event.target.value); setOverride(false)
        }}>
          <option value="">Choose an authorized target</option>
          {targets.data.map(item => <option key={item.id} value={item.id}>{item.name} · {fullUrl(item.base_url)} ({item.env_kind})</option>)}
        </select></Field> : <Empty>Add an authorized target in Projects first.</Empty>}
      </QueryState>
      {target && <div className="target-summary"><Badge value={target.env_kind} /> <code className="wrap">{fullUrl(target.base_url)}</code>
        <small>Authorized by {target.authorized_by} · Methods allowed by target: {list(target.allowed_methods)}</small></div>}
      {target?.env_kind === 'production' && <>
        <p className={`notice ${override ? 'danger' : 'warn'}`}>{override
          ? 'Unsafe production override enabled for this run.'
          : 'Production restricts testing to GET, HEAD and OPTIONS at up to 2 requests/s. Negative, boundary, stateful and performance strategies are disabled.'}</p>
        <label className="check"><input type="checkbox" checked={override} onChange={event => setOverride(event.target.checked)} />
          Allow unsafe production settings for this run</label>
      </>}
      {invalidTarget && <p className="notice danger" role="alert">This target allows additional methods. Edit its allowlist in Projects to run with production restrictions.</p>}
      {invalidSelection && <p className="notice danger" role="alert">The selected method is outside this target’s allowlist.</p>}
      <p>{selected.tags.length ? `Selected tags · ${list(selected.tags)}`
        : selected.methods.length ? `Selected methods · ${list(selected.methods)}`
          : selected.operation_ids.length ? 'Selected operations' : 'Whole specification by default'}</p>
      <div className="fields">
        <Field label="Include operation IDs" info="includeOperations" hint="Separate IDs with commas." error={refused.operation_ids}><input name="operationIds" defaultValue={selected.operation_ids.join(', ')} /></Field>
        <Field label="Exclude operation IDs" info="excludeOperations" hint="Separate IDs with commas." error={refused.exclude}><input name="exclude" defaultValue={selected.exclude.join(', ')} /></Field>
        <Field label="Include path pattern" info="pathGlob" error={refused.path_glob}><input name="pathGlob" defaultValue={selected.path_glob} /></Field>
      </div>
    </Panel>
    <Panel title="Strategies"><fieldset className="checkbox-group"><legend>Generation and execution</legend>
      {strategies.map(([id, label]) => {
        const disabled = !!restricted && (['performance', 'stateful', 'negative', 'boundary'].includes(id))
        return <label key={id}><input type="checkbox" checked={enabled.has(id) && !disabled} disabled={disabled} onChange={event => {
          const next = new Set(enabled)
          if (event.target.checked) next.add(id)
          else next.delete(id)
          setEnabled(next)
        }} />{label}</label>
      })}
    </fieldset>
      {enabled.has('stateful') && !restricted && <p className="notice warn" role="status">Stateful testing can create, update, and delete resources. Verify cleanup on the target before starting.</p>}
      {enabled.has('performance') && !restricted && <p className="notice info">Controlled measurement, not a load test.</p>}
    </Panel>
    <Panel title="Budgets and limits"><div className="fields">
      {limits.map(([id, label, fallback, max, step]) => <Field key={id} label={label} info={id} error={refused[id]}>
        {id === 'rate_limit_rps'
          ? <input type="number" name={id} required min={0} max={restricted ? 2 : max} step={step}
            value={restricted && Number(rate) > 2 ? '2' : rate} onChange={event => setRate(event.target.value)} />
          : <input type="number" name={id} required min={step === 'any' ? 0 : 1} max={max} step={step} defaultValue={saved?.limits[id] ?? fallback} />}
      </Field>)}
      <Field label="Seed" info="seed" hint="Leave blank to let the server generate it." error={refused.seed}><input name="seed" type="number" min={0}
        max={Number.MAX_SAFE_INTEGER} defaultValue={saved?.seed} /></Field>
    </div></Panel>
    <Authentication kind={kind} change={setKind} initial={saved?.auth} declared={declared} refused={refused} />
    <Panel title="Start or save"><div className="fields">
        <Field label="Run label (optional)" info="runLabel" error={refused.label}><input name="label" maxLength={200} defaultValue={saved?.label ?? ''} /></Field>
        <Field label="Saved configuration name"><input name="configName" /></Field>
      </div>
      <div aria-live="polite">{!!warnings?.length && <>
        <p>Known limits of this run. You can still start it.</p>
        <RunWarnings warnings={warnings} />
      </>}
      {foreseen && !mutation.isError && <p className="notice warn">The server would refuse this run. {foreseen.details.map(item => item.msg).join(' ')}</p>}
      {draft && check.isError && !foreseen && <p className="muted">The server could not check this configuration for known limits. You can still try to start it.</p>}</div>
      <ErrorText error={formError} />
      {notice && <p role="status">{notice}</p>}
      <div className="actions"><Button skin="primary" type="submit" disabled={!target || !!invalidTarget || !!invalidSelection || mutation.isPending}>
        <Play size={16} /> {mutation.isPending ? 'Submitting…' : 'Start run'}
      </Button>
      <Button type="submit" value="save" disabled={!target || !!invalidTarget || !!invalidSelection || mutation.isPending}>Save configuration</Button></div>
    </Panel>
  </form>
}

export function RunConfig() {
  const [params, setParams] = useSearchParams()
  const project = params.get('project') ?? ''
  const spec = params.get('spec') ?? ''
  const version = params.get('version') ?? ''
  const configId = params.get('config') ?? ''
  const configs = useQuery({
    queryKey: ['configs', project], enabled: !!project && !!configId,
    queryFn: async ({ signal }) => value(await api.GET('/api/v1/configs', { params: projectQuery(project), signal })),
  })
  const saved = configs.data?.find(item => item.id === configId)?.config
  const method = methods.find(item => item === params.get('method'))
  const selected: Data['Selection'] = saved?.selection ?? {
    operation_ids: params.getAll('operation'), tags: params.getAll('tag'), methods: method ? [method] : [], exclude: [], path_glob: '*',
  }
  const selectedVersion = version || saved?.spec_version_id || ''
  return <>
    <Page title="Run configuration" description="Choose a target, test strategies, and limits for this run."
      back={{ to: '/runs', text: 'Test Runs' }} actions={<Button asChild><Link to="/explorer">Select in API Explorer</Link></Button>} />
    <Panel title="Specification"><div className="fields">
      <ProjectSelect id={project} change={id => setParams({ project: id })} />
      <SpecSelect project={project} id={spec} change={id => setParams({ project, spec: id })} />
      <VersionSelect spec={spec} id={selectedVersion} change={id => setParams({ project, spec, version: id })} />
      {!spec && selectedVersion && <p>Saved specification version <code>{selectedVersion}</code></p>}
    </div></Panel>
    {project && configId && <QueryState query={configs} loading="saved configuration">
      {!saved && <Empty>The saved configuration is unavailable.</Empty>}
    </QueryState>}
    {project && configId && configs.isPending ? null /* The editor takes its first values from the saved configuration. */
      : project && selectedVersion ? <RunEditor key={`${project}/${spec}/${selectedVersion}/${configId}`}
      project={project} spec={spec} version={selectedVersion} selected={selected} saved={saved} />
      : !configId && <Empty>Choose a project and specification version to configure a run.</Empty>}
  </>
}
