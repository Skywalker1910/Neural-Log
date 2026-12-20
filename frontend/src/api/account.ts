import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { ApiError, api } from './client'

/**
 * Your account and your data: "Download my data" and "Delete my account"
 * (account_api.py on the server).
 *
 * Deleting is a request, not an erase. The account is switched off and
 * everyone is signed out, and for 30 days signing in again offers to restore
 * it. After that it is gone for good.
 */

export interface DeleteAccountResult {
  success: true
  /** UTC, "YYYY-MM-DD HH:MM:SS": when the account is permanently deleted. */
  purge_after: string
  recovery_days: number
  /** Where to send the browser: the sign-in page, which says what happened. */
  redirect: string
}

export interface PendingDeletion {
  id: number
  username: string
  email: string | null
  created_at: string
  /** UTC, "YYYY-MM-DD HH:MM:SS". */
  deletion_requested_at: string
  /** UTC, "YYYY-MM-DD HH:MM:SS". */
  purge_after: string
}

export const accountKeys = {
  pendingDeletions: ['admin', 'account-deletions'] as const,
}

/**
 * Fetch the export ZIP and hand it to the browser as a download.
 *
 * Not through `api`, which expects JSON. A refusal (the few-minute limit, or a
 * signed-out session) still comes back as JSON, and its message is thrown.
 */
export async function downloadMyData(): Promise<string> {
  let res: Response
  try {
    res = await fetch('/api/account/export', { credentials: 'same-origin' })
  } catch {
    throw new ApiError(0, 'Could not reach the server. Check your connection and retry.')
  }
  if (!res.ok) {
    const body = (await res.json().catch(() => ({}))) as { message?: string }
    throw new ApiError(res.status, body.message ?? `The download failed (${res.status}).`, body)
  }
  const blob = await res.blob()
  const match = /filename="([^"]+)"/.exec(res.headers.get('Content-Disposition') ?? '')
  const filename = match ? match[1] : 'neural-log-export.zip'
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  document.body.appendChild(link)
  link.click()
  link.remove()
  window.setTimeout(() => URL.revokeObjectURL(url), 10_000)
  return filename
}

export function useDownloadMyData() {
  return useMutation({ mutationFn: downloadMyData })
}

/** Schedule this account for deletion. `confirm` is the username, typed out. */
export function useDeleteAccount() {
  return useMutation({
    mutationFn: (input: { password: string; confirm: string }) =>
      api.post<DeleteAccountResult>('/api/account/delete', input),
  })
}

/** Admin: accounts waiting out their 30 days. */
export function usePendingDeletions() {
  return useQuery({
    queryKey: accountKeys.pendingDeletions,
    queryFn: () => api.get<PendingDeletion[]>('/api/admin/account-deletions'),
  })
}

/** Admin: take an account out of pending deletion. */
export function useRestoreAccount() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (id: number) => api.post<{ success: boolean }>(`/api/admin/users/${id}/restore`),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['admin'] }),
  })
}
