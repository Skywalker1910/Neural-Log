import type { StudyPlan } from '../../api/types'
import type { Accent } from '../../navigation'

const KNOWN_ACCENTS = new Set([
  'brand', 'fitness', 'learning', 'lifestyle', 'goals', 'discipline', 'recovery',
])

/** The API stores accents as free text, so narrow before indexing the palette. */
export function toAccent(value: string | null | undefined): Accent {
  return KNOWN_ACCENTS.has(value ?? '') ? (value as Accent) : 'learning'
}

export const PACE: Record<StudyPlan['pace'], string> = {
  thorough: 'Thorough',
  crash: 'Crash course',
  exam: 'Exam revision',
}

/** "Week 3 of 8", or where a plan stands once its weeks have run out. */
export function planWhen(plan: StudyPlan) {
  if (plan.status === 'done') return 'Finished'
  if (plan.status === 'archived') return 'Archived'
  if (plan.current_week > plan.week_count) return 'Past its end date'
  return `Week ${plan.current_week} of ${plan.week_count}`
}
