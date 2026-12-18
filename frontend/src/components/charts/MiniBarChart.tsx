import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'

import { usePrefersReducedMotion } from '../../lib/usePrefersReducedMotion'
import { accentStroke, type Accent } from '../../navigation'
import { axisTick, gridStroke, tooltipStyles } from './chartTheme'

export interface BarDatum {
  label: string
  /** null is nothing logged: no bar, not a zero-height one that reads as "none". */
  value: number | null
}

interface MiniBarChartProps {
  data: BarDatum[]
  accent?: Accent
  height?: number
  /** Appended in the tooltip, e.g. " kg". */
  unit?: string
  name?: string
  domain?: [number, number]
}

/** Same compacting as TrendChart, so a four-figure axis does not overflow. */
function compact(value: number): string {
  if (Math.abs(value) < 1000) return String(value)
  const thousands = value / 1000
  return `${thousands % 1 === 0 ? thousands : thousands.toFixed(1)}k`
}

function shorten(label: string): string {
  return label.length > 14 ? `${label.slice(0, 13)}…` : label
}

/**
 * A small bar chart for totals and comparisons: study minutes per week, this
 * week against last, records by exercise. Same chrome as TrendChart.
 */
export function MiniBarChart({ data, accent = 'brand', height = 160, unit = '', name = 'Value', domain }: MiniBarChartProps) {
  const reducedMotion = usePrefersReducedMotion()
  const colour = accentStroke[accent]
  return (
    <ResponsiveContainer width="100%" height={height}>
      <BarChart data={data} margin={{ top: 8, right: 8, bottom: 0, left: -8 }}>
        <CartesianGrid stroke={gridStroke} vertical={false} />
        {/* Every label when there are few bars (two periods, three groups);
            thinned when there are many. Long names are cut, the tooltip has them whole. */}
        <XAxis dataKey="label" tick={axisTick} tickLine={false} axisLine={false} minTickGap={8}
               interval={data.length <= 4 ? 0 : 'preserveStartEnd'} tickFormatter={shorten} />
        <YAxis tick={axisTick} tickLine={false} axisLine={false} width={44} tickFormatter={compact}
               domain={domain ?? [0, 'auto']} allowDecimals={!domain} />
        <Tooltip
          {...tooltipStyles}
          cursor={{ fill: 'var(--color-surface-overlay)' }}
          formatter={(value) => [value === null ? 'nothing logged' : `${Number(value).toLocaleString()}${unit}`, name]}
        />
        <Bar dataKey="value" name={name} fill={colour} radius={[4, 4, 0, 0]} maxBarSize={36}
             isAnimationActive={!reducedMotion} />
      </BarChart>
    </ResponsiveContainer>
  )
}
