// Step 5 lane FE2 workflows: run names and URLs (I-06, I-07), defaults and warnings (I-10, I-14), server
// messages beside fields (I-12), declared keys (I-13), minimization reasons (I-15), described groups
// (I-17, I-19), cURL notes (I-20), pickers (I-21), evidence (I-22) and storage (I-23, I-25, I-32).
import AxeBuilder from '@axe-core/playwright'
import { expect, type Page } from '@playwright/test'
import type { Data } from '../src/api/client'
import { screenshot, test } from './fixtures'
import { addTarget, configureRun, createProject, importBookstore, json, startRun } from './workflows'

/** WCAG 2.1 A and AA violations and sideways scrolling, in both themes at desktop and phone widths. */
async function audit(page: Page, view: string) {
  const found: string[] = []
  const toggle = page.getByRole('button', { name: 'Dark mode' })
  for (const theme of ['light', 'dark']) {
    for (const width of [1440, 375]) {
      await page.setViewportSize({ width, height: 900 })
      await page.waitForFunction(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth,
        undefined, { timeout: 3000 }).catch(() => {})
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
      if (overflow > 0) found.push(`${view} ${theme} @${width}: page scrolls ${overflow}px sideways`)
      const scan = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa']).analyze()
      for (const violation of scan.violations) {
        found.push(`${view} ${theme} @${width}: ${violation.id} ${violation.nodes.slice(0, 3).map(node => node.target.join(' ')).join(' | ')}`)
      }
      await screenshot(page, `fe2-${view}-${theme}-${width}`)
    }
    await toggle.click()
  }
  await page.setViewportSize({ width: 1440, height: 980 })
  return found
}

async function open(page: Page, path: string) {
  await page.goto(path)
  await expect(page.getByRole('heading', { level: 1 })).toBeVisible()
  await expect(page.getByText(/^Loading/)).toHaveCount(0)
}

const section = (page: Page, name: string) =>
  page.locator('section').filter({ has: page.getByRole('heading', { name, exact: true }) })

test('the target form agrees with the server defaults and shows its refusals beside the field', async ({ page, request }) => {
  const project = await createProject(page, 'Target defaults')
  await page.getByRole('button', { name: 'Add target' }).click()
  const dialog = page.getByRole('dialog')
  const boxes = dialog.getByRole('group', { name: 'Allowed methods' }).getByRole('checkbox')
  for (const kind of ['local', 'test', 'staging', 'production']) {
    await dialog.getByLabel('Environment').selectOption(kind)
    const shown = await boxes.evaluateAll(all => all.filter(box => (box as HTMLInputElement).checked).map(box => (box as HTMLInputElement).value))
    const saved = await json<Data['SavedTarget']>(await request.post('/api/v1/targets', { data: {
      project_id: project, name: kind, base_url: 'http://127.0.0.1:9', env_kind: kind,
      authorized_by: 'Browser QA', authorized_at: '2026-01-01T00:00:00Z',
    } }))
    expect([...shown].sort(), kind).toEqual([...saved.allowed_methods].sort())
  }

  await dialog.getByLabel('Environment').selectOption('local')
  await dialog.getByLabel('Target name').fill('Refused')
  await dialog.getByLabel('Base URL').fill('http://127.0.0.1:8081/?debug=1')
  await dialog.getByLabel('Authorized by').fill('Browser QA')
  await dialog.getByLabel('I confirm').check()
  await dialog.getByRole('button', { name: 'Save target' }).click()
  const url = dialog.getByLabel('Base URL')
  await expect(url).toHaveAttribute('aria-invalid', 'true')
  await expect(url).toHaveAccessibleDescription(/Target URL cannot contain credentials, query or fragment/)
  await expect(url).toBeFocused()
  await url.fill('http://127.0.0.1:8081')
  await expect(url).not.toHaveAttribute('aria-invalid', 'true')
  await dialog.getByRole('button', { name: 'Save target' }).click()
  await expect(dialog).toHaveCount(0)
  await expect(page.getByText('http://127.0.0.1:8081', { exact: true })).toBeVisible()
})

