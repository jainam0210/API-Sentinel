// Step 5 lane FE1 workflows: theme (I-08), target defaults and hints (I-09, I-10), field
// help (I-11), credential validation (I-12, I-13), linked failures (I-16), category
// filter (I-18) and the Execution settings section (I-24).
import AxeBuilder from '@axe-core/playwright'
import { expect, type Page } from '@playwright/test'
import type { Data } from '../src/api/client'
import { screenshot, test } from './fixtures'
import { addTarget, configureRun, createProject, importBookstore, json, startRun } from './workflows'

/** WCAG 2.1 A and AA violations and sideways scrolling at desktop and phone widths. */
async function audit(page: Page, view: string) {
  const found: string[] = []
  for (const width of [1440, 375]) {
    await page.setViewportSize({ width, height: 900 })
    await page.waitForFunction(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth,
      undefined, { timeout: 3000 }).catch(() => {})
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
    if (overflow > 0) found.push(`${view} @${width}: page scrolls ${overflow}px sideways`)
    const scan = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa']).analyze()
    for (const violation of scan.violations) {
      found.push(`${view} @${width}: ${violation.id} ${violation.nodes.slice(0, 3).map(node => node.target.join(' ')).join(' | ')}`)
    }
  }
  await page.setViewportSize({ width: 1440, height: 980 })
  return found
}

async function open(page: Page, path: string) {
  await page.goto(path)
  await expect(page.getByRole('heading', { level: 1 })).toBeVisible()
  await expect(page.getByText(/^Loading/)).toHaveCount(0)
}

const toggle = (page: Page) => page.getByRole('button', { name: 'Dark mode' })
const theme = (page: Page) => page.locator('html').getAttribute('data-theme')

test('the theme follows the system, is remembered, and every empty view passes in dark mode', async ({ page }) => {
  test.setTimeout(120000)
  await page.emulateMedia({ colorScheme: 'dark' })
  await open(page, '/projects')
  expect(await theme(page)).toBe('dark')
  await expect(toggle(page)).toHaveAttribute('aria-pressed', 'true')
  await page.emulateMedia({ colorScheme: 'light' })
  await expect.poll(() => theme(page)).toBe('light')

  await toggle(page).click()
  expect(await theme(page)).toBe('dark')
  await page.emulateMedia({ colorScheme: 'light' })
  await page.reload()
  await expect(toggle(page)).toHaveAttribute('aria-pressed', 'true')
  expect(await theme(page)).toBe('dark')
  expect(await page.evaluate(() => getComputedStyle(document.body).backgroundColor)).not.toBe('rgb(243, 246, 246)')

  const found: string[] = []
  for (const view of ['projects', 'explorer', 'runs', 'runs/new', 'failures', 'regressions', 'diffs', 'reports', 'settings']) {
    await open(page, '/' + view)
    found.push(...await audit(page, 'dark-empty-' + view.replace('/', '-')))
  }
  expect(found).toEqual([])
})

/** The (i) button of the field labelled `label`, and its tooltip. */
function help(page: Page, label: string) {
  const button = page.getByRole('button', { name: `About ${label}`, exact: true })
  return { button, tip: page.getByRole('tooltip') }
}

