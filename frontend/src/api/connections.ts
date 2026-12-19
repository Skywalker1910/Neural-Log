import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { api } from './client'

/**
 * Connected apps: Claude and ChatGPT, signed in over OAuth to read and log
 * through MCP (see mcp_auth.py and docs/pulse/MCP.md).
 */

export interface Connection {
  id: number
  /** "Claude", "ChatGPT", or the app's own name for a program on your computer. */
  app: string
  can_write: boolean
  /** UTC, "YYYY-MM-DD HH:MM:SS". */
  connected_at: string
  last_used_at: string | null
}

export interface AppChange {
  id: number
  type: string
  summary: string | null
  via: string
  status: 'applied' | 'undone'
  undoable: boolean
  created_at: string
}

export interface ConnectionsState {
  /** The address to paste into Claude or ChatGPT. */
  mcp_url: string
  connections: Connection[]
  recent_changes: AppChange[]
}

export const connectionKeys = {
  all: ['connections'] as const,
}

export function useConnections() {
  return useQuery({
    queryKey: connectionKeys.all,
    queryFn: () => api.get<ConnectionsState>('/api/connections'),
  })
}

export function useDisconnect() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (id: number) => api.delete<{ success: boolean }>(`/api/connections/${id}`),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: connectionKeys.all }),
  })
}

/**
 * Undo one change an app made. The same endpoint Pulse's Undo uses, so the
 * lock and the "edited since" rule apply identically. Anything the change
 * touched may now read differently, so every cached page is refreshed.
 */
export function useUndoAppChange() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (id: number) => api.post(`/api/assistant/actions/${id}/undo`, {}),
    onSuccess: () => queryClient.invalidateQueries(),
  })
}
