import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { ChevronRight, X, type LucideIcon } from 'lucide-react'

import { cn } from '../../lib/cn'
import { reportPractice } from '../../lib/practiceBus'
import { accentText, type Accent } from '../../navigation'
import { Button } from '../ui/Button'
import { CardAccentContext } from '../ui/cardAccent'
import { ConfirmationDialog } from '../ui/ConfirmationDialog'
import { ZoneDraftContext, type ZoneDraftRegistry } from './zoneDrafts'

export interface ZoneSummaryLine {
  label: string
  value: ReactNode
  /** Dims a value that is a default or simply off. */
  muted?: boolean
}

interface ZoneTileProps {
  id: string
  title: string
  description: string
  icon: LucideIcon
  accent: Accent
  lines: ZoneSummaryLine[]
  onOpen: () => void
}

/**
 * One zone of Settings at a glance: what it covers and where things stand.
 * The whole tile is the button that opens its detailed view.
 */
export function ZoneTile({ id, title, description, icon: Icon, accent, lines, onOpen }: ZoneTileProps) {
  return (
    <button
      type="button"
      onClick={onOpen}
      data-zone={id}
      data-tour={`settings-${id}`}
      aria-label={`${title}: open settings`}
      className="group flex h-full min-w-0 flex-col rounded-xl border border-line bg-surface-card p-5 text-left transition-colors hover:border-line-strong focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand"
    >
      <span className="flex items-start gap-3">
        <Icon size={22} className={cn('mt-0.5 shrink-0', accentText[accent])} aria-hidden />
        <span className="min-w-0 flex-1">
          <span className="block text-section text-ink">{title}</span>
          <span className="block text-meta text-ink-subtle">{description}</span>
        </span>
        <ChevronRight size={18} aria-hidden
                      className="mt-1 shrink-0 text-ink-subtle transition-transform group-hover:translate-x-0.5 group-hover:text-ink" />
      </span>

      <span className="mt-4 flex flex-1 flex-col divide-y divide-line border-t border-line">
        {lines.map((line) => (
          <span key={line.label} className="flex min-w-0 items-baseline justify-between gap-3 py-2">
            <span className="shrink-0 text-meta text-ink-subtle">{line.label}</span>
            <span className={cn('min-w-0 truncate text-right text-label', line.muted ? 'text-ink-subtle' : 'text-ink')}>
              {line.value}
            </span>
          </span>
        ))}
      </span>

      <span className={cn('mt-3 text-meta font-medium', accentText[accent])}>Change settings</span>
    </button>
  )
}

interface ZonePanelProps {
  /** The zone's id, reported when it is saved (see lib/practiceBus.ts). */
  id?: string
  title: string
  description: string
  icon: LucideIcon
  accent: Accent
  onClose: () => void
  /** A line in the footer, e.g. which actions happen straight away. */
  note?: string
  children: ReactNode
}

/**
 * A zone's detailed view: every setting in that area, saved together.
 *
 * Editors inside register drafts (see zoneDrafts.ts). "Save and close" saves
 * every dirty one and closes only if all of them succeeded. Closing any other
 * way - Cancel, the X, Escape, the backdrop - asks first when something is
 * unsaved.
 */
