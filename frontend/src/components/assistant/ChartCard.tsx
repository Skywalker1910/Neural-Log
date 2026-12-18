import { ChartColumn } from 'lucide-react'

import type { ChartSpec } from '../../api/assistant'
import { chartAccent, chartData, chartLabel, hasData, unitSuffix } from '../../lib/chartSpec'
import { accentText } from '../../navigation'
import { cn } from '../../lib/cn'
import { MiniBarChart, TrendChart } from '../charts'

/**
 * A chart Pulse attached to its reply, drawn from numbers the server computed.
 *
 * The model writes a sentence or two; this card carries the data. Its caption
 * is the server's own summary - the range, how many days were logged and what
 * was left out - so the honesty rules travel with the picture, and the same
 * sentence is what a screen reader hears in place of it.
 */
export function ChartCard({ spec }: { spec: ChartSpec }) {
  const accent = chartAccent(spec)
  const data = chartData(spec)
  const unit = unitSuffix(spec.unit)
  const name = spec.series[0]?.label ?? spec.title
  const domain = spec.domain ?? undefined

  return (
    <figure
      aria-label={spec.title}
      data-chart={spec.metric}
      className="ml-9 max-w-[88%] rounded-md border border-line bg-surface-card p-3"
    >
      <div className="flex items-center gap-2">
        <ChartColumn size={14} className={cn('shrink-0', accentText[accent])} aria-hidden />
        <p className="min-w-0 flex-1 truncate text-meta font-semibold text-ink">{spec.title}</p>
        {spec.bucket && (
          <span className="shrink-0 text-caption text-ink-subtle">
            {spec.observed_days} of {spec.range.days} days logged
          </span>
        )}
      </div>
      <div role="img" aria-label={chartLabel(spec)} className="mt-2">
        {hasData(spec) ? (
          spec.type === 'bar' ? (
            <MiniBarChart data={data} accent={accent} height={140} unit={unit} name={name} domain={domain} />
          ) : (
            <TrendChart data={data} accent={accent} height={140} unit={unit} name={name} domain={domain} />
          )
        ) : (
          <p className="py-6 text-center text-meta text-ink-subtle">Nothing logged in this range.</p>
        )}
      </div>
      <figcaption className="mt-2 text-caption leading-relaxed text-ink-muted">{spec.summary}</figcaption>
    </figure>
  )
}
