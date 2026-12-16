import { useState } from 'react'
import { Archive, CalendarRange, Check, ChevronDown, Sparkles } from 'lucide-react'
import { m } from 'motion/react'

import { useAssistantState, useSetStudyPlanStatus, useStudyPlans, useToggleStudyItem } from '../../api/queries'
import type { StudyPlan, StudyPlanItem } from '../../api/types'
import { openAssistant } from '../../lib/assistantBus'
import { cn } from '../../lib/cn'
import { spring } from '../../lib/motion'
import { Button } from '../ui/Button'
import { Card } from '../ui/Card'

const PACE: Record<StudyPlan['pace'], string> = {
  thorough: 'Thorough',
  crash: 'Crash course',
  exam: 'Exam revision',
}
const KIND: Record<StudyPlanItem['kind'], string> = {
  learn: 'Learn',
  practice: 'Practise',
  revise: 'Revise',
  mock: 'Mock test',
}

function duration(minutes: number) {
  const hours = Math.floor(minutes / 60)
  const rest = Math.round(minutes % 60)
  if (!hours) return `${rest}m`
  return rest ? `${hours}h ${rest}m` : `${hours}h`
}

function shortDate(iso: string) {
  return new Date(`${iso}T12:00:00`).toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
}

function Bar({ value, label }: { value: number; label: string }) {
  return (
    <div className="h-1.5 overflow-hidden rounded-full bg-surface-raised" role="progressbar" aria-label={label}
         aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(value)}>
      <m.div className="h-full rounded-full bg-learning" initial={{ width: 0 }}
             animate={{ width: `${Math.min(100, value)}%` }} transition={spring.soft} />
    </div>
  )
}

function ItemRow({ item }: { item: StudyPlanItem }) {
  const toggle = useToggleStudyItem()
  return (
    <li className="flex items-start gap-3 py-2">
      <button
        type="button"
        role="checkbox"
        aria-checked={item.done}
        aria-label={`${item.title}: ${item.done ? 'done' : 'not done'}`}
        disabled={toggle.isPending}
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

function PlanCard({ plan }: { plan: StudyPlan }) {
  const [open, setOpen] = useState(false)
  const status = useSetStudyPlanStatus()
  const week = plan.weeks.find((entry) => entry.week === plan.current_week)
  const finished = plan.current_week > plan.week_count

  return (
    <div data-entity={`study_plans:${plan.id}`} className="rounded-xl">
      <Card
        title={plan.title}
        subtitle={`${finished ? 'Finished' : `Week ${plan.current_week} of ${plan.week_count}`} · ${PACE[plan.pace]} · ${shortDate(plan.start_date)} – ${shortDate(plan.end_date)}`}
        icon={CalendarRange}
        accent="learning"
        action={
          <Button variant="ghost" size="sm" icon={Archive} disabled={status.isPending}
                  onClick={() => status.mutate({ id: plan.id, status: finished ? 'done' : 'archived' })}
                  title={finished ? 'Mark the plan done' : 'Archive this plan'}>
            {finished ? 'Done' : 'Archive'}
          </Button>
        }
      >
        {plan.goal && <p className="mb-3 text-meta text-ink-muted">Goal: {plan.goal}</p>}
        <div className="grid gap-3 sm:grid-cols-2">
          <div>
            <p className="mb-1.5 flex justify-between text-caption text-ink-subtle">
              <span>This week</span>
              <span className="tabular-nums">{duration(plan.this_week_minutes)} of {duration(plan.this_week_planned)}</span>
            </p>
            <Bar label="Studied this week" value={plan.this_week_planned ? (plan.this_week_minutes / plan.this_week_planned) * 100 : 0} />
          </div>
          <div>
            <p className="mb-1.5 flex justify-between text-caption text-ink-subtle">
              <span>Whole plan</span>
              <span className="tabular-nums">{plan.items_done} of {plan.items_total} done</span>
            </p>
            <Bar label="Plan items done" value={plan.items_total ? (plan.items_done / plan.items_total) * 100 : 0} />
          </div>
        </div>

        {week && (
          <>
            <h4 className="mt-4 text-caption uppercase tracking-[0.14em] text-ink-subtle">Week {week.week}</h4>
            <ul className="divide-y divide-line">
              {week.items.map((item) => <ItemRow key={item.id} item={item} />)}
            </ul>
          </>
        )}

        <button type="button" onClick={() => setOpen((current) => !current)} aria-expanded={open}
                className="mt-2 flex items-center gap-1 text-meta text-ink-muted hover:text-ink">
          <ChevronDown size={14} className={cn('transition-transform', open && 'rotate-180')} aria-hidden />
          {open ? 'Hide the other weeks' : 'Every week'}
        </button>
        {open && (
          <div className="mt-2 grid gap-3">
            {plan.weeks.filter((entry) => entry.week !== plan.current_week).map((entry) => (
              <div key={entry.week}>
                <h4 className="text-caption uppercase tracking-[0.14em] text-ink-subtle">
                  Week {entry.week} · {entry.items.filter((item) => item.done).length} of {entry.items.length} done
                </h4>
                <ul className="divide-y divide-line">
                  {entry.items.map((item) => <ItemRow key={item.id} item={item} />)}
                </ul>
              </div>
            ))}
          </div>
        )}
      </Card>
    </div>
  )
}

/**
 * Study plans made with Pulse, on the Learning page.
 *
 * Progress is the record, not the checkboxes alone: "this week" is the time
 * logged on the plan's topics, however it was logged. The checkboxes are for
 * the items themselves, and logging a session from a plan item in chat ticks
 * it for you.
 */
export function StudyPlans() {
  const plans = useStudyPlans()
  const assistant = useAssistantState()
  const list = plans.data?.plans ?? []

  if (plans.isLoading || plans.isError) return null
  if (!list.length) {
    if (!assistant.data?.configured) return null
    return (
      <Card title="Study plan" icon={CalendarRange} accent="learning"
            subtitle="A week-by-week plan for a subject or an exam">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <p className="text-meta text-ink-muted">
            Tell Pulse what you are studying and how much time you have. It works out whether that is a
            thorough plan, a crash course or exam revision.
          </p>
          <Button variant="secondary" size="sm" icon={Sparkles}
                  onClick={() => openAssistant({ kind: 'general', message: 'Make me a study plan.' })}>
            Plan with Pulse
          </Button>
        </div>
      </Card>
    )
  }
  return (
    <div className="grid gap-4">
      {list.map((plan) => <PlanCard key={plan.id} plan={plan} />)}
    </div>
  )
}
