import { expect, test } from '@playwright/test'

test('stock mock projects and keyboard navigation', async ({ page }) => {
  await page.goto('/')
  await expect(page.getByRole('link', { name: 'Bookstore' })).toBeVisible()
  const explorer = page.getByRole('link', { name: 'API Explorer' })
  await explorer.focus()
  await page.keyboard.press('Enter')
  await expect(page.getByRole('heading', { name: 'API Explorer', level: 1 })).toBeFocused()
  await page.getByLabel('Project', { exact: true }).selectOption('p')
  await expect(page.getByRole('heading', { name: 'List books' })).toBeVisible()
})

test('file import posts contents to the stock mock API', async ({ page }) => {
  await page.goto('/projects')
  await page.getByRole('button', { name: 'Import spec' }).click()
  const dialog = page.getByRole('dialog')
  const source = 'openapi: 3.1.0\ninfo: {title: Example, version: 1.0.0}\npaths: {}\n'
  await dialog.getByLabel('Specification name').fill('Uploaded catalog')
  await dialog.getByLabel('Version label').fill('v1')
  await dialog.getByLabel('OpenAPI file').setInputFiles({ name: 'catalog.yaml', mimeType: 'text/yaml', buffer: Buffer.from(source) })
  const posted = page.waitForRequest(request => request.method() === 'POST' && request.url().endsWith('/api/v1/specs/import'))
  await dialog.getByRole('button', { name: 'Import version' }).click()
  expect((await posted).postDataJSON()).toEqual({
    name: 'Uploaded catalog', project_id: 'p', label: 'v1', source_kind: 'file', source,
  })
  await expect(dialog).toHaveCount(0)
})
