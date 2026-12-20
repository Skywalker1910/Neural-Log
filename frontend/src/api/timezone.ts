import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { api } from './client'
import { pulseKeys } from './pulse'

/**
 * The account's time zone: one setting the server reads for the weekly letter
 * (Sunday 8 AM), Pulse notes, connected apps' "today" and its own fallback
 * "today" (see time_zones.py).
 */

export interface TimeZoneState {
  /** IANA name, e.g. "Europe/London". The default when never chosen. */
  time_zone: string
  /** False until someone picks a zone; the default is then in effect. */
  chosen: boolean
  default: string
  /** Today's date in that zone, YYYY-MM-DD. */
  today: string
}

export const timeZoneKeys = {
  account: ['account', 'time-zone'] as const,
}

export function useTimeZone() {
  return useQuery({
    queryKey: timeZoneKeys.account,
    queryFn: () => api.get<TimeZoneState>('/api/account/time-zone'),
  })
}

export function useSaveTimeZone() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (timeZone: string) => api.put<TimeZoneState>('/api/account/time-zone', { time_zone: timeZone }),
    onSuccess: (state) => {
      queryClient.setQueryData(timeZoneKeys.account, state)
      // Pulse notes' settings echo the zone they are judged in.
      void queryClient.invalidateQueries({ queryKey: pulseKeys.settings })
    },
  })
}

// --- helpers (pure, unit-tested) ----------------------------------------------------

/**
 * Browsers name zones from ICU, which still uses names the IANA database
 * retired: Chrome reports Asia/Calcutta, so a search for "Kolkata" found
 * nothing. Shown and saved under today's name; the server accepts both.
 */
const RENAMED: Record<string, string> = {
  'Asia/Calcutta': 'Asia/Kolkata', 'Asia/Katmandu': 'Asia/Kathmandu', 'Asia/Saigon': 'Asia/Ho_Chi_Minh',
  'Asia/Rangoon': 'Asia/Yangon', 'Europe/Kiev': 'Europe/Kyiv', 'Atlantic/Faeroe': 'Atlantic/Faroe',
  'America/Godthab': 'America/Nuuk', 'Africa/Asmera': 'Africa/Asmara',
  'America/Buenos_Aires': 'America/Argentina/Buenos_Aires', 'Pacific/Truk': 'Pacific/Chuuk',
  'Pacific/Ponape': 'Pacific/Pohnpei', 'Pacific/Enderbury': 'Pacific/Kanton',
}

/** Today's IANA name for a zone the browser may report under an old one. */
export function modernZone(zone: string): string {
  return RENAMED[zone] ?? zone
}

/** The zone this device is set to, or '' if the browser will not say. */
export function deviceTimeZone(): string {
  try {
    return modernZone(Intl.DateTimeFormat().resolvedOptions().timeZone || '')
  } catch {
    return ''
  }
}

/** Every zone the browser knows, by today's names, with `current` included even if it does not. */
export function zoneList(current?: string): string[] {
  let all: string[]
  try {
    all = Intl.supportedValuesOf('timeZone').map(modernZone)
  } catch {
    all = []
  }
  // Some browsers list only canonical names and omit UTC.
  if (!all.includes('UTC')) all = [...all, 'UTC']
  all = [...new Set(all)].sort()
  return current && !all.includes(current) ? [current, ...all] : all
}

/** "America/New_York" -> "America / New York". */
export function zoneLabel(zone: string): string {
  return zone.replace(/_/g, ' ').replace(/\//g, ' / ')
}

/** The zone's current UTC offset, e.g. "GMT+5:30", or '' if unknown. */
export function zoneOffset(zone: string, at: Date = new Date()): string {
  try {
    const part = new Intl.DateTimeFormat('en-US', { timeZone: zone, timeZoneName: 'shortOffset' })
      .formatToParts(at).find((p) => p.type === 'timeZoneName')
    return part?.value ?? ''
  } catch {
    return ''
  }
}

/** Zones whose name matches every word of `query`, ignoring case, spaces and underscores. */
export function filterZones(zones: string[], query: string): string[] {
  const words = query.toLowerCase().replace(/[_/]/g, ' ').split(/\s+/).filter(Boolean)
  if (!words.length) return zones
  return zones.filter((zone) => {
    const name = zone.toLowerCase().replace(/[_/]/g, ' ')
    return words.every((word) => name.includes(word))
  })
}
