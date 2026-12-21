import { useEffect, useState, useSyncExternalStore } from 'react'
import { useMutation, useQuery, useQueryClient, type QueryClient } from '@tanstack/react-query'

import { api, authState, onActivity, stepUp } from './client'
import type { AdminSession, SignedInSession } from './types'

/**
 * The admin session as the app sees it.
 *
 * The session is re-read after real activity (throttled), when the tab regains
 * focus, and at the moment it is due to expire - never on a blind timer, which
 * would count as activity on the server and keep an idle tab signed in.
 */

export const sessionKey = ['admin-auth', 'session'] as const

export function useSession() {
  return useQuery({
    queryKey: sessionKey,
    queryFn: () => api.get<AdminSession>('/api/admin/auth/session'),
    retry: false,
    staleTime: 0,
    refetchOnWindowFocus: true,
  })
}

/** Why the admin center cannot be shown, if it cannot (see client.ts). */
export function useAuthProblem() {
  return useSyncExternalStore(authState.subscribe, authState.get)
}

export function useStepUpOpen() {
  return useSyncExternalStore(stepUp.subscribe, stepUp.isOpen)
}

/** Drop every admin answer held in memory: nothing outlives a session. */
export function forgetAdminData(queryClient: QueryClient) {
  queryClient.removeQueries({ queryKey: ['admin'] })
}

export interface LoginInput {
  username: string
  password: string
  code: string
}

export function useLogin() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (input: LoginInput) => api.post<SignedInSession>('/api/admin/auth/login', input),
    onSuccess: (session) => {
      forgetAdminData(queryClient)
      queryClient.setQueryData(sessionKey, session)
      authState.set(null)
      // The response is the session itself; read it again in case the server
      // trimmed it, without waiting on that to show the zones.
      void queryClient.invalidateQueries({ queryKey: sessionKey })
    },
  })
}

export function useLogout() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: () => api.post<{ success: boolean }>('/api/admin/auth/logout'),
    onSettled: () => {
      forgetAdminData(queryClient)
      queryClient.setQueryData<AdminSession>(sessionKey, { signed_in: false })
      authState.set('signed_out')
    },
  })
}

/** Now, re-read every `ms`, for countdowns. */
export function useNow(ms = 15_000) {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), ms)
    return () => window.clearInterval(timer)
  }, [ms])
  return now
}

const ACTIVITY_THROTTLE_MS = 30_000

/** Re-read the session after activity, at most every 30 seconds. */
export function useSessionRefreshOnActivity() {
  const queryClient = useQueryClient()
  useEffect(() => {
    let last = 0
    return onActivity(() => {
      const now = Date.now()
      if (now - last < ACTIVITY_THROTTLE_MS) return
      last = now
      void queryClient.invalidateQueries({ queryKey: sessionKey })
    })
  }, [queryClient])
}
