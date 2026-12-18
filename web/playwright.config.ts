import { defineConfig } from '@playwright/test'
export default defineConfig({
  testDir: './e2e',
  use: { baseURL: 'http://127.0.0.1:5173' },
  webServer: [
    { command: 'cd .. && .venv/bin/uvicorn api_sentinel.server.app:app --port 8765', url: 'http://127.0.0.1:8765/api/v1/projects' },
    { command: 'pnpm dev --strictPort', url: 'http://127.0.0.1:5173' },
  ],
})
