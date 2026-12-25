// Step 5 lane FE2: I-06, I-07, I-10, I-12, I-13, I-14, I-15, I-17, I-19, I-20, I-21, I-22, I-23, I-25, I-28, I-32. R-35 was added after Step 9.
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { HttpResponse, http } from 'msw'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, test, vi } from 'vitest'
import { App } from './App'
import type { Data } from './api/client'
import { bySeverity } from './components/groups'
import { fullUrl, runOption } from './components/runs'
import { endpoint, server } from './test/setup'
import {
  baseline, comparison, config, exportResponse, failure, group, live, operation, report, run, runGroups, settings, spec, target, version,
} from './test/fixtures'
import { fieldHelp } from './fieldHelp'
import { fileSize } from './views/Settings'

function open(path: string) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } })
  const view = render(<QueryClientProvider client={client}>
    <MemoryRouter initialEntries={[path]}><App /></MemoryRouter>
  </QueryClientProvider>)
  return { ...view, user: userEvent.setup() }
}

const panel = (name: string) => screen.getByRole('heading', { name }).closest('section') as HTMLElement
const local: Data['SavedTarget'] = { ...target, id: 'loc', name: 'defective', env_kind: 'local', base_url: 'http://127.0.0.1:8081/' }
const other: Data['SavedTarget'] = { ...local, id: 'loc2', name: 'correct', base_url: 'http://127.0.0.1:8082/' }

/** A run as the server lists it, against a loopback target. */
function listed(id: string, port: number, extra: Partial<Data['RunSummary']> = {}): Data['RunSummary'] {
  const base = `http://127.0.0.1:${port}`
  return { ...run, id, config: { ...config, target: { ...config.target, name: 'bookstore', env_kind: 'local', base_url: `${base}/` } },
    target_name: 'bookstore', base_url: base, ...extra }
}
const nightly = listed('n1', 8081, { label: 'Nightly check', strategies: ['positive', 'negative'], started_at: '2026-12-20T08:00:00Z', failures: 1 })
const plain = listed('n2', 8082, { started_at: '2026-12-22T08:00:00Z', failures: 4 })

const configure = '/runs/new?project=p&spec=s&version=v'

/** Serves POST /runs and records what was sent. */
function acceptRuns(started: Data['RunSummary'] = live) {
  const start = vi.fn()
  server.use(http.post(endpoint('/runs'), async ({ request }) => { start(await request.json()); return HttpResponse.json(started) }),
    http.get(endpoint(`/runs/${started.id}/events`), () => new HttpResponse('', { headers: { 'Content-Type': 'text/event-stream' } })))
  return start
}

