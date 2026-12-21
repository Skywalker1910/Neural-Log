import { useCallback, type ReactNode } from 'react'
import {
  ArrowRight, BookMarked, Brain, CircleHelp, Download, FileSpreadsheet, Lock, Mail, Play, PlugZap,
  Settings as SettingsIcon, ShieldCheck, SlidersHorizontal, Sparkles, type LucideIcon,
} from 'lucide-react'
import { Link, useLocation, useNavigate, useSearchParams } from 'react-router'

import { useConnections } from '../api/connections'
import { useEmailState } from '../api/accountEmail'
import { usePulseSettings } from '../api/pulse'
import { useAssistantState, useCurrentUser, useOnboarding, useProfile } from '../api/queries'
import { useTimeZone, zoneLabel } from '../api/timezone'
import { PageHeader } from '../components/layout/PageHeader'
import { AccountDataSettings } from '../components/settings/AccountDataSettings'
import { PasswordSettings, PrivacySettings } from '../components/settings/AccountSettings'
import { EmailAddressSettings, EmailPreferencesSettings } from '../components/settings/EmailSettings'
import { ConnectedApps } from '../components/settings/ConnectedApps'
import { PulseNotesSettings } from '../components/settings/PulseNotesSettings'
import { ZonePanel, ZoneTile, type ZoneSummaryLine } from '../components/settings/SettingsZone'
import { TargetSettings, UnitSettings } from '../components/settings/TargetSettings'
import { TimeZoneSettings } from '../components/settings/TimeZoneSettings'
import { startTour } from '../components/tour/tourBus'
import { Button } from '../components/ui/Button'
import { Card } from '../components/ui/Card'
import type { Accent } from '../navigation'

/*
  Settings as zones.

  The page is a grid of equal tiles, one per area - targets, account, apps,
  Pulse, your data, privacy and help - each showing where things stand. Open
  one and its detailed view lists every setting in that area. Preferences
  there are drafts, saved together with "Save and close"; one-off actions
  (a password change, disconnecting an app, a download) happen when pressed.

  The open zone lives in the URL (?zone=apps), so Help and other pages can
  link straight to it and the back button closes it.
*/

type ZoneId = 'targets' | 'account' | 'apps' | 'pulse' | 'data' | 'privacy'

interface ZoneDef {
  id: ZoneId
  title: string
  description: string
  icon: LucideIcon
  accent: Accent
  /** Shown in the footer while nothing is unsaved. */
  note?: string
}

const ZONES: ZoneDef[] = [
  { id: 'targets', title: 'Targets and units', icon: SlidersHorizontal, accent: 'discipline',
    description: 'What your days are measured against' },
  { id: 'account', title: 'Account and security', icon: ShieldCheck, accent: 'brand',
    description: 'Email, time zone, password and who can see you',
    note: 'A new password or email address is set when you press its button.' },
  { id: 'apps', title: 'Apps and integrations', icon: PlugZap, accent: 'learning',
    description: 'Read and log from Claude or ChatGPT',
    note: 'Connecting, disconnecting and Undo happen straight away.' },
  { id: 'pulse', title: 'Pulse', icon: BookMarked, accent: 'brand',
    description: 'Notes Pulse leaves you, and what it remembers' },
  { id: 'data', title: 'Your data', icon: Download, accent: 'goals',
    description: 'Take a copy, or delete your account',
    note: 'Downloads and deletion happen when you press them.' },
  { id: 'privacy', title: 'Privacy and help', icon: Lock, accent: 'lifestyle',
    description: 'How your data is handled, and how to use the app' },
]

const SETUP_ITEM =
  'flex w-full items-center gap-3 rounded-xl border border-goals/40 bg-goals/8 px-4 py-3 transition-colors hover:border-goals'

const isZone = (value: string | null): value is ZoneId => ZONES.some((zone) => zone.id === value)

const time12 = (hhmm: string) => {
  const [h, m] = hhmm.split(':').map(Number)
  if (Number.isNaN(h) || Number.isNaN(m)) return hhmm
  return `${((h + 11) % 12) + 1}:${String(m).padStart(2, '0')} ${h < 12 ? 'AM' : 'PM'}`
}

const hours = (minutes: number) =>
  `${Math.floor(minutes / 60)} h${minutes % 60 ? ` ${minutes % 60} min` : ''}`

/* ------------------------------------------------------------------ cards */

