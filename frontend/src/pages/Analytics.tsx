import { useMemo, useRef, useState } from 'react'
import { useNavigate } from 'react-router'
import { CalendarDays, ChartLine, Download, Gauge, Target, TrendingDown, TrendingUp } from 'lucide-react'

import { useAnalytics } from '../api/queries'
import type { AnalyticsMetric, AnalyticsPeriod } from '../api/types'
import { AttributeRadar, CalendarHeatmap, TrendChart } from '../components/charts'
import { PageHeader } from '../components/layout/PageHeader'
import { Badge } from '../components/ui/Badge'
import { Button } from '../components/ui/Button'
import { Card } from '../components/ui/Card'
import { EmptyState } from '../components/ui/EmptyState'
import { QueryBoundary } from '../components/ui/QueryBoundary'
import { Reveal, RevealGroup } from '../components/ui/Reveal'
import { SkeletonGrid } from '../components/ui/Skeleton'
import { cn } from '../lib/cn'
import { accentText } from '../navigation'
import { shortDate } from '../lib/date'
import { duration } from '../lib/duration'

const PERIODS: { value: AnalyticsPeriod; label: string }[] = [
  { value: '7', label: '7 days' },
  { value: '30', label: '30 days' },
  { value: '90', label: '90 days' },
  { value: '365', label: 'Year' },
  { value: 'all', label: 'All time' },
]

/**
 * Render a metric in its own terms.
 *
 * Minutes are the obvious trap: the API stores them because that is what gets
 * logged, but "470 min" of sleep is a number you have to do arithmetic on before
 * it means anything, and "7h 50m" is not.
 */
function format(metric: AnalyticsMetric, raw: number | null): string {
  if (raw === null) return '—'
  if (metric.key === 'sleep_minutes' || metric.key === 'study_minutes') return duration(raw)
  return raw.toLocaleString(undefined, { maximumFractionDigits: 1 }) + metric.unit
}

/**
 * How to read the number above it.
 *
 * An average over 9 of 30 days is a different claim from an average over 30, and
 * the figure alone cannot tell you which you are looking at. This is the line
 * that keeps the dashboard honest rather than merely confident.
 */
function coverage(metric: AnalyticsMetric): string {
  if (metric.observed_days === 0) return 'Nothing logged yet'
  const noun = metric.aggregate === 'avg' ? 'averaged over' : 'across'
  return `${noun} ${metric.observed_days} of ${metric.days} days`
}

function PeriodPicker({
  value,
  onChange,
}: {
  value: AnalyticsPeriod
  onChange: (next: AnalyticsPeriod) => void
}) {
  return (
    <div
      role="tablist"
      aria-label="Period"
      className="flex max-w-full flex-wrap rounded-md border border-line bg-surface-card p-0.5"
    >
      {PERIODS.map((period) => {
        const active = period.value === value
        return (
          <button
            key={period.value}
            type="button"
            role="tab"
            aria-selected={active}
            onClick={() => onChange(period.value)}
            className={cn(
              'shrink-0 rounded-pill px-3.5 py-1.5 text-meta font-medium transition-colors duration-200 ease-apple',
              active ? 'bg-surface-raised text-ink' : 'text-ink-muted hover:text-ink',
            )}
          >
            {period.label}
          </button>
        )
      })}
    </div>
  )
}

/**
 * Every number for the period in one list.
 *
 * It used to be a box per metric, each with its own comparison and coverage
 * line - eleven boxes before the first chart. A row per metric reads faster
 * and leaves the right half of the page for the two pictures. Picking a row
 * charts it below.
 */
function StatList({ metrics, selected, onSelect }: {
  metrics: AnalyticsMetric[]
  selected: string | undefined
  onSelect: (key: string) => void
}) {
  return (
    <ul className="-mx-2 flex flex-col divide-y divide-line" aria-label="Your numbers">
      {metrics.map((metric) => {
        // Only a real comparison gets an arrow: no previous data is not "no change".
        const delta = metric.delta_pct
        const hasDelta = typeof delta === 'number' && delta !== 0
        const DeltaIcon = hasDelta && delta > 0 ? TrendingUp : TrendingDown
        const active = metric.key === selected
        return (
          <li key={metric.key}>
            <button
              type="button"
              aria-pressed={active}
              onClick={() => onSelect(metric.key)}
              className={cn(
                'flex min-h-12 w-full min-w-0 items-center gap-3 rounded-md px-2 py-2 text-left transition-colors',
                active ? 'bg-surface-base' : 'hover:bg-surface-base/60',
              )}
            >
              <span className={cn('size-2 shrink-0 rounded-full bg-current', accentText[metric.accent])} aria-hidden />
              <span className="min-w-0 flex-1">
                <span className="block truncate text-label text-ink">{metric.label}</span>
                <span className="block truncate text-caption text-ink-subtle">{coverage(metric)}</span>
              </span>
              <span className="flex shrink-0 flex-col items-end">
                <span className="tabular text-section font-semibold text-ink">{format(metric, metric.value)}</span>
                {hasDelta ? (
                  <span className={cn('tabular inline-flex items-center gap-0.5 text-caption',
                                      delta > 0 ? 'text-success' : 'text-danger')}>
                    <DeltaIcon size={12} aria-hidden />
                    {delta > 0 ? '+' : ''}{delta}%
                    <span className="sr-only"> vs previous</span>
                  </span>
                ) : (
                  <span className="text-caption text-ink-subtle">no comparison</span>
                )}
              </span>
            </button>
          </li>
        )
      })}
    </ul>
  )
}