describe('I-06 and I-07 runs and targets are recognisable', () => {
  test('base URLs always show the port', () => {
    expect(fullUrl('http://127.0.0.1:8081/')).toBe('http://127.0.0.1:8081')
    expect(fullUrl('http://localhost/api/')).toBe('http://localhost:80/api')
    expect(fullUrl('https://shop.example.test')).toBe('https://shop.example.test:443')
    expect(fullUrl('http://[::1]:9000')).toBe('http://[::1]:9000')
  })

  test('the run list shows label, target, URL with port, strategies and spec version', async () => {
    server.use(http.get(endpoint('/runs'), () => HttpResponse.json([plain, nightly])))
    open('/runs')
    const row = (await screen.findByRole('link', { name: 'Nightly check' })).closest('tr')!
    for (const text of ['Run n1', 'bookstore', 'http://127.0.0.1:8081', 'positive, negative', 'v1.4']) {
      expect(within(row).getByText(text)).toBeVisible()
    }
    const unlabelled = screen.getByText('Run n2').closest('tr')!
    expect(within(unlabelled).getByRole('link')).toHaveTextContent(/^bookstore · .*2026/)
    expect(within(unlabelled).getByText('http://127.0.0.1:8082')).toBeVisible()
  })

  test('R-32: runs that carry only their target configuration are still told apart by URL', async () => {
    const runs = [8081, 8082].map((port, index) => listed(`old${index}`, port, { base_url: undefined, target_name: undefined, started_at: '2026-12-20T08:00:00Z' }))
    server.use(http.get(endpoint('/runs'), () => HttpResponse.json(runs)))
    const view = open('/runs')
    for (const [index, url] of ['http://127.0.0.1:8081', 'http://127.0.0.1:8082'].entries()) {
      const row = (await screen.findByText(`Run old${index}`)).closest('tr')!
      expect(within(row).getByText(url)).toBeVisible()
    }
    view.unmount()
    open('/regressions?project=p&current=old1')
    const options = [...(await screen.findByLabelText('Current run')).querySelectorAll('option')].slice(1).map(option => option.textContent)
    expect(options).toHaveLength(2)
    expect(options.filter(text => text!.includes(' · http://127.0.0.1:8081 · '))).toHaveLength(1)
    expect(options.filter(text => text!.includes(' · http://127.0.0.1:8082 · '))).toHaveLength(1)
  })

  test('project, results, live, reports and failure views name the run and its URL', async () => {
    server.use(
      http.get(endpoint('/runs'), () => HttpResponse.json([nightly])), http.get(endpoint('/runs/n1'), () => HttpResponse.json(nightly)),
      http.get(endpoint('/reports/n1'), () => HttpResponse.json({ ...report, run: nightly })),
      http.get(endpoint('/runs/n1/events'), () => new HttpResponse('', { headers: { 'Content-Type': 'text/event-stream' } })),
      http.get(endpoint('/targets'), () => HttpResponse.json([local])),
      http.get(endpoint('/failures'), () => HttpResponse.json([{ ...failure, run_id: 'n1' }])),
    )
    const projects = open('/projects')
    expect(await screen.findByRole('link', { name: 'Nightly check' })).toHaveAttribute('href', '/runs/n1')
    expect(screen.getByText('http://127.0.0.1:8081 · positive, negative · Spec v1.4')).toBeVisible()
    expect(await screen.findByText('http://127.0.0.1:8081')).toBeVisible()
    projects.unmount()

    const results = open('/runs/n1')
    expect(await screen.findByText('Nightly check · http://127.0.0.1:8081 · Run n1')).toBeVisible()
    const summary = within(panel('Run summary'))
    for (const text of ['Nightly check', 'http://127.0.0.1:8081', 'positive, negative', 'v1.4']) expect(summary.getByText(text)).toBeVisible()
    results.unmount()

    const watching = open('/runs/n1/live')
    expect(await screen.findByText('Nightly check · http://127.0.0.1:8081')).toBeVisible()
    expect(within(panel('Run progress')).getByText('v1.4')).toBeVisible()
    watching.unmount()

    const failures = open('/failures')
    expect(await screen.findByRole('link', { name: 'Nightly check' })).toHaveAttribute('href', '/runs/n1')
    failures.unmount()

    open('/reports')
    expect(await screen.findByRole('option', { name: /^Nightly check · bookstore · http:\/\/127\.0\.0\.1:8081/ })).toBeInTheDocument()
  })

  test('the label is optional and sent only when given', async () => {
    server.use(http.get(endpoint('/targets'), () => HttpResponse.json([local, other])))
    const start = acceptRuns()
    const first = open(configure)
    await first.user.selectOptions(await screen.findByLabelText('Target'), 'loc')
    expect(screen.getByRole('option', { name: 'defective · http://127.0.0.1:8081 (local)' })).toBeInTheDocument()
    expect(screen.getByRole('option', { name: 'correct · http://127.0.0.1:8082 (local)' })).toBeInTheDocument()
    await first.user.click(screen.getByRole('button', { name: 'Start run' }))
    await waitFor(() => expect(start).toHaveBeenCalledTimes(1))
    expect(start.mock.calls[0][0]).not.toHaveProperty('label')
    first.unmount()

    const second = open(configure)
    await second.user.selectOptions(await screen.findByLabelText('Target'), 'loc')
    await second.user.type(screen.getByLabelText('Run label (optional)'), '  Before the fix ')
    await second.user.click(screen.getByRole('button', { name: 'Start run' }))
    await waitFor(() => expect(start).toHaveBeenCalledTimes(2))
    expect(start.mock.calls[1][0]).toMatchObject({ label: 'Before the fix' })
  })
})

const warnings: Data['RunWarning'][] = [
  { code: 'auth_not_configured', message: '2 operations require Bearer auth, which is not configured', operation_ids: ['getUser', 'getOrder'] },
  { code: 'budget_exceeds_duration', message: '1000 requests at 2 per second need about 500 s, more than the 300 s run limit.', operation_ids: [] },
]

