import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { api } from './client'
import type {
  AccountConnection,
  AdminOverview,
  AdminSessionRow,
  DevicesReport,
  AdminStats,
  AdminUser,
  AiActionsReport,
  AiUsageReport,
  AuditEntry,
  CoreQuestion,
  CoreQuestionInput,
  InviteCode,
  PendingDeletion,
  PulseTracesReport,
  SignInReport,
  SystemReport,
  UserDetail,
} from './types'

/**
 * Every admin query, one hook each. Keys all start with 'admin' so signing out
 * can drop the lot in one call, and an action can refresh its zone by prefix.
 */
export const adminKeys = {
  all: ['admin'] as const,
  overview: ['admin', 'overview'] as const,
  stats: ['admin', 'stats'] as const,
  users: ['admin', 'users'] as const,
  user: (id: number) => ['admin', 'users', id] as const,
  deletions: ['admin', 'account-deletions'] as const,
  inviteCodes: ['admin', 'invite-codes'] as const,
  registration: ['admin', 'registration'] as const,
  aiUsage: (days: number) => ['admin', 'ai-usage', days] as const,
  aiActions: (days: number) => ['admin', 'ai-actions', days] as const,
  pulseTraces: (days: number, page: number) => ['admin', 'pulse-traces', days, page] as const,
  survey: ['admin', 'survey', 'core'] as const,
  security: ['admin', 'security'] as const,
  audit: (limit: number, before: number | null) => ['admin', 'security', 'audit', limit, before] as const,
  signIns: ['admin', 'security', 'sign-ins'] as const,
  connections: ['admin', 'security', 'connections'] as const,
  sessions: ['admin', 'security', 'sessions'] as const,
  system: ['admin', 'system'] as const,
  devices: ['admin', 'devices'] as const,
}

/* ------------------------------------------------------------- overview */

export function useOverview() {
  return useQuery({ queryKey: adminKeys.overview, queryFn: () => api.get<AdminOverview>('/api/admin/overview') })
}

export function useStats() {
  return useQuery({ queryKey: adminKeys.stats, queryFn: () => api.get<AdminStats>('/api/admin/stats') })
}

/* --------------------------------------------------------------- people */

export function useUsers() {
  return useQuery({ queryKey: adminKeys.users, queryFn: () => api.get<AdminUser[]>('/api/admin/users') })
}

export function useUserDetail(id: number | null) {
  return useQuery({
    queryKey: adminKeys.user(id ?? 0),
    queryFn: () => api.get<UserDetail>(`/api/admin/users/${id}`),
    enabled: id !== null,
  })
}

export function usePendingDeletions() {
  return useQuery({
    queryKey: adminKeys.deletions,
    queryFn: () => api.get<PendingDeletion[]>('/api/admin/account-deletions'),
  })
}

/** People actions all touch the list, the person, the overview and deletions. */
function usePeopleRefresh() {
  const queryClient = useQueryClient()
  return (id?: number) => {
    // The list exactly; a person only when they still exist (see useDeleteUser).
    void queryClient.invalidateQueries({ queryKey: adminKeys.users, exact: true })
    if (id !== undefined) void queryClient.invalidateQueries({ queryKey: adminKeys.user(id) })
    void queryClient.invalidateQueries({ queryKey: adminKeys.deletions })
    void queryClient.invalidateQueries({ queryKey: adminKeys.overview })
  }
}

export function useToggleActive() {
  const refresh = usePeopleRefresh()
  return useMutation({
    mutationFn: (id: number) => api.post<{ success: boolean; is_active?: boolean }>(`/api/admin/users/${id}/toggle-active`),
    onSettled: (_data, _error, id) => refresh(id),
  })
}

export function useRestoreAccount() {
  const refresh = usePeopleRefresh()
  return useMutation({
    mutationFn: (id: number) => api.post<{ success: boolean }>(`/api/admin/users/${id}/restore`),
    onSettled: (_data, _error, id) => refresh(id),
  })
}

export function useSendReset() {
  return useMutation({
    mutationFn: (id: number) => api.post<{ success: boolean; to?: string; message?: string }>(`/api/admin/users/${id}/send-reset`),
  })
}

export function useSetPassword() {
  return useMutation({
    mutationFn: ({ id, password }: { id: number; password: string }) =>
      api.post<{ success: boolean }>(`/api/admin/users/${id}/reset-password`, { new_password: password }),
  })
}

export function useDeleteUser() {
  const refresh = usePeopleRefresh()
  return useMutation({
    mutationFn: (id: number) => api.delete<{ success: boolean }>(`/api/admin/users/${id}`),
    // The deleted person's own query is left alone: refetching it would only
    // answer 404 while their dialog closes. It is dropped once unused.
    onSettled: () => refresh(),
  })
}

/* --------------------------------------------------------------- access */

