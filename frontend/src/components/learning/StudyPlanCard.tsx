import { useState } from 'react'
import { Archive, CalendarRange, Check, CheckCircle2, ChevronDown, ChevronRight, RotateCcw } from 'lucide-react'
import { m } from 'motion/react'
import { Link } from 'react-router'

import { useSetStudyPlanStatus, useToggleStudyItem } from '../../api/queries'
import type { StudyPlan, StudyPlanItem } from '../../api/types'
import { cn } from '../../lib/cn'
import { spring } from '../../lib/motion'
import { Badge } from '../ui/Badge'
import { Button } from '../ui/Button'
import { Card } from '../ui/Card'
import { duration } from '../../lib/duration'
import { PACE, planWhen } from './format'

const KIND: Record<StudyPlanItem['kind'], string> = {
  learn: 'Learn',
  practice: 'Practise',
  revise: 'Revise',
  mock: 'Mock test',
}

function shortDate(iso: string) {
  return new Date(`${iso}T12:00:00`).toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
}

export function Bar({ value, label, thin }: { value: number; label: string; thin?: boolean }) {
  return (
    <div className={cn('overflow-hidden rounded-full bg-surface-raised', thin ? 'h-1' : 'h-1.5')} role="progressbar"
         aria-label={label} aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(Math.min(100, value))}>
      <m.div className="h-full rounded-full bg-learning" initial={{ width: 0 }}
             animate={{ width: `${Math.min(100, value)}%` }} transition={spring.soft} />
    </div>
  )
}

const pct = (part: number, whole: number) => (whole ? (part / whole) * 100 : 0)

function ItemRow({ item, readOnly }: { item: StudyPlanItem; readOnly: boolean }) {
  const toggle = useToggleStudyItem()
  return (
    <li className="flex items-start gap-3 py-2">
      <button
        type="button"
        role="checkbox"
        aria-checked={item.done}
        aria-label={`${item.title}: ${item.done ? 'done' : 'not done'}`}
        disabled={toggle.isPending || readOnly}
        onClick={() => toggle.mutate({ id: item.id, done: !item.done })}
        className={cn(
          'mt-0.5 flex size-5 shrink-0 items-center justify-center rounded-md border transition-colors',
          item.done ? 'border-learning bg-learning text-black' : 'border-line-strong hover:border-learning',
        )}
      >
        {item.done && <Check size={13} strokeWidth={3} aria-hidden />}
      </button>
      <span className="min-w-0 flex-1">
        <span className={cn('block text-label', item.done ? 'text-ink-subtle line-through' : 'text-ink')}>
          {item.title}
        </span>
        <span className="block text-caption text-ink-subtle">
          {KIND[item.kind]} · {duration(item.minutes)}{item.detail ? ` · ${item.detail}` : ''}
        </span>
      </span>
    </li>
  )
}

/**
 * One plan in full, on the plans page: progress, this week's items to tick,
 * every other week behind a toggle, and what you can do with the plan.
 */
