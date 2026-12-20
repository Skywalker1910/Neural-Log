import { Flame } from 'lucide-react'
import { Link } from 'react-router'

import { useCurrentUser, useGamificationSummary } from '../../api/queries'
import { Skeleton } from '../ui/Skeleton'
import { UserAvatar } from '../ui/UserAvatar'

function greeting(hour: number): string {
  if (hour < 5) return 'Still up'
  if (hour < 12) return 'Good morning'
  if (hour < 18) return 'Good afternoon'
  return 'Good evening'
}

const DATE_FORMAT: Intl.DateTimeFormatOptions = {
  weekday: 'long',
  month: 'long',
  day: 'numeric',
}

/**
 * Identity + progression strip.
 *
 * Sticky and frosted rather than a fixed panel: your level and streak are the
 * two numbers worth keeping on screen at all times, and Apple's answer to
 * "always visible but never in the way" is a material you can see through.
 */
export function TopBar() {
  const now = new Date()
  const user = useCurrentUser()
  const summary = useGamificationSummary()

  const xpPct =
    summary.data && summary.data.xp_for_next_level > 0
      ? Math.min(100, (summary.data.xp_into_level / summary.data.xp_for_next_level) * 100)
      : 0

  return (
    <header className="material-chrome sticky top-0 z-30 flex h-16 shrink-0 items-center justify-between gap-4 border-b border-line px-4 lg:px-8">
      <div className="min-w-0">
        {/*
          A <p>, not an <h1>. The bar is chrome that persists across every route,
          so heading it competes with the page's own title - two h1s on every
          screen, which is what the audit found. The page owns the h1.
        */}
        <p className="truncate text-label font-semibold tracking-tight text-ink">
          {greeting(now.getHours())}
          {user.data ? `, ${user.data.username}` : ''}
        </p>
        <p className="truncate text-meta text-ink-subtle">
          {now.toLocaleDateString(undefined, DATE_FORMAT)}
        </p>
      </div>

      <div className="flex shrink-0 items-center gap-4">
        {summary.isPending ? (
          <Skeleton className="h-8 w-32" />
        ) : summary.data ? (
          <>
            {summary.data.current_streak > 0 && (
              <span
                className="hidden items-center gap-1.5 rounded-pill bg-discipline/12 px-3 py-1 text-label text-discipline sm:flex"
                title={`${summary.data.current_streak} day streak`}
              >
                <Flame size={15} strokeWidth={2} aria-hidden />
                <span className="tabular">{summary.data.current_streak}</span>
              </span>
            )}

            <div className="hidden w-40 sm:block">
              <div className="flex items-baseline justify-between text-meta">
                <span className="font-semibold tracking-tight text-ink">
                  Level {summary.data.level}
                </span>
                <span className="tabular text-ink-subtle">
                  {summary.data.xp_into_level}/{summary.data.xp_for_next_level}
                </span>
              </div>
              <div
                className="mt-1.5 h-1.5 overflow-hidden rounded-pill bg-surface-raised"
                role="progressbar"
                aria-valuenow={Math.round(xpPct)}
                aria-valuemin={0}
                aria-valuemax={100}
                aria-label="Progress to next level"
              >
                <div
                  className="h-full rounded-pill bg-discipline transition-[width] duration-700 ease-apple"
                  style={{ width: `${xpPct}%` }}
                />
              </div>
            </div>

            {/*
              On a phone there is no room for "Level 24" and its bar, and a bare
              number in a circle read as anything at all. So it says LV, its
              ring fills toward the next level, and a tap opens Achievements.
            */}
            <Link
              to="/achievements"
              data-tour="topbar-level"
              className="relative flex size-10 shrink-0 flex-col items-center justify-center rounded-pill text-discipline sm:hidden"
              aria-label={`Level ${summary.data.level}: ${summary.data.xp_into_level.toLocaleString()} of ${summary.data.xp_for_next_level.toLocaleString()} XP to level ${summary.data.level + 1}`}
              title={`Level ${summary.data.level} · ${summary.data.xp_into_level.toLocaleString()} / ${summary.data.xp_for_next_level.toLocaleString()} XP`}
            >
              <svg viewBox="0 0 40 40" className="absolute inset-0 -rotate-90" aria-hidden>
                <circle cx="20" cy="20" r="18" fill="none" strokeWidth="2.5" className="stroke-discipline/20" />
                <circle cx="20" cy="20" r="18" fill="none" strokeWidth="2.5" strokeLinecap="round"
                        className="stroke-discipline transition-[stroke-dashoffset] duration-700 ease-apple"
                        strokeDasharray={2 * Math.PI * 18}
                        strokeDashoffset={2 * Math.PI * 18 * (1 - Math.max(xpPct, 2) / 100)} />
              </svg>
              <span className="text-[7px] font-semibold uppercase leading-none tracking-[0.12em] opacity-80" aria-hidden>Lv</span>
              <span className="tabular text-[13px] font-bold leading-tight" aria-hidden>{summary.data.level}</span>
            </Link>
          </>
        ) : null}
        <Link to="/profile" className="profile-nav-link" aria-label={user.data?.username ? `${user.data.username}'s profile` : 'Your profile'} title="Your profile">
          <UserAvatar username={user.data?.username} />
          <span>{user.data?.username || 'Profile'}</span>
        </Link>
      </div>
    </header>
  )
}
