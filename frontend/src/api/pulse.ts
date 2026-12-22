import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { api } from './client'

/**
 * Pulse notes: short messages the scheduler leaves without being asked (see
 * assistant/proactive.py), their settings, and Web Push devices.
 */

export type PulseNoteKind = 'brief' | 'wrapup' | 'streak' | 'lunch' | 'study' | 'goal' | 'task'

/** A suggested action. Tapping it only opens Pulse; any change is still a proposal with Undo. */
export interface PulseNoteAction {
  label: string
  /** Sent as the first message of a free chat. */
  message?: string
  /** 'today' opens the guided check-in instead. */
  mode?: 'general' | 'today'
}

export interface PulseNote {
  id: number
  kind: PulseNoteKind
  local_date: string
  title: string
  body: string
  action: PulseNoteAction | null
  source: 'rule' | 'model' | 'template'
  created_at: string
  read: boolean
}

export interface PulsePreferences {
  enabled: boolean
  brief_enabled: boolean
  wrapup_enabled: boolean
  streak_enabled: boolean
  lunch_enabled: boolean
  study_enabled: boolean
  goal_enabled: boolean
  task_enabled: boolean
  brief_time: string
  wrapup_time: string
  quiet_start: string
  quiet_end: string
  /** The account's time zone (see api/timezone.ts), echoed so times read right. */
  time_zone: string
  push_enabled: boolean
}

export interface PulsePushState {
  /** Whether this server has VAPID keys at all. */
  available: boolean
  public_key: string | null
  devices: number
}

export interface PulseSettings {
  preferences: PulsePreferences
  push: PulsePushState
  daily_cap: number
}

export const pulseKeys = {
  notes: ['pulse', 'notes'] as const,
  settings: ['pulse', 'settings'] as const,
}

export function usePulseNotes(enabled = true) {
  return useQuery({
    queryKey: pulseKeys.notes,
    queryFn: () => api.get<{ notes: PulseNote[]; waiting: number; unread: number }>('/api/pulse/notes'),
    enabled,
    retry: false,
  })
}

export function usePulseSettings() {
  return useQuery({
    queryKey: pulseKeys.settings,
    queryFn: () => api.get<PulseSettings>('/api/pulse/preferences'),
  })
}

export function useSavePulsePreferences() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (changes: Partial<PulsePreferences>) => api.put<PulseSettings>('/api/pulse/preferences', changes),
    // Optimistic: a checkbox should move when it is tapped, not a round trip later.
    onMutate: (changes) => {
      void queryClient.cancelQueries({ queryKey: pulseKeys.settings })
      const previous = queryClient.getQueryData<PulseSettings>(pulseKeys.settings)
      if (previous) {
        queryClient.setQueryData<PulseSettings>(pulseKeys.settings, {
          ...previous, preferences: { ...previous.preferences, ...changes },
        })
      }
      return { previous }
    },
    onError: (_error, _changes, context) => {
      if (context?.previous) queryClient.setQueryData(pulseKeys.settings, context.previous)
    },
    onSuccess: (settings) => queryClient.setQueryData(pulseKeys.settings, settings),
  })
}

export const pulseApi = {
  readAll: () => api.post<{ unread: number }>('/api/pulse/notes/read-all', {}),
  dismiss: (id: number) => api.post<{ unread: number }>(`/api/pulse/notes/${id}/dismiss`, {}),
  subscribe: (subscription: PushSubscriptionJSON) =>
    api.post<{ push: PulsePushState }>('/api/pulse/push/subscribe', subscription),
  unsubscribe: (endpoint?: string) =>
    api.post<{ push: PulsePushState }>('/api/pulse/push/unsubscribe', endpoint ? { endpoint } : {}),
}

/** The query-string a push notification opens the app with. */
export const NOTE_PARAM = 'pulse_note'
