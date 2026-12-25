import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { HttpResponse, http } from 'msw'
import { MemoryRouter } from 'react-router-dom'
import { expect, test, vi } from 'vitest'
import { App } from './App'
import type { Data } from './api/client'
import { endpoint, server } from './test/setup'
import {
  comparison, diff, event, exportResponse, failure, frame, group, hostile, live, minimized,
  operation, original, project, report, run, settings, target, version,
} from './test/fixtures'

function open(path: string) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } })
  const view = render(<QueryClientProvider client={client}>
    <MemoryRouter initialEntries={[path]}><App /></MemoryRouter>
  </QueryClientProvider>)
  return { ...view, user: userEvent.setup(), client }
}

function mockDownload() {
  const revoke = vi.fn()
  vi.stubGlobal('URL', class extends URL {
    static createObjectURL = vi.fn(() => 'blob:test')
    static revokeObjectURL = revoke
  })
  const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
  return { click, revoke }
}

const routeStates: {
  name: string; url: string; apiPath: string; loading: string; empty: string
  emptyBody?: object | null; emptyRelatedPath?: string
  missing?: { message: string; label: string; to: string }
}[] = [
  {
    name: 'Projects', url: '/projects', apiPath: '/projects', loading: 'projects',
    empty: 'No projects yet. Create a project to import a specification.',
    missing: { message: 'Projects not found.', label: 'Go to server settings', to: '/settings' },
  },
  {
    name: 'Explorer', url: '/explorer?project=p&spec=s&version=v', apiPath: '/specs/s/versions/v/operations',
    loading: 'operations', empty: 'No operations were indexed for this version.',
  },
  {
    name: 'Test Runs', url: '/runs', apiPath: '/runs', loading: 'runs', empty: 'No test runs yet.',
  },
  {
    name: 'Run configuration', url: '/runs/new?project=p&spec=s&version=v', apiPath: '/targets',
    loading: 'targets', empty: 'Add an authorized target in Projects first.',
  },
  {
    name: 'Live run', url: '/runs/r/live', apiPath: '/runs/r', loading: 'run',
    emptyBody: run, empty: 'No live events are available for this run.',
    missing: { message: 'Run not found.', label: 'Back to test runs', to: '/runs' },
  },
  {
    name: 'Run results', url: '/runs/r', apiPath: '/reports/r', loading: 'run results',
    emptyBody: { ...report, failures: [], groups: [], coverage: { ...report.coverage, operations: [] },
      performance: { ...report.performance, operations: [] } },
    empty: 'No endpoint results recorded.',
    missing: { message: 'Run not found.', label: 'Back to test runs', to: '/runs' },
  },
  {
    name: 'Failures', url: '/failures', apiPath: '/failures', loading: 'failures', empty: 'No failures recorded.',
  },
  {
    name: 'Failure group', url: '/failures/groups/g', apiPath: '/groups/g', loading: 'failure group',
    emptyBody: group, emptyRelatedPath: '/failures', empty: 'No failures recorded.',
    missing: { message: 'Failure group not found.', label: 'Back to failures', to: '/failures' },
  },
  {
    name: 'Failure inspector', url: '/failures/f', apiPath: '/failures/f', loading: 'failure',
    emptyBody: failure, emptyRelatedPath: '/runs/r/cases', empty: 'Size reduction requires both captured cases.',
    missing: { message: 'Failure not found.', label: 'Back to failures', to: '/failures' },
  },
  {
    name: 'Regressions', url: '/regressions?project=p', apiPath: '/runs',
    loading: 'comparable runs', empty: 'Complete two runs in this project to compare them.',
  },
  {
    name: 'Spec Diff', url: '/diffs?project=p&spec=s', apiPath: '/specs/s/versions',
    loading: 'specification versions', empty: 'Import two versions of this specification to compare them.',
  },
  {
    name: 'Reports', url: '/reports?run=r', apiPath: '/runs/r', loading: 'report details', emptyBody: null,
    empty: 'No details are available for this run. Choose a run to export.',
    missing: { message: 'Report run not found.', label: 'Back to reports', to: '/reports' },
  },
  {
    name: 'Settings', url: '/settings', apiPath: '/settings', loading: 'settings', emptyBody: {},
    empty: 'This server returned no settings. You can still manage the session token below.',
    missing: { message: 'Server settings not found.', label: 'Back to projects', to: '/projects' },
  },
]