export function Analytics() {
  const [period, setPeriod] = useState<AnalyticsPeriod>('30')
  const [focus, setFocus] = useState('daily_score')
  const query = useAnalytics(period)
  const navigate = useNavigate()
  const trendRef = useRef<HTMLDivElement>(null)

  function chart(key: string) {
    setFocus(key)
    // On one column the chart is below everything else; bring it to the tap.
    if (window.matchMedia('(max-width: 1023px)').matches) {
      trendRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' })
    }
  }

  const data = query.data
  const selected = useMemo(
    () => data?.metrics.find((metric) => metric.key === focus) ?? data?.metrics[0],
    [data, focus],
  )

  const trend = useMemo(
    () =>
      selected?.series.map((point) => ({
        label: shortDate(point.date),
        value: point.value,
      })) ?? [],
    [selected],
  )

  const radar = useMemo(
    () =>
      data?.attributes
        .filter((attribute) => attribute.score !== null)
        .map((attribute) => ({
          attribute: attribute.attribute,
          value: attribute.score ?? 0,
          previous: attribute.previous ?? undefined,
        })) ?? [],
    [data],
  )

  return (
    <>
      <PageHeader
        illustration="analytics"
        title="Analytics"
        description="Long-range trends across every workspace, measured only on the days you logged."
        icon={ChartLine}
        accent="learning"
        actions={
          <div className="flex min-w-0 flex-wrap items-center gap-2">
            <PeriodPicker value={period} onChange={setPeriod} />
            <Button
              variant="secondary"
              icon={Download}
              onClick={() => {
                window.location.href = '/api/export/excel'
              }}
            >
              Export
            </Button>
          </div>
        }
      />

      <QueryBoundary query={query} loading={<SkeletonGrid />}>
        {(payload) => (
          <RevealGroup className="flex flex-col gap-4" step={0.05}>
            <Reveal>
              <p className="text-meta text-ink-subtle">
                {payload.range.label} — {shortDate(payload.range.start)} to{' '}
                {shortDate(payload.range.end)}. Compared against{' '}
                {shortDate(payload.previous.start)} to {shortDate(payload.previous.end)}.{' '}
                {payload.days_logged} of {payload.range.days} days logged.
              </p>
            </Reveal>

            {/* Left: every number. Right: adherence, then attributes. Below: the line. */}
            <div className="grid gap-4 lg:grid-cols-2">
              <Reveal className="lg:row-span-2">
                <Card
                  title="Your numbers"
                  subtitle="Tap one to chart it below"
                  icon={Gauge}
                  accent="learning"
                  className="h-full"
                >
                  <StatList metrics={payload.metrics} selected={selected?.key} onSelect={chart} />
                </Card>
              </Reveal>

              <Reveal>
                <Card
                  title="Adherence"
                  subtitle="How much of your Path you completed, day by day"
                  icon={CalendarDays}
                  accent="lifestyle"
                >
                  {payload.days_logged > 0 ? (
                    <CalendarHeatmap
                      cells={payload.calendar}
                      onSelect={(date) => navigate(`/today?date=${date}`)}
                    />
                  ) : (
                    <EmptyState
                      icon={CalendarDays}
                      title="No days logged in this period"
                      description="Run through your Path and the squares start filling in."
                    />
                  )}
                </Card>
              </Reveal>

              <Reveal>
                <Card
                  title="Attributes"
                  subtitle={`Now, against ${shortDate(payload.range.start)}`}
                  icon={Target}
                  accent="goals"
                >
                  {radar.length > 0 ? (
                    <>
                      <AttributeRadar data={radar} compareLabel="Period start" height={280} />
                      <div className="mt-4 flex flex-wrap gap-2">
                        {payload.attributes
                          .filter((attribute) => attribute.delta !== null && attribute.delta !== 0)
                          .map((attribute) => (
                            <Badge
                              key={attribute.attribute}
                              tone={(attribute.delta ?? 0) > 0 ? 'success' : 'warning'}
                            >
                              {attribute.attribute} {(attribute.delta ?? 0) > 0 ? '+' : ''}
                              {attribute.delta}
                            </Badge>
                          ))}
                      </div>
                    </>
                  ) : (
                    <EmptyState
                      icon={Target}
                      title="Attributes are still forming"
                      description="They need a few days of history before a score means anything."
                    />
                  )}
                </Card>
              </Reveal>
            </div>

            <Reveal>
              <div ref={trendRef} className="scroll-mt-20">
              <Card
                title={selected?.label ?? 'Trend'}
                subtitle={selected ? coverage(selected) : undefined}
                icon={ChartLine}
                accent={selected?.accent ?? 'learning'}
                action={
                  <select
                    value={selected?.key}
                    onChange={(event) => setFocus(event.target.value)}
                    aria-label="Metric to chart"
                    className="h-8 rounded-md border border-line bg-surface-raised px-2 text-meta text-ink"
                  >
                    {payload.metrics.map((metric) => (
                      <option key={metric.key} value={metric.key}>
                        {metric.label}
                      </option>
                    ))}
                  </select>
                }
              >
                {selected && selected.observed_days > 0 ? (
                  <TrendChart
                    data={trend}
                    accent={selected.accent}
                    name={selected.label}
                    unit={selected.unit}
                    domain={selected.domain ?? undefined}
                    height={260}
                  />
                ) : (
                  <EmptyState
                    icon={ChartLine}
                    title="Nothing logged for this yet"
                    description="Log a few days and the line starts drawing. Gaps stay gaps — a day you didn't log isn't a zero."
                  />
                )}
              </Card>
              </div>
            </Reveal>

          </RevealGroup>
        )}
      </QueryBoundary>
    </>
  )
}
