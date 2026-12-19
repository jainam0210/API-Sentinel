import { mkdir } from 'node:fs/promises'
import { resolve } from 'node:path'
import { expect, test, type Page } from '@playwright/test'
import { event, fixtureResponses, frame, hostile, minimized, operation, original } from '../src/test/fixtures'

async function mockDashboard(page: Page, override: Record<string, object> = {}) {
  await page.route('**/api/v1/**', async route => {
    const path = new URL(route.request().url()).pathname.slice('/api/v1'.length)
    const body = override[path] ?? fixtureResponses[path]
    if (body === undefined) return route.fulfill({ status: 404, json: { detail: 'No fixture available' } })
    await route.fulfill({ json: body })
  })
}

test('scripts in spec descriptions and response bodies render inert', async ({ page }) => {
  const dialogs: string[] = []
  page.on('dialog', dialog => { dialogs.push(dialog.message()); void dialog.dismiss() })
  await mockDashboard(page, {
    '/specs/s/versions/v/operations': [{ ...operation, description: `Read about **pagination**. [Unsafe](javascript:alert%281%29).\n\n${hostile}` }],
    '/runs/r/cases': [{ ...original, response: { ...original.response, body: hostile } }, minimized],
  })
  await page.goto('/explorer?project=p&spec=s&version=v')
  await expect(page.getByText('pagination', { exact: true })).toBeVisible()
  await expect(page.getByText('Unsafe')).not.toHaveAttribute('href')
  await expect(page.locator('main script')).toHaveCount(0)
  await page.goto('/failures/f')
  await expect(page.getByText(hostile, { exact: true })).toBeVisible()
  await expect(page.locator('main script')).toHaveCount(0)
  expect(await page.evaluate(() => Reflect.get(window, 'dashboardInjected'))).toBeUndefined()
  expect(dialogs).toEqual([])
})

const screens = [
  ['projects', '/projects', 'Projects', 'Import spec'],
  ['explorer', '/explorer?project=p&spec=s&version=v', 'API Explorer', 'List books'],
  ['test-runs', '/runs', 'Test Runs', 'Run history'],
  ['run-config', '/runs/new?project=p&spec=s&version=v&tag=Catalog', 'Run configuration', 'Budgets and limits'],
  ['live-run', '/runs/live/live', 'Live run', 'Failure observed'],
  ['results', '/runs/r', 'Run results', 'Latency by operation'],
  ['failures', '/failures', 'Failures', 'Failure observations'],
  ['failure-group', '/failures/groups/g', 'Failure group', 'Group history'],
  ['failure-inspector', '/failures/f', 'Failure inspector', 'Minimized case'],
  ['regressions', '/regressions?project=p&current=r&comparison=cmp', 'Regressions', 'Comparison results'],
  ['spec-diff', '/diffs?project=p&spec=s&diff=d', 'Spec Diff', 'Compatibility changes'],
  ['reports', '/reports?run=r', 'Reports', 'Export formats'],
  ['settings', '/settings', 'Settings', 'Data storage'],
] as const

for (const [name, path, title, ready] of screens) {
  test(`capture ${name}`, async ({ page }) => {
    test.skip(!process.env.API_SENTINEL_SCREENSHOTS, 'Screenshot capture is opt-in')
    await mockDashboard(page)
    if (name === 'live-run') {
      const content = frame(event(1, 'progress', { cases: 30, total_cases: 48, passed: 27,
        failures: 2, unique_groups: 1, operation_id: 'listBooks', phase: 'positive', elapsed_seconds: 38 }))
        + frame(event(2, 'failure', { message: 'The response omitted the documented total field.', failure_id: 'f' }))
      await page.addInitScript(sse => {
        const fetchRequest = window.fetch.bind(window)
        window.fetch = (input, init) => {
          if (input instanceof Request && new URL(input.url).pathname.endsWith('/runs/live/events')) {
            const stream = new ReadableStream({
              start(controller) { controller.enqueue(new TextEncoder().encode(sse)) },
            })
            return Promise.resolve(new Response(stream, { headers: { 'Content-Type': 'text/event-stream' } }))
          }
          return fetchRequest(input, init)
        }
      }, content)
    }
    await page.goto(path)
    await expect(page.getByRole('heading', { level: 1, name: title })).toBeVisible()
    await expect(page.getByText(ready, { exact: true }).first()).toBeVisible()
    if (name === 'run-config') {
      await page.getByLabel('Target', { exact: true }).selectOption('t')
      await page.getByRole('checkbox', { name: 'Stateful' }).check()
    }
    if (name === 'results') await expect(page.locator('.recharts-bar-rectangle').first()).toBeVisible()
    const directory = resolve('..', '.handoff', 'screens')
    await mkdir(directory, { recursive: true })
    await page.screenshot({ path: resolve(directory, `${name}.png`), fullPage: true, animations: 'disabled' })
  })
}