test.each(routeStates)('$name shows pending, allows retry after a 503, and shows empty content', async ({
  url, apiPath, loading, empty, emptyBody = [], emptyRelatedPath,
}) => {
  let releaseError!: () => void
  const responseReady = new Promise<void>(resolve => { releaseError = resolve })
  server.use(
    http.get(endpoint(apiPath), async () => {
      await responseReady
      return HttpResponse.json({}, { status: 503 })
    }, { once: true }),
    http.get(endpoint(apiPath), () => HttpResponse.json(emptyBody)),
  )
  if (emptyRelatedPath) server.use(http.get(endpoint(emptyRelatedPath), () => HttpResponse.json([])))
  const { user } = open(url)
  try {
    expect(await screen.findByText(`Loading ${loading}…`)).toHaveAttribute('role', 'status')
  } finally {
    releaseError()
  }
  expect(await screen.findByRole('alert')).toHaveTextContent('HTTP 503')
  await user.click(screen.getByRole('button', { name: 'Retry' }))
  expect(await screen.findByText(empty)).toBeVisible()
  expect(screen.queryByRole('alert')).not.toBeInTheDocument()
})

test.each(routeStates)('$name shows a distinct not-found state with a back link for a 404', async ({
  url, apiPath, missing = { message: 'Requested resource not found.', label: 'Back to projects', to: '/projects' },
}) => {
  server.use(http.get(endpoint(apiPath), () => new HttpResponse('Not Found', { status: 404 })))
  open(url)
  const message = await screen.findByText(missing.message)
  expect(within(message.closest('[role="status"]') as HTMLElement).getByRole('link', { name: missing.label }))
    .toHaveAttribute('href', missing.to)
  expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'Retry' })).not.toBeInTheDocument()
})

test('Failure inspector shows not found when a previously loaded observation is removed', async () => {
  const { client } = open('/failures/f')
  expect(await screen.findByRole('heading', { name: 'Original case' })).toBeVisible()
  server.use(http.get(endpoint('/failures/f'), () => HttpResponse.json({}, { status: 404 })))
  await act(() => client.invalidateQueries({ queryKey: ['failure', 'f'] }))
  expect(await screen.findByText('Failure not found.')).toBeVisible()
  expect(screen.queryByRole('heading', { name: 'Original case' })).not.toBeInTheDocument()
})

test('Projects creates and deletes a project only after confirmation', async () => {
  const data = [project]
  const create = vi.fn()
  const remove = vi.fn()
  server.use(
    http.get(endpoint('/projects'), () => HttpResponse.json(data)),
    http.post(endpoint('/projects'), async ({ request }) => {
      const input = await request.json() as Data['Name']
      create(input)
      const inserted = { ...project, id: 'second', name: input.name }
      data.push(inserted)
      return HttpResponse.json(inserted)
    }),
    http.delete(endpoint('/projects/second'), () => {
      remove()
      data.pop()
      return HttpResponse.json({ id: 'second' })
    }),
  )
  const { user } = open('/projects')
  await screen.findByRole('link', { name: 'Bookstore' })
  await user.click(screen.getByRole('button', { name: 'New project' }))
  await user.type(screen.getByLabelText('Project name'), 'Second catalog')
  await user.click(screen.getByRole('button', { name: 'Create project' }))
  expect(await screen.findByRole('heading', { name: 'Second catalog' })).toBeVisible()
  expect(create).toHaveBeenCalledWith({ name: 'Second catalog' })
  await user.click(screen.getByRole('button', { name: 'Delete project' }))
  let dialog = screen.getByRole('dialog')
  await user.click(within(dialog).getByRole('button', { name: 'Cancel' }))
  expect(remove).not.toHaveBeenCalled()
  await user.click(screen.getByRole('button', { name: 'Delete project' }))
  dialog = screen.getByRole('dialog')
  await user.click(within(dialog).getByRole('button', { name: 'Delete' }))
  await waitFor(() => expect(screen.queryByRole('heading', { name: 'Second catalog' })).not.toBeInTheDocument())
  expect(remove).toHaveBeenCalledTimes(1)
})

test.each([
  ['file', 'openapi: 3.1.0'], ['url', 'https://example.test/catalog.yaml'], ['paste', '{"openapi":"3.1.0"}'],
])('Projects imports an OpenAPI version from %s', async (kind, source) => {
  const imported = vi.fn()
  server.use(http.post(endpoint('/specs/import'), async ({ request }) => {
    imported(await request.json())
    return HttpResponse.json(version)
  }))
  const { user } = open('/projects')
  await user.click(await screen.findByRole('button', { name: 'Import spec' }))
  await user.type(screen.getByLabelText('Specification name'), 'New catalog')
  await user.type(screen.getByLabelText('Version label'), 'v3')
  await user.selectOptions(screen.getByLabelText('Import source'), kind)
  if (kind === 'file') {
    const file = new File([source], 'catalog.yaml', { type: 'application/yaml' })
    const input = screen.getByLabelText<HTMLInputElement>('OpenAPI file')
    await user.upload(input, file)
    expect(input.files).toHaveLength(1)
    expect(input.form?.checkValidity()).toBe(true)
  } else if (kind === 'url') {
    await user.type(screen.getByLabelText('Spec URL'), source)
  } else {
    await user.click(screen.getByLabelText('OpenAPI document'))
    await user.paste(source)
  }
  await user.click(screen.getByRole('button', { name: 'Import version' }))
  await waitFor(() => {
    const error = screen.queryByRole('alert')
    if (error) throw new Error(error.textContent ?? 'Import failed')
    expect(imported).toHaveBeenCalledWith({
      project_id: 'p', name: 'New catalog', source_kind: kind, source, label: 'v3',
    })
  })
})

