import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { HttpResponse, http } from 'msw'
import { MemoryRouter } from 'react-router-dom'
import { expect, test, vi } from 'vitest'
import { App } from './App'
import type { Data } from './api/client'
import { endpoint, server } from './test/setup'
import {
  comparison, diff, event, exportResponse, frame, hostile, live, minimized,
  operation, original, project, settings, target, version,
} from './test/fixtures'

function open(path: string) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } })
  const view = render(<QueryClientProvider client={client}>
    <MemoryRouter initialEntries={[path]}><App /></MemoryRouter>
  </QueryClientProvider>)
  return { ...view, user: userEvent.setup(), client }
}

test('Projects shows loading, an API error with retry, and the empty state', async () => {
  server.use(
    http.get(endpoint('/projects'), () => HttpResponse.json({}, { status: 503 }), { once: true }),
    http.get(endpoint('/projects'), () => HttpResponse.json([])),
  )
  const { user } = open('/projects')
  expect(screen.getByRole('status')).toHaveTextContent('Loading projects')
  expect(await screen.findByRole('alert')).toHaveTextContent('HTTP 503')
  await user.click(screen.getByRole('button', { name: 'Retry' }))
  expect(await screen.findByText(/No projects yet/)).toBeVisible()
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

test('Run history links to results and saves configuration links under the project', async () => {
  const { user } = open('/runs')
  expect(await screen.findByRole('link', { name: 'Run r' })).toHaveAttribute('href', '/runs/r')
  await user.selectOptions(await screen.findByLabelText('Project'), 'p')
  expect(await screen.findByRole('link', { name: 'Catalog smoke check' })).toHaveAttribute('href', '/runs/new?project=p&config=cfg')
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
  expect(screen.getByRole('link', { name: 'Group g' })).toHaveAttribute('href', '/failures/groups/g')
  expect(screen.getByRole('region', { name: 'Latency measurements' })).toBeVisible()
  expect(screen.getAllByText('n/a (n<100)')).toHaveLength(2)
  expect(screen.getByText('API specification coverage — not source code coverage')).toBeVisible()
  expect(screen.getByText('query.limit')).toBeVisible()
  expect(screen.getByText('getCreated')).toBeVisible()
  expect(screen.getByText('1 / 2 observed')).toBeVisible()
  expect(screen.getByRole('link', { name: 'Compare run' })).toHaveAttribute('href', '/regressions?project=p&current=r')
})

test('Failure inspector compares captures and supports replay, export, and history', async () => {
  const exportCalled = vi.fn()
  server.use(
    http.post(endpoint('/failures/f/replay'), () => HttpResponse.json(minimized)),
    http.get(endpoint('/failures/f/export'), ({ request }) => {
      exportCalled(new URL(request.url).searchParams.get('format'))
      return HttpResponse.json(exportResponse)
    }),
  )
  const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
  Object.defineProperty(URL, 'createObjectURL', { value: () => 'blob:test', configurable: true })
  Object.defineProperty(URL, 'revokeObjectURL', { value: () => {}, configurable: true })
  const { user } = open('/failures')
  await user.click((await screen.findAllByRole('link', { name: 'listBooks' }))[0])
  expect(await screen.findByRole('heading', { name: 'Original case' })).toBeVisible()
  expect(screen.getByRole('heading', { name: 'Minimized case' })).toBeVisible()
  expect(screen.getByText('Size reduction')).toBeVisible()
  expect(screen.getByText(/The response omitted the documented total/)).toBeVisible()
  expect(await screen.findByRole('link', { name: 'View operation in API Explorer' }))
    .toHaveAttribute('href', '/explorer?project=p&version=v&operation=listBooks')
  expect(screen.getByRole('link', { name: 'Group history' })).toHaveAttribute('href', '/failures/groups/g')
  await user.click(screen.getByRole('button', { name: 'Replay case' }))
  expect(await screen.findByRole('heading', { name: 'Replay result' })).toBeVisible()
  await user.click(screen.getByRole('button', { name: 'Export JSON' }))
  expect(await screen.findByText('Export downloaded.')).toBeVisible()
  expect(exportCalled).toHaveBeenCalledWith('json')
  expect(click).toHaveBeenCalledOnce()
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
  const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
  const { user } = open('/reports?run=r')
  expect(await screen.findByRole('button', { name: 'SARIF 2.1.0' })).toBeEnabled()
  expect(screen.getAllByRole('button')).toHaveLength(8)
  await user.click(screen.getByRole('button', { name: 'SARIF 2.1.0' }))
  expect(await screen.findByText('Report downloaded.')).toBeVisible()
  expect(requested).toHaveBeenCalledWith('sarif')
  expect(click).toHaveBeenCalledOnce()
})

test('Settings saves retention and invokes GC after confirmation, using a memory-only server token', async () => {
  const gc = vi.fn()
  let stored = settings
  server.use(
    http.get(endpoint('/settings'), () => HttpResponse.json(stored)),
    http.put(endpoint('/settings'), async ({ request }) => {
      stored = { ...stored, ...await request.json() as Data['Settings'] }
      return HttpResponse.json(stored)
    }),
    http.post(endpoint('/settings/gc'), ({ request }) => {
      gc(request.headers.get('authorization'))
      return new HttpResponse(null, { status: 204 })
    }),
  )
  const { user } = open('/settings')
  expect(await screen.findByText(settings.data_dir)).toBeVisible()
  const retention = screen.getByLabelText(/Runs with full case history/)
  await user.clear(retention)
  await user.type(retention, '40')
  await user.click(screen.getByRole('button', { name: 'Save settings' }))
  expect(await screen.findByText(/Server reported retention of 40/)).toBeVisible()
  await user.type(screen.getByLabelText(/Server bearer token/), 'transient-token')
  await user.click(screen.getByRole('button', { name: 'Apply token' }))
  await user.click(await screen.findByRole('button', { name: 'Run garbage collection' }))
  expect(gc).not.toHaveBeenCalled()
  await user.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Run garbage collection' }))
  expect(await screen.findByText('Garbage collection complete.')).toBeVisible()
  expect(gc).toHaveBeenCalledWith('Bearer transient-token')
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

test('stock-shaped runs can load an unavailable data directory and missing GC route', async () => {
  server.use(
    http.get(endpoint('/settings'), () => HttpResponse.json({ retention_runs: 20, max_concurrent_runs: 1 })),
    http.post(endpoint('/settings/gc'), () => HttpResponse.json({ detail: 'Not Found' }, { status: 404 })),
  )
  const { user } = open('/settings')
  expect(await screen.findByText('Unavailable from this server')).toBeVisible()
  await user.click(screen.getByRole('button', { name: 'Run garbage collection' }))
  await user.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Run garbage collection' }))
  expect(await screen.findByRole('alert')).toHaveTextContent('Garbage collection is unavailable')
})
