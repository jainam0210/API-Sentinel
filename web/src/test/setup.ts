import '@testing-library/jest-dom/vitest'
import { cleanup } from '@testing-library/react'
import { afterEach, beforeEach, beforeAll, afterAll, vi } from 'vitest'
import { http, HttpResponse } from 'msw'
import { setupServer } from 'msw/node'
import { setSessionToken } from '../api/client'
import { fixtureResponses } from './fixtures'

export const endpoint = (path: string) => window.location.origin + '/api/v1' + path
export const server = setupServer(
  ...Object.entries(fixtureResponses).map(([path, fixture]) => http.get(endpoint(path), () => HttpResponse.json(fixture))),
  http.post(endpoint('/runs/validate'), () => HttpResponse.json({ warnings: [] })),
  http.get(endpoint('/runs/r/events'), () => new HttpResponse('', { headers: { 'Content-Type': 'text/event-stream' } })),
)
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }))
afterEach(() => {
  cleanup()
  server.resetHandlers()
  setSessionToken('')
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})
afterAll(() => server.close())

if (!HTMLDialogElement.prototype.showModal) {
  HTMLDialogElement.prototype.showModal = function () { this.setAttribute('open', '') }
  HTMLDialogElement.prototype.close = function () { this.removeAttribute('open') }
}

beforeEach(() => vi.stubGlobal('ResizeObserver', class { observe() {} unobserve() {} disconnect() {} }))

// jsdom has none, and a download frees its URL a second later, after a test's own stub is gone.
URL.revokeObjectURL ??= () => {}

if (!Blob.prototype.text) {
  Blob.prototype.text = function () {
    return new Promise<string>((resolve, reject) => {
      const reader = new FileReader()
      reader.onload = () => resolve(String(reader.result))
      reader.onerror = () => reject(reader.error)
      reader.readAsText(this)
    })
  }
}
