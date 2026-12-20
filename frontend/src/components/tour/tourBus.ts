/**
 * Starting the walkthrough from somewhere that is not the shell.
 *
 * The same shape as lib/assistantBus.ts: Help's "Replay the tour" button fires
 * an event, and the TourHost in the app shell, which owns the tour, listens.
 */

const EVENT = 'neurallog:start-tour'

export function startTour(): void {
  window.dispatchEvent(new Event(EVENT))
}

/** Returns the unsubscribe function, for an effect cleanup. */
export function onStartTour(handler: () => void): () => void {
  window.addEventListener(EVENT, handler)
  return () => window.removeEventListener(EVENT, handler)
}

const TIDY = 'neurallog:tour-tidy'

/**
 * Before every step, and when the tour ends, the tour asks the screen to put
 * away what it has open: the phone's More sheet, a badge celebration. Pulse has
 * its own close event (assistantBus.ts) and a Settings zone closes by URL.
 */
export function tidyScreen(): void {
  window.dispatchEvent(new Event(TIDY))
}

/** Returns the unsubscribe function, for an effect cleanup. */
export function onTidyScreen(handler: () => void): () => void {
  window.addEventListener(TIDY, handler)
  return () => window.removeEventListener(TIDY, handler)
}
