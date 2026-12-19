import { lazy, Suspense } from 'react'
import { Activity, FileChartColumn, FolderClosed, GitCompareArrows, Layers3, ListTree, Settings2, ShieldCheck, TriangleAlert } from 'lucide-react'
import { Navigate, NavLink, Route, Routes } from 'react-router-dom'
import { Regressions, SpecDiff } from './views/Comparisons'
import { FailureGroup, FailureInspector, Failures } from './views/Failures'
import { LiveRun } from './views/LiveRun'
import { Projects } from './views/Projects'
import { Reports } from './views/Reports'
import { RunConfig } from './views/RunConfig'
import { Runs } from './views/Runs'
import { Settings } from './views/Settings'

const Explorer = lazy(() => import('./views/Explorer').then(module => ({ default: module.Explorer })))
const Results = lazy(() => import('./views/Results').then(module => ({ default: module.Results })))

const pages = [
  ['projects', 'Projects', FolderClosed], ['explorer', 'API Explorer', ListTree], ['runs', 'Test Runs', Activity],
  ['failures', 'Failures', TriangleAlert], ['regressions', 'Regressions', GitCompareArrows], ['diffs', 'Spec Diff', Layers3],
  ['reports', 'Reports', FileChartColumn], ['settings', 'Settings', Settings2],
] as const

export function App() {
  return <div className="app">
    <a href="#main" className="skip-link">Skip to main content</a>
    <aside className="sidebar">
      <div className="brand"><span className="brand-icon"><ShieldCheck aria-hidden="true" size={22} /></span>
        <span>API Sentinel<small>API reliability workspace</small></span></div>
      <nav aria-label="Workspace">
        {pages.map(([path, label, Icon]) => <NavLink key={path} to={'/' + path}><Icon aria-hidden="true" size={18} /> {label}</NavLink>)}
      </nav>
    </aside>
    <main id="main" className="main" tabIndex={-1}>
      <div className="workspace">
        <Suspense fallback={<p className="empty" role="status">Loading view…</p>}>
          <Routes>
            <Route path="/projects" element={<Projects />} />
            <Route path="/explorer" element={<Explorer />} />
            <Route path="/runs" element={<Runs />} />
            <Route path="/runs/new" element={<RunConfig />} />
            <Route path="/runs/:runId/live" element={<LiveRun />} />
            <Route path="/runs/:runId" element={<Results />} />
            <Route path="/failures" element={<Failures />} />
            <Route path="/failures/groups/:groupId" element={<FailureGroup />} />
            <Route path="/failures/:failureId" element={<FailureInspector />} />
            <Route path="/regressions" element={<Regressions />} />
            <Route path="/diffs" element={<SpecDiff />} />
            <Route path="/reports" element={<Reports />} />
            <Route path="/settings" element={<Settings />} />
            <Route path="*" element={<Navigate replace to="/projects" />} />
          </Routes>
        </Suspense>
      </div>
    </main>
  </div>
}
