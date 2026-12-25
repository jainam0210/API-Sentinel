import { defineConfig } from '@playwright/test'

// `make media` only. `make e2e` reads playwright.config.ts, which does not look here.
const size = { width: 1280, height: 800 }

export default defineConfig({
  testDir: './media',
  testMatch: 'record.ts',
  outputDir: './test-results/media',
  use: { viewport: size, video: { mode: 'on', size }, colorScheme: 'light' },
})
