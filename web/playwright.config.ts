import { defineConfig } from '@playwright/test'

export default defineConfig({
  testDir: './e2e',
  use: { viewport: { width: 1440, height: 980 }, reducedMotion: 'reduce' },
})
