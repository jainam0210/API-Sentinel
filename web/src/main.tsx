import { createRoot } from 'react-dom/client'
import { BrowserRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { App } from './App'
import { isNotFound } from './api/client'
import { applyTheme, initialTheme } from './theme'
import './index.css'

// Before the first render, so a dark page does not flash light.
applyTheme(initialTheme())

const client = new QueryClient({
  defaultOptions: { queries: { retry: (failures, error) => !isNotFound(error) && failures < 3 } },
})

createRoot(document.getElementById('root')!).render(
  <QueryClientProvider client={client}>
    <BrowserRouter><App /></BrowserRouter>
  </QueryClientProvider>,
)
