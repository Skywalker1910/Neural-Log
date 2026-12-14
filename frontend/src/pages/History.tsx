import { Link, NavLink, Navigate, useParams, useSearchParams } from 'react-router'
import {
  ArrowDownWideNarrow,
  ArrowUpNarrowWide,
  BedDouble,
  BookOpen,
  CalendarCheck,
  ChevronLeft,
  ChevronRight,
  Dumbbell,
  HeartPulse,
  History as HistoryIcon,
  Lock,
  Pencil,
  Ruler,
  Utensils,
  X,
  type LucideIcon,
} from 'lucide-react'

import type { HistoryItem, HistoryKind } from '../api/types'
import { useHistory } from '../api/queries'
import { PageHeader } from '../components/layout/PageHeader'
import { Button } from '../components/ui/Button'
import { Card } from '../components/ui/Card'
import { EmptyState } from '../components/ui/EmptyState'
import { QueryBoundary } from '../components/ui/QueryBoundary'
import { SkeletonGrid } from '../components/ui/Skeleton'
import { cn } from '../lib/cn'
import { todayISO } from '../lib/date'
import { LOCK_DAYS, isLocked } from '../lib/lock'

/*
  "See all", for every kind of log. The workspaces show a handful of recent
  entries; this is where the rest live. Find a day, sort either way, and jump to
  the workspace to change an entry - or see that it is past the 7-day window and
  kept as recorded.
*/

const HISTORY_KINDS: { kind: HistoryKind; label: string; icon: LucideIcon }[] = [
  { kind: 'checkins', label: 'Check-ins', icon: CalendarCheck },
  { kind: 'workouts', label: 'Workouts', icon: Dumbbell },
  { kind: 'meals', label: 'Meals', icon: Utensils },
  { kind: 'sleep', label: 'Sleep', icon: BedDouble },
  { kind: 'lifestyle', label: 'Lifestyle', icon: HeartPulse },
  { kind: 'study', label: 'Study', icon: BookOpen },
  { kind: 'measurements', label: 'Measurements', icon: Ruler },
]

const ISO = /^\d{4}-\d{2}-\d{2}$/

function formatDay(iso: string) {
  const [y, m, d] = iso.split('-').map(Number)
  const value = new Date(y, m - 1, d)
  return {
    weekday: value.toLocaleDateString(undefined, { weekday: 'short' }),
    date: value.toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' }),
    // The year only when it is not this one - most of what you scroll is.
    short: value.toLocaleDateString(undefined, value.getFullYear() === new Date().getFullYear()
      ? { month: 'short', day: 'numeric' }
      : { month: 'short', day: 'numeric', year: 'numeric' }),
  }
}

