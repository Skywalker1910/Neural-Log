import { m } from 'motion/react'
import { ArrowLeft, Pencil, Trash2 } from 'lucide-react'
import { Link } from 'react-router'

import type { LearningSummary, LearningTopic } from '../../api/types'
import { cn } from '../../lib/cn'
import { spring } from '../../lib/motion'
import { accentStroke } from '../../navigation'
import { hoursMinutes } from '../../lib/duration'
import { toAccent } from './format'
import { Badge } from '../ui/Badge'
import { Button } from '../ui/Button'

/** The way back from a Learning sub-page, where the header's actions go. */
export function BackToLearning() {
  return (
    <Link to="/learning" className="flex items-center gap-2 text-meta text-ink-muted hover:text-ink">
      <ArrowLeft size={16} aria-hidden /> Learning
    </Link>
  )
}

/** A bar coloured by an area's accent, relative to the biggest in its list. */
export function AccentBar({ value, max, accent, delay = 0 }: { value: number; max: number; accent: string | null | undefined; delay?: number }) {
  // No accent (Unfiled) is drawn neutral, not in the default learning colour.
  const colour = accent ? accentStroke[toAccent(accent)] : 'var(--color-ink-subtle)'
  return (
    <div className="h-2 flex-1 overflow-hidden rounded-full bg-surface-raised">
      {/*
        Coloured from accentStroke's CSS variable rather than a Tailwind class:
        the accent is data from the server, and Tailwind only emits classes it
        can see as literal strings.
      */}
      <m.div
        className="h-full rounded-full"
        style={{ backgroundColor: colour }}
        initial={{ width: 0 }}
        animate={{ width: `${max ? (value / max) * 100 : 0}%` }}
        transition={{ ...spring.soft, delay }}
      />
    </div>
  )
}

/**
 * Where the hours actually went, by topic.
 *
 * Bars are relative to the biggest topic rather than to a target - there is no
 * "correct" split between topics, only the one you chose.
 */
export function TopicDistribution({ rows }: { rows: LearningSummary['by_topic'] }) {
  const max = Math.max(...rows.map((row) => row.minutes), 1)
  const total = rows.reduce((sum, row) => sum + row.minutes, 0)

  return (
    <div className="flex flex-col gap-2">
      {rows.map((row, index) => (
        <div key={`${row.area}-${row.topic}`} className="flex items-center gap-3">
          <span className="w-32 shrink-0 truncate text-meta text-ink-muted"
                title={row.area ? `${row.area} · ${row.topic}` : row.topic}>
            {row.topic}
          </span>
          <AccentBar value={row.minutes} max={max} accent={row.accent} delay={index * 0.04} />
          <span className="tabular w-24 shrink-0 text-right text-meta text-ink-subtle">
            {hoursMinutes(row.minutes)}
            {total > 0 && ` (${Math.round((row.minutes / total) * 100)}%)`}
          </span>
        </div>
      ))}
    </div>
  )
}

export function TopicRow({
  topic, onStudy, onEdit, onRemove,
}: {
  topic: LearningTopic
  onStudy: () => void
  onEdit: () => void
  onRemove: () => void
}) {
  return (
    // min-w-0 because a grid item defaults to min-width:auto, so without it this
    // row refuses to shrink below its three buttons plus the topic name and
    // pushes the whole page into horizontal scroll on a phone.
    <div data-entity={`learning_topics:${topic.id}`}
         className="flex min-w-0 items-center gap-2 rounded-md border border-line bg-surface-base px-3 py-2">
      <span className="min-w-0 flex-1">
        <span className="flex items-center gap-2">
          <span className="truncate text-label text-ink">{topic.name}</span>
          {topic.status !== 'active' && (
            <Badge tone={topic.status === 'done' ? 'success' : 'neutral'}>
              {topic.status}
            </Badge>
          )}
        </span>
        <span className="block truncate text-meta text-ink-subtle">
          {hoursMinutes(topic.total_minutes)} · {topic.session_count ?? 0} session
          {topic.session_count === 1 ? '' : 's'}
          {topic.last_studied && ` · last ${topic.last_studied}`}
        </span>
      </span>
      <Button size="sm" variant="ghost" icon={Pencil} className="shrink-0"
              aria-label={`Edit ${topic.name}`} onClick={onEdit} />
      <Button size="sm" variant="ghost" icon={Trash2} className="shrink-0"
              aria-label={`Archive ${topic.name}`} onClick={onRemove} />
      <Button size="sm" variant="secondary" className="shrink-0" onClick={onStudy}>
        Study
      </Button>
    </div>
  )
}

/** A row of tabs, as on Analytics. */
export function Tabs<T extends string>({ label, value, options, onChange }: {
  label: string
  value: T
  options: { value: T; label: string; count?: number }[]
  onChange: (next: T) => void
}) {
  return (
    <div role="tablist" aria-label={label}
         className="flex max-w-full flex-wrap self-start rounded-md border border-line bg-surface-card p-0.5">
      {options.map((option) => {
        const active = option.value === value
        return (
          <button key={option.value} type="button" role="tab" aria-selected={active}
                  onClick={() => onChange(option.value)}
                  className={cn(
                    'shrink-0 rounded-pill px-3.5 py-1.5 text-meta font-medium transition-colors duration-200 ease-apple',
                    active ? 'bg-surface-raised text-ink' : 'text-ink-muted hover:text-ink',
                  )}>
            {option.label}
            {option.count != null && <span className="ml-1.5 tabular-nums text-ink-subtle">{option.count}</span>}
          </button>
        )
      })}
    </div>
  )
}
