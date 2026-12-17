import { useMemo, useState } from 'react'
import { m } from 'motion/react'
import { Link } from 'react-router'
import {
  ArrowRight, BookOpen, Brain, CalendarRange, Clock, Flame, FolderTree, Plus, Sparkles, Target, Trash2,
} from 'lucide-react'

import type { LearningArea, LearningSession, LearningSummary } from '../api/types'
import {
  useAssistantState, useDeleteSession, useLearningAreas, useLearningSummary, useLearningTopics,
  useStudyPlans,
} from '../api/queries'
import { AreaEditor } from '../components/learning/TopicEditor'
import { SessionLogger } from '../components/learning/SessionLogger'
import { PlanSummary } from '../components/learning/StudyPlanCard'
import { AccentBar } from '../components/learning/parts'
import { toAccent } from '../components/learning/format'
import { hoursMinutes } from '../lib/duration'
import { TrendChart } from '../components/charts'
import { PageHeader } from '../components/layout/PageHeader'
import { AnimatedNumber } from '../components/ui/AnimatedNumber'
import { Button } from '../components/ui/Button'
import { Card } from '../components/ui/Card'
import { DataTable, type Column } from '../components/ui/DataTable'
import { EmptyState } from '../components/ui/EmptyState'
import { QueryBoundary } from '../components/ui/QueryBoundary'
import { Reveal, RevealGroup } from '../components/ui/Reveal'
import { SkeletonGrid } from '../components/ui/Skeleton'
import { planWithPulse } from '../lib/assistantBus'
import { cn } from '../lib/cn'
import { shiftISO, shortDate, todayISO } from '../lib/date'
import { isLocked } from '../lib/lock'
import { RECENT_ROWS, SeeAllLink } from '../components/ui/SeeAllLink'
import { spring } from '../lib/motion'
import { accentText } from '../navigation'
import { ViaAssistant } from '../components/assistant/ViaAssistant'

/*
  Learning follows Home's layout: a 2x2 grid that answers, in order, how this
  week is going, how the last month has gone, what the plans ask of you, and
  where the time is going - then the recent sessions underneath. Managing
  plans, areas and topics happens on their own pages, so the dashboard stays
  the same size however many of them there are.
*/

/** How many plans and areas a quadrant shows before "see all". */
const PLAN_ROWS = 3
const AREA_ROWS = 5

function PanelLink({ to, children }: { to: string; children: string }) {
  return (
    <Link to={to}
          className="inline-flex h-8 items-center gap-1.5 rounded-md px-2.5 text-meta text-ink-muted transition-colors hover:bg-surface-raised hover:text-ink">
      {children} <ArrowRight size={14} aria-hidden />
    </Link>
  )
}

