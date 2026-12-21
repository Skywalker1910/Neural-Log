import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { api } from './client'
import { adminKeys } from './queries'

/**
 * Account requests (account_requests.py on the server).
 *
 * People without an invite ask at /request-access; an admin approves, which
 * creates a single-use invite code and emails it, or declines, optionally with
 * a short note. An admin can also invite an address directly. Requests are
 * deleted 90 days after they are decided (or, if never decided, after they
 * were made).
 */

export type AccountRequestStatus = 'pending' | 'approved' | 'declined'

export interface AccountRequest {
  id: number
  name: string
  email: string
  note: string | null
  status: AccountRequestStatus
  /** UTC, "YYYY-MM-DD HH:MM:SS". */
  created_at: string
  decided_at: string | null
  /** The admin's username. */
  decided_by: string | null
  invite_code: string | null
  /** Who signed up with the invite code, once someone has. */
  invite_used_by: string | null
  invite_revoked: boolean
  /** An account already uses this address. */
  has_account: boolean
}

export interface AccountRequestList {
  requests: AccountRequest[]
  pending: number
  retention_days: number
}

export interface InvitationResult {
  success: true
  code: string
  /** False when the address could not be emailed (it is on the do-not-send list). */
  emailed: boolean
  signup_url: string
  message: string
}

export const accountRequestKeys = {
  all: ['admin', 'account-requests'] as const,
  list: (showDecided: boolean) => ['admin', 'account-requests', showDecided ? 'all' : 'pending'] as const,
}

export function useAccountRequests(showDecided: boolean) {
  return useQuery({
    queryKey: accountRequestKeys.list(showDecided),
    queryFn: () =>
      api.get<AccountRequestList>(`/api/admin/account-requests?status=${showDecided ? 'all' : 'pending'}`),
  })
}

function useRefresh() {
  const queryClient = useQueryClient()
  return () => {
    void queryClient.invalidateQueries({ queryKey: accountRequestKeys.all })
    void queryClient.invalidateQueries({ queryKey: adminKeys.overview })
    // Approving and inviting create invite codes, listed in their own card.
    void queryClient.invalidateQueries({ queryKey: adminKeys.inviteCodes })
  }
}

export function useApproveRequest() {
  const refresh = useRefresh()
  return useMutation({
    mutationFn: (id: number) => api.post<InvitationResult>(`/api/admin/account-requests/${id}/approve`),
    onSettled: refresh,
  })
}

export function useDeclineRequest() {
  const refresh = useRefresh()
  return useMutation({
    mutationFn: ({ id, notify }: { id: number; notify: boolean }) =>
      api.post<{ success: true; emailed: boolean }>(`/api/admin/account-requests/${id}/decline`, { notify }),
    onSettled: refresh,
  })
}

export function useInviteByEmail() {
  const refresh = useRefresh()
  return useMutation({
    mutationFn: (body: { name: string; email: string }) => api.post<InvitationResult>('/api/admin/invitations', body),
    onSettled: refresh,
  })
}
