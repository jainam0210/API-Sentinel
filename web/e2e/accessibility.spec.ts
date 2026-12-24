import AxeBuilder from '@axe-core/playwright'
import { expect, type Page } from '@playwright/test'
import type { Data } from '../src/api/client'
import { screenshot, test } from './fixtures'
import { addTarget, configureRun, createProject, importBookstore, json, startRun } from './workflows'

// F-17: every view at desktop, tablet and phone widths.
const widths = [1440, 800, 375]

/** WCAG 2.1 A and AA violations, plus sideways page scrolling, as short findings. */
async function audit(page: Page, view: string) {
  const found: string[] = []
  for (const width of widths) {
    await page.setViewportSize({ width, height: 900 })
    // Charts redraw a moment after a resize. Judge the settled layout.
    const sideways = () => document.documentElement.scrollWidth - document.documentElement.clientWidth
    await page.waitForFunction(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth,
      undefined, { timeout: 3000 }).catch(() => {})
    const overflow = await page.evaluate(sideways)
    if (overflow > 0) found.push(`${view} @${width}: page scrolls ${overflow}px sideways`)
    const scan = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa']).analyze()
    for (const violation of scan.violations) {
      found.push(`${view} @${width}: ${violation.id} ${violation.nodes.slice(0, 3).map(node => node.target.join(' ')).join(' | ')}`)
    }
    await screenshot(page, `a11y-${view}-${width}`)
  }
  await page.setViewportSize({ width: 1440, height: 980 })
  return found
}

async function open(page: Page, path: string) {
  await page.goto(path)
  await expect(page.getByRole('heading', { level: 1 })).toBeVisible()
  await expect(page.getByText(/^Loading/)).toHaveCount(0)
}

const views = ['projects', 'explorer', 'runs', 'runs/new', 'failures', 'regressions', 'diffs', 'reports', 'settings']

test('empty views pass the accessibility and width checks', async ({ page }) => {
  test.setTimeout(120000)
  const found: string[] = []
  for (const view of views) {
    await open(page, '/' + view)
    found.push(...await audit(page, 'empty-' + view.replace('/', '-')))
  }
  expect(found).toEqual([])
})

test('views with real run data pass the accessibility and width checks', async ({ page, request, bookstore }) => {
  test.setTimeout(240000)
  const found: string[] = []
  const project = await createProject(page, 'A bookstore project with a deliberately long name to wrap')
  const v1 = await importBookstore(page, 'v1')
  const v2 = await importBookstore(page, 'v2')
  const target = await addTarget(page, bookstore)
  found.push(...await audit(page, 'projects'))
  await page.getByRole('button', { name: 'Add target' }).click()
  await expect(page.getByRole('dialog')).toBeVisible()
  found.push(...await audit(page, 'target-dialog'))
  await page.keyboard.press('Escape')

  await page.getByRole('link', { name: 'Explore', exact: true }).first().click()
  await page.getByRole('button', { name: 'GET /books', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'List books in ascending ID order' })).toBeVisible()
  found.push(...await audit(page, 'explorer'))

  await open(page, '/runs/new?' + new URLSearchParams({ project, spec: v1.spec_id, version: v1.id, operation: 'listBooks' }))
  await expect(page.getByLabel('Target', { exact: true }).locator('option')).not.toHaveCount(1)
  found.push(...await audit(page, 'run-config'))
  await configureRun(page, target, { rate: 50, maxExamples: 20, mixed: true })
  const run = await startRun(page)
  await expect(page.getByText('completed', { exact: true })).toBeVisible({ timeout: 60000 })
  found.push(...await audit(page, 'live-run'))

  await open(page, `/runs/${run.id}`)
  await expect(page.getByRole('heading', { name: 'Failure categories' })).toBeVisible()
  // Identifiers are random, so check the widest one could be: all wide letters, no break points.
  const groups = page.getByRole('list', { name: 'Failure groups' }).getByText(/· Group /)
  await expect(groups.first()).toBeVisible()
  await groups.evaluateAll(labels => labels.forEach(label => { label.textContent = 'Group ' + 'm'.repeat(73) }))
  found.push(...await audit(page, 'results'))

  const failures = await json<Data['Failure'][]>(await request.get(`/api/v1/runs/${run.id}/failures`))
  expect(failures.length).toBeGreaterThan(0)
  await open(page, '/failures')
  await expect(page.locator('table a[href^="/failures/"]').first()).toBeVisible()
  found.push(...await audit(page, 'failures'))
  await open(page, `/failures/groups/${failures[0].group_id}`)
  await expect(page.getByRole('heading', { name: 'Group history' })).toBeVisible()
  found.push(...await audit(page, 'failure-group'))
  await open(page, `/failures/${failures[0].id}`)
  await expect(page.getByRole('heading', { name: 'Original case' })).toBeVisible()
  found.push(...await audit(page, 'failure-inspector'))

  await open(page, '/diffs')
  await page.getByLabel('Project', { exact: true }).selectOption(project)
  await page.getByLabel('Specification', { exact: true }).selectOption(v1.spec_id)
  await page.getByLabel('Old version').selectOption(v1.id)
  await page.getByLabel('New version').selectOption(v2.id)
  await page.getByRole('button', { name: 'Compare versions' }).click()
  await expect(page.getByRole('heading', { name: 'Compatibility changes' })).toBeVisible({ timeout: 30000 })
  found.push(...await audit(page, 'spec-diff'))

  for (const view of ['runs', 'regressions', 'reports', 'settings']) {
    await open(page, `/${view}?project=${project}`)
    found.push(...await audit(page, view))
  }
  expect(found).toEqual([])
})

test('the keyboard reaches the content, the navigation and dialogs', async ({ page }) => {
  await open(page, '/projects')
  await page.keyboard.press('Tab')
  const skip = page.getByRole('link', { name: 'Skip to main content' })
  await expect(skip).toBeFocused()
  await expect(skip).toBeInViewport()
  await page.keyboard.press('Enter')
  await expect(page.locator('main')).toBeFocused()

  await open(page, '/projects') // Wait for the app, or the first Tab is lost.
  await page.keyboard.press('Tab')
  for (const name of ['Projects', 'API Explorer', 'Test Runs', 'Failures', 'Regressions', 'Spec Diff', 'Reports', 'Settings']) {
    await page.keyboard.press('Tab')
    await expect(page.getByRole('navigation', { name: 'Workspace' }).getByRole('link', { name })).toBeFocused()
  }

  const trigger = page.getByRole('button', { name: 'New project' })
  await trigger.focus()
  await page.keyboard.press('Enter')
  const dialog = page.getByRole('dialog')
  await expect(dialog).toBeVisible()
  // A modal dialog must keep focus: walk further than it has controls.
  for (let step = 0; step < 8; step++) {
    await page.keyboard.press('Tab')
    expect(await page.evaluate(() => document.activeElement === document.body || !!document.activeElement?.closest('dialog'))).toBe(true)
  }
  await page.keyboard.press('Escape')
  await expect(dialog).toHaveCount(0)
  await expect(trigger).toBeFocused()

  // Moving inside the app announces the new view by focusing its heading.
  await page.getByRole('link', { name: 'Test Runs' }).focus()
  await page.keyboard.press('Enter')
  await expect(page.getByRole('heading', { name: 'Test Runs', level: 1 })).toBeFocused()
})