test('Projects requires named authorization and records target environment and confirmation time', async () => {
  const save = vi.fn()
  server.use(http.post(endpoint('/targets'), async ({ request }) => {
    save(await request.json()); return HttpResponse.json(target)
  }))
  const { user } = open('/projects')
  await user.click(await screen.findByRole('button', { name: 'Add target' }))
  await user.type(screen.getByLabelText('Target name'), 'QA')
  await user.type(screen.getByLabelText('Base URL'), 'https://qa.example.test')
  await user.selectOptions(screen.getByLabelText('Environment'), 'staging')
  await user.type(screen.getByLabelText('Authorized by'), 'Test Engineer')
  expect(screen.getByRole('button', { name: 'Save target' })).toBeDisabled()
  await user.click(screen.getByRole('checkbox', { name: /I confirm I am authorized/ }))
  await user.click(screen.getByRole('button', { name: 'Save target' }))
  await waitFor(() => expect(save).toHaveBeenCalledWith(expect.objectContaining({
    env_kind: 'staging', authorized_by: 'Test Engineer', authorized_at: expect.stringMatching(/^\d{4}-\d{2}-\d{2}T/),
  })))
})

test.each([
  ['whole', ''], ['operation', 'operation=listBooks'], ['tag', 'tag=Catalog'], ['method', 'method=GET'],
])('Explorer displays the operation contract and hands off a %s selection', async (mode, query) => {
  const { user } = open('/explorer?project=p&spec=s&version=v')
  expect(await screen.findByRole('heading', { name: 'List books' })).toBeVisible()
  expect(screen.getAllByText('Catalog').length).toBeGreaterThan(0)
  expect(screen.getByText('Documented statuses')).toBeVisible()
  expect(screen.getByText('Authentication')).toBeVisible()
  expect(screen.getByText('Parameters')).toBeVisible()
  expect(screen.getByText('Response schemas')).toBeVisible()
  expect(screen.getByText('Historical failures')).toBeVisible()
  expect(screen.getByText('API specification coverage — not source code coverage')).toBeVisible()
  await user.selectOptions(screen.getByLabelText('Select by'), mode)
  expect(screen.getByRole('link', { name: 'Configure run' })).toHaveAttribute('href',
    '/runs/new?project=p&spec=s&version=v' + (query ? '&' + query : ''))
  await user.click(screen.getByRole('link', { name: 'Configure run' }))
  expect(await screen.findByRole('heading', { name: 'Run configuration' })).toBeVisible()
})

test('Explorer shows the selected POST request schema and configures that operation', async () => {
  const { user } = open('/explorer?project=p&spec=s&version=v')
  expect(await screen.findByRole('heading', { name: 'List books' })).toBeVisible()
  await user.selectOptions(screen.getByLabelText('Select by'), 'operation')
  await user.click(screen.getAllByRole('button', { name: 'POST /books' })[0])
  expect(screen.getByRole('heading', { name: 'Create a book' })).toBeVisible()
  const schema = screen.getByText('Request schema').closest('details')!
  const displayed = within(schema).getByText('"application/json"').closest('code')!
  expect(JSON.parse(displayed.textContent ?? '')).toEqual({
    content: { 'application/json': { schema: { type: 'object' } } },
  })
  expect(screen.getByLabelText('Selection')).toHaveValue('createBook')
  await user.click(screen.getByRole('link', { name: 'Configure run' }))
  expect(await screen.findByLabelText(/Include operation IDs/)).toHaveValue('createBook')
})