describe('I-10 and I-14 defaults and warnings', () => {
  test('Local and Test start at 20 requests per second, others at 2, and a typed rate stays', async () => {
    const targets = (['local', 'test', 'staging', 'production'] as const)
      .map(kind => ({ ...local, id: kind, env_kind: kind, allowed_methods: ['GET', 'HEAD', 'OPTIONS'] }))
    server.use(http.get(endpoint('/targets'), () => HttpResponse.json(targets)))
    const { user } = open(configure)
    const choose = async (kind: string) => user.selectOptions(await screen.findByLabelText('Target'), kind)
    const rate = () => screen.getByLabelText('Rate limit (requests/s)')
    for (const [kind, expected] of [['local', 20], ['staging', 2], ['test', 20], ['production', 2]] as const) {
      await choose(kind)
      expect(rate()).toHaveValue(expected)
    }
    await choose('staging')
    await user.clear(rate())
    await user.type(rate(), '7')
    await choose('local')
    expect(rate()).toHaveValue(7)
  })

  test('a saved configuration keeps its own rate', async () => {
    server.use(http.get(endpoint('/targets'), () => HttpResponse.json([local])))
    const { user } = open('/runs/new?project=p&config=cfg')
    await user.selectOptions(await screen.findByLabelText('Target'), 'loc')
    expect(screen.getByLabelText('Rate limit (requests/s)')).toHaveValue(2)
  })

  test('warnings appear while configuring and starting still takes one click', async () => {
    const order: string[] = []
    const checked = vi.fn()
    const start = acceptRuns()
    server.use(http.post(endpoint('/runs/validate'), async ({ request }) => {
      checked(await request.json()); order.push('validate')
      return HttpResponse.json({ warnings })
    }), http.post(endpoint('/runs'), async ({ request }) => {
      start(await request.json()); order.push('start')
      return HttpResponse.json({ ...live, warnings })
    }), http.get(endpoint('/runs/live'), () => HttpResponse.json({ ...live, warnings })))
    const { user } = open(configure)
    await user.selectOptions(await screen.findByLabelText('Target'), 't')
    const shown = within(await screen.findByRole('list', { name: 'Run warnings' }))
    expect(shown.getAllByRole('listitem')).toHaveLength(2)
    expect(shown.getByText(warnings[0].message)).toBeVisible()
    expect(shown.getByText('getUser')).toBeVisible()
    expect(shown.getByText('getOrder')).toBeVisible()
    expect(shown.getByText('auth not configured')).toBeVisible()
    expect(start).not.toHaveBeenCalled()
    await user.click(screen.getByRole('button', { name: 'Start run' }))
    // Loading and loaded pages each have this heading, so look again if the first one is replaced.
    await waitFor(() => expect(screen.getByRole('heading', { name: 'Live run' })).toBeVisible())
    expect(order.at(-1)).toBe('start')
    expect(order[0]).toBe('validate')
    expect(checked.mock.calls.at(-1)![0]).toEqual(start.mock.calls[0][0])
    // The run keeps them, so its own page shows them too.
    expect(within(await screen.findByRole('list', { name: 'Run warnings' })).getByText(warnings[1].message)).toBeVisible()
  })

  test('a start before the background check still validates first', async () => {
    const order: string[] = []
    server.use(
      http.post(endpoint('/runs/validate'), () => { order.push('validate'); return HttpResponse.json({ warnings: [] }) }),
      http.post(endpoint('/runs'), () => { order.push('start'); return HttpResponse.json(live) }),
    )
    const { user } = open(configure)
    await user.selectOptions(await screen.findByLabelText('Target'), 't')
    await user.click(screen.getByRole('button', { name: 'Start run' }))
    await waitFor(() => expect(order).toContain('start'))
    expect(order.indexOf('validate')).toBeGreaterThanOrEqual(0)
    expect(order.indexOf('validate')).toBeLessThan(order.indexOf('start'))
  })

  test('an unavailable check does not stop the run', async () => {
    const start = acceptRuns()
    server.use(http.post(endpoint('/runs/validate'), () => HttpResponse.json({}, { status: 503 })))
    const { user } = open(configure)
    await user.selectOptions(await screen.findByLabelText('Target'), 't')
    expect(await screen.findByText(/could not check this configuration/)).toBeVisible()
    await user.click(screen.getByRole('button', { name: 'Start run' }))
    await waitFor(() => expect(start).toHaveBeenCalledTimes(1))
  })

  test('the results page shows the stored warnings', async () => {
    server.use(http.get(endpoint('/reports/r'), () => HttpResponse.json({ ...report, run: { ...run, warnings } })))
    open('/runs/r')
    expect(within(await screen.findByRole('list', { name: 'Run warnings' })).getByText(warnings[0].message)).toBeVisible()
  })
})

const refusal = (loc: string[], msg: string) => HttpResponse.json({ detail: [{ type: 'invalid_request', loc, msg }] }, { status: 422 })

describe('I-28 operations left out of a run', () => {
  test('the results page lists each one with its reason', async () => {
    const line = 'Skipped dropItem (DELETE /items/{id}): excluded by selection: exclude "dropItem".'
    server.use(http.get(endpoint('/reports/n1'), () => HttpResponse.json({ ...report, run: nightly, limitations: [line] })))
    const { user } = open('/runs/n1')
    await user.click(await screen.findByText('Limitations'))
    expect(within(panel('Run summary')).getByText(line)).toBeVisible()
  })
})

