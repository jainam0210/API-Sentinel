import { cloneElement, useEffect, useId, useRef } from 'react'
import type { FormEvent, ReactElement, ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { ArrowLeft, CircleAlert, Inbox } from 'lucide-react'
import { isNotFound } from '../api/client'
import { Button } from './ui/button'

export const coverageLabel = 'API specification coverage — not source code coverage'
export const methods = ['GET', 'HEAD', 'OPTIONS', 'POST', 'PUT', 'PATCH', 'DELETE', 'TRACE'] as const
export const readOnlyMethods = methods.slice(0, 3)
export const words = (value: string) => value.replaceAll('_', ' ')
export const list = (values: readonly (string | number)[]) => values.join(', ') || 'None'
export const stamp = (date?: string | null) => date ? new Date(date).toLocaleString() : '—'

export function Page({ title, description, actions, back }: {
  title: string; description?: string; actions?: ReactNode; back?: { to: string; text: string }
}) {
  const heading = useRef<HTMLHeadingElement>(null)
  useEffect(() => {
    document.title = `${title} · API Sentinel`
    // Announce in-app navigation. On the first page load focus stays at the top, so the
    // skip link and the navigation come first. The router numbers its history entries.
    if (window.history.state?.idx) heading.current?.focus()
  }, [title])
  return <header className="page-header">
    {back && <Link className="back-link" to={back.to}><ArrowLeft size={15} /> {back.text}</Link>}
    <div className="page-title">
      <div><h1 ref={heading} tabIndex={-1}>{title}</h1>{description && <p>{description}</p>}</div>
      {actions && <div className="actions">{actions}</div>}
    </div>
  </header>
}

export function Panel({ title, action, children, className = '' }: {
  title: string; action?: ReactNode; children: ReactNode; className?: string
}) {
  return <section className={`panel ${className}`}>
    <header className="panel-header"><h2>{title}</h2>{action}</header>
    <div className="panel-body">{children}</div>
  </section>
}

export function Empty({ children }: { children: ReactNode }) {
  return <p className="empty"><Inbox aria-hidden="true" size={18} />{children}</p>
}

export function ErrorText({ error }: { error: unknown }) {
  if (!error) return null
  return <p className="notice danger" role="alert"><CircleAlert aria-hidden="true" size={18} />
    <span>{error instanceof Error ? error.message : 'Something went wrong. Try again.'}</span>
  </p>
}

export function QueryState({ query, loading, missing, children }: {
  query: { isPending: boolean; isError: boolean; error: unknown; refetch: () => unknown }
  loading: string; missing?: { message: string; to: string; label: string }; children: ReactNode
}) {
  if (query.isPending) return <p className="empty" role="status">Loading {loading}…</p>
  if (query.isError && isNotFound(query.error)) return <div role="status">
    <Empty>{missing?.message ?? 'Requested resource not found.'}</Empty>
    <Link to={missing?.to ?? '/projects'}>{missing?.label ?? 'Back to projects'}</Link>
  </div>
  if (query.isError) return <div><ErrorText error={query.error} />
    <Button onClick={() => query.refetch()}>Retry</Button></div>
  return children
}

export function Badge({ value, tone }: { value: string; tone?: 'good' | 'warn' | 'danger' | 'neutral' | 'info' }) {
  const defaultTone = ['completed', 'deterministic', 'resolved', 'succeeded', 'non_breaking', 'local', 'GET', 'HEAD', 'OPTIONS'].includes(value) ? 'good'
    : ['error', 'breaking', 'confirmed_contract_violation', 'production', 'DELETE'].includes(value) ? 'danger'
    : ['flaky', 'potentially_breaking', 'cancelled', 'interrupted', 'staging', 'not_reproduced', 'not_attempted'].includes(value) ? 'warn'
    : ['running', 'queued', 'test', 'POST', 'PUT', 'PATCH'].includes(value) ? 'info' : 'neutral'
  return <span className={`badge ${tone ?? defaultTone}`}>{words(value)}</span>
}

export function Field({ label, children, hint }: {
  label: string; children: ReactElement<{ id: string; 'aria-describedby'?: string }>; hint?: string
}) {
  const id = useId()
  return <div className="field">
    <label htmlFor={id}>{label}</label>
    {cloneElement(children, { id, 'aria-describedby': hint ? `${id}-hint` : undefined })}
    {hint && <small id={`${id}-hint`}>{hint}</small>}
  </div>
}

export function Table({ headings, children, label }: { headings: string[]; children: ReactNode; label?: string }) {
  return <div className="table-scroll" tabIndex={0} role="region" aria-label={label ?? headings.join(', ')}>
    <table><thead><tr>{headings.map(head => <th key={head} scope="col">{head}</th>)}</tr></thead>
      <tbody>{children}</tbody></table>
  </div>
}

export function Metrics({ items }: { items: [string, ReactNode][] }) {
  return <dl className="metrics">{items.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>
}

export function Dialog({ title, close, children }: { title: string; close: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null)
  const id = useId()
  useEffect(() => {
    const dialog = ref.current
    const opener = document.activeElement
    dialog?.showModal()
    return () => {
      dialog?.close()
      // The dialog is already removed here, so the browser cannot hand focus back itself.
      if (opener instanceof HTMLElement && opener.isConnected) opener.focus()
    }
  }, [])
  return <dialog ref={ref} aria-labelledby={id} onCancel={event => { event.preventDefault(); close() }}>
    <header className="dialog-header"><h2 id={id}>{title}</h2><Button onClick={close} aria-label="Close dialog">×</Button></header>
    <div className="dialog-body">{children}</div>
  </dialog>
}

export function Confirm({ title, children, close, submit, pending, error, label = 'Delete' }: {
  title: string; children: ReactNode; close: () => void; submit: () => void; pending: boolean; error: unknown; label?: string
}) {
  return <Dialog title={title} close={close}><p>{children}</p><ErrorText error={error} />
    <div className="actions dialog-actions"><Button onClick={close}>Cancel</Button>
      <Button skin="danger" onClick={submit} disabled={pending}>{pending ? 'Working…' : label}</Button></div>
  </Dialog>
}

export function formData(event: FormEvent<HTMLFormElement>) {
  event.preventDefault()
  return new FormData(event.currentTarget)
}

export function Code({ value, body = false }: { value: unknown; body?: boolean }) {
  const source = value === undefined ? '(no content)' : body && typeof value === 'string' ? value : JSON.stringify(value, null, 2)
  if (body && typeof value === 'string' && !/^\s*[\[{"]/.test(value)) {
    return <pre tabIndex={0} className="code"><code>{value}</code></pre>
  }
  const tokens = source.split(/("(?:[^"\\]|\\.)*"(?=\s*:)|"(?:[^"\\]|\\.)*"|\b(?:true|false|null)\b|-?\b\d+(?:\.\d+)?(?:[eE][+-]?\d+)?\b)/g)
  return <pre tabIndex={0} className="code"><code>{tokens.map((token, i) => i % 2
    ? <span key={i} className={token.startsWith('"') ? (/^\s*:/.test(tokens[i + 1] ?? '') ? 'code-key' : 'code-string') : 'code-literal'}>{token}</span>
    : token)}</code></pre>
}
