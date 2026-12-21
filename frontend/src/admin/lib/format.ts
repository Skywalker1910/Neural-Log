/**
 * Formatting shared by the zones.
 *
 * The server writes UTC times as "YYYY-MM-DD HH:MM:SS" (SQLite's
 * CURRENT_TIMESTAMP), which `new Date()` would read as local time. parseTime
 * reads that as UTC, and also takes ISO strings and epoch seconds, so the
 * screens do not care which one a field uses.
 */

export function parseTime(value: string | number | null | undefined): Date | null {
  if (value === null || value === undefined || value === '') return null
  if (typeof value === 'number') return new Date(value < 1e12 ? value * 1000 : value)
  const sqlite = /^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}(:\d{2}(\.\d+)?)?$/.test(value)
  const date = new Date(sqlite ? `${value.replace(' ', 'T')}Z` : value)
  return Number.isNaN(date.getTime()) ? null : date
}

/** "Dec 21, 2026", or "Not yet". */
export function dateLabel(value: string | number | null | undefined): string {
  const date = parseTime(value)
  if (!date) return 'Not yet'
  return date.toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' })
}

/** "Dec 21, 2:05 PM", or "Not yet". */
export function when(value: string | number | null | undefined): string {
  const date = parseTime(value)
  if (!date) return 'Not yet'
  return date.toLocaleString(undefined, { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' })
}

/** "in 12 min", "3 h ago", "just now". */
export function relative(value: string | number | null | undefined, now = Date.now()): string {
  const date = parseTime(value)
  if (!date) return '—'
  const seconds = Math.round((date.getTime() - now) / 1000)
  const abs = Math.abs(seconds)
  if (abs < 45) return seconds >= 0 ? 'in under a minute' : 'just now'
  const [amount, unit] = abs < 3600 ? [Math.round(abs / 60), 'min']
    : abs < 172_800 ? [Math.round(abs / 3600), 'h']
      : [Math.round(abs / 86_400), 'd']
  return seconds >= 0 ? `in ${amount} ${unit}` : `${amount} ${unit} ago`
}

/** Whole minutes left until a time, never negative. */
export function minutesUntil(value: string | number | null | undefined, now = Date.now()): number {
  const date = parseTime(value)
  if (!date) return 0
  return Math.max(0, Math.ceil((date.getTime() - now) / 60_000))
}

export function bytes(value: number): string {
  if (value < 1024) return `${value} B`
  const units = ['KB', 'MB', 'GB', 'TB']
  let size = value / 1024
  let unit = 0
  while (size >= 1024 && unit < units.length - 1) {
    size /= 1024
    unit += 1
  }
  return `${size.toFixed(size < 10 ? 1 : 0)} ${units[unit]}`
}

export const plural = (count: number, one: string, many = `${one}s`) =>
  `${count.toLocaleString()} ${count === 1 ? one : many}`

/** Seconds as "45 s", "12 min", "2 h". */
export function duration(seconds: number): string {
  if (seconds < 60) return `${Math.max(1, Math.round(seconds))} s`
  if (seconds < 3600) return `${Math.ceil(seconds / 60)} min`
  return `${Math.round(seconds / 3600)} h`
}
