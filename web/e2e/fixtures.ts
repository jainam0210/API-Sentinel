import { spawn } from 'node:child_process'
import { mkdtemp, mkdir, rm } from 'node:fs/promises'
import { createServer as createHttpServer } from 'node:http'
import { tmpdir } from 'node:os'
import { join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { test as base, type Page } from '@playwright/test'
import { createServer } from 'vite'

const webRoot = fileURLToPath(new URL('..', import.meta.url))
const root = resolve(webRoot, '..')
export const bookKey = 'bookstore-demo-key'

export async function uvicorn(app: string, env: NodeJS.ProcessEnv) {
  const child = spawn(join(root, '.venv/bin/python'), [
    '-m', 'uvicorn', app, '--host', '127.0.0.1', '--port', '0', '--no-access-log',
  ], { cwd: root, env: { ...process.env, ...env }, stdio: ['ignore', 'ignore', 'pipe'] })
  let logs = ''
  const stopped = new Promise<void>(resolve => child.once('close', () => resolve()))
  async function close() {
    child.kill()
    const deadline = setTimeout(() => child.kill('SIGKILL'), 10000)
    try { await stopped } finally { clearTimeout(deadline) }
  }
  let startupDeadline: ReturnType<typeof setTimeout> | undefined
  try {
    const origin = await new Promise<string>((resolve, reject) => {
      startupDeadline = setTimeout(() => reject(new Error(`${app} did not start:\n${logs}`)), 20000)
      child.once('error', reject)
      void stopped.then(() => reject(new Error(`${app} exited:\n${logs}`)))
      child.stderr.setEncoding('utf8').on('data', (chunk: string) => {
        logs = (logs + chunk).slice(-12000)
        const address = logs.match(/Uvicorn running on (http:\/\/127\.0\.0\.1:\d+)/)?.[1]
        if (address) resolve(address)
      })
    })
    return { origin, close }
  } catch (error) {
    await close()
    throw error
  } finally {
    clearTimeout(startupDeadline)
  }
}

export const test = base.extend<{ bookstore: string }>({
  baseURL: async ({}, use) => {
    const directory = await mkdtemp(join(tmpdir(), 'sentinel-browser-'))
    try {
      const api = await uvicorn('api_sentinel.server.app:app', {
        API_SENTINEL_DB: join(directory, 'sentinel.db'),
        API_SENTINEL_TOKEN: '',
        BOOK_KEY: bookKey,
      })
      try {
        const web = await createServer({
          root: webRoot,
          cacheDir: join(directory, 'vite'),
          server: { middlewareMode: true, proxy: { '/api': { target: api.origin, changeOrigin: false } }, hmr: false, ws: false },
        })
        const http = createHttpServer(web.middlewares)
        try {
          await new Promise<void>((resolve, reject) => {
            http.once('error', reject).listen(0, '127.0.0.1', resolve)
          })
          const address = http.address()
          if (!address || typeof address === 'string') throw new Error('Vite did not bind to a loopback port')
          await use(`http://127.0.0.1:${address.port}`)
        } finally {
          await new Promise<void>(resolve => {
            http.close(() => resolve())
            http.closeAllConnections()
          })
          await web.close()
        }
      } finally {
        await api.close()
      }
    } finally {
      await rm(directory, { recursive: true, force: true })
    }
  },
  bookstore: async ({}, use) => {
    const demo = await uvicorn('demo.bookstore.app:app', { DEMO_VARIANT: 'defective', DEMO_MARKERS: 'off' })
    try { await use(demo.origin) } finally { await demo.close() }
  },
})

export async function screenshot(page: Page, name: string) {
  if (!process.env.API_SENTINEL_SCREENSHOTS) return
  const directory = join(root, '.handoff/screens')
  await mkdir(directory, { recursive: true })
  await page.screenshot({ path: join(directory, `${name}.png`), fullPage: true, animations: 'disabled' })
}
