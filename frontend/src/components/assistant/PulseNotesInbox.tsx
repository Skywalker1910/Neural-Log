import { useEffect, useRef, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import {
  ArrowUpRight, Flame, GraduationCap, ListChecks, MoonStar, Sunrise, Target, UtensilsCrossed, X, type LucideIcon,
} from 'lucide-react'

import { pulseApi, pulseKeys, usePulseNotes, type PulseNote, type PulseNoteKind } from '../../api/pulse'
import { queryKeys } from '../../api/queries'
import { cn } from '../../lib/cn'
import { accentText, type Accent } from '../../navigation'

const KIND: Record<PulseNoteKind, { icon: LucideIcon; accent: Accent }> = {
  brief: { icon: Sunrise, accent: 'brand' },
  wrapup: { icon: MoonStar, accent: 'recovery' },
  streak: { icon: Flame, accent: 'discipline' },
  lunch: { icon: UtensilsCrossed, accent: 'lifestyle' },
  study: { icon: GraduationCap, accent: 'learning' },
  goal: { icon: Target, accent: 'goals' },
  task: { icon: ListChecks, accent: 'goals' },
}

const SHOWN = 3

/**
 * Notes Pulse left on its own, at the top of the panel.
 *
 * Quiet by design: nothing when there are none, three at most before "more",
 * and opening the panel counts as reading them (which clears the launcher's
 * dot). A note's button only starts a chat; whatever it leads to still goes
 * through a proposal and Undo.
 */
export function PulseNotesInbox({ onAction }: { onAction: (note: PulseNote) => void }) {
  const queryClient = useQueryClient()
  const notes = usePulseNotes()
  const [expanded, setExpanded] = useState(false)
  const [hidden, setHidden] = useState<number[]>([])
  const markedRead = useRef(false)

  const list = (notes.data?.notes ?? []).filter((note) => !hidden.includes(note.id))
  const unread = notes.data?.unread ?? 0

  useEffect(() => {
    if (markedRead.current || !unread) return
    markedRead.current = true
    void pulseApi.readAll()
      .then(() => queryClient.invalidateQueries({ queryKey: queryKeys.assistantState }))
      .catch(() => {})
  }, [unread, queryClient])

  if (!list.length) return null

  function dismiss(note: PulseNote) {
    setHidden((current) => [...current, note.id])
    void pulseApi.dismiss(note.id)
      .then(() => queryClient.invalidateQueries({ queryKey: pulseKeys.notes }))
      .catch(() => setHidden((current) => current.filter((id) => id !== note.id)))
  }

  const visible = expanded ? list : list.slice(0, SHOWN)

  return (
    <section aria-label="Notes from Pulse" className="pulse-notes mb-5">
      <div className="mb-2 flex items-center justify-between gap-2 px-1">
        <h2 className="text-caption font-semibold uppercase tracking-wide text-ink-subtle">From Pulse</h2>
        {list.length > SHOWN && (
          <button type="button" onClick={() => setExpanded((value) => !value)}
                  className="text-caption font-medium text-ink-subtle hover:text-ink">
            {expanded ? 'Show fewer' : `Show all ${list.length}`}
          </button>
        )}
      </div>
      <ul className="space-y-2">
        {visible.map((note) => {
          const kind = KIND[note.kind] ?? KIND.brief
          return (
            <li key={note.id} className="pulse-note relative flex gap-3 rounded-md border border-line bg-surface-card p-3">
              <span className={cn('mt-0.5 flex w-5 shrink-0 justify-center', accentText[kind.accent])}>
                <kind.icon size={16} aria-hidden />
              </span>
              <div className="min-w-0 flex-1">
                <p className="flex items-center gap-1.5 pr-6 text-label font-semibold text-ink">
                  {!note.read && <span className="pulse-unread size-1.5 shrink-0 rounded-full bg-brand" aria-label="New" />}
                  <span className="min-w-0 break-words">{note.title}</span>
                </p>
                <p className="mt-0.5 break-words text-meta leading-relaxed text-ink-muted">{note.body}</p>
                {note.action && (
                  <button
                    type="button"
                    onClick={() => {
                      onAction(note)
                      dismiss(note)
                    }}
                    className="mt-2 inline-flex items-center gap-1 text-caption font-medium text-brand-hover hover:underline"
                  >
                    {note.action.label} <ArrowUpRight size={12} aria-hidden />
                  </button>
                )}
              </div>
              <button
                type="button"
                onClick={() => dismiss(note)}
                aria-label={`Dismiss: ${note.title}`}
                title="Dismiss"
                className="absolute right-1.5 top-1.5 flex size-7 items-center justify-center rounded-full text-ink-subtle hover:bg-surface-overlay hover:text-ink"
              >
                <X size={14} aria-hidden />
              </button>
            </li>
          )
        })}
      </ul>
    </section>
  )
}
