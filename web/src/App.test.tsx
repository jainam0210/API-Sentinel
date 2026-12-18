import { expect, test } from 'vitest'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { App, pages } from './App'

test.each(pages)('sidebar selects /%s', (path, label) => {
  const client = new QueryClient()
  client.setQueryData(['projects'], [{ id: '1', name: '<script>', created_at: '2026-01-01' }])
  const html = renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={['/' + path]}><App /></MemoryRouter>
    </QueryClientProvider>,
  )
  expect(html).toContain('aria-current="page"')
  expect(html).toContain(label + '</h1>')
  expect(html).not.toContain('<script>')
  if (path === 'projects') expect(html).toContain('&lt;script&gt;')
})