export function PlanCard({ plan, defaultOpen = false }: { plan: StudyPlan; defaultOpen?: boolean }) {
  const [open, setOpen] = useState(defaultOpen)
  const status = useSetStudyPlanStatus()
  const active = plan.status === 'active'
  const week = active ? plan.weeks.find((entry) => entry.week === plan.current_week) : undefined
  const rest = plan.weeks.filter((entry) => entry !== week)

  return (
    <div data-entity={`study_plans:${plan.id}`} id={`plan-${plan.id}`} className="min-w-0 scroll-mt-24 rounded-xl">
      <Card
        title={plan.title}
        subtitle={`${planWhen(plan)} · ${PACE[plan.pace]} · ${shortDate(plan.start_date)} – ${shortDate(plan.end_date)}`}
        icon={CalendarRange}
        accent="learning"
        action={
          <div className="flex gap-1">
            {active ? (
              <>
                <Button variant="ghost" size="sm" icon={CheckCircle2} disabled={status.isPending}
                        onClick={() => status.mutate({ id: plan.id, status: 'done' })}
                        aria-label={`Mark ${plan.title} done`}>
                  Done
                </Button>
                <Button variant="ghost" size="sm" icon={Archive} disabled={status.isPending}
                        onClick={() => status.mutate({ id: plan.id, status: 'archived' })}
                        aria-label={`Archive ${plan.title}`}>
                  Archive
                </Button>
              </>
            ) : (
              <Button variant="ghost" size="sm" icon={RotateCcw} disabled={status.isPending}
                      onClick={() => status.mutate({ id: plan.id, status: 'active' })}
                      aria-label={`Restore ${plan.title}`}>
                Restore
              </Button>
            )}
          </div>
        }
      >
        <p className="mb-3 flex flex-wrap items-center gap-2 text-meta text-ink-muted">
          <Badge tone="neutral">{plan.subject}</Badge>
          {plan.level && <span className="capitalize">{plan.level}</span>}
          {plan.goal && <span>· Goal: {plan.goal}</span>}
        </p>
        <div className="grid gap-3 sm:grid-cols-2">
          {active && (
            <div>
              <p className="mb-1.5 flex justify-between text-caption text-ink-subtle">
                <span>This week</span>
                <span className="tabular-nums">{duration(plan.this_week_minutes)} of {duration(plan.this_week_planned)}</span>
              </p>
              <Bar label="Studied this week" value={pct(plan.this_week_minutes, plan.this_week_planned)} />
            </div>
          )}
          <div>
            <p className="mb-1.5 flex justify-between text-caption text-ink-subtle">
              <span>Whole plan</span>
              <span className="tabular-nums">{plan.items_done} of {plan.items_total} done</span>
            </p>
            <Bar label="Plan items done" value={pct(plan.items_done, plan.items_total)} />
          </div>
        </div>

        {week && (
          <>
            <h4 className="mt-4 text-caption uppercase tracking-[0.14em] text-ink-subtle">Week {week.week} · this week</h4>
            <ul className="divide-y divide-line">
              {week.items.map((item) => <ItemRow key={item.id} item={item} readOnly={false} />)}
            </ul>
          </>
        )}

        {rest.length > 0 && (
          <button type="button" onClick={() => setOpen((current) => !current)} aria-expanded={open}
                  className="mt-2 flex items-center gap-1 text-meta text-ink-muted hover:text-ink">
            <ChevronDown size={14} className={cn('transition-transform', open && 'rotate-180')} aria-hidden />
            {open ? 'Hide the other weeks' : week ? 'Every week' : 'Show the weeks'}
          </button>
        )}
        {open && (
          <div className="mt-2 grid gap-3">
            {rest.map((entry) => (
              <div key={entry.week}>
                <h4 className="text-caption uppercase tracking-[0.14em] text-ink-subtle">
                  Week {entry.week} · {entry.items.filter((item) => item.done).length} of {entry.items.length} done
                </h4>
                <ul className="divide-y divide-line">
                  {entry.items.map((item) => <ItemRow key={item.id} item={item} readOnly={!active} />)}
                </ul>
              </div>
            ))}
          </div>
        )}
      </Card>
    </div>
  )
}

/** One plan as a line on the Learning dashboard; the whole row opens it. */
export function PlanSummary({ plan }: { plan: StudyPlan }) {
  return (
    <Link
      to={`/learning/plans?plan=${plan.id}`}
      data-entity={`study_plans:${plan.id}`}
      className="group flex items-center gap-3 rounded-lg border border-line bg-surface-base/60 px-3 py-2.5 transition-colors hover:border-learning/50"
    >
      <span className="min-w-0 flex-1">
        <span className="flex items-baseline justify-between gap-2">
          <span className="truncate text-label text-ink">{plan.title}</span>
          <span className="shrink-0 text-caption tabular-nums text-ink-subtle">
            {duration(plan.this_week_minutes)} / {duration(plan.this_week_planned)}
          </span>
        </span>
        <span className="mb-1.5 block truncate text-caption text-ink-subtle">
          {planWhen(plan)} · {PACE[plan.pace]} · {plan.items_done} of {plan.items_total} done
        </span>
        <Bar thin label={`${plan.title}: studied this week`} value={pct(plan.this_week_minutes, plan.this_week_planned)} />
      </span>
      <ChevronRight size={16} className="shrink-0 text-ink-subtle transition-transform group-hover:translate-x-0.5" aria-hidden />
    </Link>
  )
}
