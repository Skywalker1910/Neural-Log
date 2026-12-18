import { useEffect, useMemo, useState } from 'react'
import { BellRing } from 'lucide-react'
import { useQueryClient } from '@tanstack/react-query'

import { ApiError } from '../../api/client'
import {
  pulseApi, pulseKeys, usePulseSettings, useSavePulsePreferences, type PulsePreferences, type PulseSettings,
} from '../../api/pulse'
import { useAssistantState } from '../../api/queries'
import { deviceSubscribed, pushSupport, subscribeDevice, unsubscribeDevice } from '../../lib/push'
import { Button } from '../ui/Button'
import { Card } from '../ui/Card'
import { Select, TextInput } from '../ui/Field'

type Toggle = keyof Pick<PulsePreferences,
  'brief_enabled' | 'wrapup_enabled' | 'streak_enabled' | 'lunch_enabled' | 'study_enabled' | 'goal_enabled' | 'task_enabled'>

const KINDS: { key: Toggle; label: string; hint: string; time?: 'brief_time' | 'wrapup_time' }[] = [
  { key: 'brief_enabled', label: 'Morning brief', time: 'brief_time',
    hint: 'Two or three sentences on yesterday and what is due today.' },
  { key: 'wrapup_enabled', label: 'Evening wrap-up', time: 'wrapup_time',
    hint: 'What you logged today, and anything still open.' },
  { key: 'streak_enabled', label: 'Streak at risk', hint: 'At 8 PM, if nothing is logged today.' },
  { key: 'lunch_enabled', label: 'Lunch reminder', hint: 'At 3 PM, if you log food and lunch is missing.' },
  { key: 'study_enabled', label: 'Study plan', hint: 'At 5 PM, if this week’s plan has items and you have not studied.' },
  { key: 'goal_enabled', label: 'Goal deadlines', hint: 'When a goal is due within a week.' },
  { key: 'task_enabled', label: 'Tasks due today', hint: 'In the morning, when tasks are due.' },
]

function zones(current: string): string[] {
  let all: string[]
  try {
    all = Intl.supportedValuesOf('timeZone')
  } catch {
    all = []
  }
  return all.includes(current) ? all : [current, ...all]
}

function deviceZone(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone
  } catch {
    return ''
  }
}

function Check({ checked, disabled, onChange, label, hint }: {
  checked: boolean; disabled?: boolean; onChange: (value: boolean) => void; label: string; hint?: string
}) {
  return (
    <label className="flex min-w-0 items-start gap-3">
      <input
        type="checkbox"
        checked={checked}
        disabled={disabled}
        onChange={(event) => onChange(event.target.checked)}
        className="mt-0.5 size-4 shrink-0 accent-[var(--color-brand)]"
      />
      <span className="min-w-0">
        <span className="block text-label text-ink">{label}</span>
        {hint && <span className="block text-meta text-ink-subtle">{hint}</span>}
      </span>
    </label>
  )
}

function TimeField({ value, label, disabled, onSave }: {
  value: string; label: string; disabled?: boolean; onSave: (value: string) => void
}) {
  // Remounted (keyed by value) when the saved time changes, so no syncing effect.
  const [draft, setDraft] = useState(value)
  return (
    // The input is full-width by design; the wrapper sets its size.
    <span className="block w-36 shrink-0">
      <TextInput
        type="time"
        aria-label={label}
        value={draft}
        disabled={disabled}
        onChange={(event) => setDraft(event.target.value)}
        onBlur={() => { if (/^\d\d:\d\d$/.test(draft) && draft !== value) onSave(draft) }}
      />
    </span>
  )
}

function PushControls({ settings }: { settings: PulseSettings }) {
  const queryClient = useQueryClient()
  const support = pushSupport()
  const [here, setHere] = useState<boolean | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    void deviceSubscribed().then(setHere).catch(() => setHere(false))
  }, [])

  async function toggle(on: boolean) {
    setBusy(true)
    setError(null)
    try {
      if (on) {
        const subscription = await subscribeDevice(settings.push.public_key!)
        await pulseApi.subscribe(subscription)
      } else {
        const endpoint = await unsubscribeDevice()
        await pulseApi.unsubscribe(endpoint)
      }
      setHere(on)
      await queryClient.invalidateQueries({ queryKey: pulseKeys.settings })
    } catch (failure) {
      setError(failure instanceof ApiError || failure instanceof Error ? failure.message : 'Could not change that.')
    } finally {
      setBusy(false)
    }
  }

  if (!settings.push.available) {
    return <p className="text-meta text-ink-subtle">Phone notifications are not set up on this server yet, so notes appear in Pulse only.</p>
  }
  return (
    <div className="flex flex-col gap-2">
      {support === 'supported' ? (
        <Check
          checked={Boolean(here)}
          disabled={busy || here === null || !settings.preferences.enabled}
          onChange={(value) => void toggle(value)}
          label="Send notes to this device"
          hint={settings.push.devices > 0
            ? `On for ${settings.push.devices} device${settings.push.devices === 1 ? '' : 's'}.`
            : 'Your browser will ask for permission.'}
        />
      ) : (
        <p className="text-meta text-ink-subtle">This browser cannot receive push notifications.</p>
      )}
      <p className="text-meta text-ink-subtle">
        On iPhone, notifications only work from the installed app: open this site in Safari, tap Share, then
        Add to Home Screen, and turn this on from there.
      </p>
      {error && <p role="alert" className="text-meta text-danger">{error}</p>}
    </div>
  )
}

