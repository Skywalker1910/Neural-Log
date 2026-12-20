/**
 * "The person just did this", for the walkthrough's practice steps.
 *
 * A practice step waits for something real to happen in the app - a day saved,
 * a Pulse card saved, a Settings zone saved - and the only trustworthy place to
 * learn that is the success handler that did it. Those handlers fire one of
 * these; the tour, if it is running, listens. Nothing listens otherwise, and
 * firing costs nothing. Same shape as assistantBus.ts.
 */

const EVENT = 'neurallog:practice'

export type PracticeSignal =
  /** The check-in was saved (PUT /api/days/<date> succeeded). */
  | 'day-saved'
  /** A Pulse card was saved: the proposal's apply succeeded. */
  | 'pulse-applied'
  /** A Settings zone closed through Save and close, or Done: `settings-saved:<zone>`. */
  | `settings-saved:${string}`

export function reportPractice(signal: PracticeSignal): void {
  window.dispatchEvent(new CustomEvent<PracticeSignal>(EVENT, { detail: signal }))
}

/** Returns the unsubscribe function, for an effect cleanup. */
export function onPractice(handler: (signal: PracticeSignal) => void): () => void {
  const listener = (event: Event) => handler((event as CustomEvent<PracticeSignal>).detail)
  window.addEventListener(EVENT, listener)
  return () => window.removeEventListener(EVENT, listener)
}
