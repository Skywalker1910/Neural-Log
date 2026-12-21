import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'

import '@fontsource-variable/inter'
import '../index.css'
import '../engagement.css'
import './admin.css'
import { AdminApp } from './AdminApp'
import { ApiError } from './api/client'

/*
  The admin center's own entry (admin.html), built by vite.admin.config.ts to
  dist-admin and served only by the admin container on its own host. Nothing
  here is imported by the main app, and nothing of the main app's pages is
  imported here - only the shared UI primitives and styles.
*/

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 30_000,
      // A refusal (signed out, wrong device) will not change on a retry.
      retry: (count, error) => !(error instanceof ApiError && error.status >= 400 && error.status < 500) && count < 1,
      refetchOnWindowFocus: false,
    },
  },
})

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <AdminApp />
    </QueryClientProvider>
  </StrictMode>,
)
