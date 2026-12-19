import { useProjects, useSpecs, useVersions } from '../api/client'
import { Empty, Field, QueryState } from './dashboard'

export function ProjectSelect({ id, change }: { id: string; change: (id: string) => void }) {
  const projects = useProjects()
  return <QueryState query={projects} loading="projects">
    {projects.data?.length ? <Field label="Project"><select value={id} onChange={event => change(event.target.value)}>
      <option value="">Choose a project</option>
      {projects.data.map(project => <option key={project.id} value={project.id}>{project.name}</option>)}
    </select></Field> : <Empty>Create a project to get started.</Empty>}
  </QueryState>
}

export function SpecSelect({ project, id, change }: { project: string; id: string; change: (id: string) => void }) {
  const specs = useSpecs(project)
  if (!project) return null
  return <QueryState query={specs} loading="specifications">
    {specs.data?.length ? <Field label="Specification"><select value={id} onChange={event => change(event.target.value)}>
      <option value="">Choose a specification</option>
      {specs.data.map(spec => <option key={spec.id} value={spec.id}>{spec.name}</option>)}
    </select></Field> : <Empty>Import a specification for this project.</Empty>}
  </QueryState>
}

export function VersionSelect({ spec, id, change }: { spec: string; id: string; change: (id: string) => void }) {
  const versions = useVersions(spec)
  if (!spec) return null
  return <QueryState query={versions} loading="versions">
    {versions.data?.length ? <Field label="Version"><select value={id} onChange={event => change(event.target.value)}>
      <option value="">Choose a version</option>
      {versions.data.map(version => <option key={version.id} value={version.id}>{version.label}</option>)}
    </select></Field> : <Empty>Import a version to continue.</Empty>}
  </QueryState>
}

export function explorerLink(projectId: string, versionId: string, operationId: string) {
  return '/explorer?' + new URLSearchParams({ project: projectId, version: versionId, operation: operationId })
}
