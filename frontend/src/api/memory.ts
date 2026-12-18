import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { api } from './client'

/**
 * What Pulse remembers: types and hooks for /api/memories.
 *
 * In their own module rather than queries.ts and types.ts, so the memory work
 * can land without touching the two files every other feature edits too.
 */

export type MemoryKind = 'preference' | 'routine' | 'fact' | 'goal_context' | 'dislike'

export interface Memory {
  id: number
  kind: MemoryKind
  text: string
  /** said: told to Pulse. inferred: Pulse noticed it. manual: typed on this page. */
  source: 'said' | 'inferred' | 'manual'
  /** Why Pulse suggested it: a quote, or the logged days a pattern was seen on. */
  evidence: string | null
  confidence: number | null
  status: 'confirmed' | 'suggested'
  pinned: boolean
  created_at: string
  updated_at: string
  last_used_at: string | null
}

export interface MemoriesResponse {
  memories: Memory[]
  kinds: MemoryKind[]
}

export const MEMORY_KINDS: { value: MemoryKind; label: string }[] = [
  { value: 'preference', label: 'Preferences' },
  { value: 'routine', label: 'Routines' },
  { value: 'fact', label: 'About you' },
  { value: 'goal_context', label: 'Behind your goals' },
  { value: 'dislike', label: 'Dislikes' },
]

export const memoryKey = ['memories'] as const

export function useMemories() {
  return useQuery({
    queryKey: memoryKey,
    queryFn: () => api.get<MemoriesResponse>('/api/memories'),
  })
}

function useMemoryMutation<TVars>(mutationFn: (vars: TVars) => Promise<unknown>) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: memoryKey }),
  })
}

export function useAddMemory() {
  return useMemoryMutation((body: { text: string; kind: MemoryKind }) =>
    api.post<Memory>('/api/memories', body))
}

export function useUpdateMemory() {
  return useMemoryMutation(({ id, ...body }: {
    id: number
    text?: string
    kind?: MemoryKind
    pinned?: boolean
    status?: 'confirmed' | 'dismissed'
  }) => api.put<Memory>(`/api/memories/${id}`, body))
}

export function useDeleteMemory() {
  return useMemoryMutation((id: number) => api.delete<{ success: boolean }>(`/api/memories/${id}`))
}

export function useForgetEverything() {
  return useMemoryMutation(() =>
    api.post<{ success: boolean; forgotten: number }>('/api/memories/forget-all', { confirm: true }))
}