test('Run config sends reference-only auth and the selected scope, and gates production overrides', async () => {
  const start = vi.fn()
  server.use(
    http.get(endpoint('/runs/live'), () => HttpResponse.json({ ...live, status: 'completed' })),
    http.post(endpoint('/runs'), async ({ request }) => {
      start(await request.json())
      return HttpResponse.json({ ...live, status: 'completed' })
    }),
  )
  const { user } = open('/runs/new?project=p&spec=s&version=v&tag=Catalog')
  await user.selectOptions(await screen.findByLabelText('Target'), 't')
  await user.click(screen.getByRole('checkbox', { name: 'Stateful' }))
  expect(screen.getByText(/Stateful testing can create/)).toBeVisible()
  await user.selectOptions(screen.getByLabelText('Target'), 'prod')
  expect(screen.getByText(/Production restricts testing/)).toBeVisible()
  expect(screen.getByRole('checkbox', { name: 'Stateful' })).toBeDisabled()
  expect(screen.getByRole('checkbox', { name: 'Performance' })).not.toBeChecked()
  expect(screen.getByLabelText('Rate limit (requests/s)')).toHaveAttribute('max', '2')
  await user.click(screen.getByRole('checkbox', { name: 'Allow unsafe production settings for this run' }))
  expect(screen.getByText(/Unsafe production override enabled/)).toBeVisible()
  expect(screen.getByRole('checkbox', { name: 'Stateful' })).toBeEnabled()
  await user.click(screen.getByRole('checkbox', { name: 'Allow unsafe production settings for this run' }))
  await user.selectOptions(screen.getByLabelText('Authentication type'), 'bearer')
  await user.type(screen.getByLabelText(/Token reference/), 'env:CATALOG_TOKEN')
  await user.type(screen.getByLabelText(/Exclude operation IDs/), 'deleteBook')
  await user.click(screen.getByRole('button', { name: 'Start run' }))
  await waitFor(() => expect(screen.getByRole('heading', { name: 'Live run' })).toBeVisible())
  expect(start).toHaveBeenCalledWith(expect.objectContaining({
    auth: { kind: 'bearer', scopes: [], values: { token: 'env:CATALOG_TOKEN' } },
    selection: expect.objectContaining({ tags: ['Catalog'], exclude: ['deleteBook'] }),
    allow_unsafe_production: false,
    strategies: expect.objectContaining({ stateful: { enabled: false, options: {} } }),
  }))
  expect(start.mock.calls[0][0].target).not.toHaveProperty('project_id')
})

test('Run history links to results and saved configurations under the project', async () => {
  const { user } = open('/runs')
  const row = (await screen.findByText('Run r')).closest('tr')!
  expect(within(row).getByRole('link')).toHaveAttribute('href', '/runs/r')
  await user.selectOptions(await screen.findByLabelText('Project'), 'p')
  expect(await screen.findByRole('link', { name: 'Catalog smoke check' })).toHaveAttribute('href', '/runs/new?project=p&config=cfg')
})

test('Run config saves and reopens edited settings from run history', async () => {
  const saved: Data['SavedConfig'][] = []
  const start = vi.fn()
  server.use(
    http.get(endpoint('/configs'), () => HttpResponse.json(saved)),
    http.post(endpoint('/configs'), async ({ request }) => {
      const input = await request.json() as Omit<Data['SavedConfig'], 'id'>
      const entry = { id: 'edited', ...input }
      saved.push(entry)
      return HttpResponse.json(entry)
    }),
    http.post(endpoint('/runs'), () => {
      start()
      return HttpResponse.json(run)
    }),
  )
  const { user } = open('/runs/new?project=p&spec=s&version=v&tag=Writing')
  await user.selectOptions(await screen.findByLabelText('Target'), 't')
  await user.selectOptions(screen.getByLabelText('Authentication type'), 'bearer')
  await user.type(screen.getByLabelText(/Token reference/), 'env:CATALOG_TOKEN')
  await user.click(screen.getByRole('checkbox', { name: 'Negative' }))
  const textFields = [
    [/Include operation IDs/, 'createBook'], [/Exclude operation IDs/, 'deleteBook'], ['Include path pattern', '/books*'],
  ] as const
  const numbers = [['Examples per operation', 23], ['Rate limit (requests/s)', 3], ['Seed', 127]] as const
  for (const [label, value] of [...textFields, ...numbers]) {
    const field = screen.getByLabelText(label)
    await user.clear(field)
    await user.type(field, String(value))
  }
  await user.type(screen.getByLabelText('Saved configuration name'), 'Write-side checks')
  await user.click(screen.getByRole('button', { name: 'Save configuration' }))
  expect(await screen.findByText('Saved configuration “Write-side checks”.')).toBeVisible()
  expect(start).not.toHaveBeenCalled()
  expect(saved).toEqual([expect.objectContaining({
    name: 'Write-side checks',
    config: expect.objectContaining({
      project_id: 'p', spec_version_id: 'v', target: expect.objectContaining({ base_url: target.base_url }),
    }),
  })])
  await user.click(within(screen.getByRole('main')).getByRole('link', { name: 'Test Runs' }))
  await user.selectOptions(await screen.findByLabelText('Project'), 'p')
  await user.click(await screen.findByRole('link', { name: 'Write-side checks' }))
  expect(await screen.findByText('Selected tags · Writing')).toBeVisible()
  expect(screen.getByText('Saved specification version')).toHaveTextContent('v')
  for (const [label, value] of [...textFields, ...numbers]) {
    expect(screen.getByLabelText(label)).toHaveValue(value)
  }
  expect(screen.getByRole('checkbox', { name: 'Negative' })).toBeChecked()
  expect(screen.getByLabelText('Authentication type')).toHaveValue('bearer')
  expect(screen.getByLabelText(/Token reference/)).toHaveValue('env:CATALOG_TOKEN')
})

