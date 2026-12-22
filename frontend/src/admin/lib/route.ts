import { useSyncExternalStore } from 'react'

/**
 * Where you are in the admin center, kept in the URL hash: `#/people`,
 * `#/people/42` (a person open), `#/security`. A reload keeps your place and
 * the back button steps out of a zone.
 *
 * A hash rather than paths so the admin server needs no SPA fallback route:
 * it serves admin.html at `/` and nothing else.
 */

export const ZONE_IDS = ['overview', 'people', 'access', 'email', 'pulse', 'content', 'security', 'devices', 'system'] as const
export type ZoneId = (typeof ZONE_IDS)[number]

export interface AdminRoute {
  /** null on the home grid. */
  zone: ZoneId | null
  /** What is open inside the zone, e.g. a person's id. */
  item: string | null
}

export function parseHash(hash: string): AdminRoute {
  const [zone, item] = hash.replace(/^#\/?/, '').split('/')
  const known = (ZONE_IDS as readonly string[]).includes(zone)
  return { zone: known ? (zone as ZoneId) : null, item: known && item ? decodeURIComponent(item) : null }
}

export function hrefFor(zone: ZoneId | null, item?: string | number | null): string {
  if (!zone) return '#/'
  return item === undefined || item === null ? `#/${zone}` : `#/${zone}/${encodeURIComponent(String(item))}`
}

export function navigate(zone: ZoneId | null, item?: string | number | null) {
  window.location.hash = hrefFor(zone, item)
}

const subscribe = (listener: () => void) => {
  window.addEventListener('hashchange', listener)
  return () => window.removeEventListener('hashchange', listener)
}

const snapshot = () => window.location.hash

export function useRoute(): AdminRoute {
  return parseHash(useSyncExternalStore(subscribe, snapshot))
}
