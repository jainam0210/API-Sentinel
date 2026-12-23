import { readFile } from 'node:fs/promises'
import { expect, type APIResponse, type Page } from '@playwright/test'
import type { Data } from '../src/api/client'

export async function json<T>(response: APIResponse | Awaited<ReturnType<Page['waitForResponse']>>): Promise<T> {
  expect(response.ok(), `${response.url()} returned HTTP ${response.status()}`).toBeTruthy()
  return response.json()
}

export async function createProject(page: Page, name: string) {
  await page.goto('/projects')
  await expect(page.getByText('No projects yet.', { exact: false })).toBeVisible()
  await page.getByRole('button', { name: 'New project' }).click()
  const dialog = page.getByRole('dialog')
  await dialog.getByLabel('Project name').fill(name)
  const saved = page.waitForResponse(response => response.url().endsWith('/api/v1/projects') && response.request().method() === 'POST')
  await dialog.getByRole('button', { name: 'Create project' }).click()
  const project = await json<Data['Project']>(await saved)
  await expect(page.getByRole('link', { name })).toHaveAttribute('aria-current', 'true')
  return project.id
}

export async function importBookstore(page: Page, label: 'v1' | 'v2') {
  await page.getByRole('button', { name: label === 'v1' ? 'Import spec' : 'Add version' }).click()
  const dialog = page.getByRole('dialog')
  if (label === 'v1') await dialog.getByLabel('Specification name').fill('Bookstore API')
  await dialog.getByLabel('Version label').fill(label)
  await dialog.getByLabel('OpenAPI file').setInputFiles(`../demo/specs/${label}.yaml`)
  const imported = page.waitForResponse(response => response.request().method() === 'POST' &&
    (label === 'v1' ? response.url().endsWith('/specs/import') : response.url().endsWith('/versions')))
  await dialog.getByRole('button', { name: 'Import version' }).click()
  const version = await json<Data['SpecVersion']>(await imported)
  await expect(page.getByRole('row').filter({ hasText: label }).getByRole('link', { name: 'Explore' })).toBeVisible()
  return version
}

export async function addTarget(page: Page, origin: string, production = false) {
  const name = production ? 'Production-labelled bookstore' : 'Local bookstore'
  await page.getByRole('button', { name: 'Add target' }).click()
  const dialog = page.getByRole('dialog')
  await dialog.getByLabel('Target name').fill(name)
  await dialog.getByLabel('Base URL').fill(origin)
  if (production) {
    await dialog.getByLabel('Environment').selectOption('production')
    await dialog.getByLabel('Allow private network addresses').check()
  }
  await dialog.getByLabel('Authorized by').fill('Browser QA')
  await dialog.getByLabel('I confirm').check()
  const saved = page.waitForResponse(response => response.url().endsWith('/api/v1/targets') && response.request().method() === 'POST')
  await dialog.getByRole('button', { name: 'Save target' }).click()
  const target = await json<Data['SavedTarget']>(await saved)
  await expect(dialog).toHaveCount(0)
  await expect(page.getByText(name, { exact: true })).toBeVisible()
  return target.id
}

export async function configureRun(page: Page, target: string, { rate, maxExamples, mixed = false }: {
  rate: number; maxExamples: number; mixed?: boolean
}) {
  await page.getByLabel('Target', { exact: true }).selectOption(target)
  await page.getByLabel('Authentication type').selectOption('api_key')
  await page.getByLabel('Key reference').fill('env:BOOK_KEY')
  await page.getByLabel('Key name').fill('X-API-Key')
  await page.getByLabel('Spec examples').uncheck()
  await page.getByLabel('Positive', { exact: true }).check()
  if (mixed) {
    await page.getByLabel('Negative', { exact: true }).check()
    await page.getByLabel('Boundary', { exact: true }).check()
  }
  await page.getByLabel('Examples per operation').fill(String(maxExamples))
  await page.getByLabel('Total requests').fill('150')
  await page.getByLabel('Rate limit').fill(String(rate))
  await page.getByLabel('Seed').fill('42')
}

export async function startRun(page: Page) {
  const saved = page.waitForResponse(response => response.url().endsWith('/api/v1/runs') && response.request().method() === 'POST')
  await page.getByRole('button', { name: 'Start run' }).click()
  const run = await json<Data['RunSummary']>(await saved)
  await expect(page).toHaveURL(new RegExp(`/runs/${run.id}/live$`))
  return run
}

export async function download(page: Page, label: string, expectedName: string) {
  const pending = page.waitForEvent('download')
  await page.getByRole('button', { name: label, exact: true }).click()
  const file = await pending
  expect(file.suggestedFilename()).toBe(expectedName)
  return readFile(await file.path(), 'utf8')
}
