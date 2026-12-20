/**
 * Opening the assistant from somewhere that is not the assistant.
 *
 * The launcher lives in the app shell and the Today page wants to open it in
 * check-in mode. Threading a callback down through the router to do that means
 * every page between them carries a prop it does not use, and a context provider
 * means a re-render of the whole tree whenever the panel opens.
 *
 * A window event is the smaller thing. The coupling is one-directional and
 * stringly-typed in exactly one place - here - and a page that fires it does not
 * need to know whether anything is listening, which is right: on an instance
 * with no API key, nothing is.
 */

const EVENT = 'neurallog:open-assistant'

export interface OpenAssistantRequest {
  /** 'today' runs the guided check-in; 'general' is free chat. */
  kind: 'general' | 'today'
  /** The day being discussed, for a check-in. Defaults to today on the server. */
  date?: string
  /** Sent as the first message when the panel opens, e.g. "Make me a study plan." */
  message?: string
  /**
   * Typed into the composer but not sent: the person reads it and presses Send
   * themselves. The walkthrough's Pulse practice opens Pulse this way.
   */
  draft?: string
}

export function openAssistant(request: OpenAssistantRequest): void {
  window.dispatchEvent(new CustomEvent<OpenAssistantRequest>(EVENT, { detail: request }))
}

/** Returns the unsubscribe function, for an effect cleanup. */
export function onOpenAssistant(handler: (request: OpenAssistantRequest) => void): () => void {
  const listener = (event: Event) => handler((event as CustomEvent<OpenAssistantRequest>).detail)
  window.addEventListener(EVENT, listener)
  return () => window.removeEventListener(EVENT, listener)
}

/** Opens Pulse already asking for a study plan. */
export function planWithPulse(): void {
  openAssistant({ kind: 'general', message: 'Make me a study plan.' })
}

const CLOSED = 'neurallog:assistant-closed'

/** Fired by the launcher when the panel closes. The walkthrough waits on it. */
export function notifyAssistantClosed(): void {
  window.dispatchEvent(new Event(CLOSED))
}

/** Returns the unsubscribe function, for an effect cleanup. */
export function onAssistantClosed(handler: () => void): () => void {
  window.addEventListener(CLOSED, handler)
  return () => window.removeEventListener(CLOSED, handler)
}

const CLOSE = 'neurallog:close-assistant'

/**
 * Asks the launcher to close the panel, if it is open. The walkthrough fires it
 * before every step, so a Pulse panel left open never covers the next target.
 * Deliberately does not fire `notifyAssistantClosed`: nobody pressed Close.
 */
export function closeAssistant(): void {
  window.dispatchEvent(new Event(CLOSE))
}

/** Returns the unsubscribe function, for an effect cleanup. */
export function onCloseAssistant(handler: () => void): () => void {
  window.addEventListener(CLOSE, handler)
  return () => window.removeEventListener(CLOSE, handler)
}
