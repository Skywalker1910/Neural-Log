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