test('Run config keeps which custom headers are identifiers', async () => {
  const saved: Data['SavedConfig'][] = []
  server.use(
    http.get(endpoint('/configs'), () => HttpResponse.json(saved)),
    http.post(endpoint('/configs'), async ({ request }) => {
      const input = await request.json() as Omit<Data['SavedConfig'], 'id'>
      saved.push({ id: 'tenant', ...input })
      return HttpResponse.json(saved.at(-1))
    }),
  )
  const values = { 'X-Tenant-ID': { ref: 'env:TENANT', secret: false }, 'X-Service-Key': 'env:SERVICE_KEY' }
  const { user } = open('/runs/new?project=p&spec=s&version=v')
  await user.selectOptions(await screen.findByLabelText('Target'), 't')
  await user.selectOptions(screen.getByLabelText('Authentication type'), 'headers')
  const headers = screen.getByLabelText(/Header references/)
  await user.type(headers, 'X-Tenant-ID=env:TENANT public')
  await user.type(screen.getByLabelText('Saved configuration name'), 'Tenant')
  await user.click(screen.getByRole('button', { name: 'Save configuration' }))
  expect(await screen.findByRole('alert')).toHaveTextContent(/Use env:VARIABLE or session:ID/)
  expect(saved).toEqual([])

  await user.clear(headers)
  await user.type(headers, 'X-Tenant-ID=env:TENANT secret:false{Enter}X-Service-Key=env:SERVICE_KEY')
  await user.click(screen.getByRole('button', { name: 'Save configuration' }))
  await waitFor(() => expect(saved).toHaveLength(1))
  expect(saved[0].config.auth.values).toEqual(values)
})

test('Run config reopens identifier headers as they were saved', async () => {
  const config = {
    ...run.config,
    auth: {
      kind: 'headers' as const, scopes: [],
      values: { 'X-Tenant-ID': { ref: 'env:TENANT', secret: false }, 'X-Service-Key': 'env:SERVICE_KEY' },
    },
  }
  server.use(http.get(endpoint('/configs'), () => HttpResponse.json([{ id: 'tenant', name: 'Tenant', config }])))
  open('/runs/new?project=p&config=tenant')
  expect(await screen.findByLabelText(/Header references/))
    .toHaveValue('X-Tenant-ID=env:TENANT secret:false\nX-Service-Key=env:SERVICE_KEY')
})

test('Live run resumes with Last-Event-ID, deduplicates, and applies completion', async () => {
  const cursor = vi.fn()
  let finished = false
  server.use(
    http.get(endpoint('/runs/live'), () => HttpResponse.json(finished ? { ...live, status: 'completed', cases: 12 } : live)),
    http.get(endpoint('/runs/live/events'), ({ request }) => {
      const last = request.headers.get('last-event-id')
      cursor(last)
      if (last === '2') finished = true
      const body = last === '2'
        ? frame(event(2, 'failure', { message: 'Duplicate event' })) + frame(event(3, 'run_done', { cases: 12 }))
        : frame(event(1, 'progress', { cases: 8, total_cases: 12, operation_id: 'listBooks', phase: 'positive', elapsed_seconds: 22 }), '\r\n')
          + frame(event(2, 'failure', { message: 'Documented body differs', failure_id: 'f' }))
      return new HttpResponse(body, { headers: { 'Content-Type': 'text/event-stream' } })
    }),
  )
  open('/runs/live/live')
  expect(await screen.findByText('Documented body differs')).toBeVisible()
  expect(screen.getByRole('progressbar')).toHaveAttribute('value', '8')
  expect(screen.getByText('listBooks')).toBeVisible()
  expect(screen.getByText('22 s')).toBeVisible()
  expect(screen.getByRole('link', { name: 'Inspect' })).toHaveAttribute('href', '/failures/f')
  expect(await screen.findByText('completed')).toBeVisible()
  expect(cursor.mock.calls).toEqual([[null], ['2']])
  expect(screen.queryByText('Duplicate event')).not.toBeInTheDocument()
})

test('Live run cancels after confirmation', async () => {
  const cancel = vi.fn()
  server.use(
    http.get(endpoint('/runs/live/events'), () => new HttpResponse('', { headers: { 'Content-Type': 'text/event-stream' } })),
    http.post(endpoint('/runs/live/cancel'), () => {
      cancel()
      return HttpResponse.json({ ...live, status: 'cancelled' })
    }),
  )
  const { user } = open('/runs/live/live')
  await user.click(await screen.findByRole('button', { name: 'Cancel run' }))
  expect(cancel).not.toHaveBeenCalled()
  await user.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Cancel run' }))
  expect(await screen.findByText('cancelled')).toBeVisible()
  expect(cancel).toHaveBeenCalledTimes(1)
})