/**
 * When Pulse may speak first, and how.
 *
 * Its own section, saved as you change it. Hidden on an instance without an
 * API key, the same as Pulse itself.
 */
export function PulseNotesSettings() {
  const assistant = useAssistantState()
  const query = usePulseSettings()
  const save = useSavePulsePreferences()
  const settings = query.data
  const prefs = settings?.preferences
  const zoneList = useMemo(() => zones(prefs?.time_zone ?? 'America/New_York'), [prefs?.time_zone])
  const here = deviceZone()

  if (!assistant.data?.configured) return null

  const update = (changes: Partial<PulsePreferences>) => save.mutate(changes)
  const off = !prefs?.enabled

  return (
    <Card title="Pulse notes" subtitle="Short notes Pulse leaves on its own" icon={BellRing} accent="brand">
      {!prefs || !settings ? (
        query.isError
          ? <p className="text-label text-danger">Could not load these settings.</p>
          : <p className="text-meta text-ink-subtle">Loading…</p>
      ) : (
        <div className="flex flex-col gap-5">
          <Check
            checked={prefs.enabled}
            disabled={save.isPending}
            onChange={(enabled) => update({ enabled })}
            label="Let Pulse leave notes"
            hint={`At most ${settings.daily_cap} a day, never in quiet hours. Notes only suggest; nothing is logged for you.`}
          />

          <fieldset className="flex flex-col gap-3" disabled={!prefs.enabled}>
            <legend className="mb-2 text-caption font-semibold uppercase tracking-wide text-ink-subtle">Which notes</legend>
            {KINDS.map((kind) => (
              <div key={kind.key} className="flex flex-wrap items-start justify-between gap-x-4 gap-y-2">
                <div className="min-w-0 flex-1 basis-56">
                  <Check checked={prefs[kind.key]} disabled={off} onChange={(value) => update({ [kind.key]: value })}
                         label={kind.label} hint={kind.hint} />
                </div>
                {kind.time && (
                  <TimeField key={prefs[kind.time]} value={prefs[kind.time]} label={`${kind.label} time`}
                             disabled={off || !prefs[kind.key]} onSave={(value) => update({ [kind.time!]: value })} />
                )}
              </div>
            ))}
          </fieldset>

          <div className="flex flex-col gap-2">
            <span className="text-caption font-semibold uppercase tracking-wide text-ink-subtle">Quiet hours</span>
            <div className="flex flex-wrap items-center gap-2 text-label text-ink-muted">
              <TimeField key={prefs.quiet_start} value={prefs.quiet_start} label="Quiet hours start" disabled={off}
                         onSave={(quiet_start) => update({ quiet_start })} />
              <span>to</span>
              <TimeField key={prefs.quiet_end} value={prefs.quiet_end} label="Quiet hours end" disabled={off}
                         onSave={(quiet_end) => update({ quiet_end })} />
            </div>
          </div>

          <div className="flex flex-col gap-2">
            <label htmlFor="pulse-time-zone" className="text-caption font-semibold uppercase tracking-wide text-ink-subtle">
              Time zone
            </label>
            <div className="flex min-w-0 flex-wrap items-center gap-2">
              <Select id="pulse-time-zone" value={prefs.time_zone} disabled={off}
                      onChange={(event) => update({ time_zone: event.target.value })}
                      className="min-w-0 max-w-full flex-1 basis-56">
                {zoneList.map((zone) => <option key={zone} value={zone}>{zone.replace(/_/g, ' ')}</option>)}
              </Select>
              {here && here !== prefs.time_zone && zoneList.includes(here) && (
                <Button size="sm" variant="ghost" disabled={off} onClick={() => update({ time_zone: here })}>
                  Use {here.replace(/_/g, ' ')}
                </Button>
              )}
            </div>
          </div>

          <div className="flex flex-col gap-2">
            <span className="text-caption font-semibold uppercase tracking-wide text-ink-subtle">On your phone</span>
            <PushControls settings={settings} />
          </div>

          {save.isError && (
            <p role="alert" className="text-label text-danger">
              {save.error instanceof ApiError ? save.error.message : 'Could not save that. Try again.'}
            </p>
          )}
        </div>
      )}
    </Card>
  )
}