/** What Pulse remembers: one line out to its own page. */
function PulseMemoryCard() {
  return (
    <Card title="Memory" subtitle="Facts and preferences Pulse keeps about you" icon={Brain} accent="brand">
      <p className="text-meta text-ink-subtle">
        Pulse remembers what you tell it and suggests things it notices. You can see, pin, edit
        or forget every one of them.
      </p>
      <Link
        to="/settings/memory"
        className="mt-3 inline-flex items-center gap-1.5 text-label text-brand underline-offset-2 hover:underline"
      >
        What Pulse remembers <ArrowRight size={14} aria-hidden />
      </Link>
    </Card>
  )
}

/** Take a copy of everything you have logged, as a spreadsheet. */
function ExportCard() {
  return (
    <Card title="Download a spreadsheet" subtitle="Everything you have logged, in Excel" icon={FileSpreadsheet} accent="goals">
      <a
        href="/api/export/excel"
        className="flex items-center gap-3 rounded-md border border-line bg-surface-base px-3 py-2.5 transition-colors hover:border-line-strong"
      >
        <FileSpreadsheet size={20} className="shrink-0 text-success" aria-hidden />
        <span className="min-w-0 flex-1">
          <span className="block text-label text-ink">Export everything to Excel</span>
          <span className="block text-meta text-ink-subtle">One workbook, a sheet for each kind of log.</span>
        </span>
        <ArrowRight size={16} className="shrink-0 text-ink-subtle" aria-hidden />
      </a>
    </Card>
  )
}

/** Only while onboarding is unfinished. */
function FinishSetupCard({ left }: { left: number }) {
  return (
    <Card title="Finish setting up" subtitle={`${left} ${left === 1 ? 'step' : 'steps'} left`} icon={Sparkles} accent="goals">
      <p className="text-meta text-ink-subtle">
        A few answers about you make your targets estimates instead of guesses.
      </p>
      <a href="/welcome" className="mt-3 inline-flex items-center gap-1.5 text-label text-brand underline-offset-2 hover:underline">
        Finish setting up <ArrowRight size={14} aria-hidden />
      </a>
    </Card>
  )
}

const PROMISES = [
  'Your data is never sold, rented or shared with outside parties for their own use.',
  'No ads, and no tracking cookies: only the ones that keep you signed in and safe.',
  'Pulse sends what it needs to OpenAI to write a reply, and asks OpenAI not to store it.',
  'Claude or ChatGPT see your log only after you connect them, and only until you disconnect.',
  'You can download everything, or delete your account, from Your data.',
]

function PrivacyCard() {
  return (
    <Card title="Privacy" subtitle="Your data stays yours" icon={Lock} accent="lifestyle">
      <ul className="mb-4 flex flex-col gap-2">
        {PROMISES.map((promise) => (
          <li key={promise} className="flex gap-2 text-meta text-ink-muted">
            <ShieldCheck size={16} className="mt-0.5 shrink-0 text-success" aria-hidden />
            <span>{promise}</span>
          </li>
        ))}
      </ul>
      <a href="/privacy"
         className="flex items-center gap-3 rounded-md border border-line bg-surface-base px-3 py-2.5 transition-colors hover:border-line-strong">
        <Lock size={18} className="shrink-0 text-lifestyle" aria-hidden />
        <span className="min-w-0 flex-1">
          <span className="block text-label text-ink">Read the privacy policy</span>
          <span className="block text-meta text-ink-subtle">Every service Neural Log runs on, and every control you have.</span>
        </span>
        <ArrowRight size={16} className="shrink-0 text-ink-subtle" aria-hidden />
      </a>
    </Card>
  )
}

function HelpCard({ onTour }: { onTour: () => void }) {
  return (
    <Card title="Help" subtitle="How to use Neural Log" icon={CircleHelp} accent="lifestyle">
      <p className="mb-4 text-meta text-ink-subtle">
        Search answers by area, try example Pulse messages, or take the hands-on tour of the
        features you will use most.
      </p>
      <div className="flex flex-wrap gap-2">
        <Button variant="primary" icon={Play} onClick={onTour}>Take the tour</Button>
        <Link to="/help"
              className="inline-flex h-9 items-center gap-1.5 rounded-md border border-line bg-surface-raised px-3.5 text-label text-ink hover:border-line-strong">
          Open Help <ArrowRight size={14} aria-hidden />
        </Link>
      </div>
    </Card>
  )
}

/* -------------------------------------------------------------- summaries */