test('Results shows endpoint, failure, latency, coverage, and comparison data', async () => {
  open('/runs/r')
  expect(await screen.findByRole('heading', { name: 'Per-endpoint results' })).toBeVisible()
  expect(screen.getByRole('heading', { name: 'Failure categories' })).toBeVisible()
  expect(await screen.findByRole('link', { name: 'GET /books' })).toHaveAttribute('href', '/failures/groups/g')
  expect(screen.getByRole('region', { name: 'Latency measurements' })).toBeVisible()
  expect(screen.getAllByText('n/a (n<100)')).toHaveLength(2)
  expect(screen.getByText('API specification coverage — not source code coverage')).toBeVisible()
  expect(screen.getByText('query.limit')).toBeVisible()
  expect(screen.getByText('getCreated')).toBeVisible()
  expect(screen.getByText('1 / 2 observed')).toBeVisible()
  expect(screen.getByRole('link', { name: 'Compare run' })).toHaveAttribute('href', '/regressions?project=p&current=r')
})

test('Results shows phase cleanup, reproduction, link source, label and unmeasured throughput', async () => {
  server.use(http.get(endpoint('/reports/r'), () => HttpResponse.json({
    ...report,
    run: { ...run, passed: 45 },
    coverage: { ...report.coverage, operations: [{ ...report.coverage.operations[0], links_exercised: ['inferred a', 'user b'] }] },
    performance: { run_id: run.id, operations: [{ ...report.performance.operations[0], requests_per_second: null }] },
    phases: [
      { phase: 'examples', skipped: 0, reproduction: { complete: 0, incomplete: 0 } },
      { phase: 'stateful', skipped: 0, reproduction: { complete: 3, incomplete: 2 },
        cleanup: { created: 9, deleted: 7, removed: 5, still_present: 1, unverified: 1, unconfirmed: 4 },
        stateful_minimization: 'not achieved' },
      { phase: 'performance', skipped: 0, label: 'controlled measurement, not a load test', requests: 50,
        duration_seconds: 2, requests_per_second: 25, concurrency: 4 },
    ],
  })))
  open('/runs/r')
  const stateful = within(await screen.findByRole('region', { name: 'stateful phase' }))
  expect(stateful.getByText(/unconfirmed leftovers 4/)).toBeVisible()
  expect(stateful.getByText(/confirmed removed 5, accepted but still present 1, removal not verified 1/)).toBeVisible()
  expect(stateful.getByText('3 measured with three replays, 2 incomplete')).toBeVisible()
  expect(stateful.getByText('not achieved')).toBeVisible()
  const performance = within(screen.getByRole('region', { name: 'performance phase' }))
  expect(performance.getByText('controlled measurement, not a load test')).toBeVisible()
  expect(performance.getByText('50 requests in 2.00 s at 25.00 req/s, concurrency 4')).toBeVisible()
  expect(screen.queryByRole('region', { name: 'examples phase' })).not.toBeInTheDocument()
  expect(screen.getByText(/inferred a/)).toBeVisible()
  expect(within(screen.getByRole('region', { name: 'Latency measurements' })).getByText('n/a')).toBeVisible()
  expect(screen.getByText('Passed').parentElement).toHaveTextContent('45')
})

test('Live run shows the stored passed count when progress events are gone', async () => {
  server.use(http.get(endpoint('/runs/r'), () => HttpResponse.json({ ...run, passed: 45 })),
    http.get(endpoint('/runs/r/events'), () => new HttpResponse('', { headers: { 'Content-Type': 'text/event-stream' } })))
  open('/runs/r/live')
  expect((await screen.findByText('Passed')).parentElement).toHaveTextContent('45')
})

test('Results charts p95 alongside the median for an operation', async () => {
  vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockReturnValue(720)
  vi.spyOn(HTMLElement.prototype, 'clientHeight', 'get').mockReturnValue(180)
  const computedStyle = window.getComputedStyle.bind(window)
  vi.spyOn(window, 'getComputedStyle').mockImplementation(element => {
    const style = computedStyle(element)
    if (element.classList.contains('recharts-responsive-container')) style.padding = '0px'
    return style
  })
  open('/runs/r')
  const chart = within(await screen.findByRole('group', { name: /Latency chart/ }))
  const plot = await chart.findByRole('application')
  act(() => plot.focus())
  const tooltip = within(await chart.findByRole('status'))
  expect(tooltip.getByText('listBooks')).toBeVisible()
  expect(tooltip.getByText('68 ms').closest('li')).toHaveTextContent(/P95\s*:\s*68 ms/)
  expect(tooltip.getByText('24 ms').closest('li')).toHaveTextContent(/Median\s*:\s*24 ms/)
})

