import type { ChartSpec } from '../api/assistant'
import type { Accent } from '../navigation'

/**
 * Turning a Pulse chart spec into what the chart components draw.
 *
 * Kept out of the component so it can be tested without a DOM, and so the
 * rule that matters - a missing value stays null and is never drawn as zero -
 * is stated in one place.
 */

const ACCENTS: Accent[] = ['brand', 'fitness', 'learning', 'lifestyle', 'goals', 'discipline', 'recovery']

export interface ChartDatum {
  label: string
  value: number | null
  tooltipLabel?: string
}

/** The first series as chart points. Nulls stay nulls: a gap, not a zero. */
export function chartData(spec: ChartSpec): ChartDatum[] {
  const series = spec.series[0]
  if (!series) return []
  return series.points.map((point) => ({
    label: point.label,
    value: typeof point.value === 'number' && Number.isFinite(point.value) ? point.value : null,
    tooltipLabel: point.label,
  }))
}

/** The design-system accent the server named, or the brand colour. */
export function chartAccent(spec: ChartSpec): Accent {
  return (ACCENTS as string[]).includes(spec.accent) ? (spec.accent as Accent) : 'brand'
}

/** "kcal" reads " kcal" after a number; "/5" reads "/5". */
export function unitSuffix(unit: string): string {
  if (!unit) return ''
  return unit.startsWith('/') ? unit : ` ${unit}`
}

/**
 * What a screen reader hears instead of the picture: the title, the server's
 * summary (range, logged days, what was left out), and how many buckets had
 * nothing logged.
 */
export function chartLabel(spec: ChartSpec): string {
  const data = chartData(spec)
  const empty = data.filter((point) => point.value === null).length
  const gaps = empty > 0 && spec.bucket ? ` ${empty} of ${data.length} ${spec.bucket}s have nothing logged.` : ''
  return `${spec.title}. ${spec.summary}${gaps}`
}

/** Whether there is anything to draw at all. */
export function hasData(spec: ChartSpec): boolean {
  return chartData(spec).some((point) => point.value !== null)
}
