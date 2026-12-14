import { shiftISO } from './date'

/*
  The 7-day edit window, as the client sees it. The server (locks.py) is the
  guarantee; this only keeps the UI from offering an edit it would refuse.

  The client uses the local date with no grace. The server allows an extra day
  because it only knows UTC, so the client always locks at or before the server
  does - a button that is shown will work.
*/
export const LOCK_DAYS = 7

/** The earliest date that can still be changed. */
export function editableFrom(today: string): string {
  return shiftISO(today, -LOCK_DAYS)
}

export function isLocked(date: string, today: string): boolean {
  return date < editableFrom(today)
}

export const LOCK_EXPLAINER =
  `Entries can be changed for ${LOCK_DAYS} days after their date. After that they are kept as recorded, so your scores, streaks and weekly reviews stay true to what happened.`