test('Failure inspector compares captures and supports replay, export, and history', async () => {
  const exportCalled = vi.fn()
  server.use(
    http.post(endpoint('/failures/f/replay'), () => HttpResponse.json({
      ...minimized, request: { ...minimized.request, body: 'gA==', body_encoding: 'base64' },
    })),
    http.get(endpoint('/failures/f/export'), ({ request }) => {
      exportCalled(new URL(request.url).searchParams.get('format'))
      return HttpResponse.json(exportResponse)
    }),
  )
  const { click, revoke } = mockDownload()
  const { user } = open('/failures')
  await user.click((await screen.findAllByRole('link', { name: 'listBooks' }))[0])
  expect(await screen.findByRole('heading', { name: 'Original case' })).toBeVisible()
  expect(screen.getByRole('heading', { name: 'Minimized case' })).toBeVisible()
  // (64 - 26) / 64 of the whole request, with the body and query listed by themselves.
  expect(screen.getByText('Size reduction').nextSibling).toHaveTextContent('59.4%')
  const sizes = within(screen.getByRole('region', { name: 'Request size by part' }))
  expect(sizes.getByRole('row', { name: /body/i })).toHaveTextContent('51 → 13')
  expect(sizes.getByRole('row', { name: /query/i })).toHaveTextContent('13 → 13')
  expect(sizes.getByRole('row', { name: /total/i })).toHaveTextContent('64 → 26')
  expect(screen.getByText('Observed').nextSibling)
    .toHaveTextContent(new Date('2026-12-18T08:30:05Z').toLocaleString())
  expect(screen.getByText(/The response omitted the documented total/)).toBeVisible()
  expect(await screen.findByRole('link', { name: 'View operation in API Explorer' }))
    .toHaveAttribute('href', '/explorer?project=p&version=v&operation=listBooks')
  expect(screen.getByRole('link', { name: 'Group history' })).toHaveAttribute('href', '/failures/groups/g')
  await user.click(screen.getByRole('button', { name: 'Replay case' }))
  expect(await screen.findByRole('heading', { name: 'Replay result' })).toBeVisible()
  // Only the replayed body is raw bytes.
  expect(screen.getByText(/shown as base64/)).toBeVisible()
  await user.click(screen.getByRole('button', { name: 'Export JSON' }))
  await waitFor(() => expect(revoke).toHaveBeenCalledWith('blob:test'), { timeout: 2000 })
  expect(screen.getByText('Export downloaded.')).toBeVisible()
  expect(exportCalled).toHaveBeenCalledWith('json')
  expect(click).toHaveBeenCalledOnce()
})

test('Failure group history follows the inspector link and includes only that group', async () => {
  server.use(http.get(endpoint('/failures'), () => HttpResponse.json([
    failure,
    { ...failure, id: 'other-group', group_id: 'g2', operation_id: 'createBook' },
    { ...failure, id: 'previous', run_id: 'base' },
  ])))
  const { user } = open('/failures/f')
  await user.click(await screen.findByRole('link', { name: 'Group history' }))
  expect(await screen.findByRole('heading', { name: 'Failure group' })).toBeVisible()
  const history = within(await screen.findByRole('table'))
  expect(history.getAllByRole('link', { name: 'listBooks' }).map(link => link.getAttribute('href')))
    .toEqual(['/failures/f', '/failures/previous'])
  expect(history.getAllByRole('row')).toHaveLength(3)
  expect((await history.findByText('Run base')).closest('td')!.querySelector('a')).toHaveAttribute('href', '/runs/base')
  expect(history.queryByRole('link', { name: 'createBook' })).not.toBeInTheDocument()
})

test('Failure inspector highlights JSON keys and string values in the captured body', async () => {
  open('/failures/f')
  const capture = (await screen.findByRole('heading', { name: 'Original case' })).closest('section')!
  const request = within(capture)
  expect(request.getByText('"filter"')).toHaveClass('code-key')
  expect(request.getByText('"science fiction"')).toHaveClass('code-string')
})

test('Regressions defaults to the previous run and renders comparison categories', async () => {
  const compare = vi.fn()
  server.use(http.post(endpoint('/compare'), async ({ request }) => {
    compare(await request.json())
    return HttpResponse.json(comparison)
  }))
  const { user } = open('/regressions?project=p&current=r')
  expect(await screen.findByLabelText('Baseline run')).toHaveValue('base')
  await user.click(screen.getByRole('button', { name: 'Compare runs' }))
  expect(await screen.findByRole('heading', { name: 'Comparison results' })).toBeVisible()
  expect(compare).toHaveBeenCalledWith({ project_id: 'p', run_a: 'base', run_b: 'r', kind: 'compare' })
  for (const label of ['New failures', 'Resolved', 'Persistent failures', 'Behaviour changes', 'Latency changes']) {
    expect(screen.getByText(label, { exact: false })).toBeVisible()
  }
  expect(screen.getByText(/Insufficient latency samples/)).toBeVisible()
})

test('Spec Diff submits old and new versions, sorts breaking first and describes direction', async () => {
  const compare = vi.fn()
  server.use(http.post(endpoint('/diffs'), async ({ request }) => {
    compare(await request.json())
    return HttpResponse.json(diff)
  }))
  const { user } = open('/diffs?project=p&spec=s')
  await user.selectOptions(await screen.findByLabelText('Old version'), 'v')
  await user.selectOptions(screen.getByLabelText('New version'), 'v2')
  await user.click(screen.getByRole('button', { name: 'Compare versions' }))
  const entries = await screen.findAllByRole('article')
  expect(entries[0]).toHaveTextContent('breaking')
  expect(entries[0]).toHaveTextContent('Request · client → server')
  expect(entries[1]).toHaveTextContent('Response · server → client')
  expect(entries[0]).toHaveTextContent('Old fragment')
  expect(entries[0]).toHaveTextContent('New fragment')
  expect(compare).toHaveBeenCalledWith({ project_id: 'p', old_version_id: 'v', new_version_id: 'v2' })
})

