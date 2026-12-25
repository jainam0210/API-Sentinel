// Step 5 lane FE1: I-08, I-09, I-10 (client), I-11, I-12, I-13 (client), I-16, I-18, I-24.
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { HttpResponse, http } from 'msw'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, test, vi } from 'vitest'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { App } from './App'
import type { Data } from './api/client'
import { fieldHelp, type HelpTopic } from './fieldHelp'
import { endpoint, server } from './test/setup'
import { failure, group, report, settings, target } from './test/fixtures'
import { themeKey } from './theme'
import { invalidHeaderLines } from './views/RunConfig'

function open(path: string) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } })
  const view = render(<QueryClientProvider client={client}>
    <MemoryRouter initialEntries={[path]}><App /></MemoryRouter>
  </QueryClientProvider>)
  return { ...view, user: userEvent.setup() }
}

afterEach(() => {
  window.localStorage.clear()
  delete document.documentElement.dataset.theme
  document.documentElement.style.colorScheme = ''
})

/** A controllable prefers-color-scheme media query. */
function systemScheme(dark: boolean) {
  const listeners = new Set<(event: MediaQueryListEvent) => void>()
  const media = {
    matches: dark, media: '(prefers-color-scheme: dark)',
    addEventListener: (_: string, listener: (event: MediaQueryListEvent) => void) => listeners.add(listener),
    removeEventListener: (_: string, listener: (event: MediaQueryListEvent) => void) => listeners.delete(listener),
  }
  vi.stubGlobal('matchMedia', vi.fn(() => media))
  return {
    change(next: boolean) {
      media.matches = next
      act(() => listeners.forEach(listener => listener({ matches: next } as MediaQueryListEvent)))
    },
  }
}

const themeOf = () => document.documentElement.dataset.theme
const toggle = () => screen.getByRole('button', { name: 'Dark mode' })