export function History() {
  const { kind: rawKind } = useParams()
  const [params, setParams] = useSearchParams()
  const today = todayISO()

  const current = HISTORY_KINDS.find((k) => k.kind === rawKind)
  const on = params.get('date') ?? ''
  const sort = params.get('sort') === 'asc' ? 'asc' : 'desc'
  const page = Math.max(1, Number(params.get('page')) || 1)
  const day = ISO.test(on) ? on : undefined

  const query = useHistory(current?.kind ?? 'checkins', { from: day, to: day, sort, page })

  if (!current) return <Navigate to="/history/checkins" replace />

  const update = (next: Record<string, string | null>) => {
    const merged = new URLSearchParams(params)
    for (const [key, value] of Object.entries(next)) {
      if (value) merged.set(key, value)
      else merged.delete(key)
    }
    // Any change of filter starts again from the first page.
    if (!('page' in next)) merged.delete('page')
    setParams(merged, { replace: true })
  }

  return (
    <>
      <PageHeader
        illustration="analytics"
        accent="brand"
        icon={HistoryIcon}
        title="History"
        description={`Everything you have logged. Entries can be changed for ${LOCK_DAYS} days, then they are locked.`}
      />

      <nav className="-mx-1 mb-4 flex gap-2 overflow-x-auto px-1 pb-1" aria-label="Kind of entry">
        {HISTORY_KINDS.map(({ kind, label, icon: Icon }) => (
          <NavLink
            key={kind}
            to={`/history/${kind}`}
            className={({ isActive }) => cn(
              'inline-flex h-9 shrink-0 items-center gap-1.5 rounded-full border px-3.5 text-meta transition-colors',
              isActive ? 'border-line-strong bg-surface-raised text-ink' : 'border-line text-ink-muted hover:text-ink',
            )}
          >
            <Icon size={15} aria-hidden /> {label}
          </NavLink>
        ))}
      </nav>

      <Card
        title={current.label}
        icon={current.icon}
        subtitle={query.data ? `${query.data.total.toLocaleString()} ${query.data.total === 1 ? 'entry' : 'entries'}${day ? ` on ${formatDay(day).date}` : ''}` : undefined}
        bodyClassName="p-0"
      >
          <div className="flex flex-wrap items-center gap-2 border-b border-line px-4 py-3 sm:px-5">
            <label className="relative inline-flex items-center">
              <span className="sr-only">Find a date</span>
              <input
                type="date"
                value={on}
                max={today}
                onChange={(event) => update({ date: event.target.value || null })}
                className="h-8 rounded-md border border-line bg-surface-base px-2.5 text-meta text-ink outline-none focus:border-brand"
              />
            </label>
            {day && (
              <Button size="sm" variant="ghost" icon={X} onClick={() => update({ date: null })}>
                All dates
              </Button>
            )}
            <Button
              size="sm"
              variant="secondary"
              icon={sort === 'desc' ? ArrowDownWideNarrow : ArrowUpNarrowWide}
              onClick={() => update({ sort: sort === 'desc' ? 'asc' : null })}
            >
              {sort === 'desc' ? 'Newest first' : 'Oldest first'}
            </Button>
          </div>
        <QueryBoundary query={query} loading={<div className="p-5"><SkeletonGrid /></div>}>
          {(data) => data.items.length === 0 ? (
            <EmptyState
              icon={current.icon}
              title={day ? 'Nothing logged that day' : `No ${current.label.toLowerCase()} yet`}
              description={day ? 'Try another date, or clear the date to see everything.' : undefined}
            />
          ) : (
            <>
              <ul className="divide-y divide-line">
                {data.items.map((item) => (
                  <HistoryRow key={`${item.id}-${item.date}`} item={item} locked={item.locked || isLocked(item.date, today)} />
                ))}
              </ul>
              <Pager
                page={data.page}
                perPage={data.per_page}
                total={data.total}
                onPage={(next) => update({ page: next > 1 ? String(next) : null })}
              />
            </>
          )}
        </QueryBoundary>
      </Card>
    </>
  )
}

function HistoryRow({ item, locked }: { item: HistoryItem; locked: boolean }) {
  const { weekday, short } = formatDay(item.date)
  return (
    <li className="flex items-center gap-3 px-4 py-3.5 sm:gap-4 sm:px-5">
      <div className="w-[4.5rem] shrink-0 sm:w-24">
        <p className="text-caption uppercase text-ink-subtle">{weekday}</p>
        <p className="tabular whitespace-nowrap text-meta text-ink">{short}</p>
      </div>
      <div className="min-w-0 flex-1">
        <p className="truncate text-label text-ink">{item.title}</p>
        {item.detail && <p className="truncate text-meta text-ink-muted">{item.detail}</p>}
      </div>
      {locked ? (
        <span
          className="inline-flex shrink-0 items-center gap-1.5 text-meta text-ink-subtle"
          title={`Locked: more than ${LOCK_DAYS} days old`}
        >
          <Lock size={14} aria-hidden /> <span className="hidden sm:inline">Locked</span>
          <span className="sr-only sm:hidden">Locked</span>
        </span>
      ) : (
        <Link
          to={item.href}
          className="inline-flex h-8 shrink-0 items-center gap-1.5 rounded-md border border-line px-3 text-meta text-ink-muted transition-colors hover:border-line-strong hover:text-ink"
        >
          <Pencil size={13} aria-hidden /> <span className="sr-only sm:not-sr-only">Edit</span>
        </Link>
      )}
    </li>
  )
}

function Pager({ page, perPage, total, onPage }: { page: number; perPage: number; total: number; onPage: (page: number) => void }) {
  const pages = Math.max(1, Math.ceil(total / perPage))
  if (pages === 1) return null
  const first = (page - 1) * perPage + 1
  const last = Math.min(total, page * perPage)
  return (
    <div className="flex items-center justify-between gap-2 border-t border-line px-5 py-3">
      <p className="tabular text-meta text-ink-subtle">
        {first}–{last} of {total.toLocaleString()}
      </p>
      <div className="flex gap-2">
        <Button size="sm" variant="ghost" icon={ChevronLeft} disabled={page <= 1} onClick={() => onPage(page - 1)} aria-label="Previous page" />
        <Button size="sm" variant="ghost" icon={ChevronRight} disabled={page >= pages} onClick={() => onPage(page + 1)} aria-label="Next page" />
      </div>
    </div>
  )
}