function useZoneSummaries(): Record<ZoneId, ZoneSummaryLine[]> {
  const profile = useProfile()
  const user = useCurrentUser()
  const zone = useTimeZone()
  const connections = useConnections()
  const assistant = useAssistantState()
  const pulse = usePulseSettings()
  const email = useEmailState()

  const loading = '…'
  const targets = profile.data?.targets
  const estimated = (key: string) => targets?.sources?.[key] !== 'set'
  const calories = targets?.calories

  const apps = connections.data?.connections ?? []
  const appState = (name: string) => {
    if (!connections.data) return loading
    const mine = apps.filter((app) => app.app === name)
    if (mine.length === 0) return 'Not connected'
    return mine.some((app) => app.can_write) ? 'Reads and logs' : 'Reads only'
  }
  const recent = connections.data?.recent_changes?.length ?? 0

  const prefs = pulse.data?.preferences
  const kinds = prefs
    ? [prefs.brief_enabled, prefs.wrapup_enabled, prefs.streak_enabled, prefs.lunch_enabled,
       prefs.study_enabled, prefs.goal_enabled, prefs.task_enabled].filter(Boolean).length
    : 0

  return {
    targets: [
      { label: 'Calories', muted: estimated('calories'),
        value: !targets ? loading : calories ? `${calories.toLocaleString()} kcal${estimated('calories') ? ' · estimated' : ''}` : 'Estimated' },
      { label: 'Water', value: !targets ? loading : targets.water_ml != null ? `${targets.water_ml.toLocaleString()} ml` : '—' },
      { label: 'Sleep', value: !targets ? loading : targets.sleep_minutes != null ? hours(targets.sleep_minutes) : '—' },
      { label: 'Weights in', value: profile.data ? (profile.data.profile.weight_unit === 'lb' ? 'Pounds' : 'Kilograms') : loading },
    ],
    account: [
      { label: 'Signed in as', value: user.data?.username ?? loading },
      { label: 'Time zone', value: zone.data ? zoneLabel(zone.data.time_zone) : loading, muted: zone.data ? !zone.data.chosen : false },
      { label: 'Leaderboard', value: user.data ? (user.data.leaderboard_opt_out ? 'Hidden' : 'Shown') : loading },
      { label: 'Email', muted: !email.data?.confirmed,
        value: !email.data ? loading : !email.data.email ? 'Not added' : email.data.confirmed ? 'Confirmed' : 'Waiting for confirmation' },
    ],
    apps: [
      { label: 'Claude', value: appState('Claude'), muted: appState('Claude') === 'Not connected' },
      { label: 'ChatGPT', value: appState('ChatGPT'), muted: appState('ChatGPT') === 'Not connected' },
      { label: 'Recent changes', value: connections.data ? (recent ? `${recent} from apps` : 'None') : loading, muted: !recent },
    ],
    pulse: assistant.data?.configured === false
      ? [{ label: 'Pulse', value: 'Not set up on this server', muted: true },
         { label: 'Memory', value: 'See and edit', muted: true }]
      : [
          { label: 'Notes', value: prefs ? (prefs.enabled ? `On · ${kinds} of 7 kinds` : 'Off') : loading, muted: prefs ? !prefs.enabled : false },
          { label: 'Quiet hours', value: prefs?.quiet_start && prefs.quiet_end ? `${time12(prefs.quiet_start)} – ${time12(prefs.quiet_end)}` : prefs ? '—' : loading },
          { label: 'Memory', value: 'See and edit', muted: true },
        ],
    data: [
      { label: 'Download my data', value: 'Report, PDF, JSON, CSV' },
      { label: 'Spreadsheet', value: 'Excel workbook' },
      { label: 'Delete account', value: '30 days to change your mind', muted: true },
    ],
    privacy: [
      { label: 'Your data', value: 'Never sold or shared' },
      { label: 'Privacy policy', value: 'In plain words', muted: true },
      { label: 'Help', value: 'Answers and a guided tour', muted: true },
    ],
  }
}

/* ------------------------------------------------------------------- page */