/** Quadrant one: this week against the goal, and the numbers that sit behind it. */
function WeekPanel({ totals }: { totals: LearningSummary['totals'] }) {
  const pct = totals.weekly_target_minutes
    ? Math.min(100, (totals.this_week_minutes / totals.weekly_target_minutes) * 100) : 0
  const stats = [
    {
      label: 'Streak', icon: Flame, tone: 'text-discipline',
      value: totals.streak_days ?? 0, unit: totals.streak_days === 1 ? 'day' : 'days', note: 'Days in a row',
    },
    {
      label: 'Block depth', icon: Target, tone: 'text-goals',
      value: totals.depth_pct, unit: '%', note: `Of a ${totals.target_block_minutes}m deep block`,
    },
    {
      label: 'All time', icon: BookOpen, tone: 'text-learning',
      text: hoursMinutes(totals.minutes), note: `${totals.sessions} session${totals.sessions === 1 ? '' : 's'}`,
    },
  ]
  return (
    <Card title="This week" subtitle="Study time against your weekly goal" icon={Clock} accent="learning"
          className="flex h-full flex-col" bodyClassName="flex flex-1 flex-col justify-around gap-8 py-6">
      <div>
        <div className="mb-2 flex items-baseline justify-between gap-3">
          <p className="tabular text-metric font-semibold text-ink">
            {hoursMinutes(totals.this_week_minutes)}
            <span className="ml-2 text-label font-normal text-ink-subtle">
              of {hoursMinutes(totals.weekly_target_minutes)}
            </span>
          </p>
          <p className="tabular text-meta text-ink-muted">{Math.round(pct)}%</p>
        </div>
        <div className="h-2.5 overflow-hidden rounded-full bg-surface-raised" role="progressbar"
             aria-label="Weekly goal" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(pct)}>
          <m.div className="h-full rounded-full bg-learning" initial={{ width: 0 }}
                 animate={{ width: `${pct}%` }} transition={spring.soft} />
        </div>
      </div>

      <div className="grid grid-cols-3 divide-x divide-line">
        {stats.map(({ label, icon: Icon, tone, value, unit, text, note }) => (
          <div key={label} className="min-w-0 px-2 first:pl-0 last:pr-0 sm:px-5">
            <p className="flex items-center gap-1.5 text-meta text-ink-muted">
              <Icon size={14} className={tone} aria-hidden />
              <span className="truncate">{label}</span>
            </p>
            <p className="mt-1 tabular text-section font-semibold text-ink sm:text-metric">
              {text ?? (value == null ? '—' : (
                <>
                  <AnimatedNumber value={value} />
                  <span className="ml-1 text-meta font-normal text-ink-subtle">{unit}</span>
                </>
              ))}
            </p>
            <p className="truncate text-meta text-ink-subtle" title={note}>{note}</p>
          </div>
        ))}
      </div>
    </Card>
  )
}

/** Quadrant two: the last month, day by day. */
function TimePanel({ data, onLog }: { data: LearningSummary; onLog: () => void }) {
  /*
    Days with no study are filled in as zero rather than left out: the endpoint
    only returns days with sessions, and plotting that directly draws a line
    from one study day to the next, so a rest day looks like continuity. The
    fill runs only between the first and last logged day - extending it back
    would invent a history of not studying before you started.
  */
  const trend = useMemo(() => {
    const days = data.by_day
    if (days.length === 0) return []
    const minutesByDate = new Map(days.map((point) => [point.date, point.minutes]))
    const points: { label: string; value: number }[] = []
    let cursor = days[0].date
    const last = days[days.length - 1].date
    // Bounded so a corrupt date cannot spin here.
    for (let guard = 0; cursor <= last && guard < 400; guard += 1) {
      points.push({
        label: shortDate(cursor),
        value: Math.round(((minutesByDate.get(cursor) ?? 0) / 60) * 10) / 10,
      })
      cursor = shiftISO(cursor, 1)
    }
    return points
  }, [data.by_day])

  return (
    <Card title="Study time" subtitle="Hours per day, last 30 days" icon={Clock} accent="learning" className="h-full">
      {trend.length === 0 ? (
        <EmptyState
          icon={Brain}
          title="Nothing studied yet"
          description="Log a session and Knowledge stops being a guess. Add start and end times and Focus becomes measurable too."
          action={<Button variant="primary" icon={Plus} onClick={onLog}>Study session</Button>}
        />
      ) : (
        <TrendChart data={trend} accent="learning" unit="h" name="Studied" height={280} />
      )}
    </Card>
  )
}

