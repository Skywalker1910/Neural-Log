/**
 * Pulse's chat as one continuous thread, the way a messaging app shows it.
 *
 * Every conversation is kept on the server; this file decides how they read
 * when laid end to end: a date chip where the day changes, a quiet "New chat"
 * or "Check-in" line where one conversation gives way to the next, and a time
 * on every message. What the model sees is unchanged - it still gets only the
 * live conversation - so scrolling back costs nothing per turn.
 */
import type { ChartSpec } from '../../api/assistant'
import { isoDate, weekdayMonthDay } from '../../lib/date'

export interface Turn {
  role: 'user' | 'assistant'
  text: string
  /** The stored message id. Absent for a turn sent this session until reload. */
  id?: number
  /** When it was said, as an ISO timestamp (UTC from the server). */
  at?: string
  /** Which conversation it belongs to: `c<id>` from the server, or this session's. */
  group?: string
  /** 'today' for a guided check-in, with the day it was about. */
  kind?: 'general' | 'today'
  subjectDate?: string | null
  /** This session's replies carry their trace, which the thumbs rate. */
  traceId?: number | null
  /** A photo sent this session, as a local object URL. Never uploaded for keeps. */
  image?: string
  /** Charts the analytics tools drew for this reply. Not kept in history. */
  charts?: ChartSpec[]
}

/** A message as `/api/assistant/conversation` and `/api/assistant/thread` return it. */
export interface StoredMessage {
  id: number
  role: 'user' | 'assistant'
  text: string
  at: string | null
  conversation_id: number
  kind?: 'general' | 'today'
  subject_date?: string | null
}

export interface ThreadPage {
  messages: StoredMessage[]
  next: number | null
}

export function fromStored(message: StoredMessage): Turn {
  return {
    id: message.id,
    role: message.role,
    text: message.text,
    at: message.at ?? undefined,
    group: `c${message.conversation_id}`,
    kind: message.kind,
    subjectDate: message.subject_date ?? null,
  }
}

/** What a plate photo says in the chat - matches PLATE_PHOTO_TEXT on the server. */
export const PLATE_PHOTO_TEXT = 'Photo of my plate'

/** Now, in the shape the server stamps messages with. */
export function now(): string {
  return new Date().toISOString()
}

function localDay(at: string): string {
  return isoDate(new Date(at))
}

/** "Today", "Yesterday", "Mon, Dec 14", or with the year once it is not this one. */
export function dayLabel(at: string): string {
  const day = localDay(at)
  const today = new Date()
  if (day === isoDate(today)) return 'Today'
  const yesterday = new Date(today)
  yesterday.setDate(today.getDate() - 1)
  if (day === isoDate(yesterday)) return 'Yesterday'
  const label = weekdayMonthDay(day)
  return day.slice(0, 4) === String(today.getFullYear()) ? label : `${label}, ${day.slice(0, 4)}`
}

/** "9:41 AM", in the reader's own clock. */
export function timeLabel(at: string): string {
  return new Date(at).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })
}

/**
 * What to draw above `current`: a date chip when the day changes, and a
 * conversation line when it starts a different conversation from `previous`.
 */
export function dividersBefore(
  previous: Turn | undefined,
  current: Turn,
  live: { group: string; kind: 'general' | 'today' },
): { day: string | null; chat: string | null } {
  const day = current.at && (!previous?.at || localDay(previous.at) !== localDay(current.at))
    ? dayLabel(current.at)
    : null

  const group = current.group ?? live.group
  const previousGroup = previous ? previous.group ?? live.group : null
  let chat: string | null = null
  if (previousGroup && previousGroup !== group) {
    const kind = current.group ? current.kind : live.kind
    chat = kind === 'today'
      ? `Check-in${current.subjectDate ? ` for ${weekdayMonthDay(current.subjectDate)}` : ''}`
      : 'New chat'
  }
  return { day, chat }
}
