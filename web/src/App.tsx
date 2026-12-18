import { Navigate, NavLink, Route, Routes } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import type { components } from './api/schema'
import { Button } from './components/ui/button'

export const pages = [
  ['projects', 'Projects'], ['explorer', 'API Explorer'], ['runs', 'Test Runs'],
  ['failures', 'Failures'], ['regressions', 'Regressions'], ['diffs', 'Spec Diff'],
  ['reports', 'Reports'], ['settings', 'Settings'],
] as const

type Project = components['schemas']['Project']

function Projects() {
  const query = useQuery({
    queryKey: ['projects'],
    queryFn: async ({ signal }): Promise<Project[]> => {
      const response = await fetch('/api/v1/projects', { signal })
      if (!response.ok) throw Error('Could not load projects')
      return response.json()
    },
    retry: false,
  })
  if (query.isPending) return <p role="status">Loading projects…</p>
  if (query.isError) return <p role="alert">Could not load projects. <Button onClick={() => query.refetch()}>Retry</Button></p>
  if (!query.data.length) return <p>No projects yet.</p>
  return <ul>{query.data.map(project =>
    <li key={project.id} className="flex flex-wrap justify-between gap-3 border-b border-slate-200 py-4">
      <strong>{project.name}</strong>
      <time dateTime={project.created_at}>Created {project.created_at.slice(0, 10)}</time>
    </li>
  )}</ul>
}

export function App() {
  return <div className="min-h-screen bg-slate-50 text-slate-900 md:flex">
    <aside className="border-r border-slate-200 bg-white p-5 md:w-60">
      <div className="mb-7 flex items-center gap-3 font-bold">
        <svg aria-hidden="true" viewBox="0 0 32 36" width="28" fill="#0f766e">
          <path d="M16 0 31 6v11q0 11-15 19Q1 28 1 17V6Z"/>
          <path d="M5 17h6l3-7 4 14 3-7h6" fill="none" stroke="white" strokeWidth="2.5"/>
        </svg>
        API Sentinel
      </div>
      <nav aria-label="Workspace" className="grid grid-cols-2 gap-1 text-slate-600 md:grid-cols-1">
        {pages.map(([path, label]) => <Button key={path} asChild>
          <NavLink to={'/' + path}>{label}</NavLink>
        </Button>)}
      </nav>
    </aside>
    <main className="mx-auto w-full max-w-5xl p-6 md:p-12">
      <p className="mb-3 text-xs font-semibold uppercase tracking-widest text-teal-800">Local workspace · Mock data</p>
      <Routes>
        {pages.map(([path, label]) => <Route key={path} path={'/' + path} element={
          <section>
            <h1 className="mb-6 text-3xl font-semibold tracking-tight">{label}</h1>
            {path === 'projects' ? <Projects /> : <p className="text-slate-600">This view is pending implementation.</p>}
          </section>
        } />)}
        <Route path="*" element={<Navigate replace to="/projects" />} />
      </Routes>
    </main>
  </div>
}