test('labelled runs, warnings, described groups, evidence and per-project cleanup', async ({ page, request, bookstore }) => {
  test.setTimeout(240000)
  const found: string[] = []
  const project = await createProject(page, 'Step 5 API data')
  const version = await importBookstore(page, 'v1')
  const target = await addTarget(page, bookstore)
  const settings = await json<Data['StorageSettings']>(await request.get('/api/v1/settings'))
  await json(await request.put('/api/v1/settings', { data: { retention_runs: 1, max_concurrent_runs: settings.max_concurrent_runs } }))
  const configure = '/runs/new?' + new URLSearchParams({ project, spec: version.spec_id, version: version.id })

  // I-10, I-13, I-14: defaults and the check before starting.
  await open(page, configure)
  await page.getByLabel('Target', { exact: true }).selectOption(target)
  await expect(page.getByLabel('Rate limit (requests/s)')).toHaveValue('20')
  await page.getByLabel('Authentication type').selectOption('api_key')
  await expect(page.getByLabel('Key name')).toHaveValue('X-API-Key')
  await expect(page.getByLabel('Key location')).toHaveValue('header')
  await page.getByLabel('Key reference').fill('env:BOOK_KEY')
  const warnings = page.getByRole('list', { name: 'Run warnings' })
  await expect(warnings.getByText(/require Bearer auth, which is not configured/)).toBeVisible()
  await expect(warnings.getByText('getUser', { exact: true })).toBeVisible()
  await expect(warnings.getByText(/budget exceeds duration/i)).toHaveCount(0)
  await page.getByLabel('Rate limit (requests/s)').fill('2')
  await expect(warnings.getByText(/budget exceeds duration/i)).toBeVisible()
  found.push(...await audit(page, 'run-config-warnings'))

  // I-06, I-10: a labelled run starts with one click and keeps its warnings.
  await page.getByLabel('Include operation IDs').fill('createBook, listBooks, getUser')
  await configureRun(page, target, { rate: 50, maxExamples: 20, mixed: true })
  await page.getByLabel('Run label (optional)').fill('Before the fix')
  const checked = page.waitForResponse(response => response.url().endsWith('/api/v1/runs/validate'))
  const first = await startRun(page)
  await checked
  expect(first).toMatchObject({ label: 'Before the fix', base_url: bookstore, spec_label: 'v1' })
  await expect(page.getByText(`Before the fix · ${bookstore}`, { exact: true })).toBeVisible()
  await expect(warnings.getByText('1 operation requires Bearer auth, which is not configured')).toBeVisible()
  await expect(page.getByText('completed', { exact: true })).toBeVisible({ timeout: 90000 })

  await open(page, configure)
  await page.getByLabel('Include operation IDs').fill('createBook, listBooks, getUser')
  await configureRun(page, target, { rate: 50, maxExamples: 20, mixed: true })
  const second = await startRun(page)
  await expect(page.getByText('completed', { exact: true })).toBeVisible({ timeout: 90000 })

  await open(page, '/runs')
  const row = page.getByRole('row').filter({ has: page.getByRole('link', { name: 'Before the fix' }) })
  for (const text of [bookstore, 'positive, negative, boundary', 'v1']) await expect(row.getByText(text, { exact: true })).toBeVisible()
  found.push(...await audit(page, 'runs'))

  // I-17, I-19: groups of the second run, with both counts.
  const groups = await json<Data['FailureGroup'][]>(await request.get(`/api/v1/groups?run_id=${second.id}`))
  expect(groups.some(group => group.occurrences > group.occurrences_in_run!)).toBe(true)
  await open(page, `/runs/${second.id}`)
  await expect(warnings.getByText('getUser', { exact: true })).toBeVisible()
  const items = page.getByRole('list', { name: 'Failure groups' }).locator(':scope > li')
  await expect(items).toHaveCount(groups.length)
  const order = ['confirmed_contract_violation', 'potential_implementation_defect', 'spec_ambiguity', 'unsupported_validation', 'environment']
  const shownOrder = (await items.locator('a').evaluateAll(links => links.map(link => link.getAttribute('href')!.split('/').at(-1)!)))
    .map(id => groups.find(group => group.id === id)!)
  expect(shownOrder.map(group => order.indexOf(group.classification!))).toEqual(
    shownOrder.map(group => order.indexOf(group.classification!)).sort((a, b) => a - b))
  for (const group of groups) {
    const item = items.filter({ hasText: `Group ${group.id}` })
    await expect(item.getByRole('link')).toHaveText(`${group.method} ${group.path}`)
    await expect(item).toContainText(`${group.occurrences_in_run} in this run · ${group.occurrences} across the project`)
    await expect(item).toContainText(group.summary!)
  }
  found.push(...await audit(page, 'results-groups'))
  await open(page, `/failures?project=${project}`)
  await expect(page.getByRole('list', { name: 'Failure groups' }).locator(':scope > li').first()).toBeVisible()
  await expect(page.getByText(/in this run/)).toHaveCount(0)

  // I-15, I-20: the inspector.
  const failures = await json<Data['Failure'][]>(await request.get(`/api/v1/runs/${second.id}/failures`))
  const failure = failures.find(item => item.minimization !== 'succeeded') ?? failures[0]
  await open(page, `/failures/${failure.id}`)
  await expect(section(page, 'Minimization')).toContainText(failure.minimization_reason!)
  const pending = page.waitForEvent('download')
  await page.getByRole('button', { name: 'Export cURL' }).click()
  await pending
  await expect(page.getByRole('note')).toHaveText('Set API_SENTINEL_X_API_KEY to the value of env:BOOK_KEY before running.')
  await expect(page.locator('section').filter({ has: page.getByRole('heading', { name: 'Exported cURL' }) }).last().locator('pre')).toContainText('curl')
  found.push(...await audit(page, 'inspector-curl'))

  // I-21, I-22: pickers and evidence.
  await open(page, `/regressions?project=${project}&current=${second.id}`)
  const options = page.getByLabel('Current run').locator('option')
  await expect(options.nth(1)).toHaveAttribute('value', second.id)
  await expect(options.nth(2)).toHaveText(new RegExp(`^Before the fix · Local bookstore · ${bookstore} · positive, negative, boundary · \\d+ failures? · `))
  const responded = page.waitForResponse(response => response.url().endsWith('/api/v1/compare') && response.request().method() === 'POST')
  await page.getByRole('button', { name: 'Compare runs' }).click()
  const comparison = await json<Data['RegressionReport']>(await responded)
  const persistent = comparison.persistent.findIndex(item => item.baseline?.failure_id && item.current?.failure_id)
  expect(persistent).toBeGreaterThanOrEqual(0)
  const change = comparison.persistent[persistent]
  const result = page.locator('details').filter({ has: page.getByText(/^Persistent failures/) }).locator('.finding').nth(persistent)
  await expect(result.getByRole('row', { name: /^Status/ }).getByRole('cell')).toHaveText([String(change.baseline!.status), String(change.current!.status)])
  await expect(result.getByRole('link', { name: 'Open baseline failure' })).toHaveAttribute('href', `/failures/${change.baseline!.failure_id}`)
  await expect(result.getByRole('link', { name: 'Open current failure' })).toHaveAttribute('href', `/failures/${change.current!.failure_id}`)
  found.push(...await audit(page, 'comparison-evidence'))

  const replayed = await json<Data['RegressionReport']>(await request.post('/api/v1/compare', {
    data: { project_id: project, run_a: first.id, run_b: second.id, kind: 'replay' }, timeout: 90000,
  }))
  await open(page, `/regressions?project=${project}&comparison=${replayed.id}`)
  await expect(page.getByRole('cell', { name: 'replayed', exact: true }).first()).toBeVisible()

  // I-23, I-25, I-32: storage.
  await open(page, '/settings')
  await expect(section(page, 'Data storage').getByText(/\/sentinel\.db$/)).toBeVisible()
  await expect(section(page, 'Data storage').getByText(/^\d+(\.\d)? (B|KiB|MiB)$/)).toBeVisible()
  await page.getByRole('button', { name: 'Run garbage collection' }).click()
  await expect(page.getByText(/Retention is per project: the newest 1 finished run of/)).toBeVisible()
  const cleaned = page.getByRole('region', { name: 'Cleanup by project' }).getByRole('row', { name: /Step 5 API data/ })
  await expect(cleaned.getByRole('cell').first()).toHaveText('2')
  await expect(cleaned.getByRole('cell').nth(1)).toHaveText('1')
  found.push(...await audit(page, 'settings-cleanup'))
  expect(found).toEqual([])
})