describe('I-08 dark and light mode', () => {
  test('follows the system setting until a choice is made', async () => {
    const system = systemScheme(true)
    open('/settings')
    expect(await screen.findByRole('heading', { name: 'Settings', level: 1 })).toBeVisible()
    expect(toggle()).toHaveAttribute('aria-pressed', 'true')
    expect(themeOf()).toBe('dark')
    expect(document.documentElement.style.colorScheme).toBe('dark')
    system.change(false)
    expect(themeOf()).toBe('light')
    expect(toggle()).toHaveAttribute('aria-pressed', 'false')
    expect(window.localStorage.getItem(themeKey)).toBeNull()
  })

  test('remembers the choice across visits and then ignores system changes', async () => {
    const system = systemScheme(false)
    const first = open('/projects')
    expect(themeOf()).toBe('light')
    await first.user.click(toggle())
    expect(themeOf()).toBe('dark')
    expect(window.localStorage.getItem(themeKey)).toBe('dark')
    system.change(false)
    expect(themeOf()).toBe('dark')
    first.unmount()

    open('/projects')
    expect(toggle()).toHaveAttribute('aria-pressed', 'true')
    expect(themeOf()).toBe('dark')
  })

  test('works when storage is unavailable', async () => {
    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => { throw new Error('denied') })
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => { throw new Error('denied') })
    const { user } = open('/projects')
    expect(themeOf()).toBe('light')
    await user.click(toggle())
    expect(themeOf()).toBe('dark')
    expect(toggle()).toHaveAttribute('aria-pressed', 'true')
  })

  // Both themes must define every colour, and text colours must keep WCAG AA contrast.
  const css = readFileSync(resolve(__dirname, 'index.css'), 'utf8')
  const block = (selector: string) => {
    const start = css.indexOf(selector + ' {')
    const body = css.slice(start, css.indexOf('}', start))
    return Object.fromEntries([...body.matchAll(/--([\w-]+):\s*(#[0-9a-f]{3,8})/gi)].map(match => [match[1], match[2]]))
  }
  const light = block(':root')
  const dark = block(':root[data-theme="dark"]')
  const luminance = (hex: string) => {
    const [r, g, b] = [1, 3, 5].map(i => parseInt(hex.slice(i, i + 2), 16) / 255)
      .map(c => c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b
  }
  const contrast = (a: string, b: string) => {
    const [high, low] = [luminance(a), luminance(b)].sort((x, y) => y - x)
    return (high + 0.05) / (low + 0.05)
  }
  const pairs: [string, string[]][] = [
    ['ink', ['bg', 'surface', 'surface-alt', 'hover', 'current', 'empty-bg']],
    ['muted', ['bg', 'surface', 'surface-alt', 'hover']],
    ['link', ['bg', 'surface', 'surface-alt', 'current', 'soft-teal', 'hover']],
    ['nav-ink', ['surface', 'hover']], ['heading-ink', ['surface-alt']], ['summary-ink', ['surface']],
    ['button-ink', ['surface', 'control-hover']], ['subtle-ink', ['surface']], ['empty-ink', ['empty-bg']],
    ['neutral-ink', ['neutral-bg']], ['good-ink', ['good-bg']], ['info-ink', ['info-bg']],
    ['warn-ink', ['warn-bg']], ['danger-ink', ['danger-bg', 'surface']], ['code-ink', ['code-bg']],
  ]

  test.each([['light', light], ['dark', dark]])('the %s palette keeps text contrast at 4.5:1 or more', (_, palette) => {
    const low: string[] = []
    for (const [text, backgrounds] of pairs) {
      for (const background of backgrounds) {
        const ratio = contrast(palette[text], palette[background])
        if (ratio < 4.5) low.push(`${text} on ${background}: ${ratio.toFixed(2)}`)
      }
    }
    expect(Object.keys(light).length).toBeGreaterThan(30)
    expect(Object.keys(dark).sort()).toEqual(Object.keys(light).sort())
    expect(low).toEqual([])
  })
})

async function openTargetDialog() {
  const view = open('/projects')
  await view.user.click(await screen.findByRole('button', { name: 'Add target' }))
  return { ...view, dialog: screen.getByRole('dialog') }
}

describe('I-09 authorized by hint', () => {
  test('explains who to name', async () => {
    await openTargetDialog()
    const input = screen.getByLabelText('Authorized by')
    expect(input).toHaveAttribute('placeholder', 'Your name')
    expect(screen.getByText('Your name — the person who confirms you may test this API')).toBeVisible()
    expect(input).toHaveAccessibleDescription(/^Your name — the person who confirms you may test this API/)
  })
})

describe('I-10 method defaults follow the environment', () => {
  const checked = (dialog: HTMLElement) => within(within(dialog).getByRole('group', { name: 'Allowed methods' }))
    .getAllByRole('checkbox').filter(box => (box as HTMLInputElement).checked).map(box => (box as HTMLInputElement).value)
  const writes = ['GET', 'HEAD', 'OPTIONS', 'POST', 'PUT', 'PATCH', 'DELETE']

  test('Local and Test preselect all but TRACE; Staging and Production read only', async () => {
    const save = vi.fn()
    server.use(http.post(endpoint('/targets'), async ({ request }) => { save(await request.json()); return HttpResponse.json(target) }))
    const { user, dialog } = await openTargetDialog()
    expect(screen.getByLabelText('Environment')).toHaveValue('local')
    expect(checked(dialog)).toEqual(writes)
    await user.selectOptions(screen.getByLabelText('Environment'), 'staging')
    expect(checked(dialog)).toEqual(['GET', 'HEAD', 'OPTIONS'])
    await user.selectOptions(screen.getByLabelText('Environment'), 'test')
    expect(checked(dialog)).toEqual(writes)
    await user.selectOptions(screen.getByLabelText('Environment'), 'production')
    expect(checked(dialog)).toEqual(['GET', 'HEAD', 'OPTIONS'])
    await user.selectOptions(screen.getByLabelText('Environment'), 'local')
    await user.click(within(dialog).getByRole('checkbox', { name: 'DELETE' }))
    await user.type(screen.getByLabelText('Target name'), 'Local')
    await user.type(screen.getByLabelText('Base URL'), 'http://127.0.0.1:8081')
    await user.type(screen.getByLabelText('Authorized by'), 'Test Engineer')
    await user.click(screen.getByRole('checkbox', { name: /I confirm I am authorized/ }))
    await user.click(screen.getByRole('button', { name: 'Save target' }))
    await waitFor(() => expect(save).toHaveBeenCalledWith(expect.objectContaining({
      env_kind: 'local', allowed_methods: ['GET', 'HEAD', 'OPTIONS', 'POST', 'PUT', 'PATCH'],
    })))
  })

  test('editing keeps the saved methods until the environment changes', async () => {
    const { user } = open('/projects')
    await user.click((await screen.findAllByRole('button', { name: 'Edit' }))[0])
    const dialog = screen.getByRole('dialog')
    expect(checked(dialog)).toEqual(target.allowed_methods)
    await user.selectOptions(screen.getByLabelText('Environment'), 'test')
    expect(checked(dialog)).toEqual(writes)
  })
})

/** Every form control in `region` sits next to an (i) button for its own field. */
function expectInfoOnEveryControl(region: HTMLElement) {
  const controls = [...region.querySelectorAll('input, select, textarea')]
  expect(controls.length).toBeGreaterThan(0)
  const missing = controls.filter(control => {
    const container = control.closest('.field') ?? control.closest('.check') ?? control.closest('fieldset')
    return !container || !within(container as HTMLElement).queryByRole('button', { name: /^About / })
  }).map(control => control.getAttribute('name') ?? control.id)
  expect(missing).toEqual([])
}

const panel = (name: string) => screen.getByRole('heading', { name }).closest('section') as HTMLElement

/** Hovering an (i) button shows the field's full help text from fieldHelp. */
async function expectHelp(user: ReturnType<typeof userEvent.setup>, label: string, topic: HelpTopic) {
  const button = screen.getByRole('button', { name: `About ${label}` })
  await user.hover(button)
  const tip = screen.getByRole('tooltip')
  const help = fieldHelp[topic]
  for (const part of [help.meaning, help.format, help.example, help.default]) expect(tip).toHaveTextContent(part)
  expect(button).toHaveAccessibleDescription(expect.stringContaining(help.meaning))
  await user.unhover(button)
  await waitFor(() => expect(screen.queryByRole('tooltip')).toBeNull())
}

describe('I-11 field help', () => {
  test('every help entry has a meaning, format, example and default', () => {
    for (const [topic, help] of Object.entries(fieldHelp)) {
      for (const part of ['meaning', 'format', 'example', 'default'] as const) {
        expect(help[part].trim(), `${topic}.${part}`).not.toBe('')
      }
    }
  })

  test('every Add target field has help', async () => {
    const { user, dialog } = await openTargetDialog()
    expectInfoOnEveryControl(dialog)
    await expectHelp(user, 'Base URL', 'baseUrl')
    await expectHelp(user, 'Allowed methods', 'allowedMethods')
    await expectHelp(user, 'Allow private network addresses', 'privateNetwork')
    // The fieldset keeps its plain name although the (i) button sits in its legend.
    expect(within(dialog).getByRole('group', { name: 'Allowed methods' })).toBeVisible()
  })

  test('every Run configuration selection, budget and authentication field has help', async () => {
    const { user } = open('/runs/new?project=p&spec=s&version=v')
    await user.selectOptions(await screen.findByLabelText('Target'), 't')
    expectInfoOnEveryControl(panel('Target and selection'))
    expectInfoOnEveryControl(panel('Budgets and limits'))
    await expectHelp(user, 'Rate limit (requests/s)', 'rate_limit_rps')
    await expectHelp(user, 'Seed', 'seed')
    for (const kind of ['none', 'bearer', 'api_key', 'basic', 'headers', 'oauth2_cc']) {
      await user.selectOptions(screen.getByLabelText('Authentication type'), kind)
      expectInfoOnEveryControl(panel('Authentication'))
    }
    await expectHelp(user, 'Client secret reference', 'client_secret')
  })

  test('every Settings field has help', async () => {
    const { user } = open('/settings')
    expect(await screen.findByRole('heading', { name: 'Run retention' })).toBeVisible()
    for (const name of ['Run retention', 'Execution', 'Server access']) expectInfoOnEveryControl(panel(name))
    await expectHelp(user, 'Maximum concurrent runs', 'maxConcurrentRuns')
  })

  test('the tooltip opens on keyboard focus and closes on Escape or blur', async () => {
    const { user } = open('/settings')
    const input = await screen.findByLabelText(/Runs with full case history/)
    input.focus()
    await user.tab({ shift: true })
    const button = screen.getByRole('button', { name: 'About Runs with full case history' })
    expect(button).toHaveFocus()
    expect(screen.getByRole('tooltip')).toHaveTextContent(fieldHelp.retentionRuns.meaning)
    await user.keyboard('{Escape}')
    expect(screen.queryByRole('tooltip')).toBeNull()
    expect(button).toHaveFocus()
    await user.click(button)
    expect(screen.getByRole('tooltip')).toBeVisible()
    await user.tab()
    expect(input).toHaveFocus()
    expect(screen.queryByRole('tooltip')).toBeNull()
    // The field itself is described by the help, so focusing the input announces it too.
    expect(input).toHaveAccessibleDescription(expect.stringContaining(fieldHelp.retentionRuns.meaning))
  })

  test('Escape closes only the tooltip inside a dialog', async () => {
    const { user, dialog } = await openTargetDialog()
    within(dialog).getByRole('button', { name: 'About Target name' }).focus()
    await waitFor(() => expect(screen.getByRole('tooltip')).toBeVisible())
    await user.keyboard('{Escape}')
    expect(screen.queryByRole('tooltip')).toBeNull()
    expect(screen.getByRole('dialog')).toBeVisible()
  })
})

describe('I-12 and I-13 credential fields', () => {
  test('a reference without env: or session: is flagged inline and cleared once fixed', async () => {
    const { user } = open('/runs/new?project=p&spec=s&version=v')
    await user.selectOptions(await screen.findByLabelText('Target'), 't')
    await user.selectOptions(screen.getByLabelText('Authentication type'), 'api_key')
    const reference = screen.getByLabelText('Key reference')
    await user.type(reference, 'BOOK_KEY')
    expect(screen.queryByText('Use env:VARIABLE or session:ID')).toBeNull()
    await user.tab()
    expect(screen.getByText('Use env:VARIABLE or session:ID')).toBeVisible()
    expect(reference).toHaveAttribute('aria-invalid', 'true')
    expect(reference).toHaveAccessibleDescription(expect.stringContaining('Use env:VARIABLE or session:ID'))
    await user.clear(reference)
    await user.type(reference, 'env:BOOK_KEY')
    expect(screen.queryByText('Use env:VARIABLE or session:ID')).toBeNull()
    expect(reference).not.toHaveAttribute('aria-invalid')
    await user.clear(reference)
    await user.type(reference, 'session:abc_123')
    expect(screen.queryByText('Use env:VARIABLE or session:ID')).toBeNull()
  })

  test('header references name the line that needs a reference', async () => {
    const { user } = open('/runs/new?project=p&spec=s&version=v')
    await user.selectOptions(await screen.findByLabelText('Target'), 't')
    await user.selectOptions(screen.getByLabelText('Authentication type'), 'headers')
    await user.type(screen.getByLabelText('Header references'), 'X-Tenant=env:TENANT{Enter}X-Key=SERVICE_KEY')
    await user.tab()
    expect(screen.getByText(/Use env:VARIABLE or session:ID after Name= \(check line 2\)/)).toBeVisible()
  })

  test('I-34: a TOML header line is refused with the line to write instead', async () => {
    const start = vi.fn()
    server.use(http.post(endpoint('/runs'), async ({ request }) => { start(await request.json()); return HttpResponse.json({}) }))
    const { user } = open('/runs/new?project=p&spec=s&version=v')
    await user.selectOptions(await screen.findByLabelText('Target'), 't')
    await user.selectOptions(screen.getByLabelText('Authentication type'), 'headers')
    const field = screen.getByLabelText('Header references')
    await user.click(field)
    await user.paste('X-Tenant-ID = { ref = "env:TENANT_ID", secret = false }\nX-Key=SERVICE_KEY\nX-Raw = { ref = "pasted-value" }')
    await user.tab()
    const refusal = field.closest('.field')?.querySelector('.field-error')?.textContent
    expect(refusal?.split('\n')).toEqual([
      'Line 1: that is the TOML file syntax; in this field write the line as X-Tenant-ID=env:TENANT_ID secret:false',
      // Whatever is not a reference is never repeated.
      'Line 3: that is the TOML file syntax; in this field write the line as X-Raw=env:VARIABLE',
      'Use env:VARIABLE or session:ID after Name= (check line 2).',
    ])
    await user.click(screen.getByRole('button', { name: 'Start run' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('that is the TOML file syntax')
    expect(start).not.toHaveBeenCalled()

    // The line the message gives is one the field accepts.
    await user.clear(field)
    await user.paste('X-Tenant-ID=env:TENANT_ID secret:false')
    expect(field).not.toHaveAttribute('aria-invalid')
  })

  test('I-34: the header references help and tooltip show a secret and an identifier header', async () => {
    const { user } = open('/runs/new?project=p&spec=s&version=v')
    await user.selectOptions(await screen.findByLabelText('Authentication type'), 'headers')
    const example = 'X-Service-Key=env:SERVICE_KEY\nX-Tenant-ID=env:TENANT_ID secret:false'
    expect(screen.getByText(/^One header per line/).textContent).toContain(`For example:\n${example}`)
    await user.hover(screen.getByRole('button', { name: 'About Header references' }))
    expect(screen.getByRole('tooltip').textContent).toContain(`Example: ${example}`)
    expect(invalidHeaderLines(example)).toEqual([])
  })

  test('I-36: a second = refuses the line, names it and drops nothing', async () => {
    const start = vi.fn()
    server.use(http.post(endpoint('/runs'), async ({ request }) => { start(await request.json()); return HttpResponse.json({}) }))
    const { user } = open('/runs/new?project=p&spec=s&version=v')
    await user.selectOptions(await screen.findByLabelText('Target'), 't')
    await user.selectOptions(screen.getByLabelText('Authentication type'), 'headers')
    const field = screen.getByLabelText('Header references')
    await user.click(field)
    await user.paste('X-Key=env:KEY\nX=env:A=junk\nX-Tenant=env:TENANT secret=false')
    await user.tab()
    const refusal = field.closest('.field')?.querySelector('.field-error')?.textContent
    const message = 'only one = is allowed. Write it as Name=env:VARIABLE or Name=session:ID, then secret:false for an identifier.'
    expect(refusal?.split('\n')).toEqual([`Line 2: ${message}`, `Line 3: ${message}`])
    expect(field).toHaveAttribute('aria-invalid', 'true')
    await user.click(screen.getByRole('button', { name: 'Start run' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Line 2: only one = is allowed.')
    expect(start).not.toHaveBeenCalled()
    expect(invalidHeaderLines('X=env:A=\nX==env:A\nX=env:A secret:false=1\nX = env:A')).toEqual([1, 2, 3])
  })

  test('I-35: a header named like a record field is refused and named', async () => {
    const start = vi.fn()
    server.use(http.post(endpoint('/runs'), async ({ request }) => { start(await request.json()); return HttpResponse.json({}) }))
    const { user } = open('/runs/new?project=p&spec=s&version=v')
    await user.selectOptions(await screen.findByLabelText('Target'), 't')
    await user.selectOptions(screen.getByLabelText('Authentication type'), 'headers')
    const field = screen.getByLabelText('Header references')
    await user.click(field)
    await user.paste('X-Key=env:KEY\nSeed=env:SEED\nstatus=env:STATUS secret:false')
    await user.tab()
    const message = (name: string) => `Header ${name} cannot carry a credential: API Sentinel's records use a field of that name, and masking the header would mask the field too`
    const refusal = field.closest('.field')?.querySelector('.field-error')?.textContent
    expect(refusal?.split('\n')).toEqual([`Line 2: ${message('Seed')}`, `Line 3: ${message('status')}`])
    await user.click(screen.getByRole('button', { name: 'Start run' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Header Seed cannot carry a credential')
    expect(start).not.toHaveBeenCalled()
    await user.clear(field)
    await user.paste('X-Seed=env:SEED')
    expect(field).not.toHaveAttribute('aria-invalid')
  })

  test('I-35: an API key header named like a record field is refused', async () => {
    const start = vi.fn()
    server.use(http.post(endpoint('/runs'), async ({ request }) => { start(await request.json()); return HttpResponse.json({}) }))
    const { user } = open('/runs/new?project=p&spec=s&version=v')
    await user.selectOptions(await screen.findByLabelText('Target'), 't')
    await user.selectOptions(screen.getByLabelText('Authentication type'), 'api_key')
    await user.type(screen.getByLabelText('Key reference'), 'env:BOOK_KEY')
    const name = screen.getByLabelText('Key name')
    await user.type(name, 'Method')
    await user.tab()
    expect(name).toHaveAccessibleDescription(expect.stringContaining('Header Method cannot carry a credential'))
    await user.click(screen.getByRole('button', { name: 'Start run' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Header Method cannot carry a credential')
    expect(start).not.toHaveBeenCalled()
  })

  test.each([['query', 'Query parameter', 'parameter'], ['cookie', 'Cookie', 'cookie']])('I-35: a %s API key named like a record field is refused', async (location, label, noun) => {
    const start = vi.fn()
    server.use(http.post(endpoint('/runs'), async ({ request }) => { start(await request.json()); return HttpResponse.json({}) }))
    const { user } = open('/runs/new?project=p&spec=s&version=v')
    await user.selectOptions(await screen.findByLabelText('Target'), 't')
    await user.selectOptions(screen.getByLabelText('Authentication type'), 'api_key')
    await user.selectOptions(screen.getByLabelText('Key location'), location)
    await user.type(screen.getByLabelText('Key reference'), 'env:BOOK_KEY')
    const name = screen.getByLabelText('Key name')
    await user.type(name, 'Seed')
    await user.tab()
    const message = `${label} Seed cannot carry a credential: API Sentinel's records use a field of that name, and masking the ${noun} would mask the field too`
    expect(name).toHaveAccessibleDescription(expect.stringContaining(message))
    await user.click(screen.getByRole('button', { name: 'Start run' }))
    expect(await screen.findByRole('alert')).toHaveTextContent(message)
    expect(start).not.toHaveBeenCalled()
    await user.clear(name)
    await user.type(name, 'x-seed')
    expect(name).not.toHaveAttribute('aria-invalid')
  })

  test('I-36: an API key header name with = is refused', async () => {
    const start = vi.fn()
    server.use(http.post(endpoint('/runs'), async ({ request }) => { start(await request.json()); return HttpResponse.json({}) }))
    const { user } = open('/runs/new?project=p&spec=s&version=v')
    await user.selectOptions(await screen.findByLabelText('Target'), 't')
    await user.selectOptions(screen.getByLabelText('Authentication type'), 'api_key')
    await user.type(screen.getByLabelText('Key reference'), 'env:BOOK_KEY')
    const name = screen.getByLabelText('Key name')
    await user.type(name, 'X-API-Key=env:BOOK_KEY')
    await user.tab()
    const message = 'The API key header name has an extra =. Enter the header name alone, for example X-API-Key'
    expect(name).toHaveAccessibleDescription(expect.stringContaining(message))
    await user.click(screen.getByRole('button', { name: 'Start run' }))
    expect(await screen.findByRole('alert')).toHaveTextContent(message)
    expect(start).not.toHaveBeenCalled()
  })

  test('API key name is required, hinted and never sent empty', async () => {
    const start = vi.fn()
    server.use(http.post(endpoint('/runs'), async ({ request }) => { start(await request.json()); return HttpResponse.json({}) }))
    const { user } = open('/runs/new?project=p&spec=s&version=v')
    await user.selectOptions(await screen.findByLabelText('Target'), 't')
    await user.selectOptions(screen.getByLabelText('Authentication type'), 'api_key')
    const name = screen.getByLabelText('Key name')
    expect(name).toBeRequired()
    expect(name).toHaveAttribute('placeholder', 'X-API-Key')
    await user.type(screen.getByLabelText('Key reference'), 'env:BOOK_KEY')
    await user.click(screen.getByRole('button', { name: 'Start run' }))
    expect(await screen.findByText('Enter the key name, for example X-API-Key.')).toBeVisible()
    expect(start).not.toHaveBeenCalled()
  })

  test('a blank key name is refused even without browser validation', async () => {
    const start = vi.fn()
    server.use(http.post(endpoint('/runs'), async ({ request }) => { start(await request.json()); return HttpResponse.json({}) }))
    const { user, container } = open('/runs/new?project=p&spec=s&version=v')
    await user.selectOptions(await screen.findByLabelText('Target'), 't')
    await user.selectOptions(screen.getByLabelText('Authentication type'), 'api_key')
    await user.type(screen.getByLabelText('Key reference'), 'env:BOOK_KEY')
    await user.type(screen.getByLabelText('Key name'), '   ')
    container.querySelector('form')!.noValidate = true
    await user.click(screen.getByRole('button', { name: 'Start run' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Enter the key name, for example X-API-Key.')
    expect(start).not.toHaveBeenCalled()
  })
})

const sibling: Data['Failure'] = {
  ...failure, id: 'f3', group_id: 'g2', category: 'undocumented_status', check_name: 'status_code_conformance',
}

describe('I-16 failures from the same request', () => {
  test('are listed together and linked to each other', async () => {
    const unrelated = { ...failure, id: 'other', original_case_id: 'another' }
    const earlier = { ...failure, id: 'previous', run_id: 'base' }
    server.use(http.get(endpoint('/failures'), () => HttpResponse.json([failure, unrelated, earlier, sibling])))
    open('/failures')
    const table = await screen.findByRole('region', { name: /Operation, Category/ })
    const rows = within(table).getAllByRole('row').slice(1)
    expect(rows.map(row => within(row).getAllByRole('link')[0].getAttribute('href')))
      .toEqual(['/failures/f', '/failures/f3', '/failures/other', '/failures/previous'])
    expect(within(rows[0]).getByText(/Same request as/)).toBeVisible()
    expect(within(rows[0]).getByRole('link', { name: 'undocumented status' })).toHaveAttribute('href', '/failures/f3')
    expect(within(rows[1]).getByRole('link', { name: 'response schema violation' })).toHaveAttribute('href', '/failures/f')
    // Another run or another case is a different request.
    expect(within(rows[2]).queryByText(/Same request as/)).toBeNull()
    expect(within(rows[3]).queryByText(/Same request as/)).toBeNull()
  })

  test('the inspector links the other failures of its request', async () => {
    server.use(http.get(endpoint('/failures'), () => HttpResponse.json([failure, sibling, { ...failure, id: 'previous', run_id: 'base' }])))
    const { user } = open('/failures/f')
    const section = (await screen.findByRole('heading', { name: 'Other failures from this request' })).closest('section')!
    const links = within(section).getAllByRole('link')
    expect(links.map(link => link.getAttribute('href'))).toEqual(['/failures/f3'])
    expect(within(section).getByText('status_code_conformance')).toBeVisible()
    server.use(
      http.get(endpoint('/failures/f3'), () => HttpResponse.json(sibling)),
      http.get(endpoint('/groups/g2'), () => HttpResponse.json({ ...group, id: 'g2' })),
    )
    await user.click(links[0])
    expect(await screen.findByText(/createBook|listBooks · Observation f3/)).toBeVisible()
  })

  test('the inspector shows nothing extra for a single failure', async () => {
    open('/failures/f')
    expect(await screen.findByRole('heading', { name: 'Original case' })).toBeVisible()
    expect(screen.queryByRole('heading', { name: 'Other failures from this request' })).toBeNull()
  })
})

describe('I-18 failure category filter', () => {
  const groupLinks = () => within(panel('Unique failure groups')).queryAllByRole('link').map(link => link.getAttribute('href'))
  // The first link of each row opens that failure; later ones point to failures of the same request.
  const failureLinks = () => within(panel('Failure observations in this run')).queryAllByRole('row').slice(1)
    .map(row => within(row).getAllByRole('link')[0].getAttribute('href'))
  const categories = () => panel('Failure categories')

  test('clicking a category filters groups and failures, and both resets work', async () => {
    const { user } = open('/runs/r')
    expect(await screen.findByRole('heading', { name: 'Failure categories' })).toBeVisible()
    await waitFor(() => expect(groupLinks()).toEqual(['/failures/groups/g', '/failures/groups/g2']))
    expect(failureLinks()).toEqual(['/failures/f', '/failures/f2', '/failures/f3'])
    const all = within(categories()).getByRole('button', { name: /All categories/ })
    expect(all).toHaveAttribute('aria-pressed', 'true')

    const status = within(categories()).getByRole('button', { name: /undocumented status/i })
    await user.click(status)
    expect(status).toHaveAttribute('aria-pressed', 'true')
    expect(all).toHaveAttribute('aria-pressed', 'false')
    expect(groupLinks()).toEqual(['/failures/groups/g2'])
    expect(failureLinks()).toEqual(['/failures/f3'])
    expect(screen.getByRole('status')).toHaveTextContent('Showing 1 failure group and 1 failure observation in undocumented status.')

    await user.click(screen.getByRole('button', { name: 'Show all categories' }))
    expect(groupLinks()).toEqual(['/failures/groups/g', '/failures/groups/g2'])
    expect(failureLinks()).toHaveLength(3)
    expect(all).toHaveFocus()
    expect(screen.queryByRole('button', { name: 'Show all categories' })).toBeNull()

    const schema = within(categories()).getByRole('button', { name: /response schema violation/i })
    await user.click(schema)
    expect(groupLinks()).toEqual(['/failures/groups/g'])
    expect(failureLinks()).toEqual(['/failures/f', '/failures/f2'])
    await user.click(schema)
    expect(schema).toHaveAttribute('aria-pressed', 'false')
    expect(groupLinks()).toHaveLength(2)
    await user.click(status)
    await user.click(all)
    expect(groupLinks()).toHaveLength(2)
  })

  test('the filter is read from the address, and an unknown category shows everything', async () => {
    const filtered = open('/runs/r?category=undocumented_status')
    expect(await screen.findByRole('heading', { name: 'Failure categories' })).toBeVisible()
    await waitFor(() => expect(groupLinks()).toEqual(['/failures/groups/g2']))
    filtered.unmount()
    open('/runs/r?category=timeout')
    expect(await screen.findByRole('heading', { name: 'Failure categories' })).toBeVisible()
    await waitFor(() => expect(groupLinks()).toEqual(['/failures/groups/g', '/failures/groups/g2']))
    expect(screen.queryByRole('button', { name: 'Show all categories' })).toBeNull()
  })

  test('failures of one request in the run are shown together', async () => {
    server.use(http.get(endpoint('/reports/r'), () => HttpResponse.json({
      ...report, failures: [failure, { ...failure, id: 'f2', original_case_id: 'second' }, sibling],
    })))
    open('/runs/r')
    expect(await screen.findByRole('heading', { name: 'Failure categories' })).toBeVisible()
    expect(failureLinks()).toEqual(['/failures/f', '/failures/f3', '/failures/f2'])
  })
})

describe('I-24 execution settings', () => {
  test('maximum concurrent runs has its own Execution section and saves on its own', async () => {
    const saved = vi.fn()
    let stored = { ...settings }
    server.use(
      http.get(endpoint('/settings'), () => HttpResponse.json(stored)),
      http.put(endpoint('/settings'), async ({ request }) => {
        const body = await request.json() as Data['Settings']
        saved(body)
        stored = { ...stored, ...body }
        return HttpResponse.json(stored)
      }),
    )
    const { user } = open('/settings')
    expect(await screen.findByRole('heading', { name: 'Execution' })).toBeVisible()
    expect(within(panel('Run retention')).queryByLabelText(/Maximum concurrent runs/)).toBeNull()
    const concurrency = within(panel('Execution')).getByLabelText(/Maximum concurrent runs/)
    await user.clear(concurrency)
    await user.type(concurrency, '2')
    await user.click(screen.getByRole('button', { name: 'Save execution settings' }))
    expect(await screen.findByText('Server reported a concurrency limit of 2.')).toBeVisible()
    expect(saved).toHaveBeenLastCalledWith({ retention_runs: 20, max_concurrent_runs: 2 })

    const retention = screen.getByLabelText(/Runs with full case history/)
    await user.clear(retention)
    await user.type(retention, '5')
    await user.click(screen.getByRole('button', { name: 'Save settings' }))
    expect(await screen.findByText('Server reported retention of 5 runs.')).toBeVisible()
    expect(saved).toHaveBeenLastCalledWith({ retention_runs: 5, max_concurrent_runs: 2 })
  })
})
