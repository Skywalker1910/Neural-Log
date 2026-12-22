import type { ReactNode } from 'react'
import { ArrowLeft, ChevronRight, LayoutGrid, LogOut, MonitorSmartphone, ShieldCheck, Timer } from 'lucide-react'

import logoUrl from '../../assets/brand/logo.png'

import { Button } from '../../components/ui/Button'
import { cn } from '../../lib/cn'
import { accentText } from '../../navigation'
import { useLogout, useNow } from '../api/session'
import type { SignedInSession } from '../api/types'
import { minutesUntil, parseTime } from '../lib/format'
import { hrefFor, type ZoneId } from '../lib/route'
import { ZONES, type SummaryLine, type ZoneDef } from '../zones'

/**
 * The admin center's frame: the session bar on top, a strip of zones under it,
 * and either the tile grid (home) or one zone's detailed view.
 */

function SessionBar({ session }: { session: SignedInSession }) {
  const logout = useLogout()
  const now = useNow(15_000)
  const idle = minutesUntil(session.idle_expires_at, now)
  const steppedUntil = parseTime(session.stepped_up_until)
  const stepped = steppedUntil && steppedUntil.getTime() > now ? minutesUntil(session.stepped_up_until, now) : 0

  return (
    <header className="admin-topbar" data-testid="session-bar">
      <a href="#/" className="admin-title" aria-label="Neural Log admin center home" data-testid="admin-brand">
        <img src={logoUrl} alt="" aria-hidden className="size-7 shrink-0 object-contain" />
        <span className="hidden sm:inline">Neural Log</span>
        <span className="admin-badge">Admin</span>
      </a>
      <div className="flex min-w-0 flex-1 flex-wrap items-center justify-end gap-x-4 gap-y-1 text-meta text-ink-muted">
        <span className="min-w-0 truncate font-medium text-ink" data-testid="session-admin">{session.admin.username}</span>
        {session.device.label && (
          <span className="hidden min-w-0 items-center gap-1 truncate md:inline-flex" title="Enrolled device">
            <MonitorSmartphone size={14} aria-hidden />
            {session.device.label}
            {session.device.fingerprint_tail && <span className="tabular text-ink-subtle">…{session.device.fingerprint_tail}</span>}
          </span>
        )}
        <span className="inline-flex items-center gap-1 tabular" title="Signed out after this long without activity" data-testid="session-idle">
          <Timer size={14} aria-hidden />
          {idle} min
        </span>
        {stepped > 0 && (
          <span className="hidden items-center gap-1 text-success sm:inline-flex" title="A fresh code covers dangerous actions until then">
            <ShieldCheck size={14} aria-hidden /> Confirmed, {stepped} min
          </span>
        )}
        <Button size="sm" variant="ghost" icon={LogOut} loading={logout.isPending} onClick={() => logout.mutate()}>
          Sign out
        </Button>
      </div>
    </header>
  )
}

function ZoneStrip({ current }: { current: ZoneId | null }) {
  return (
    <nav aria-label="Zones" className="admin-zone-strip">
      <a href="#/" className={cn('admin-zone-link', current === null && 'is-current')}
         aria-current={current === null ? 'page' : undefined}>
        <LayoutGrid size={15} aria-hidden /> All
      </a>
      {ZONES.map((zone) => {
        const Icon = zone.icon
        return (
          <a key={zone.id} href={hrefFor(zone.id)} className={cn('admin-zone-link', current === zone.id && 'is-current')}
             aria-current={current === zone.id ? 'page' : undefined}>
            <Icon size={15} className={accentText[zone.accent]} aria-hidden /> {zone.title}
          </a>
        )
      })}
    </nav>
  )
}

export function Shell({ session, zone, children }: { session: SignedInSession; zone: ZoneId | null; children: ReactNode }) {
  return (
    <div className="admin-shell">
      <SessionBar session={session} />
      <ZoneStrip current={zone} />
      <main id="main" className="admin-content" data-page-theme="admin">{children}</main>
    </div>
  )
}

export function ZoneTile({ zone, lines }: { zone: ZoneDef; lines: SummaryLine[] }) {
  const Icon = zone.icon
  return (
    <a
      href={hrefFor(zone.id)}
      data-zone={zone.id}
      aria-label={`${zone.title}: open`}
      className="group flex h-full min-w-0 flex-col rounded-xl border border-line bg-surface-card p-5 text-left transition-colors hover:border-line-strong focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand"
    >
      <span className="flex items-start gap-3">
        <Icon size={22} className={cn('mt-0.5 shrink-0', accentText[zone.accent])} aria-hidden />
        <span className="min-w-0 flex-1">
          <span className="block text-section text-ink">{zone.title}</span>
          <span className="block text-meta text-ink-subtle">{zone.description}</span>
        </span>
        <ChevronRight size={18} aria-hidden
                      className="mt-1 shrink-0 text-ink-subtle transition-transform group-hover:translate-x-0.5 group-hover:text-ink" />
      </span>
      <span className="mt-4 flex flex-1 flex-col divide-y divide-line border-t border-line">
        {lines.map((line) => (
          <span key={line.label} className="flex min-w-0 items-baseline justify-between gap-3 py-2">
            <span className="shrink-0 text-meta text-ink-subtle">{line.label}</span>
            <span className={cn('min-w-0 truncate text-right text-label',
              line.alert ? 'text-warning' : line.muted ? 'text-ink-subtle' : 'text-ink')}>
              {line.value}
            </span>
          </span>
        ))}
      </span>
    </a>
  )
}

/** The heading of an open zone, with the way back to the grid. */
export function ZoneHeader({ zone, actions }: { zone: ZoneDef; actions?: ReactNode }) {
  const Icon = zone.icon
  return (
    <div className="mb-5 flex flex-wrap items-start gap-3">
      <a href="#/" className="admin-back" aria-label="All zones">
        <ArrowLeft size={16} aria-hidden /> <span className="sm:hidden">All</span><span className="hidden sm:inline">All zones</span>
      </a>
      <div className="flex min-w-0 basis-full items-start gap-3 sm:basis-auto sm:flex-1">
        <Icon size={26} className={cn('mt-1 shrink-0', accentText[zone.accent])} aria-hidden />
        <div className="min-w-0">
          <h1 className="text-heading text-ink">{zone.title}</h1>
          <p className="text-meta text-ink-subtle">{zone.description}</p>
        </div>
      </div>
      {actions && <div className="shrink-0">{actions}</div>}
    </div>
  )
}
