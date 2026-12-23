import { expect, type APIRequestContext } from '@playwright/test'
import { test } from './fixtures'

async function project(request: APIRequestContext, name: string) {
  const created = await request.post('/api/v1/projects', { data: { name } })
  expect(created.ok()).toBeTruthy()
  return (await created.json()).id as string
}

test('live projects and keyboard navigation', async ({ page, request }) => {
  const id = await project(request, 'Bookstore')
  const source = JSON.stringify({ openapi: '3.1.0', info: { title: 'Books', version: '1' },
    paths: { '/books': { get: { summary: 'List books', description: 'Read **catalog**', responses: { '200': { description: 'OK' } } } } } })
  const imported = await request.post('/api/v1/specs/import', { data: { project_id: id, name: 'Books', source_kind: 'paste', source, label: '1' } })
  expect(imported.ok()).toBeTruthy()
  await page.goto('/')
  await expect(page.getByRole('link', { name: 'Bookstore' })).toBeVisible()
  const explorer = page.getByRole('link', { name: 'API Explorer' })
  await explorer.focus()
  await page.keyboard.press('Enter')
  await expect(page.getByRole('heading', { name: 'API Explorer', level: 1 })).toBeFocused()
  await page.getByLabel('Project', { exact: true }).selectOption(id)
  await expect(page.getByRole('heading', { name: 'List books' })).toBeVisible()
  await expect(page.locator('.markdown strong')).toHaveText('catalog')
})

test('file import posts contents to the live API', async ({ page, request }) => {
  const id = await project(request, 'Upload')
  await page.goto('/projects?project=' + id)
  await page.getByRole('button', { name: 'Import spec' }).click()
  const dialog = page.getByRole('dialog')
  const source = 'openapi: 3.1.0\ninfo: {title: Example, version: 1.0.0}\npaths: {}\n'
  await dialog.getByLabel('Specification name').fill('Uploaded catalog')
  await dialog.getByLabel('Version label').fill('v1')
  await dialog.getByLabel('OpenAPI file').setInputFiles({ name: 'catalog.yaml', mimeType: 'text/yaml', buffer: Buffer.from(source) })
  const posted = page.waitForRequest(request => request.method() === 'POST' && request.url().endsWith('/api/v1/specs/import'))
  await dialog.getByRole('button', { name: 'Import version' }).click()
  expect((await posted).postDataJSON()).toEqual({
    name: 'Uploaded catalog', project_id: id, label: 'v1', source_kind: 'file', source,
  })
  await expect(dialog).toHaveCount(0)
})
