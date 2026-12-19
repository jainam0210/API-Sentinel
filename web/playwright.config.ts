import { mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { createServer } from 'node:net'
import { defineConfig } from '@playwright/test'

function freePort() {
  return new Promise<string>((resolve, reject) => {
    const server = createServer().once('error', reject).listen(0, '127.0.0.1', () => {
      const address = server.address()
      if (!address || typeof address === 'string') {
        server.close()
        reject(new Error('Could not allocate a loopback port'))
        return
      }
      server.close(error => error ? reject(error) : resolve(String(address.port)))
    })
  })
}

const apiPort = process.env.PLAYWRIGHT_SENTINEL_API_PORT ?? await freePort()
const webPort = process.env.PLAYWRIGHT_SENTINEL_WEB_PORT ?? await freePort()
process.env.PLAYWRIGHT_SENTINEL_API_PORT = apiPort
process.env.PLAYWRIGHT_SENTINEL_WEB_PORT = webPort

const database = process.env.PLAYWRIGHT_SENTINEL_DB ?? join(mkdtempSync(join(tmpdir(), 'sentinel-e2e-')), 'test.db')
process.env.PLAYWRIGHT_SENTINEL_DB = database
const demoPort = process.env.PLAYWRIGHT_BOOKSTORE_PORT ?? await freePort()
process.env.PLAYWRIGHT_BOOKSTORE_PORT = demoPort
const apiURL = `http://127.0.0.1:${apiPort}`
const webURL = `http://127.0.0.1:${webPort}`

export default defineConfig({
  testDir: './e2e',
  use: { baseURL: webURL, viewport: { width: 1440, height: 980 }, reducedMotion: 'reduce' },
  webServer: [
    { command: `cd .. && .venv/bin/uvicorn demo.bookstore.app:app --port ${demoPort} --no-access-log`, url: `http://127.0.0.1:${demoPort}/health`, env: { DEMO_VARIANT: "defective" } },
    { command: `cd .. && .venv/bin/uvicorn api_sentinel.server.app:app --port ${apiPort}`, url: apiURL + '/api/v1/projects', env: { API_SENTINEL_DB: database, BOOK_KEY: 'bookstore-demo-key' } },
    { command: `pnpm dev --port ${webPort} --strictPort`, url: webURL, env: { API_SENTINEL_PROXY: apiURL } },
  ],
})
