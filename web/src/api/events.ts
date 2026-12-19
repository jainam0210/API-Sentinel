import { apiFetch } from './client'
import type { Data } from './client'

const eventTypes = ['run_started', 'phase_started', 'case_done', 'failure', 'progress', 'phase_done',
  'run_done', 'run_cancelled', 'run_error'] satisfies Data['Event']['type'][]

function decode(frame: string, runId: string): Data['Event'] | undefined {
  const data = frame.split(/\r\n|\r|\n/).filter(line => line.startsWith('data:'))
    .map(line => line.slice(5).replace(/^ /, '')).join('\n')
  if (!data) return undefined
  const event: Data['Event'] = JSON.parse(data)
  if (!event || event.run_id !== runId || !Number.isSafeInteger(event.seq) || event.seq < 1
    || !eventTypes.includes(event.type) || !event.payload || typeof event.payload !== 'object'
    || typeof event.ts !== 'string') throw new Error('The server sent an invalid run event.')
  return event
}

export async function* readEvents(runId: string, sequence: number, signal: AbortSignal) {
  const endpoint = new URL(`/api/v1/runs/${encodeURIComponent(runId)}/events`, window.location.origin)
  const headers = new Headers({ Accept: 'text/event-stream' })
  if (sequence) headers.set('Last-Event-ID', String(sequence))
  const response = await apiFetch(new Request(endpoint, { headers, signal, cache: 'no-store' }))
  if (!response.ok || !response.body || !response.headers.get('content-type')?.startsWith('text/event-stream')) {
    throw new Error(`Could not open the event stream (HTTP ${response.status}).`)
  }
  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  try {
    for (;;) {
      const { done, value } = await reader.read()
      if (done) return
      buffer += decoder.decode(value, { stream: true })
      let boundary = /(?:\r\n|\r(?!\n)|\n){2}/.exec(buffer)
      while (boundary) {
        const frame = buffer.slice(0, boundary.index)
        buffer = buffer.slice(boundary.index + boundary[0].length)
        const event = decode(frame, runId)
        if (event && event.seq > sequence) {
          sequence = event.seq
          yield event
        }
        boundary = /(?:\r\n|\r(?!\n)|\n){2}/.exec(buffer)
      }
    }
  } finally {
    try { await reader.cancel() } catch { /* The fetch may already be aborted. */ }
    reader.releaseLock()
  }
}

export const terminalStatus = {
  run_done: 'completed', run_cancelled: 'cancelled', run_error: 'error',
} as const

export function isTerminal(event: Data['Event']): event is Data['Event'] & { type: keyof typeof terminalStatus } {
  return Object.hasOwn(terminalStatus, event.type)
}
