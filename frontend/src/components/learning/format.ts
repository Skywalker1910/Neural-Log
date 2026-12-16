import type { StudyPlan } from '../../api/types'
import type { Accent } from '../../navigation'

const KNOWN_ACCENTS = new Set([
  'brand', 'fitness', 'learning', 'lifestyle', 'goals', 'discipline', 'recovery',
])

/** The API stores accents as free text, so narrow before indexing the palette. */
export function toAccent(value: string | null | undefined): Accent {
  return KNOWN_ACCENTS.has(value ?? '') ? (value as Accent) : 'learning'
}

export function hoursMinutes(minutes: number | null | undefined) {
  if (!minutes) return '0m'
  const h = Math.floor(minutes / 60)
  const mins = Math.round(minutes % 60)
  return h > 0 ? `${h}h ${mins}m` : `${mins}m`
}

/** Shorter than hoursMinutes for whole hours: "3h", "3h 20m", "45m". */
export function duration(minutes: number | null | undefined) {
  if (!minutes) return '0m'
  const hours = Math.floor(minutes / 60)
  const rest = Math.round(minutes % 60)
  if (!hours) return `${rest}m`
  return rest ? `${hours}h ${rest}m` : `${hours}h`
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