function ZoneBody({ zone, unfinished, onTour }: { zone: ZoneId; unfinished: number | null; onTour: () => void }) {
  const wideLeft = (left: ReactNode, right: ReactNode) => (
    <div className="grid items-start gap-4 lg:grid-cols-[3fr_2fr]">
      {left}
      <div className="flex min-w-0 flex-col gap-4">{right}</div>
    </div>
  )

  switch (zone) {
    case 'targets':
      return wideLeft(<TargetSettings />, <>
        <UnitSettings />
        {unfinished !== null && <FinishSetupCard left={unfinished} />}
      </>)
    case 'account':
      return (
        <div className="grid items-start gap-4 lg:grid-cols-2">
          {/* The time zone stays first: the walkthrough's time zone step points at it. */}
          <div className="flex min-w-0 flex-col gap-4">
            <TimeZoneSettings />
            <EmailPreferencesSettings />
          </div>
          <div className="flex min-w-0 flex-col gap-4">
            <EmailAddressSettings />
            <PasswordSettings />
            <PrivacySettings />
          </div>
        </div>
      )
    case 'apps':
      return <ConnectedApps />
    case 'pulse':
      return wideLeft(<PulseNotesSettings />, <PulseMemoryCard />)
    case 'data':
      return wideLeft(<AccountDataSettings />, <ExportCard />)
    case 'privacy':
      return (
        <div className="grid items-start gap-4 lg:grid-cols-2">
          <PrivacyCard />
          <HelpCard onTour={onTour} />
        </div>
      )
  }
}

export function Settings() {
  const onboarding = useOnboarding()
  const unfinished = onboarding.data && !onboarding.data.completed
    ? onboarding.data.steps.length - onboarding.data.step
    : null
  const summaries = useZoneSummaries()
  const email = useEmailState()
  // An account with no confirmed address cannot reset a forgotten password.
  const emailStep = !email.data || email.data.confirmed ? null
    : email.data.email ? 'confirm your email address' : 'add an email address'
  const [params, setParams] = useSearchParams()
  const navigate = useNavigate()
  const location = useLocation()

  const requested = params.get('zone')
  const open = isZone(requested) ? ZONES.find((zone) => zone.id === requested) : undefined

  const openZone = (id: ZoneId) => setParams({ zone: id }, { state: { zoneOpenedHere: true } })
  const closeZone = useCallback(() => {
    // Opened from this page: step back, so Back doesn't reopen it. Arrived by
    // a link straight to the zone: just drop it from the address.
    if ((location.state as { zoneOpenedHere?: boolean } | null)?.zoneOpenedHere) navigate(-1)
    else setParams({}, { replace: true })
  }, [location.state, navigate, setParams])

  const takeTour = () => {
    setParams({}, { replace: true })
    startTour()
  }

  return (
    <>
      <PageHeader
        title="Settings"
        description="Pick an area to see and change everything in it."
        icon={SettingsIcon}
        accent="brand"
      />

      {(unfinished !== null || emailStep) && (
        <div className="mb-5 flex flex-col gap-2" data-testid="finish-setup">
          {unfinished !== null && (
            <a href="/welcome" className={SETUP_ITEM}>
              <Sparkles size={18} className="shrink-0 text-goals" aria-hidden />
              <span className="min-w-0 flex-1 text-label text-ink">
                Finish setting up: {unfinished} {unfinished === 1 ? 'step' : 'steps'} left, so your targets are estimates, not guesses.
              </span>
              <ArrowRight size={16} className="shrink-0 text-ink-subtle" aria-hidden />
            </a>
          )}
          {emailStep && (
            <button type="button" className={`${SETUP_ITEM} text-left`} onClick={() => openZone('account')}>
              <Mail size={18} className="shrink-0 text-goals" aria-hidden />
              <span className="min-w-0 flex-1 text-label text-ink">
                Finish setting up: {emailStep}, so you can reset your password if you forget it.
              </span>
              <ArrowRight size={16} className="shrink-0 text-ink-subtle" aria-hidden />
            </button>
          )}
        </div>
      )}

      <div className="grid auto-rows-fr gap-4 sm:grid-cols-2 xl:grid-cols-3">
        {ZONES.map((zone) => (
          <ZoneTile key={zone.id} id={zone.id} title={zone.title} description={zone.description}
                    icon={zone.icon} accent={zone.accent} lines={summaries[zone.id]}
                    onOpen={() => openZone(zone.id)} />
        ))}
      </div>

      {open && (
        <ZonePanel key={open.id} id={open.id} title={open.title} description={open.description} icon={open.icon}
                   accent={open.accent} note={open.note} onClose={closeZone}>
          <ZoneBody zone={open.id} unfinished={unfinished} onTour={takeTour} />
        </ZonePanel>
      )}
    </>
  )
}
