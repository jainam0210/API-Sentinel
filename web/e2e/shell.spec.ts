import { expect, test } from '@playwright/test'
test('mock projects and navigation', async ({ page }) => {
  await page.goto('/')
  await expect(page.getByText('Bookstore')).toBeVisible()
  await page.getByRole('link', { name: 'API Explorer' }).click()
  await expect(page.getByRole('heading')).toHaveText('API Explorer')
})
