import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { api } from './client'

/**
 * The Email zone: what the outbox holds, product news, and the do-not-send
 * list. Sending news needs a fresh one-time code (the client asks for it).
 */

export type EmailBackend = 'smtp' | 'file' | 'memory' | 'off' | string
export type OutboxStatus = 'queued' | 'sent' | 'failed' | 'suppressed'

export interface OutboxMessage {
  id: number
  kind: string
  sender: string
  to_address: string
  subject: string
  status: OutboxStatus
  attempts: number
  last_error: string | null
  /** UTC, "YYYY-MM-DD HH:MM:SS". */
  created_at: string
  sent_at: string | null
}

export interface OutboxSummary {
  backend: EmailBackend
  domain: string
  senders: Record<string, string>
  counts: Partial<Record<OutboxStatus, number>>
  recent: OutboxMessage[]
}

export interface NewsDraft {
  subject: string
  body: string
}

export interface NewsPreview {
  subject: string
  from: string
  html: string
  text: string
}

export interface Campaign {
  id: number
  subject: string
  body: string
  created_at: string
  sent_at: string | null
  recipients: number
  created_by: string | null
  counts: Record<OutboxStatus, number>
}

export interface Suppression {
  address: string
  /** 'admin', or 'bounce' / 'complaint' from the mail service. */
  reason: string
  created_at: string
}

export const emailKeys = {
  all: ['admin', 'email'] as const,
  outbox: ['admin', 'email', 'outbox'] as const,
  recipients: ['admin', 'email', 'recipients'] as const,
  campaigns: ['admin', 'email', 'campaigns'] as const,
  suppressions: ['admin', 'email', 'suppressions'] as const,
  preview: (draft: NewsDraft) => ['admin', 'email', 'preview', draft.subject, draft.body] as const,
}

export function useEmailOutbox() {
  return useQuery({ queryKey: emailKeys.outbox, queryFn: () => api.get<OutboxSummary>('/api/admin/email/outbox') })
}

export function useNewsRecipients() {
  return useQuery({
    queryKey: emailKeys.recipients,
    queryFn: () => api.get<{ count: number }>('/api/admin/email/news/recipients'),
  })
}

export function useCampaigns() {
  return useQuery({
    queryKey: emailKeys.campaigns,
    queryFn: () => api.get<{ campaigns: Campaign[] }>('/api/admin/email/campaigns'),
  })
}

export function useSuppressions() {
  return useQuery({
    queryKey: emailKeys.suppressions,
    queryFn: () => api.get<{ suppressions: Suppression[] }>('/api/admin/email/suppressions'),
  })
}

/** The draft through the real `news` template. Only asked for a complete draft. */
export function useNewsPreview(draft: NewsDraft) {
  return useQuery({
    queryKey: emailKeys.preview(draft),
    queryFn: () => api.post<NewsPreview>('/api/admin/email/news/preview', draft),
    enabled: draft.subject.trim() !== '' && draft.body.trim() !== '',
    placeholderData: (previous) => previous,
    retry: false,
  })
}

export function useSendNewsTest() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (draft: NewsDraft) =>
      api.post<{ success: boolean; id: number; to: string }>('/api/admin/email/news/test', draft),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: emailKeys.outbox }),
  })
}

export function useSendNews() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (payload: NewsDraft & { confirm_count: number }) =>
      api.post<{ success: boolean; campaign_id: number; queued: number }>('/api/admin/email/news/send', payload),
    onSettled: () => queryClient.invalidateQueries({ queryKey: emailKeys.all }),
  })
}

export function useAddSuppression() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (address: string) =>
      api.post<{ success: boolean; address: string }>('/api/admin/email/suppressions', { address }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: emailKeys.all }),
  })
}

export function useRemoveSuppression() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (address: string) =>
      api.delete<{ success: boolean }>(`/api/admin/email/suppressions?address=${encodeURIComponent(address)}`),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: emailKeys.all }),
  })
}
