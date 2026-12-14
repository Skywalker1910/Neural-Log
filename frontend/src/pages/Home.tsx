import { ArrowRight, ArrowUpRight, CalendarCheck, CalendarDays, ChartLine, Flame, Radar, Sparkles, Trophy, TrendingUp } from 'lucide-react'
import { Link } from 'react-router'

import { m } from 'motion/react'

import type { AttributeScore, HomeSummary } from '../api/types'
import { useHomeSummary } from '../api/queries'
import { AttributeRadar, TrendChart, type AttributeDatum } from '../components/charts'
import { SetupBanner } from '../components/onboarding/SetupBanner'
import { AnimatedNumber } from '../components/ui/AnimatedNumber'
import { Card } from '../components/ui/Card'
import { EmptyState } from '../components/ui/EmptyState'
import { QueryBoundary } from '../components/ui/QueryBoundary'
import { Reveal, RevealGroup } from '../components/ui/Reveal'
import { SkeletonGrid } from '../components/ui/Skeleton'
import { longDate, monthDay, weekdayMonthDay } from '../lib/date'
import { EASE } from '../lib/motion'
import { useToday } from '../lib/useToday'

/** The minimum active attributes before a radar shape means anything. */
const RADAR_MIN_AXES = 3

/*
  Home answers three questions, in this order: what is today asking of me,
  where do I stand, and how has it been going. It used to answer them all at
  once - a hero, a level card, four number tiles, a today card and a chart,
  with a score of 76 that silently belonged to ten days ago. Each number left
  now says what it is and when it is from.
*/

function TodayStrip({ today, date }: { today: HomeSummary['today']; date: string }) {
  const status = today.logged
    ? `Checked in · ${today.items_completed} of ${today.items_total} done`
    : 'Not checked in yet'

  return (
    <Card accent="discipline" bodyClassName="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
      <div className="flex min-w-0 items-center gap-4">
        <span className="flex size-12 shrink-0 items-center justify-center rounded-full bg-discipline/12 text-discipline">
          <CalendarCheck size={22} aria-hidden />
        </span>
        <div className="min-w-0">
          <p className="text-label font-medium text-ink-muted">Today</p>
          <p className="text-section font-semibold text-ink">{longDate(date)}</p>
          <p className={today.logged ? 'text-meta text-success' : 'text-meta text-ink-subtle'}>{status}</p>
        </div>
      </div>
      <div className="flex flex-wrap gap-2 sm:shrink-0">
        <Link
          to="/today"
          className="app-button button-primary inline-flex items-center gap-2 rounded-md border px-4 text-meta font-medium"
        >
          {today.logged ? 'Review check-in' : 'Start check-in'} <ArrowRight size={16} aria-hidden />
        </Link>
        <Link
          to="/feed"
          className="app-button button-secondary inline-flex items-center gap-2 rounded-md border px-4 text-meta font-medium"
        >
          Weekly story <ArrowUpRight size={16} aria-hidden />
        </Link>
      </div>
    </Card>
  )
}

function LevelBar({ data }: { data: HomeSummary }) {
  const pct = data.xp_for_next_level ? Math.min(100, (data.xp_into_level / data.xp_for_next_level) * 100) : 0
  return (
    <Card accent="discipline" bodyClassName="flex flex-wrap items-center gap-x-6 gap-y-3">
      <div className="flex items-center gap-4">
        <span className="flex size-12 shrink-0 items-center justify-center rounded-full bg-discipline/12 text-discipline">
          <Sparkles size={22} aria-hidden />
        </span>
        <div>
          <p className="tabular text-section font-semibold text-ink">
            Level <AnimatedNumber value={data.level} />
          </p>
          <p className="text-meta text-ink-muted">
            <span className="tabular">{(data.xp_for_next_level - data.xp_into_level).toLocaleString()}</span> XP to level {data.level + 1}
          </p>
        </div>
      </div>
      <div
        className="h-2 min-w-40 flex-1 overflow-hidden rounded-full bg-surface-raised"
        role="progressbar"
        aria-valuenow={Math.round(pct)}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-label="Progress to next level"
      >
        <m.div
          className="h-full rounded-full bg-discipline"
          initial={{ width: 0 }}
          animate={{ width: `${pct}%` }}
          transition={{ duration: 0.9, ease: EASE }}
        />
      </div>
    </Card>
  )
}

interface Stat {
  label: string
  /** Fits a third of a phone screen without truncating. */
  short: string
  value: number
  unit?: string
  note: string
  icon: typeof Flame
  tone: string
}