test('field help, target defaults, credential checks, linked failures and the category filter', async ({ page, request, bookstore }) => {
  test.setTimeout(240000)
  const found: string[] = []
  const project = await createProject(page, 'Step 5 dashboard fixes')
  const version = await importBookstore(page, 'v1')

  // I-09, I-10, I-11 in the Add target dialog.
  await page.getByRole('button', { name: 'Add target' }).click()
  const dialog = page.getByRole('dialog')
  const methods = dialog.getByRole('group', { name: 'Allowed methods' })
  const checkedMethods = async () => (await methods.getByRole('checkbox').evaluateAll(boxes =>
    boxes.filter(box => (box as HTMLInputElement).checked).map(box => (box as HTMLInputElement).value)))
  expect(await checkedMethods()).toEqual(['GET', 'HEAD', 'OPTIONS', 'POST', 'PUT', 'PATCH', 'DELETE'])
  await dialog.getByLabel('Environment').selectOption('staging')
  expect(await checkedMethods()).toEqual(['GET', 'HEAD', 'OPTIONS'])
  await dialog.getByLabel('Environment').selectOption('test')
  expect(await checkedMethods()).toEqual(['GET', 'HEAD', 'OPTIONS', 'POST', 'PUT', 'PATCH', 'DELETE'])
  await dialog.getByLabel('Environment').selectOption('local')
  await expect(dialog.getByLabel('Authorized by')).toHaveAttribute('placeholder', 'Your name')
  await expect(dialog.getByText('Your name — the person who confirms you may test this API', { exact: true })).toBeVisible()

  const authorized = help(page, 'Authorized by')
  await authorized.button.hover()
  await expect(authorized.tip).toContainText('Your name — the person who confirms you may test this API')
  await expect(authorized.tip).toContainText('Default:')
  // The pointer may move onto the tooltip without closing it.
  await authorized.tip.hover()
  await expect(authorized.tip).toBeVisible()
  await page.mouse.move(0, 0)
  await expect(authorized.tip).toHaveCount(0)
  await dialog.getByLabel('Environment').focus()
  await page.keyboard.press('Tab')
  await expect(authorized.button).toBeFocused()
  await expect(authorized.tip).toBeVisible()
  await screenshot(page, 'fe1-light-target-dialog-help')
  found.push(...await audit(page, 'target-dialog-tooltip'))
  await page.keyboard.press('Escape')
  await expect(authorized.tip).toHaveCount(0)
  await expect(dialog).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(dialog).toHaveCount(0)
  const target = await addTarget(page, bookstore)

  // I-11, I-12 and I-13 in Run configuration.
  await open(page, '/runs/new?' + new URLSearchParams({ project, spec: version.spec_id, version: version.id }))
  await page.getByLabel('Target', { exact: true }).selectOption(target)
  await page.getByLabel('Authentication type').selectOption('api_key')
  const reference = page.getByLabel('Key reference')
  await reference.fill('BOOK_KEY')
  await reference.blur()
  await expect(page.getByText('Use env:VARIABLE or session:ID', { exact: true })).toBeVisible()
  await expect(reference).toHaveAttribute('aria-invalid', 'true')
  await reference.fill('env:BOOK_KEY')
  await expect(page.getByText('Use env:VARIABLE or session:ID', { exact: true })).toHaveCount(0)
  const keyName = page.getByLabel('Key name')
  await expect(keyName).toHaveAttribute('placeholder', 'X-API-Key')
  // The specification declares the name (I-13), so clear it to see the requirement.
  await expect(keyName).toHaveValue('X-API-Key')
  await keyName.clear()
  await page.getByRole('button', { name: 'Start run' }).click()
  await expect(page.getByText('Enter the key name, for example X-API-Key.', { exact: true })).toBeVisible()
  await expect(page).toHaveURL(/\/runs\/new\?/)
  const rate = help(page, 'Rate limit (requests/s)')
  await rate.button.focus()
  await expect(rate.tip).toContainText('Default: Local and Test: 20. Staging and Production: 2.')
  await screenshot(page, 'fe1-light-run-config-help')
  found.push(...await audit(page, 'run-config-tooltip'))
  await page.keyboard.press('Escape')

  await page.getByLabel('Include operation IDs').fill('createBook, listBooks')
  await configureRun(page, target, { rate: 50, maxExamples: 20, mixed: true })
  const run = await startRun(page)
  await expect(page.getByText('completed', { exact: true })).toBeVisible({ timeout: 90000 })

  // I-18: the category filter on the results page.
  const report = await json<Data['Report']>(await request.get(`/api/v1/reports/${run.id}`))
  const byCategory = new Map<string, Data['Failure'][]>()
  for (const failure of report.failures) byCategory.set(failure.category, [...byCategory.get(failure.category) ?? [], failure])
  expect(byCategory.size).toBeGreaterThan(1)
  const [category, chosen] = [...byCategory].sort((a, b) => a[1].length - b[1].length)[0]
  await open(page, `/runs/${run.id}`)
  const categories = page.getByRole('list', { name: 'Filter by failure category' })
  const groupLinks = page.locator('section').filter({ has: page.getByRole('heading', { name: 'Unique failure groups' }) })
    .getByRole('list', { name: 'Failure groups' }).getByRole('link')
  const observations = page.locator('section').filter({ has: page.getByRole('heading', { name: 'Failure observations in this run' }) })
    .locator('tbody tr')
  await expect(groupLinks).toHaveCount(report.groups.length)
  await expect(observations).toHaveCount(report.failures.length)
  await categories.getByRole('button', { name: new RegExp(category.replaceAll('_', ' '), 'i') }).click()
  await expect(page).toHaveURL(new RegExp(`category=${category}`))
  await expect(groupLinks).toHaveCount(new Set(chosen.map(failure => failure.group_id)).size)
  await expect(observations).toHaveCount(chosen.length)
  await screenshot(page, 'fe1-light-results-filtered')
  await page.reload()
  await expect(observations).toHaveCount(chosen.length)
  await page.getByRole('button', { name: 'Show all categories' }).click()
  await expect(observations).toHaveCount(report.failures.length)
  await expect(categories.getByRole('button', { name: /All categories/ })).toBeFocused()

  // I-16: failures of one request link to each other.
  const requests = new Map<string, Data['Failure'][]>()
  for (const failure of report.failures) requests.set(failure.original_case_id, [...requests.get(failure.original_case_id) ?? [], failure])
  const shared = [...requests.values()].find(items => items.length > 1)
  expect(shared, 'the defective bookstore returns a request with two failures').toBeTruthy()
  const [first, second] = shared!
  await expect(observations.filter({ has: page.locator(`a[href="/failures/${first.id}"]`) }).first()).toContainText('Same request as')
  await open(page, `/failures/${first.id}`)
  const others = page.locator('section').filter({ has: page.getByRole('heading', { name: 'Other failures from this request' }) })
  await expect(others.locator(`a[href="/failures/${second.id}"]`)).toBeVisible()

  // Dark mode with real data.
  await toggle(page).click()
  found.push(...await audit(page, 'dark-failure-inspector'))
  await screenshot(page, 'fe1-dark-failure-inspector')
  await open(page, `/runs/${run.id}?category=${category}`)
  found.push(...await audit(page, 'dark-results-filtered'))
  await screenshot(page, 'fe1-dark-results-filtered')
  await open(page, '/runs/new?' + new URLSearchParams({ project, spec: version.spec_id, version: version.id }))
  await page.getByLabel('Target', { exact: true }).selectOption(target)
  await page.getByLabel('Authentication type').selectOption('api_key')
  await page.getByLabel('Key reference').fill('BOOK_KEY')
  await page.getByLabel('Key reference').blur()
  await help(page, 'Key reference').button.hover()
  found.push(...await audit(page, 'dark-run-config'))
  await screenshot(page, 'fe1-dark-run-config-help')
  await open(page, `/projects?project=${project}`)
  found.push(...await audit(page, 'dark-projects'))
  await screenshot(page, 'fe1-dark-projects')

  // I-24: Execution has its own section and save.
  await open(page, '/settings')
  const execution = page.locator('section').filter({ has: page.getByRole('heading', { name: 'Execution', exact: true }) })
  await execution.getByLabel('Maximum concurrent runs').fill('2')
  await execution.getByRole('button', { name: 'Save execution settings' }).click()
  await expect(execution.getByRole('status')).toHaveText('Server reported a concurrency limit of 2.')
  const retention = page.locator('section').filter({ has: page.getByRole('heading', { name: 'Run retention', exact: true }) })
  await expect(retention.getByLabel('Maximum concurrent runs')).toHaveCount(0)
  found.push(...await audit(page, 'dark-settings'))
  await screenshot(page, 'fe1-dark-settings')
  await toggle(page).click()
  await screenshot(page, 'fe1-light-settings')
  await open(page, `/projects?project=${project}`)
  await screenshot(page, 'fe1-light-projects')
  await open(page, `/runs/${run.id}`)
  await screenshot(page, 'fe1-light-results')
  expect(found).toEqual([])
})