export function ZonePanel({ id, title, description, icon: Icon, accent, onClose, note, children }: ZonePanelProps) {
  const panelRef = useRef<HTMLDivElement>(null)
  const saves = useRef(new Map<string, () => Promise<unknown>>())
  const [dirty, setDirty] = useState<ReadonlySet<string>>(new Set())
  const [saving, setSaving] = useState(false)
  const [failed, setFailed] = useState(false)
  const [confirmDiscard, setConfirmDiscard] = useState(false)

  const registry = useMemo<ZoneDraftRegistry>(() => ({
    set: (id, isDirty, save) => {
      saves.current.set(id, save)
      setDirty((current) => {
        if (current.has(id) === isDirty) return current
        const next = new Set(current)
        if (isDirty) next.add(id)
        else next.delete(id)
        return next
      })
    },
    remove: (id) => {
      saves.current.delete(id)
      setDirty((current) => {
        if (!current.has(id)) return current
        const next = new Set(current)
        next.delete(id)
        return next
      })
    },
  }), [])

  const requestClose = useCallback(() => {
    if (saving) return
    if (dirty.size > 0) setConfirmDiscard(true)
    else onClose()
  }, [dirty, saving, onClose])

  const saveAndClose = async () => {
    const pending = [...dirty].map((id) => saves.current.get(id)).filter((save) => save !== undefined)
    if (pending.length === 0) {
      // Done with nothing to save still confirms what is there.
      if (id) reportPractice(`settings-saved:${id}`)
      onClose()
      return
    }
    setSaving(true)
    setFailed(false)
    const results = await Promise.allSettled(pending.map((save) => save()))
    setSaving(false)
    if (results.some((result) => result.status === 'rejected')) setFailed(true)
    else {
      if (id) reportPractice(`settings-saved:${id}`)
      onClose()
    }
  }

  useEffect(() => {
    panelRef.current?.focus()
    const previousOverflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    return () => { document.body.style.overflow = previousOverflow }
  }, [])

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== 'Escape' || confirmDiscard) return
      // A dialog opened from inside this one (a setup guide, a confirmation)
      // handles its own Escape; only the topmost dialog should react.
      const dialogs = document.querySelectorAll('[role="dialog"]')
      if (dialogs[dialogs.length - 1] !== panelRef.current) return
      requestClose()
    }
    document.addEventListener('keydown', onKeyDown)
    return () => document.removeEventListener('keydown', onKeyDown)
  }, [requestClose, confirmDiscard])

  const unsaved = dirty.size

  return (
    <div className="fixed inset-0 z-50 flex items-stretch justify-center bg-black/75 sm:items-center sm:p-6"
         onClick={requestClose}>
      <div
        ref={panelRef}
        role="dialog"
        aria-modal="true"
        // "Pulse settings", not "Pulse": the assistant's own panel is "Pulse".
        aria-label={`${title} settings`}
        tabIndex={-1}
        onClick={(event) => event.stopPropagation()}
        className="flex h-full w-full max-w-5xl flex-col overflow-hidden border-line bg-surface-base shadow-overlay outline-none sm:h-auto sm:max-h-[min(90vh,960px)] sm:rounded-xl sm:border"
      >
        <header className="flex items-start gap-3 border-b border-line px-5 py-4">
          <Icon size={24} className={cn('mt-1 shrink-0', accentText[accent])} aria-hidden />
          <div className="min-w-0 flex-1">
            <h2 className="text-heading text-ink">{title}</h2>
            <p className="text-meta text-ink-subtle">{description}</p>
          </div>
          <button type="button" onClick={requestClose} aria-label="Close" disabled={saving}
                  className="-mr-1 rounded-md p-1.5 text-ink-subtle transition-colors hover:bg-surface-raised hover:text-ink">
            <X size={20} aria-hidden />
          </button>
        </header>

        <div className="min-h-0 flex-1 overflow-y-auto px-4 py-5 sm:px-6">
          <ZoneDraftContext.Provider value={registry}>
            {/* Every card inside wears the zone's colour. */}
            <CardAccentContext.Provider value={accent}>{children}</CardAccentContext.Provider>
          </ZoneDraftContext.Provider>
        </div>

        {/* data-tour-keep-clear: the walkthrough never parks its card on Save. */}
        <footer data-tour-keep-clear className="flex flex-wrap items-center justify-between gap-3 border-t border-line px-5 py-3.5">
          <p className="min-w-0 flex-1 basis-56 text-meta" role="status">
            {failed ? (
              <span className="text-danger">Some changes could not be saved. They are still here: try again.</span>
            ) : unsaved > 0 ? (
              <span className="text-ink">Unsaved changes in {unsaved} {unsaved === 1 ? 'section' : 'sections'}.</span>
            ) : (
              <span className="text-ink-subtle">{note ?? 'No unsaved changes.'}</span>
            )}
          </p>
          <div className="ml-auto flex gap-2">
            <Button variant="ghost" onClick={requestClose} disabled={saving}>Cancel</Button>
            <Button variant="primary" onClick={saveAndClose} loading={saving}>
              {unsaved > 0 ? 'Save and close' : 'Done'}
            </Button>
          </div>
        </footer>
      </div>

      {confirmDiscard && (
        <div onClick={(event) => event.stopPropagation()}>
          <ConfirmationDialog
            open
            title="Discard your changes?"
            description="You changed settings here without saving them."
            confirmLabel="Discard"
            cancelLabel="Keep editing"
            destructive
            onConfirm={() => { setConfirmDiscard(false); onClose() }}
            onCancel={() => setConfirmDiscard(false)}
          />
        </div>
      )}
    </div>
  )
}
