import { expect } from '@playwright/test'
import type { Data } from '../src/api/client'
import { bookKey, screenshot, test } from './fixtures'
import { addTarget, configureRun, createProject, download, importBookstore, json, startRun } from './workflows'

test('compares real bookstore versions and exports the persisted compatibility report', async ({ page, bookstore }) => {
  const project = await createProject(page, 'Bookstore compatibility')
  const v1 = await importBookstore(page, 'v1')
  const v2 = await importBookstore(page, 'v2')
  const target = await addTarget(page, bookstore)

  await page.getByRole('link', { name: 'Spec Diff' }).click()
  await page.getByLabel('Project', { exact: true }).selectOption(project)
  await page.getByLabel('Specification', { exact: true }).selectOption(v1.spec_id)
  await page.getByLabel('Old version').selectOption(v1.id)
  await page.getByLabel('New version').selectOption(v2.id)
  const compared = page.waitForResponse(response => response.url().endsWith('/api/v1/diffs') && response.request().method() === 'POST')
  await page.getByRole('button', { name: 'Compare versions' }).click()
  const diff = await json<Data['SpecDiffReport']>(await compared)
  expect(diff).toMatchObject({ old_version_id: v1.id, new_version_id: v2.id, oasdiff_version: '1.46.0' })

  await expect(page.getByRole('heading', { name: 'Compatibility changes' })).toBeVisible()
  await page.reload()
  await expect(page.getByRole('button', { name: `${v1.id} → ${v2.id}` })).toBeVisible()
  const rows = page.getByRole('article')
  const pageSize = rows.filter({ has: page.getByRole('heading', { name: 'listBooks', exact: true }) })
    .filter({ has: page.getByText('breaking', { exact: true }) })
  await expect(pageSize.getByText('Request · client → server')).toBeVisible()
  await expect(pageSize.getByText('breaking', { exact: true })).toBeVisible()
  await expect(pageSize.locator('pre').nth(0)).toContainText('"maximum": 50')
  await expect(pageSize.locator('pre').nth(1)).toContainText('"maximum": 25')
  await expect(rows.filter({ has: page.getByRole('heading', { name: 'getCatalogueSummary', exact: true }) })).toContainText('non breaking')
  await screenshot(page, 'spec-diff')

  await page.goto('/runs/new?' + new URLSearchParams({ project, spec: v1.spec_id, version: v1.id, operation: 'health' }))
  await page.getByLabel('Target', { exact: true }).selectOption(target)
  await page.getByLabel('Seed').fill('42')
  const run = await startRun(page)
  await expect(page.getByText('completed', { exact: true })).toBeVisible({ timeout: 20000 })
  await page.getByRole('link', { name: 'View results' }).click()
  await page.getByRole('link', { name: 'Export report' }).click()
  const exported = JSON.parse(await download(page, 'JSON', `api-sentinel-${run.id}.json`))
  expect(exported.spec_diffs).toEqual([diff])
})

test('scripts in imported Markdown and captured bookstore responses stay inert', async ({ page, request, bookstore }) => {
  const script = '<script>window.dashboardCanary = 1</script>'
  const dialogs: string[] = []
  page.on('dialog', dialog => { dialogs.push(dialog.message()); void dialog.dismiss() })

  const book = await request.post(bookstore + '/books', {
    headers: { 'X-API-Key': bookKey },
    data: { title: script, author: 'Browser fixture', price_cents: 1200 },
  })
  expect(book.status()).toBe(201)
  const { id } = await json<{ id: number }>(book)
  await createProject(page, 'Bookstore text rendering')
  const target = await addTarget(page, bookstore)
  await page.getByRole('button', { name: 'Import spec' }).click()
  const form = page.getByRole('dialog')
  await form.getByLabel('Import source').selectOption('paste')
  await form.getByLabel('Specification name').fill('Text rendering')
  await form.getByLabel('Version label').fill('v1')
  await form.getByLabel('OpenAPI document').fill(JSON.stringify({
    openapi: '3.1.0', info: { title: 'Text rendering', version: '1' },
    paths: {
      [`/books/${id}`]: {
        get: {
          operationId: 'getFixtureBook',
          summary: 'Read the fixture book',
          description: `Read about **pagination**.\n\n${script}`,
          responses: {
            '200': {
              description: 'Book',
              content: { 'application/json': { schema: { type: 'object', required: ['fixture_only_field'] } } },
            },
          },
        },
      },
    },
  }))
  await form.getByRole('button', { name: 'Import version' }).click()
  await page.getByRole('link', { name: 'Explore', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Read the fixture book' })).toBeVisible()
  await expect(page.locator('.markdown strong')).toHaveText('pagination')
  await expect(page.locator('main script')).toHaveCount(0)
  expect(await page.evaluate(() => Reflect.get(window, 'dashboardCanary'))).toBeUndefined()

  await page.getByRole('link', { name: 'Configure run' }).click()
  await configureRun(page, target, { rate: 10, maxExamples: 1 })
  const run = await startRun(page)
  await expect(page.getByText('completed', { exact: true })).toBeVisible({ timeout: 20000 })
  const failures = await json<Data['Failure'][]>(await request.get(`/api/v1/runs/${run.id}/failures`))
  expect(failures).toHaveLength(1)
  await page.getByRole('link', { name: 'View results' }).click()
  await page.locator(`a[href="/failures/groups/${failures[0].group_id}"]`).click()
  await page.locator(`table a[href="/failures/${failures[0].id}"]`).click()
  const capture = page.locator('section').filter({ has: page.getByRole('heading', { name: 'Original case', exact: true }) })
  await expect(capture.getByText('HTTP 200', { exact: true })).toBeVisible()
  await expect(capture.locator('pre:visible').filter({ hasText: '"title"' })).toContainText(script)
  await expect(page.locator('main script')).toHaveCount(0)
  expect(await page.evaluate(() => Reflect.get(window, 'dashboardCanary'))).toBeUndefined()
  expect(dialogs).toEqual([])
  await screenshot(page, 'xss-inert-response')
})
