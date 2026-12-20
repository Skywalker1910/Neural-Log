import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { api } from './client'

/**
 * The first-run walkthrough's progress: GET and PUT /api/tutorial.
 *
 * Its own module, like memory.ts, so the tour lands without touching the files
 * every other feature edits. See tutorial_api.py for the contract.
 */

export type TutorialEvent = 'step' | 'complete' | 'skip' | 'pulse_complete' | 'restart'

export interface TutorialState {
  version: number
  last_step: string | null
  completed_at: string | null
  skipped_at: string | null
  pulse_completed_at: string | null
  /** Decided server-side: true until the tour is finished or skipped. */
  should_start: boolean
  /** On PUT only: achievements this event unlocked. */
  newly_earned?: { code: string; name: string }[]
}

export const tutorialKey = ['tutorial'] as const

export function useTutorial(enabled = true) {
  return useQuery({
    queryKey: tutorialKey,
    queryFn: () => api.get<TutorialState>('/api/tutorial'),
    enabled,
    staleTime: Infinity,
  })
}

export function useTutorialEvent() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: { event: TutorialEvent; step?: string }) =>
      api.put<TutorialState>('/api/tutorial', body),
    onSuccess: (state) => {
      queryClient.setQueryData(tutorialKey, state)
      // An unlock pays XP: the level bar and the achievements page should see it.
      if (state.newly_earned?.length) {
        void queryClient.invalidateQueries({ queryKey: ['gamification'] })
        void queryClient.invalidateQueries({ queryKey: ['achievements'] })
      }
    },
  })
}
