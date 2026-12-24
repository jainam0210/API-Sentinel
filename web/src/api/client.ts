import createClient from 'openapi-fetch'
import { useQuery } from '@tanstack/react-query'
import type { components, paths } from './schema'

export type Data = components['schemas']

let sessionToken = ''
export function setSessionToken(value: string) {
  sessionToken = value.trim()
}

export function apiFetch(request: Request) {
  if (new URL(request.url).origin !== window.location.origin) throw new Error('API requests must use this origin.')
  if (sessionToken) request.headers.set('Authorization', `Bearer ${sessionToken}`)
  return fetch(request, { redirect: 'error' })
}

export const api = createClient<paths>({ baseUrl: window.location.origin, fetch: apiFetch })

/** One explained validation error: where it is and what to do. */
export type ErrorDetail = { loc: string[]; msg: string }

export class HttpError extends Error {
  constructor(public readonly status: number, message: string, public readonly details: ErrorDetail[] = []) {
    super(message)
    this.name = 'HttpError'
  }
}

export const isNotFound = (error: unknown) => error instanceof HttpError && error.status === 404

export const describeDetail = ({ loc, msg }: ErrorDetail) => `${loc.length ? loc.join('.') + ' · ' : ''}${msg}`

export function value<T>(result: { data?: T; error?: unknown; response: Response }): T {
  if (result.data !== undefined && result.response.ok) return result.data
  const detail = (result.error as { detail?: unknown } | undefined)?.detail
  const details: ErrorDetail[] = Array.isArray(detail)
    ? detail.flatMap(item => typeof item?.msg === 'string'
      ? [{ loc: Array.isArray(item.loc) ? item.loc.map(String) : [], msg: item.msg }] : [])
    : []
  const { status } = result.response
  throw new HttpError(status, details.map(describeDetail).join('\n') || `API request failed (HTTP ${status}).`, details)
}

export const runPath = (run: string) => ({ path: { run_id: run } })
export const specPath = (spec: string) => ({ path: { spec_id: spec } })
export const failurePath = (failure: string) => ({ path: { failure_id: failure } })
export const projectQuery = (project: string) => ({ query: { project_id: project || undefined } })

export function useProjects() {
  return useQuery({
    queryKey: ['projects'],
    queryFn: async ({ signal }) => value(await api.GET('/api/v1/projects', { signal })),
  })
}

export function useSpecs(project: string) {
  return useQuery({
    queryKey: ['specs', project],
    enabled: !!project,
    queryFn: async ({ signal }) => value(await api.GET('/api/v1/specs', { params: projectQuery(project), signal })),
  })
}

export function useVersions(spec: string) {
  return useQuery({
    queryKey: ['versions', spec],
    enabled: !!spec,
    queryFn: async ({ signal }) => value(await api.GET('/api/v1/specs/{spec_id}/versions', { params: specPath(spec), signal })),
  })
}

export function useTargets(project: string) {
  return useQuery({
    queryKey: ['targets', project],
    enabled: !!project,
    queryFn: async ({ signal }) => value(await api.GET('/api/v1/targets', { params: projectQuery(project), signal })),
  })
}

export function useRuns(project = '', enabled = true) {
  return useQuery({
    queryKey: ['runs', project], enabled,
    queryFn: async ({ signal }) => value(await api.GET('/api/v1/runs', { params: projectQuery(project), signal })),
  })
}

export function useGroups({ project, run }: { project?: string; run?: string }) {
  return useQuery({
    queryKey: ['groups', project ?? '', run ?? ''],
    queryFn: async ({ signal }) => value(await api.GET('/api/v1/groups', {
      params: { query: { project_id: project || undefined, run_id: run || undefined } }, signal,
    })),
  })
}

export function useRun(run: string) {
  return useQuery({
    queryKey: ['run', run],
    enabled: !!run,
    queryFn: async ({ signal }) => value(await api.GET('/api/v1/runs/{run_id}', { params: runPath(run), signal })),
  })
}

export function download(id: string, file: Data['Export']) {
  const extensions = { json: 'json', md: 'md', html: 'html', junit: 'xml', sarif: 'sarif', csv: 'csv', curl: 'sh', pytest: 'py' }
  const url = URL.createObjectURL(new Blob([file.content], { type: file.media_type }))
  const link = document.createElement('a')
  link.href = url
  link.download = `api-sentinel-${id}.${extensions[file.format]}`
  link.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}
