import { lazy, Suspense, useEffect, useState } from 'react'
import { Sparkles } from 'lucide-react'
import { AnimatePresence } from 'motion/react'

import { NOTE_PARAM } from '../../api/pulse'
import { useAssistantState } from '../../api/queries'
import { notifyAssistantClosed, onCloseAssistant, onOpenAssistant, type OpenAssistantRequest } from '../../lib/assistantBus'
import { cn } from '../../lib/cn'
import './assistant.css'

/*
  The panel - its cards, forms and streaming chat - is most of the assistant's
  code, and nobody needs it to see Home. So it is its own chunk: the shell ships
  only this button, and the panel is fetched in the background once we know the
  instance has an API key, so opening it does not wait on the network either.
*/
const loadPanel = () => import('./AssistantPanel')
const AssistantPanel = lazy(() => loadPanel().then((module) => ({ default: module.AssistantPanel })))

/**
 * The button, and the panel it opens.
 *
 * Renders nothing when the instance has no API key - see AssistantPanel.tsx
 * for why.
 */
export function AssistantLauncher() {
  // A tapped push notification opens the app at /?pulse_note=ID: start with
  // Pulse open, where the note is waiting.
  const [request, setRequest] = useState<OpenAssistantRequest | null>(() =>
    new URLSearchParams(window.location.search).has(NOTE_PARAM) ? { kind: 'general' } : null)
  const assistant = useAssistantState()

  // Today's "check in by chat" button fires this. Subscribed unconditionally:
  // hooks cannot be called after an early return, and it costs nothing.
  useEffect(() => onOpenAssistant(setRequest), [])
  // The walkthrough tidying up between steps.
  useEffect(() => onCloseAssistant(() => setRequest(null)), [])

  // ...and tidy the address bar.
  useEffect(() => {
    const url = new URL(window.location.href)
    if (!url.searchParams.has(NOTE_PARAM)) return
    url.searchParams.delete(NOTE_PARAM)
    window.history.replaceState(window.history.state, '', url.pathname + url.search + url.hash)
  }, [])

  const configured = Boolean(assistant.data?.configured)
  useEffect(() => {
    if (configured) void loadPanel()
  }, [configured])

  const unread = assistant.data?.pulse_unread ?? 0

  if (!configured) return null

  return (
    <>
      {!request && (
        <button
          type="button"
          onClick={() => setRequest({ kind: 'general' })}
          data-tour="pulse-launcher"
          aria-label={unread ? `Open Pulse, ${unread} new note${unread === 1 ? '' : 's'}` : 'Open Pulse'}
          title="Ask Pulse"
          className={cn(
            'assistant-launcher fixed bottom-20 right-4 z-40 flex h-12 items-center gap-2.5 rounded-full lg:bottom-6 lg:right-6',
            'border border-line-strong bg-surface-raised/90 p-1.5 backdrop-blur-md lg:pr-4',
            'transition-[transform,border-color] duration-200 ease-apple hover:-translate-y-0.5 hover:border-brand/50',
          )}
        >
          <span className="assistant-mark relative flex size-9 items-center justify-center rounded-full text-white">
            <Sparkles size={18} aria-hidden />
            {unread > 0 && <span className="pulse-launcher-dot absolute -right-0.5 -top-0.5 size-3 rounded-full" aria-hidden />}
          </span>
          <span className="hidden text-label font-medium text-ink lg:inline">Ask Pulse</span>
        </button>
      )}

      <AnimatePresence>
        {request && (
          // Keyed by mode: switching from free chat to a check-in should
          // start a fresh panel, not carry the old transcript into it.
          <Suspense key={request.kind} fallback={null}>
            <AssistantPanel request={request} onClose={() => { setRequest(null); notifyAssistantClosed() }} />
          </Suspense>
        )}
      </AnimatePresence>
    </>
  )
}
