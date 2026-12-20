import { useMemo, useState } from 'react'
import { Globe, LocateFixed } from 'lucide-react'

import { ApiError } from '../../api/client'
import {
  deviceTimeZone, filterZones, useSaveTimeZone, useTimeZone, zoneLabel, zoneList, zoneOffset,
} from '../../api/timezone'
import { Button } from '../ui/Button'
import { Card } from '../ui/Card'
import { Select, TextInput } from '../ui/Field'
import { useZoneDraft } from './zoneDrafts'

function localTime(zone: string): string {
  try {
    return new Intl.DateTimeFormat(undefined, { timeZone: zone, weekday: 'short', hour: 'numeric', minute: '2-digit' })
      .format(new Date())
  } catch {
    return ''
  }
}

/**
 * The account's time zone: one setting for the weekly letter, Pulse notes,
 * connected apps and what "today" means. Inside a Settings zone the choice is
 * a draft, saved with the zone; on its own it is saved as soon as it is picked.
 */
export function TimeZoneSettings() {
  const query = useTimeZone()
  const save = useSaveTimeZone()
  const [search, setSearch] = useState('')
  const [draft, setDraft] = useState<string | null>(null)
  const stored = query.data?.time_zone ?? ''
  const pending = draft !== null && draft !== stored
  const saved = pending ? draft : stored
  const all = useMemo(() => zoneList(saved || undefined), [saved])
  const matches = useMemo(() => filterZones(all, search), [all, search])
  const here = deviceTimeZone()
  const hereKnown = Boolean(here) && all.includes(here)
  const differs = hereKnown && here !== saved

  const inZone = useZoneDraft('time-zone', pending, async () => {
    if (draft) await save.mutateAsync(draft)
    setDraft(null)
    setSearch('')
  })

  const choose = (zone: string) => {
    if (!zone) return
    if (inZone) setDraft(zone === stored ? null : zone)
    else if (zone !== stored) save.mutate(zone, { onSuccess: () => setSearch('') })
  }

  return (
    // The wrapper is what the walkthrough's time zone step points at.
    <div data-tour="settings-time-zone" className="min-w-0">
    <Card title="Time zone" subtitle="When your days start and end" icon={Globe} accent="brand">
      {!query.data ? (
        query.isError
          ? <p className="text-label text-danger">Could not load your time zone.</p>
          : <p className="text-meta text-ink-subtle">Loading…</p>
      ) : (
        <div className="flex flex-col gap-4">
          <div className="min-w-0">
            <p className="text-label text-ink">
              {zoneLabel(saved)}
              {zoneOffset(saved) && <span className="text-ink-subtle"> · {zoneOffset(saved)}</span>}
            </p>
            <p className="text-meta text-ink-subtle">
              {pending
                ? `Saves when you press Save and close. It is ${localTime(saved)} there.`
                : query.data.chosen ? `It is ${localTime(saved)} there.` : 'The default, until you choose one.'}
            </p>
          </div>

          {differs && (
            <p role="status" className="flex flex-wrap items-center gap-x-2 gap-y-1 text-meta text-ink-muted">
              <span>This device is set to {zoneLabel(here)}.</span>
              <button type="button" className="text-brand disabled:opacity-50" disabled={save.isPending}
                      onClick={() => choose(here)}>
                Switch to it
              </button>
            </p>
          )}

          <div className="flex flex-col gap-2">
            <label htmlFor="account-time-zone-search"
                   className="text-caption font-semibold uppercase tracking-wide text-ink-subtle">
              Change time zone
            </label>
            <TextInput id="account-time-zone-search" type="search" placeholder="Search, e.g. London or Kolkata"
                       value={search} onChange={(event) => setSearch(event.target.value)} autoComplete="off" />
            <Select aria-label="Time zone" value={matches.includes(saved) ? saved : ''} disabled={save.isPending}
                    onChange={(event) => choose(event.target.value)}>
              {!matches.includes(saved) && (
                <option value="" disabled>
                  {matches.length ? `${matches.length} match${matches.length === 1 ? '' : 'es'}: pick one` : 'No zone matches that search'}
                </option>
              )}
              {matches.map((zone) => <option key={zone} value={zone}>{zoneLabel(zone)}</option>)}
            </Select>
            <div>
              <Button size="sm" variant="secondary" icon={LocateFixed} disabled={!hereKnown || !differs || save.isPending}
                      loading={save.isPending} onClick={() => choose(here)}>
                Use this device’s time zone
              </Button>
            </div>
          </div>

          <p className="text-meta text-ink-subtle">
            Your weekly letter arrives on Sunday at 8:00 AM in this zone, and Pulse notes keep to its clock. It also
            decides which day “today” is when you log from Claude or ChatGPT.
          </p>

          {save.isError && (
            <p role="alert" className="text-label text-danger">
              {save.error instanceof ApiError ? save.error.message : 'Could not save that. Try again.'}
            </p>
          )}
        </div>
      )}
    </Card>
    </div>
  )
}