/** Quadrant three: plans on the go, each a line that opens it. */
function PlansPanel() {
  const plans = useStudyPlans()
  const assistant = useAssistantState()
  const list = plans.data?.plans ?? []
  const canPlan = Boolean(assistant.data?.configured)

  return (
    <Card title="Study plans" icon={CalendarRange} accent="learning" className="flex h-full flex-col"
          bodyClassName="flex flex-1 flex-col gap-3"
          subtitle={list.length ? `${list.length} on the go` : 'A week-by-week plan for a subject or an exam'}
          action={<PanelLink to="/learning/plans">All plans</PanelLink>}>
      {list.length === 0 ? (
        <p className="text-meta text-ink-muted">
          {canPlan
            ? 'Tell Pulse what you are studying and how much time you have. It works out whether that is a thorough plan, a crash course or exam revision.'
            : 'No plans on the go.'}
        </p>
      ) : (
        <div className="flex flex-col gap-2">
          {list.slice(0, PLAN_ROWS).map((plan) => <PlanSummary key={plan.id} plan={plan} />)}
          {list.length > PLAN_ROWS && (
            <Link to="/learning/plans" className="text-meta text-ink-muted hover:text-ink">
              and {list.length - PLAN_ROWS} more
            </Link>
          )}
        </div>
      )}
      {canPlan && (
        <div className="mt-auto pt-1">
          <Button size="sm" variant="secondary" icon={Sparkles} onClick={planWithPulse}>
            {list.length ? 'New plan' : 'Plan with Pulse'}
          </Button>
        </div>
      )}
    </Card>
  )
}

/** Quadrant four: each area's last month, against the others. */
function AreasPanel({ data, areas, onNewArea }: {
  data: LearningSummary
  areas: LearningArea[]
  onNewArea: () => void
}) {
  const unfiled = data.by_topic.filter((row) => !row.area).reduce((sum, row) => sum + row.minutes, 0)
  const rows = [...areas]
    .sort((a, b) => (b.recent_minutes ?? 0) - (a.recent_minutes ?? 0) || a.name.localeCompare(b.name))
    .slice(0, AREA_ROWS)
  const max = Math.max(unfiled, ...rows.map((area) => area.recent_minutes ?? 0), 1)

  return (
    <Card title="Areas" subtitle="Where the time went, last 30 days" icon={FolderTree} accent="learning"
          className="flex h-full flex-col" bodyClassName="flex flex-1 flex-col gap-3"
          action={<PanelLink to="/learning/areas">Manage</PanelLink>}>
      {rows.length === 0 && !unfiled ? (
        <p className="text-meta text-ink-muted">
          Nothing organised yet. Areas are the subjects you study and topics are what you sit down
          with; group your sessions and this shows where the time goes.
        </p>
      ) : (
        <ul className="flex flex-col gap-3">
          {rows.map((area, index) => (
            <li key={area.id} data-entity={`learning_areas:${area.id}`}>
              <div className="mb-1 flex items-baseline gap-2">
                <span className={cn('text-caption', accentText[toAccent(area.accent)])} aria-hidden>●</span>
                <span className="truncate text-label text-ink">{area.name}</span>
                <span className="truncate text-caption text-ink-subtle">
                  {area.topic_count ?? 0} topic{area.topic_count === 1 ? '' : 's'}
                  {area.active_plans ? ` · ${area.active_plans} plan${area.active_plans === 1 ? '' : 's'}` : ''}
                </span>
                <span className="ml-auto shrink-0 tabular text-meta text-ink-muted">{hoursMinutes(area.recent_minutes)}</span>
              </div>
              <AccentBar value={area.recent_minutes ?? 0} max={max} accent={area.accent} delay={index * 0.04} />
            </li>
          ))}
          {unfiled > 0 && (
            <li>
              <div className="mb-1 flex items-baseline gap-2">
                <span className="truncate text-label text-ink-muted">Unfiled</span>
                <span className="ml-auto shrink-0 tabular text-meta text-ink-muted">{hoursMinutes(unfiled)}</span>
              </div>
              <AccentBar value={unfiled} max={max} accent={null} />
            </li>
          )}
          {areas.length > AREA_ROWS && (
            <li>
              <Link to="/learning/areas" className="text-meta text-ink-muted hover:text-ink">
                and {areas.length - AREA_ROWS} more
              </Link>
            </li>
          )}
        </ul>
      )}
      <div className="mt-auto pt-1">
        <Button size="sm" variant="secondary" icon={FolderTree} onClick={onNewArea}>New area</Button>
      </div>
    </Card>
  )
}