/** Three numbers in one surface: on a phone, three full cards filled a screen. */
function StreakStats({ data }: { data: HomeSummary }) {
  const plural = (n: number) => (n === 1 ? 'day' : 'days')
  const stats: Stat[] = [
    {
      label: 'Current streak', short: 'Streak', value: data.current_streak, unit: plural(data.current_streak),
      note: data.streak_multiplier_pct > 0 ? `+${data.streak_multiplier_pct}% XP` : 'Check in to start',
      icon: Flame, tone: 'text-fitness',
    },
    {
      label: 'Longest streak', short: 'Best', value: data.longest_streak, unit: plural(data.longest_streak),
      note: data.longest_streak > 0 && data.current_streak === data.longest_streak ? 'On it now' : 'Personal best',
      icon: Trophy, tone: 'text-discipline',
    },
    { label: 'Days logged', short: 'Logged', value: data.days_logged, note: 'All time', icon: CalendarDays, tone: 'text-lifestyle' },
  ]
  return (
    <Card bodyClassName="grid grid-cols-3 divide-x divide-line">
      {stats.map(({ label, short, value, unit, note, icon: Icon, tone }) => (
        <div key={label} className="min-w-0 px-2 first:pl-0 last:pr-0 sm:px-5">
          <p className="flex items-center gap-1.5 text-meta text-ink-muted">
            <Icon size={14} className={tone} aria-hidden />
            <span className="truncate sm:hidden">{short}</span>
            <span className="hidden truncate sm:inline">{label}</span>
          </p>
          <p className="mt-1 tabular text-section font-semibold text-ink sm:text-metric">
            <AnimatedNumber value={value} />
            {unit && <span className="ml-1 text-meta font-normal text-ink-subtle">{unit}</span>}
          </p>
          <p className="truncate text-meta text-ink-subtle">{note}</p>
        </div>
      ))}
    </Card>
  )
}

function TrendPanel({ data }: { data: HomeSummary }) {
  /*
    One point per calendar day, ending today. Unlogged days stay null so the
    line breaks where they happened; closing the gap would draw a continuous
    fortnight out of a few scattered days.
  */
  const last = data.trend.length - 1
  const points = data.trend.map((point, index) => ({
    label: index === last ? 'Today' : monthDay(point.date),
    tooltipLabel: weekdayMonthDay(point.date),
    value: point.daily_score,
  }))
  const observed = points.filter((point) => point.value !== null).length
  const first = data.trend[0]?.date
  const latest = data.latest_score

  return (
    <Card
      title="Daily score"
      subtitle={first ? `${monthDay(first)} – today` : undefined}
      icon={ChartLine}
      accent="learning"
      action={
        latest?.daily_score != null ? (
          <div className="text-right">
            <p className="tabular text-section font-semibold text-ink">{Math.round(latest.daily_score)}</p>
            <p className="text-meta text-ink-subtle">
              {latest.date === data.date ? 'today' : `last check-in, ${weekdayMonthDay(latest.date)}`}
            </p>
          </div>
        ) : undefined
      }
    >
      {observed === 0 ? (
        <EmptyState
          icon={TrendingUp}
          title="No check-ins in the last two weeks"
          description="Check in today and your score starts drawing here."
        />
      ) : (
        <>
          <TrendChart data={points} accent="learning" height={220} name="Daily score" domain={[0, 100]} />
          <p className="mt-2 text-meta text-ink-subtle">Gaps are days without a check-in.</p>
        </>
      )}
    </Card>
  )
}

function AttributePanel({ attributes }: { attributes: AttributeScore[] }) {
  const active = attributes
    .filter((a) => a.status === 'active' && a.score !== null)
    .sort((a, b) => (b.score ?? 0) - (a.score ?? 0))
  const data: AttributeDatum[] = attributes.map((attribute) => ({
    attribute: attribute.attribute,
    value: attribute.status === 'active' ? (attribute.score ?? 0) : 0,
  }))

  return (
    <Card title="Character sheet" subtitle="Built from what you actually logged" icon={Radar} accent="goals">
      {active.length < RADAR_MIN_AXES ? (
        <EmptyState
          icon={Radar}
          title="Your character sheet is still forming"
          description={
            <>
              Attributes need a few days of history before a score means anything.
              {active.length > 0 && ` ${active.length} of 8 so far.`}
            </>
          }
        />
      ) : (
        <>
          <AttributeRadar data={data} height={300} />
          <p className="mt-2 text-center text-meta text-ink-muted">
            Strongest: <span className="text-ink">{active.slice(0, 2).map((a) => a.attribute).join(' and ')}</span>
            {' · '}
            Room to grow: <span className="text-ink">{active[active.length - 1].attribute}</span>
          </p>
        </>
      )}
    </Card>
  )
}

export function Home() {
  const today = useToday()
  const query = useHomeSummary(today)

  return (
    <QueryBoundary query={query} loading={<SkeletonGrid />}>
      {(data) => (
        <RevealGroup className="flex flex-col gap-4" step={0.07}>
          {/* Renders nothing once setup is finished or declined. */}
          <Reveal><SetupBanner /></Reveal>

          <Reveal><TodayStrip today={data.today} date={data.date} /></Reveal>
          <Reveal><LevelBar data={data} /></Reveal>

          <Reveal><StreakStats data={data} /></Reveal>

          <Reveal><TrendPanel data={data} /></Reveal>
          <Reveal><AttributePanel attributes={data.attributes} /></Reveal>
        </RevealGroup>
      )}
    </QueryBoundary>
  )
}