/** The registration mode in force (REGISTRATION_MODE on the server). */
export function useRegistration() {
  return useQuery({
    queryKey: adminKeys.registration,
    queryFn: () => api.get<{ mode: 'open' | 'invite' | 'closed' }>('/api/admin/registration'),
  })
}

export function useInviteCodes() {
  return useQuery({ queryKey: adminKeys.inviteCodes, queryFn: () => api.get<InviteCode[]>('/api/admin/invite-codes') })
}

export function useCreateInviteCode() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (label: string) => api.post<{ code: string }>('/api/admin/invite-codes', { label: label || undefined }),
    onSettled: () => queryClient.invalidateQueries({ queryKey: adminKeys.inviteCodes }),
  })
}

export function useRevokeInviteCode() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (id: number) => api.post<{ success: boolean }>(`/api/admin/invite-codes/${id}/revoke`),
    onSettled: () => queryClient.invalidateQueries({ queryKey: adminKeys.inviteCodes }),
  })
}

/* ---------------------------------------------------------------- pulse */

export function useAiUsage(days = 30) {
  return useQuery({
    queryKey: adminKeys.aiUsage(days),
    queryFn: () => api.get<AiUsageReport>(`/api/admin/ai-usage?days=${days}`),
  })
}

export function useAiActions(days = 30) {
  return useQuery({
    queryKey: adminKeys.aiActions(days),
    queryFn: () => api.get<AiActionsReport>(`/api/admin/ai-actions?days=${days}`),
  })
}

/** One page of Pulse turns plus aggregates over the window. */
export function usePulseTraces(days = 30, page = 1) {
  return useQuery({
    queryKey: adminKeys.pulseTraces(days, page),
    queryFn: () => api.get<PulseTracesReport>(`/api/admin/pulse-traces?days=${days}&page=${page}&per_page=20`),
    placeholderData: (previous) => previous,
  })
}

/* -------------------------------------------------------------- content */

/** PUT and DELETE address the numeric row id; the slug is only a fallback. */
export const questionKey = (question: CoreQuestion) => question.db_id ?? question.id
const questionPath = (id: CoreQuestion['id']) => `/api/admin/survey/core/${encodeURIComponent(String(id))}`

export function useCoreQuestions() {
  return useQuery({
    queryKey: adminKeys.survey,
    queryFn: () => api.get<{ questions: CoreQuestion[]; types?: string[] }>('/api/admin/survey/core'),
  })
}

export function useSaveCoreQuestion() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ id, input }: { id: CoreQuestion['id'] | null; input: CoreQuestionInput }) =>
      id === null
        ? api.post<CoreQuestion>('/api/admin/survey/core', input)
        : api.put<CoreQuestion>(questionPath(id), input),
    onSettled: () => queryClient.invalidateQueries({ queryKey: adminKeys.survey }),
  })
}

export function useArchiveCoreQuestion() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (id: CoreQuestion['id']) => api.delete<{ success: boolean }>(questionPath(id)),
    onSettled: () => queryClient.invalidateQueries({ queryKey: adminKeys.survey }),
  })
}

/* ------------------------------------------------------------- security */

export function useAudit(limit: number, before: number | null) {
  return useQuery({
    queryKey: adminKeys.audit(limit, before),
    queryFn: () =>
      api.get<{ entries: AuditEntry[]; next_before?: number | null }>(
        `/api/admin/security/audit?limit=${limit}${before !== null ? `&before=${before}` : ''}`,
      ),
    placeholderData: (previous) => previous,
  })
}

export function useSignIns() {
  return useQuery({ queryKey: adminKeys.signIns, queryFn: () => api.get<SignInReport>('/api/admin/security/sign-ins') })
}

export function useAccountConnections() {
  return useQuery({
    queryKey: adminKeys.connections,
    queryFn: () => api.get<{ connections: AccountConnection[] }>('/api/admin/security/connections'),
  })
}

export function useRevokeConnection() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (id: number) => api.post<{ success: boolean }>(`/api/admin/security/connections/${id}/revoke`),
    onSettled: () => {
      void queryClient.invalidateQueries({ queryKey: adminKeys.connections })
      void queryClient.invalidateQueries({ queryKey: adminKeys.users })
    },
  })
}

export function useAdminSessions() {
  return useQuery({
    queryKey: adminKeys.sessions,
    queryFn: () => api.get<{ sessions: AdminSessionRow[] }>('/api/admin/security/sessions'),
  })
}

export function useRevokeSession() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (id: number) => api.post<{ success: boolean }>(`/api/admin/security/sessions/${id}/revoke`),
    onSettled: () => queryClient.invalidateQueries({ queryKey: adminKeys.sessions }),
  })
}

/* --------------------------------------------------------------- system */

export function useSystem() {
  return useQuery({ queryKey: adminKeys.system, queryFn: () => api.get<SystemReport>('/api/admin/system') })
}

/* -------------------------------------------------------------- devices */

export function useDevices() {
  return useQuery({ queryKey: adminKeys.devices, queryFn: () => api.get<DevicesReport>('/api/admin/devices') })
}