test('Reports offers formats and downloads the selected artifact', async () => {
  const requested = vi.fn()
  server.use(http.get(endpoint('/reports/r/export'), ({ request }) => {
    requested(new URL(request.url).searchParams.get('format'))
    return HttpResponse.json({ ...exportResponse, format: 'sarif' })
  }))
  const { click, revoke } = mockDownload()
  const { user } = open('/reports?run=r')
  expect(await screen.findByRole('button', { name: 'SARIF 2.1.0' })).toBeEnabled()
  expect(within(screen.getByRole('main')).getAllByRole('button')).toHaveLength(8)
  await user.click(screen.getByRole('button', { name: 'SARIF 2.1.0' }))
  await waitFor(() => expect(revoke).toHaveBeenCalledWith('blob:test'), { timeout: 2000 })
  expect(screen.getByText('Report downloaded.')).toBeVisible()
  expect(requested).toHaveBeenCalledWith('sarif')
  expect(click).toHaveBeenCalledOnce()
})

test('Settings saves retention and applies a memory-only server token', async () => {
  const load = vi.fn()
  let stored = settings
  server.use(
    http.get(endpoint('/settings'), ({ request }) => {
      load(request.headers.get('authorization'))
      return HttpResponse.json(stored)
    }),
    http.put(endpoint('/settings'), async ({ request }) => {
      stored = { ...stored, ...await request.json() as Data['Settings'] }
      return HttpResponse.json(stored)
    }),
  )
  const { user } = open('/settings')
  expect(await screen.findByRole('heading', { name: 'Run retention' })).toBeVisible()
  const retention = screen.getByLabelText(/Runs with full case history/)
  await user.clear(retention)
  await user.type(retention, '40')
  await user.click(screen.getByRole('button', { name: 'Save settings' }))
  expect(await screen.findByText(/Server reported retention of 40/)).toBeVisible()
  await user.type(screen.getByLabelText(/Server bearer token/), 'transient-token')
  await user.click(screen.getByRole('button', { name: 'Apply token' }))
  await waitFor(() => expect(load).toHaveBeenLastCalledWith('Bearer transient-token'))
  expect(JSON.stringify(window.localStorage)).not.toContain('transient-token')
})

test('XSS is inert in spec Markdown and captured bodies', async () => {
  server.use(
    http.get(endpoint('/specs/s/versions/v/operations'), () => HttpResponse.json([{
      ...operation, description: `Use **pagination**. [Unsafe](javascript:alert%281%29).\n\n${hostile}`,
    }])),
    http.get(endpoint('/runs/r/cases'), () => HttpResponse.json([{ ...original, response: { ...original.response, body: hostile } }, minimized])),
  )
  const explorer = open('/explorer?project=p&spec=s&version=v')
  expect(await screen.findByText('pagination', { exact: true })).toHaveProperty('tagName', 'STRONG')
  expect(screen.getByText('Unsafe')).not.toHaveAttribute('href')
  expect(explorer.container.querySelector('script')).toBeNull()
  explorer.unmount()
  const inspector = open('/failures/f')
  expect(await screen.findByText(hostile)).toBeVisible()
  expect(inspector.container.querySelector('script')).toBeNull()
})

test('Settings disables cleanup without a storage directory', async () => {
  server.use(
    http.get(endpoint('/settings'), () => HttpResponse.json({ retention_runs: 20, max_concurrent_runs: 1 })),
  )
  open('/settings')
  expect(await screen.findByText('Unavailable from this server')).toBeVisible()
  const cleanup = screen.getByRole('button', { name: 'Run garbage collection' })
  expect(cleanup).toBeDisabled()
})

test('Settings invokes typed retention cleanup', async () => {
  server.use(http.post(endpoint('/settings/gc'), () => HttpResponse.json({ cases_removed: 7 })))
  const { user } = open('/settings')
  await user.click(await screen.findByRole('button', { name: 'Run garbage collection' }))
  expect(await screen.findByText('Removed 7 case records.')).toBeVisible()
})

test('Settings keeps server access available when the settings response has no content', async () => {
  server.use(http.get(endpoint('/settings'), () => new HttpResponse(null, { status: 204 })))
  open('/settings')
  expect(await screen.findByText(/This server returned no settings/)).toBeVisible()
  expect(screen.getByLabelText(/Server bearer token/)).toBeEnabled()
  expect(screen.queryByRole('button', { name: 'Save settings' })).not.toBeInTheDocument()
})
