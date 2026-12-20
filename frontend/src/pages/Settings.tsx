import {
  ArrowRight, BookMarked, Brain, CircleHelp, Download, Lock, FileSpreadsheet, PlugZap, Settings as SettingsIcon,
  ShieldCheck, SlidersHorizontal, Sparkles,
} from 'lucide-react'
import { Link } from 'react-router'

import { useOnboarding } from '../api/queries'
import { PageHeader } from '../components/layout/PageHeader'
import { AccountDataSettings } from '../components/settings/AccountDataSettings'
import { PasswordSettings, PrivacySettings } from '../components/settings/AccountSettings'
import { ConnectedApps } from '../components/settings/ConnectedApps'
import { PulseNotesSettings } from '../components/settings/PulseNotesSettings'
import { SettingsGroup } from '../components/settings/SettingsGroup'
import { TargetSettings, UnitSettings } from '../components/settings/TargetSettings'
import { TimeZoneSettings } from '../components/settings/TimeZoneSettings'
import { Card } from '../components/ui/Card'
import { Reveal } from '../components/ui/Reveal'

/*
  Settings in quadrants, like Analytics and Learning: two columns on a
  desktop, one on a phone, then a full-width row for your data.

    left                         right
    Your targets                 Account and security
      Targets, Units               Password, Privacy
    Apps and integrations        Pulse
      Connected apps               Pulse notes, What Pulse remembers
    ----------------------------------------------------------------
    Your data (wide: cards side by side)
      Download a copy, Finish setting up

  The columns are independent stacks rather than grid rows, so a tall group
  on one side never leaves a hole on the other. To add a card, drop
  `<Reveal><YourCard /></Reveal>` into the group it belongs to.
*/

const GROUPS = [
  { id: 'targets', label: 'Targets' },
  { id: 'account', label: 'Account' },
  { id: 'apps', label: 'Apps' },
  { id: 'pulse', label: 'Pulse' },
  { id: 'data', label: 'Your data' },
]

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

/** Take a copy of everything you have logged. */
function ExportCard() {
  return (
    <Card title="Download a copy" subtitle="Everything you have logged, yours to keep" icon={Download} accent="brand">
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

/** Where to read the privacy policy and get help. */
function PrivacyAndHelpCard() {
  const row = 'flex items-center gap-3 rounded-md border border-line bg-surface-base px-3 py-2.5 transition-colors hover:border-line-strong'
  return (
    <Card title="Privacy and help" subtitle="Your data stays yours" icon={Lock} accent="brand">
      <p className="mb-3 text-meta text-ink-subtle">
        Neural Log never sells or shares your data with outside parties. The policy explains the
        few services it relies on to run, and every control you have.
      </p>
      <div className="flex flex-col gap-2">
        <a href="/privacy" className={row}>
          <Lock size={18} className="shrink-0 text-brand" aria-hidden />
          <span className="min-w-0 flex-1 text-label text-ink">Privacy policy</span>
          <ArrowRight size={16} className="shrink-0 text-ink-subtle" aria-hidden />
        </a>
        <Link to="/help" className={row}>
          <CircleHelp size={18} className="shrink-0 text-brand" aria-hidden />
          <span className="min-w-0 flex-1 text-label text-ink">Help and the guided tour</span>
          <ArrowRight size={16} className="shrink-0 text-ink-subtle" aria-hidden />
        </Link>
      </div>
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

export function Settings() {
  const onboarding = useOnboarding()
  const unfinished = onboarding.data && !onboarding.data.completed
    ? onboarding.data.steps.length - onboarding.data.step
    : null

  return (
    <>
      <PageHeader
        title="Settings"
        description="Targets, account, time zone, connected apps, and your data."
        icon={SettingsIcon}
        accent="brand"
      />

      <nav aria-label="Settings sections" className="mb-6 flex flex-wrap gap-2">
        {GROUPS.map((group) => (
          <a
            key={group.id}
            href={`#settings-${group.id}`}
            className="rounded-pill border border-line px-3 py-1 text-meta text-ink-muted transition-colors hover:border-line-strong hover:text-ink"
          >
            {group.label}
          </a>
        ))}
      </nav>

      <div className="flex flex-col gap-8">
        <div className="grid items-start gap-8 lg:grid-cols-2 lg:gap-6">
          <div className="flex min-w-0 flex-col gap-8">
            <SettingsGroup id="targets" title="Your targets" icon={SlidersHorizontal} accent="discipline"
                           description="What your days are measured against, and in what units">
              <Reveal><TargetSettings /></Reveal>
              <Reveal><UnitSettings /></Reveal>
            </SettingsGroup>

            <SettingsGroup id="apps" title="Apps and integrations" icon={PlugZap}
                           description="Read and log from Claude or ChatGPT">
              <Reveal><ConnectedApps /></Reveal>
            </SettingsGroup>
          </div>

          <div className="flex min-w-0 flex-col gap-8">
            <SettingsGroup id="account" title="Account and security" icon={ShieldCheck}
                           description="Signing in, your time zone, and what other people can see">
              <Reveal><TimeZoneSettings /></Reveal>
              <Reveal><PasswordSettings /></Reveal>
              <Reveal><PrivacySettings /></Reveal>
            </SettingsGroup>

            <SettingsGroup id="pulse" title="Pulse" icon={BookMarked}
                           description="Notes Pulse leaves you, and what it remembers">
              <Reveal><PulseNotesSettings /></Reveal>
              <Reveal><PulseMemoryCard /></Reveal>
            </SettingsGroup>
          </div>
        </div>

        <SettingsGroup id="data" title="Your data" icon={Download} wide
                       description="Take a copy of everything, whenever you like">
          <Reveal><AccountDataSettings /></Reveal>
          {/* Stacked, so the tall account card on the left leaves no hole on the right. */}
          <div className="flex min-w-0 flex-col gap-4">
            <Reveal><ExportCard /></Reveal>
            <Reveal><PrivacyAndHelpCard /></Reveal>
          </div>
          {unfinished !== null && <Reveal><FinishSetupCard left={unfinished} /></Reveal>}
        </SettingsGroup>
      </div>
    </>
  )
}
