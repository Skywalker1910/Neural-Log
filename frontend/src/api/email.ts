import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { api } from './client'

/**
 * The account's email address and which emails it gets (mailer.py,
 * account_email.py). Account and security email always goes to a confirmed
 * address; the weekly letter and product news are the two choices.
 */

export type WeeklyLetterMode = 'off' | 'notice' | 'full'

export interface EmailState {
  /** '' for an account from before email was asked for. */
  email: string
  confirmed: boolean
  weekly_letter: WeeklyLetterMode
  product_news: boolean
}

export interface EmailPreferences {
  weekly_letter: WeeklyLetterMode
  product_news: boolean
}

export const emailKeys = {
  state: ['account', 'email'] as const,
}

export function useEmailState() {
  return useQuery({
    queryKey: emailKeys.state,
    queryFn: () => api.get<EmailState>('/api/email/preferences'),
  })
}

export function useSaveEmailPreferences() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (prefs: Partial<EmailPreferences>) =>
      api.put<EmailPreferences & { success: boolean }>('/api/email/preferences', prefs),
    onSuccess: (saved) => {
      queryClient.setQueryData<EmailState>(emailKeys.state, (current) =>
        current ? { ...current, weekly_letter: saved.weekly_letter, product_news: saved.product_news } : current)
    },
  })
}

export function useChangeEmail() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: { email: string; password: string }) =>
      api.post<{ success: boolean; email: string; confirmed: boolean; message: string }>('/api/account/email', body),
    onSuccess: (result) => {
      queryClient.setQueryData<EmailState>(emailKeys.state, (current) =>
        current ? { ...current, email: result.email, confirmed: false } : current)
    },
  })
}

export function useResendConfirmation() {
  return useMutation({
    mutationFn: () => api.post<{ success: boolean; message: string }>('/api/account/email/resend'),
  })
}
