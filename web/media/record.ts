// Records the README's GIF and screenshots against the demo bookstore. Run it with `make media`.
// It uses its own database and random ports, so stored runs are not shown or changed.
import { expect, type Page } from '@playwright/test'
import { test, uvicorn } from '../e2e/fixtures'
import { addTarget, createProject, importBookstore, startRun } from '../e2e/workflows'

const media = '../docs/media'
const pause = (page: Page, seconds: number) => page.waitForTimeout(seconds * 1000)

// The fixture's server inherits these. They are the demo's public values.
process.env.BOOK_BEARER = 'Bearer bookstore-demo-bearer'

async function configure(page: Page, target: string) {
  await page.getByLabel('Target', { exact: true }).selectOption(target)
  await pause(page, 0.6)
  await page.getByLabel('Exclude operation IDs').fill('reset')
  for (const name of ['Negative', 'Boundary', 'Stateful']) await page.getByLabel(name, { exact: true }).check()
  await pause(page, 0.6)
  await page.getByLabel('Examples per operation').fill('15')
  await page.getByLabel('Rate limit').fill('100')
  await page.getByLabel('Seed').fill('42')
  await page.getByLabel('Authentication type').selectOption('headers')
  await page.getByLabel('Header references')
    .fill('X-API-Key=env:BOOK_KEY\nAuthorization=env:BOOK_BEARER')
  await pause(page, 1)
}

async function finish(page: Page) {
  await expect(page.getByText('completed', { exact: true })).toBeVisible({ timeout: 120000 })
}

async function shot(page: Page, name: string) {
  await page.evaluate(() => window.scrollTo(0, 0))
  await page.screenshot({ path: `${media}/${name}.png`, animations: 'disabled' })
}

test('the main workflow', async ({ page, bookstore }) => {
  test.setTimeout(180000)
  await createProject(page, 'Bookstore')
  await importBookstore(page, 'v1')
  await pause(page, 0.8)
  const target = await addTarget(page, bookstore)
  await pause(page, 0.8)
  await page.getByRole('link', { name: 'Explore', exact: true }).click()
  await page.getByRole('button', { name: 'POST /books', exact: true }).click()
  await pause(page, 1.5)
  await page.getByRole('link', { name: 'Configure run' }).click()
  await configure(page, target)
  await startRun(page)
  await finish(page)
  await pause(page, 1.2)
  await page.getByRole('link', { name: 'View results' }).click()
  await pause(page, 2)
  const groups = page.getByRole('list', { name: 'Failure groups' })
  await groups.scrollIntoViewIfNeeded()
  await pause(page, 2)
  await groups.getByRole('link').first().click()
  await pause(page, 1.5)
  await page.locator('table a[href^="/failures/"]').first().click()
  await expect(page.getByRole('heading', { name: 'Failure inspector' })).toBeVisible()
  await pause(page, 1.5)
  await page.getByRole('button', { name: 'Replay case' }).click()
  const replayed = page.getByRole('heading', { name: 'Replay result' })
  await expect(replayed).toBeVisible()
  await replayed.scrollIntoViewIfNeeded()
  await pause(page, 2.5)
})

test('screenshots', async ({ page, bookstore }) => {
  test.setTimeout(240000)
  const correct = await uvicorn('demo.bookstore.app:app', { DEMO_VARIANT: 'correct', DEMO_MARKERS: 'off' })
  try {
    await createProject(page, 'Bookstore')
    await importBookstore(page, 'v1')
    const targets = [
      await addTarget(page, correct.origin, false, 'Correct bookstore'),
      await addTarget(page, bookstore, false, 'Defective bookstore'),
    ]
    await page.getByRole('link', { name: 'Explore', exact: true }).click()
    await page.getByRole('button', { name: 'POST /books', exact: true }).click()
    await page.getByRole('link', { name: 'Configure run' }).click()
    const configuration = page.url()
    for (const target of targets) {
      await page.goto(configuration)
      await configure(page, target)
      await startRun(page)
      await finish(page)
    }
    await page.getByRole('link', { name: 'View results' }).click()
    const results = page.url()
    await expect(page.getByRole('list', { name: 'Failure groups' })).toBeVisible()
    await shot(page, 'results-light')

    await page.getByRole('list', { name: 'Failure groups' }).getByRole('link').first().click()
    await page.locator('table a[href^="/failures/"]').first().click()
    await expect(page.getByRole('heading', { name: 'Original case' })).toBeVisible()
    await shot(page, 'failure-light')

    await page.goto(configuration.replace(/\/runs\/new/, '/explorer'))
    await page.getByRole('button', { name: 'Dark mode' }).click()
    await page.getByRole('button', { name: 'POST /books', exact: true }).click()
    await shot(page, 'explorer-dark')

    await page.goto(results)
    await page.getByRole('link', { name: 'Compare run' }).click()
    await page.getByRole('button', { name: 'Compare runs' }).click()
    await expect(page.locator('.compared-runs')).toBeVisible()
    await shot(page, 'regressions-dark')
  } finally {
    await correct.close()
  }
})
