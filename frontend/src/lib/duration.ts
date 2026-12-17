/**
 * Minutes as people read them. The API stores durations in minutes because that
 * is what gets logged, but "470 min" is a number you have to do arithmetic on
 * before it means anything, and "7h 50m" is not.
 *
 * One home for these so Learning, the study plan cards and Analytics cannot
 * drift into three slightly different spellings of the same number.
 */

/** Always both units past an hour: "3h 0m", "3h 20m", "45m". Empty is "0m". */
export function hoursMinutes(minutes: number | null | undefined) {
  if (!minutes) return '0m'
  const h = Math.floor(minutes / 60)
  const mins = Math.round(minutes % 60)
  return h > 0 ? `${h}h ${mins}m` : `${mins}m`
}

/** Shorter than hoursMinutes for whole hours: "3h", "3h 20m", "45m". Empty is "0m". */
export function duration(minutes: number | null | undefined) {
  if (!minutes) return '0m'
  const hours = Math.floor(minutes / 60)
  const rest = Math.round(minutes % 60)
  if (!hours) return `${rest}m`
  return rest ? `${hours}h ${rest}m` : `${hours}h`
}