export function Learning() {
  const summary = useLearningSummary()
  const areas = useLearningAreas()
  const topics = useLearningTopics()
  const removeSession = useDeleteSession()

  const [logging, setLogging] = useState<number | null | undefined>(undefined)
  const [creatingArea, setCreatingArea] = useState(false)

  const sessionColumns: Column<LearningSession>[] = [
    {
      key: 'date',
      header: 'Date',
      render: (row) => <span className="tabular text-ink">{row.date}</span>,
    },
    {
      key: 'topic',
      header: 'Topic',
      render: (row) => (
        <span className="flex items-center gap-2">
          {row.area_name && (
            <span className={cn('text-caption', accentText[toAccent(row.area_accent)])}>●</span>
          )}
          <span className="truncate">{row.topic_name ?? 'Unfiled'}</span>
          {row.via_assistant && <ViaAssistant />}
        </span>
      ),
    },
    {
      key: 'duration',
      header: 'Time',
      align: 'right',
      render: (row) => <span className="tabular">{hoursMinutes(row.duration_minutes)}</span>,
    },
    {
      key: 'when',
      header: 'Block',
      align: 'right',
      hideBelow: 'sm',
      render: (row) => (
        <span className="tabular text-ink-subtle">
          {row.started_at && row.ended_at ? `${row.started_at}–${row.ended_at}` : '—'}
        </span>
      ),
    },
    {
      key: 'actions',
      header: '',
      align: 'right',
      // Past the 7-day window a session is kept as recorded.
      render: (row) => isLocked(row.date, todayISO()) ? null : (
        <Button
          size="sm" variant="ghost" icon={Trash2}
          aria-label={`Delete session on ${row.date}`}
          onClick={() => removeSession.mutate(row.id)}
        />
      ),
    },
  ]

  return (
    <>
      <PageHeader
        illustration="learning"
        title="Learning"
        description="Study time feeds Knowledge. How that time is shaped feeds Focus."
        icon={Brain}
        accent="learning"
        actions={
          <Button size="sm" variant="primary" icon={Plus} onClick={() => setLogging(null)}>
            Study session
          </Button>
        }
      />

      <QueryBoundary query={summary} loading={<SkeletonGrid />}>
        {(data) => (
          <RevealGroup className="flex flex-col gap-4" step={0.07}>
            <div className="grid gap-4 lg:grid-cols-2">
              <Reveal className="h-full"><WeekPanel totals={data.totals} /></Reveal>
              <Reveal className="h-full"><TimePanel data={data} onLog={() => setLogging(null)} /></Reveal>
              <Reveal className="h-full"><PlansPanel /></Reveal>
              <Reveal className="h-full">
                <AreasPanel data={data} areas={areas.data?.areas ?? []} onNewArea={() => setCreatingArea(true)} />
              </Reveal>
            </div>

            <Reveal>
              <Card title="Recent sessions" icon={BookOpen} accent="learning" action={<SeeAllLink kind="study" />}>
                <DataTable
                  columns={sessionColumns}
                  rows={data.recent.slice(0, RECENT_ROWS)}
                  rowKey={(row) => row.id}
                  entityKey={(row) => `learning_sessions:${row.id}`}
                  empty="No sessions yet."
                />
              </Card>
            </Reveal>
          </RevealGroup>
        )}
      </QueryBoundary>

      {/* Keyed and conditionally mounted so the logger seeds from the topic it
          was opened for. */}
      {logging !== undefined && (
        <SessionLogger
          key={logging ?? 'new'}
          open
          topicId={logging}
          topics={topics.data?.topics ?? []}
          onClose={() => setLogging(undefined)}
        />
      )}
      {creatingArea && <AreaEditor open area={null} onClose={() => setCreatingArea(false)} />}
    </>
  )
}
