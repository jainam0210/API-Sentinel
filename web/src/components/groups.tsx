import { useId } from 'react'
import { Link } from 'react-router-dom'
import type { Data } from '../api/client'
import { Badge, Empty, stamp } from './dashboard'

type Group = Data['FailureGroup']

// Severity follows the classification: findings about the API come before open questions.
const severity: NonNullable<Group['classification']>[] = [
  'confirmed_contract_violation', 'potential_implementation_defect', 'spec_ambiguity', 'unsupported_validation', 'environment',
]
const rank = (group: Group) => {
  const index = group.classification ? severity.indexOf(group.classification) : -1
  return index < 0 ? severity.length : index
}

/** Most severe first, then the most often seen: in the run when one is shown, then in the project. */
export const bySeverity = (groups: readonly Group[]) => [...groups].sort((a, b) => rank(a) - rank(b)
  || (b.occurrences_in_run ?? 0) - (a.occurrences_in_run ?? 0) || b.occurrences - a.occurrences)

export const endpointOf = (item: { method?: string | null; path?: string | null; operation_id?: string | null }) =>
  item.method && item.path ? `${item.method} ${item.path}` : item.operation_id || 'Unknown operation'

export function GroupChips({ group }: { group: Group }) {
  return <>
    {group.category && <Badge value={group.category} />}
    {group.classification && <Badge value={group.classification} />}
    <Badge value={group.status} />
  </>
}

function GroupRow({ group }: { group: Group }) {
  const summary = useId()
  return <li className="row failure-group">
    <div className="line"><Link to={`/failures/groups/${encodeURIComponent(group.id)}`} aria-describedby={summary}>
      <code>{endpointOf(group)}</code></Link>
      <span className="occurrences">{group.occurrences_in_run != null && <><strong>{group.occurrences_in_run} in this run</strong> · </>}
        {group.occurrences} across the project</span></div>
    <p id={summary}>{group.summary ?? 'No summary recorded.'}</p>
    <div className="actions"><GroupChips group={group} /></div>
    <small>First seen {stamp(group.first_seen)} · Group {group.id}</small>
  </li>
}

export function FailureGroups({ groups }: { groups: readonly Group[] }) {
  return groups.length ? <>
    <p className="muted">Counts are failure observations. Most severe first, then most frequent.</p>
    <ul className="plain-list" aria-label="Failure groups">{bySeverity(groups).map(group => <GroupRow key={group.id} group={group} />)}</ul>
  </> : <Empty>No failure groups.</Empty>
}

/** What to put in each variable of an exported cURL command. Holds references, never values. */
export function PlaceholderNotes({ file }: { file: Data['Export'] }) {
  const notes = Object.entries(file.placeholders ?? {})
  if (!notes.length) return null
  return <div className="notice info" role="note"><ul className="plain-list">{notes.map(([variable, reference]) => {
    // The export says exactly what a variable holds, such as an encoded pair for Basic.
    const start = `# Set ${variable} to `
    const line = file.content.split('\n').find(item => item.startsWith(start) && item.endsWith(' before running'))
    const what = line?.slice(start.length, -' before running'.length) ?? `the value of ${reference}`
    return <li key={variable}>Set <code>{variable}</code> to {what} before running.</li>
  })}</ul></div>
}