describe('I-12 server messages appear beside their field', () => {
  test('a target URL the server refuses is marked and focused, and an edit clears it', async () => {
    const message = 'Target URL cannot contain credentials, query or fragment'
    server.use(http.post(endpoint('/targets'), () => refusal(['body', 'base_url'], message)))
    const { user } = open('/projects')
    await user.click(await screen.findByRole('button', { name: 'Add target' }))
    await user.type(screen.getByLabelText('Target name'), 'Local')
    await user.type(screen.getByLabelText('Base URL'), 'http://127.0.0.1:8081/?a=1')
    await user.type(screen.getByLabelText('Authorized by'), 'Test Engineer')
    await user.click(screen.getByRole('checkbox', { name: /I confirm I am authorized/ }))
    await user.click(screen.getByRole('button', { name: 'Save target' }))
    const url = screen.getByLabelText('Base URL')
    await waitFor(() => expect(url).toHaveAttribute('aria-invalid', 'true'))
    expect(url).toHaveAccessibleDescription(expect.stringContaining(message))
    expect(url).toHaveFocus()
    expect(screen.getByRole('alert')).toHaveTextContent('The server refused the marked fields.')
    expect(screen.getByLabelText('Target name')).not.toHaveAttribute('aria-invalid')
    await user.type(url, '1')
    expect(url).not.toHaveAttribute('aria-invalid')
    expect(screen.queryByRole('alert')).toBeNull()
  })

  test.each([
    ['bearer', ['body', 'auth', 'values'], 'Use env:VARIABLE or session:ID', 'Token reference'],
    ['api_key', ['body', 'auth'], 'API key requires a location and a key name, for example header X-API-Key', 'Key name'],
    ['oauth2_cc', ['body'], 'OAuth host must be explicitly allowed', 'Token URL'],
    ['headers', ['body', 'auth'], 'A header that carries credentials is always secret', 'Header references'],
  ] as const)('a refused %s configuration marks its field and starts nothing', async (kind, loc, message, label) => {
    const start = acceptRuns()
    server.use(http.post(endpoint('/runs/validate'), () => refusal([...loc], message)))
    const { user } = open(configure)
    await user.selectOptions(await screen.findByLabelText('Target'), 't')
    await user.selectOptions(screen.getByLabelText('Authentication type'), kind)
    const values: Record<string, string> = {
      'Token reference': 'env:TOKEN', 'Key reference': 'env:KEY', 'Key name': 'X-API-Key', 'Client ID reference': 'env:ID',
      'Client secret reference': 'env:SECRET', 'Token URL': 'https://auth.example.test/token', 'Header references': 'X-Key=env:KEY',
    }
    for (const [name, text] of Object.entries(values)) {
      const field = screen.queryByLabelText(name)
      if (field) await user.type(field, text)
    }
    await user.click(screen.getByRole('button', { name: 'Start run' }))
    await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent('The server refused the marked fields.'))
    expect(screen.getByLabelText(label)).toHaveAttribute('aria-invalid', 'true')
    expect(screen.getByLabelText(label)).toHaveAccessibleDescription(expect.stringContaining(message))
    expect(document.querySelectorAll('[aria-invalid="true"]')).toHaveLength(1)
    expect(start).not.toHaveBeenCalled()
  })

  test('a refusal without a field stays with the form', async () => {
    server.use(http.post(endpoint('/targets'), () => refusal(['request'], 'Invalid request data')))
    const { user } = open('/projects')
    await user.click(await screen.findByRole('button', { name: 'Add target' }))
    await user.type(screen.getByLabelText('Target name'), 'Local')
    await user.type(screen.getByLabelText('Base URL'), 'http://127.0.0.1:8081')
    await user.type(screen.getByLabelText('Authorized by'), 'Test Engineer')
    await user.click(screen.getByRole('checkbox', { name: /I confirm I am authorized/ }))
    await user.click(screen.getByRole('button', { name: 'Save target' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('request · Invalid request data')
    expect(document.querySelector('[aria-invalid="true"]')).toBeNull()
  })
})

const scheme = (id: string, name: string, location: string): Data['SecurityScheme'] => ({ id, type: 'apiKey', location, name, scheme: null })
const bearer: Data['SecurityScheme'] = { id: 'Bearer', type: 'http', scheme: 'bearer', location: null, name: null }

describe('I-13 the API key comes from the specification', () => {
  const declare = (...schemes: Data['SecurityScheme'][]) =>
    server.use(http.get(endpoint(`/specs/${spec.id}/versions`), () => HttpResponse.json([{ ...version, security_schemes: schemes }])))

  test('name and location are prefilled, sent, and can be replaced', async () => {
    declare(bearer, scheme('Key', 'api_key', 'query'))
    const start = acceptRuns()
    const { user } = open(configure)
    await user.selectOptions(await screen.findByLabelText('Target'), 't')
    await user.selectOptions(screen.getByLabelText('Authentication type'), 'api_key')
    expect(screen.getByLabelText('Key name')).toHaveValue('api_key')
    expect(screen.getByLabelText('Key location')).toHaveValue('query')
    expect(screen.getByText('Declared by the specification: api_key (query)')).toBeVisible()
    await user.type(screen.getByLabelText('Key reference'), 'env:BOOK_KEY')
    await user.clear(screen.getByLabelText('Key name'))
    expect(screen.getByLabelText('Key name')).toHaveValue('')
    await user.type(screen.getByLabelText('Key name'), 'other_key')
    await user.click(screen.getByRole('button', { name: 'Start run' }))
    await waitFor(() => expect(start).toHaveBeenCalled())
    expect(start.mock.calls[0][0].auth).toEqual({ kind: 'api_key', scopes: [], location: 'query', name: 'other_key', values: { key: 'env:BOOK_KEY' } })
  })

  test('with several keys, the one the selected operation uses comes first', async () => {
    const admin = scheme('Admin', 'X-Admin-Key', 'header')
    const reader = scheme('Reader', 'reader', 'cookie')
    declare(admin, reader)
    server.use(http.get(endpoint('/specs/s/versions/v/operations'), () => HttpResponse.json([
      { ...operation, security_schemes: [reader] }, { ...operation, operation_id: 'reset', security_schemes: [admin] },
    ])))
    const { user } = open(configure + '&operation=listBooks')
    await user.selectOptions(await screen.findByLabelText('Authentication type'), 'api_key')
    await waitFor(() => expect(screen.getByLabelText('Key name')).toHaveValue('reader'))
    expect(screen.getByLabelText('Key location')).toHaveValue('cookie')
  })

  test('a saved key name wins over the specification', async () => {
    declare(scheme('Key', 'X-API-Key', 'header'))
    server.use(http.get(endpoint('/configs'), () => HttpResponse.json([{ id: 'cfg', name: 'Saved', config: {
      ...config, auth: { kind: 'api_key', location: 'cookie', name: 'mine', values: { key: 'env:KEY' }, scopes: [] } } }])))
    open(configure + '&config=cfg')
    await waitFor(() => expect(screen.getByLabelText('Key name')).toHaveValue('mine'))
    expect(screen.getByLabelText('Key location')).toHaveValue('cookie')
  })
})

describe('I-15 minimization reason', () => {
  test('the reason is next to the status, also when captures are gone', async () => {
    server.use(
      http.get(endpoint('/failures/f'), () => HttpResponse.json({ ...failure, minimized_case_id: null, minimization: 'not_attempted',
        minimization_reason: 'a stateful step: it depends on the requests before it' })),
      http.get(endpoint('/runs/r/cases'), () => HttpResponse.json([])),
    )
    open('/failures/f')
    await screen.findByRole('heading', { name: 'Minimization' })
    expect(panel('Minimization')).toHaveTextContent('not attempted: a stateful step: it depends on the requests before it.')
  })

  test('older failures say that no reason was recorded', async () => {
    server.use(http.get(endpoint('/failures/f'), () => HttpResponse.json({ ...failure, minimization_reason: null })))
    open('/failures/f')
    await screen.findByRole('heading', { name: 'Minimization' })
    expect(panel('Minimization')).toHaveTextContent('succeeded: no reason was recorded for this failure.')
  })
})

describe('I-17 and I-19 failure groups', () => {
  test('sort by severity, then occurrences in the run, then in the project', () => {
    const make = (id: string, classification: Data['FailureGroup']['classification'], inRun: number | null, occurrences: number) =>
      ({ ...group, id, classification, occurrences_in_run: inRun, occurrences })
    const sorted = bySeverity([
      make('ambiguous', 'spec_ambiguity', 50, 90), make('few', 'confirmed_contract_violation', 1, 80), make('none', null, 99, 99),
      make('defect', 'potential_implementation_defect', 9, 9), make('tie-more', 'confirmed_contract_violation', 3, 9),
      make('tie-less', 'confirmed_contract_violation', 3, 4), make('environment', 'environment', 70, 70),
    ])
    expect(sorted.map(item => item.id)).toEqual(['tie-more', 'tie-less', 'few', 'defect', 'ambiguous', 'environment', 'none'])
  })

  test('a run page asks for its own groups and labels both counts', async () => {
    const asked = vi.fn()
    server.use(http.get(endpoint('/groups'), ({ request }) => {
      asked(new URL(request.url).search)
      return HttpResponse.json([runGroups[1], { ...runGroups[0], occurrences: 17 }])
    }))
    open('/runs/r')
    const rows = await waitFor(() => {
      const found = within(panel('Unique failure groups')).getAllByRole('listitem')
      expect(found[0]).toHaveTextContent('17 across the project')
      return found
    })
    expect(asked).toHaveBeenCalledWith('?run_id=r')
    expect(within(rows[0]).getByRole('link', { name: 'GET /books' })).toHaveAttribute('href', '/failures/groups/g')
    expect(rows[0]).toHaveTextContent('2 in this run · 17 across the project')
    for (const text of ['response schema violation', 'confirmed contract violation', "required field 'total' missing (status 200)"]) {
      expect(within(rows[0]).getByText(text)).toBeVisible()
    }
    const secondary = within(rows[0]).getByText(/Group g/)
    expect(secondary.tagName).toBe('SMALL')
    expect(secondary).toHaveTextContent(`First seen ${new Date('2026-12-17T08:30:00Z').toLocaleString()}`)
    expect(within(rows[1]).getByRole('link', { name: 'POST /books' })).toBeVisible()
  })

  test('the Failures page lists the project groups without a run count', async () => {
    const asked = vi.fn()
    server.use(http.get(endpoint('/groups'), ({ request }) => {
      asked(new URL(request.url).search)
      return HttpResponse.json([group])
    }))
    open('/failures?project=p')
    expect(await screen.findByText('3 across the project')).toBeVisible()
    expect(asked).toHaveBeenCalledWith('?project_id=p')
    expect(screen.queryByText(/in this run/)).toBeNull()
  })
})

function mockDownload() {
  vi.stubGlobal('URL', class extends URL {
    static createObjectURL = vi.fn(() => 'blob:test')
    static revokeObjectURL = vi.fn()
  })
  vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
}

describe('I-20 cURL placeholders', () => {
  const curl = (what: string, reference: string): Data['Export'] => ({
    format: 'curl', media_type: 'text/x-shellscript', placeholders: { API_SENTINEL_X_API_KEY: reference },
    content: `# Set API_SENTINEL_X_API_KEY to ${what} before running\ncurl http://127.0.0.1:8081/books\n`,
  })

  test('the note stands above the exported command', async () => {
    mockDownload()
    server.use(http.get(endpoint('/failures/f/export'), () => HttpResponse.json(curl('the value of env:BOOK_KEY', 'env:BOOK_KEY'))))
    const { user } = open('/failures/f')
    await user.click(await screen.findByRole('button', { name: 'Export cURL' }))
    const note = await screen.findByRole('note')
    expect(note).toHaveTextContent('Set API_SENTINEL_X_API_KEY to the value of env:BOOK_KEY before running.')
    const command = note.parentElement!.querySelector('pre')!
    expect(command).toHaveTextContent('curl http://127.0.0.1:8081/books')
    expect(note.compareDocumentPosition(command) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  })

  test('other exports show no command, and report downloads carry the note', async () => {
    mockDownload()
    server.use(
      http.get(endpoint('/failures/f/export'), () => HttpResponse.json(exportResponse)),
      http.get(endpoint('/reports/r/export'), () =>
        HttpResponse.json(curl('the base64 of user:password from env:USER, env:PASS', 'env:USER, env:PASS'))),
    )
    const inspector = open('/failures/f')
    await inspector.user.click(await screen.findByRole('button', { name: 'Export JSON' }))
    expect(await screen.findByText('Export downloaded.')).toBeVisible()
    expect(screen.queryByRole('heading', { name: 'Exported cURL' })).toBeNull()
    inspector.unmount()
    const reports = open('/reports?run=r')
    await reports.user.click(await screen.findByRole('button', { name: 'cURL' }))
    expect(await screen.findByRole('note')).toHaveTextContent('to the base64 of user:password from env:USER, env:PASS before running.')
  })
})

describe('I-21 run pickers', () => {
  test('describe each run and list the newest first', async () => {
    const oldest = { ...baseline, id: 'old', started_at: '2026-12-01T00:00:00Z' }
    server.use(http.get(endpoint('/runs'), () => HttpResponse.json([oldest, nightly, plain])))
    open('/regressions?project=p&current=n2')
    const current = await screen.findByLabelText('Current run')
    const options = [...current.querySelectorAll('option')].slice(1)
    expect(options.map(option => option.value)).toEqual(['n2', 'n1', 'old'])
    expect(options[1]).toHaveTextContent('Nightly check · bookstore · http://127.0.0.1:8081 · positive, negative · 1 failure · '
      + new Date('2026-12-20T08:00:00Z').toLocaleString())
    expect(options[0].textContent).toBe(runOption(plain))
    expect(options[0]).toHaveTextContent('4 failures')
    expect([...screen.getByLabelText('Baseline run').querySelectorAll('option')].slice(1).map(option => option.value)).toEqual(['n1', 'old'])
  })
})

const before: Data['Evidence'] = { case_id: 'a1', failure_id: 'fa', status: 500, content_type: 'text/plain', schema_path: '/items/0/isbn', elapsed_ms: 12.34 }
const after: Data['Evidence'] = { case_id: 'b1', failure_id: null, status: 201, content_type: 'application/json', schema_path: null, elapsed_ms: 7 }
const finding: Data['Change'] = {
  operation_id: 'createBook', case_id: 'a1', method: 'POST', path: '/books', category: 'unexpected_server_error',
  explanation: 'The server returned a 5xx response.', baseline: before, current: after,
}

describe('I-22 comparison evidence', () => {
  const show = (changes: Partial<Data['RegressionReport']>) => {
    server.use(http.get(endpoint('/compare/cmp'), () => HttpResponse.json({ ...comparison, newly_failing: [], resolved: [], persistent: [],
      behaviour_changed: [], latency_changed: [], ...changes })))
    return open('/regressions?project=p&comparison=cmp')
  }
  const cells = (table: HTMLElement, row: string) =>
    within(within(table).getByRole('row', { name: new RegExp(`^${row}`) })).getAllByRole('cell').map(cell => cell.textContent)

  test('shows both sides and says what changed for a resolved finding', async () => {
    show({ resolved: [finding] })
    const table = await screen.findByRole('table', { name: 'Evidence for POST /books' })
    expect(cells(table, 'Status')).toEqual(['500', '201'])
    expect(cells(table, 'Content type')).toEqual(['text/plain', 'application/json'])
    expect(cells(table, 'Failing schema path')).toEqual(['/items/0/isbn', '—'])
    expect(cells(table, 'Latency')).toEqual(['12.3 ms', '7.0 ms'])
    const item = table.closest('li')!
    expect(item).toHaveTextContent('What changed: 500 → 201')
    expect(within(item).getByText('unexpected server error')).toBeVisible()
    expect(within(item).getByText('The server returned a 5xx response.')).toBeVisible()
    expect(within(item).getByRole('link', { name: 'Open baseline failure' })).toHaveAttribute('href', '/failures/fa')
    expect(within(item).queryByRole('link', { name: 'Open current failure' })).toBeNull()
  })

  test('links both failures of a persistent finding', async () => {
    show({ persistent: [{ ...finding, current: { ...after, failure_id: 'fb' } }] })
    expect(await screen.findByRole('link', { name: 'Open current failure' })).toHaveAttribute('href', '/failures/fb')
    expect(screen.getByRole('link', { name: 'Open baseline failure' })).toHaveAttribute('href', '/failures/fa')
    expect(screen.queryByText(/What changed/)).toBeNull()
  })

  test('a replay comparison shows neither side as a stored case', async () => {
    show({ kind: 'replay', newly_failing: [{ ...finding, baseline: { ...before, case_id: null, failure_id: null }, current: { ...after, case_id: null } }] })
    const table = await screen.findByRole('table', { name: 'Evidence for POST /books' })
    expect(cells(table, 'Captured case')).toEqual(['replayed', 'replayed'])
    expect(screen.getByText(/^Both sides were replayed for this comparison/)).toBeVisible()
  })

  test('R-15: says what was not compared and why the result is weak', async () => {
    const warning = 'Only 3 of 8 baseline requests were compared, so this result says little.'
    const view = show({ unmatched: 4, no_response: 1, warnings: [warning] })
    expect(await screen.findByText(warning)).toBeVisible()
    expect(screen.getByText(/^Not compared: 4 baseline requests .*, 1 without a usable response\.$/)).toBeVisible()
    view.unmount()
    show({ unmatched: 0, no_response: 0, warnings: [] })
    await screen.findByText('Comparison results')
    expect(screen.queryByText(/^Not compared/)).toBeNull()
  })

  test('latency findings and older comparisons without evidence stay readable', async () => {
    show({ latency_changed: [{ operation_id: 'listBooks', case_id: '', method: 'GET', path: '/books', fields: { old_median_ms: 24 } }],
      persistent: [{ operation_id: 'createBook', case_id: 'x' }] })
    expect(await screen.findByText('"old_median_ms"')).toBeVisible()
    expect(screen.getByText('GET /books')).toBeVisible()
    expect(screen.queryByRole('table', { name: /Evidence/ })).toBeNull()
  })

  test('a long list of behaviour changes starts closed and failures stay open', async () => {
    show({ persistent: Array.from({ length: 11 }, () => finding), behaviour_changed: Array.from({ length: 11 }, () => finding), status_changed: [finding] })
    const section = async (title: string) => (await screen.findByText(title, { exact: false, selector: 'summary' })).closest('details')
    expect(await section('Persistent failures')).toHaveAttribute('open')
    expect(await section('Status changes')).toHaveAttribute('open')
    expect(await section('Behaviour changes')).not.toHaveAttribute('open')
  })

  test('R-35: lists what was ignored as volatile, by source, with the hidden changes', async () => {
    const path = { value_changes: 0, type_changes: 0, presence_changes: 0 }
    const { user } = show({ volatile_paths: [
      { ...path, path: '/meta', source: 'configured', value_changes: 2, type_changes: 1 },
      { ...path, path: '/unused', source: 'configured' },
      { ...path, path: '/items/*/id', source: 'heuristic', value_changes: 1 },
    ] })
    const summary = await screen.findByText('Ignored as volatile', { selector: 'summary' })
    const section = summary.closest('details')!
    expect(section).not.toHaveAttribute('open')
    expect(summary).toHaveTextContent('Ignored as volatile 3')
    await user.click(summary)
    const configured = within(section).getByRole('region', { name: 'configured volatile paths' })
    expect(within(configured).getByText('configured', { selector: '.badge' })).toBeVisible()
    expect(within(configured).getAllByText('3 changes hidden (2 value, 1 type)')).toHaveLength(2)
    expect(within(configured).getByText('/unused').closest('li')).toHaveTextContent('/unused0 changes hidden')
    const heuristic = within(section).getByRole('region', { name: 'heuristic volatile paths' })
    expect(within(heuristic).getByText('/items/*/id').closest('li')).toHaveTextContent('1 change hidden (1 value)')
    expect(within(section).queryByRole('region', { name: 'detected volatile paths' })).toBeNull()
    await user.hover(within(heuristic).getByRole('button', { name: 'About heuristic volatile paths' }))
    expect(within(heuristic).getByRole('tooltip')).toHaveTextContent(fieldHelp.volatileHeuristic.meaning)
  })

  test('R-35: a comparison stored before the paths were recorded shows them as unknown', async () => {
    const view = show({ volatile_paths: null })
    const summary = await screen.findByText('Ignored as volatile', { selector: 'summary' })
    expect(summary).toHaveTextContent('Ignored as volatile unknown')
    expect(summary.closest('details')).toHaveTextContent('This comparison was stored before')
    view.unmount()
    show({ volatile_paths: [] })
    const none = await screen.findByText('Ignored as volatile', { selector: 'summary' })
    expect(none).toHaveTextContent('Ignored as volatile 0')
  })

  test('names the compared runs', async () => {
    server.use(http.get(endpoint('/runs'), () => HttpResponse.json([nightly, plain])))
    show({ run_a: 'n1', run_b: 'n2', persistent: [finding] })
    expect(await screen.findByRole('link', { name: 'Baseline · Nightly check' })).toHaveAttribute('href', '/runs/n1')
    expect(screen.getByRole('link', { name: /^Current · bookstore · / })).toHaveAttribute('href', '/runs/n2')
  })
})

describe('I-23, I-25 and I-32 storage and cleanup', () => {
  test('sizes are readable', () => {
    expect([0, 1023, 1024, 1536, 5 * 1024 ** 2, 3 * 1024 ** 3].map(fileSize))
      .toEqual(['0 B', '1023 B', '1.0 KiB', '1.5 KiB', '5.0 MiB', '3.0 GiB'])
  })

  test('shows the database file and its size', async () => {
    server.use(http.get(endpoint('/settings'), () =>
      HttpResponse.json({ ...settings, database_path: '/tmp/sentinel-handson.db', database_size_bytes: 2621440 })))
    open('/settings')
    expect(await screen.findByText('/tmp/sentinel-handson.db')).toBeVisible()
    expect(screen.getByText('2.5 MiB')).toBeVisible()
    expect(within(panel('Run retention')).getByText(/^Counted per project/)).toBeVisible()
  })

  test('the cleanup result explains each project', async () => {
    const project = (project_id: string, project_name: string, runs_checked: number, runs_kept_in_full: number, protected_cases: number, cases_removed: number) =>
      ({ project_id, project_name, runs_checked, runs_kept_in_full, protected_cases, cases_removed })
    server.use(http.post(endpoint('/settings/gc'), () => HttpResponse.json({
      cases_removed: 0, retention_runs: 1, projects: [project('p', 'Bookstore', 8, 1, 143, 0), project('q', 'CLI runs', 0, 0, 0, 0)],
    })))
    const { user } = open('/settings')
    await user.click(await screen.findByRole('button', { name: 'Run garbage collection' }))
    expect(await screen.findByText('Removed 0 case records.')).toBeVisible()
    expect(screen.getByText(/Retention is per project: the newest 1 finished run of/)).toBeVisible()
    const table = within(screen.getByRole('region', { name: 'Cleanup by project' }))
    expect(within(table.getByRole('row', { name: /Bookstore/ })).getAllByRole('cell').map(cell => cell.textContent)).toEqual(['8', '1', '143', '0'])
    expect(table.getByRole('row', { name: /CLI runs/ })).toBeVisible()
  })
})
