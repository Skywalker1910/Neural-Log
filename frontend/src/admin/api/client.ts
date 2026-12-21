/**
 * The admin center's own fetch wrapper.
 *
 * Separate from the main app's client on purpose. That one sends you to /login
 * when a session ends; the admin host has no /login page, and its sign-in is a
 * screen inside this SPA. Here the three refusals the admin API can give are
 * turned into state the app renders, never into a navigation:
 *
 * - 401 `{error: 'signed_out'}`: no session, or it expired. The app shows the
 *   sign-in screen.
 * - 403 `{error: 'device_required'}`: this device has no enrolled certificate.
 *   The app shows a screen saying so, with no form on it.
 * - 428 `{error: 'confirm_required'}`: a dangerous action wants a fresh
 *   one-time code. The step-up broker below asks for one (the dialog resolves
 *   it), then the original request is retried once.
 *
 * Writes carry the same double-submit CSRF header as the main app: the admin
 * host sets its own `csrf_token` cookie, and it is echoed in `X-CSRF-Token`.
 */

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
    public body?: Record<string, unknown>,
  ) {
    super(message)
    this.name = 'ApiError'
  }

  /** The machine-readable `error` field, when the server sent one. */
  get code(): string | undefined {
    const code = this.body?.error
    return typeof code === 'string' ? code : undefined
  }
}

/* ------------------------------------------------------------ auth state */

/** Why the app cannot show the admin center right now, if it cannot. */
export type AuthProblem = 'signed_out' | 'device_required' | null

type Listener = () => void

function createStore<T>(initial: T) {
  let value = initial
  const listeners = new Set<Listener>()
  return {
    get: () => value,
    set(next: T) {
      if (Object.is(next, value)) return
      value = next
      listeners.forEach((listener) => listener())
    },
    subscribe(listener: Listener) {
      listeners.add(listener)
      return () => { listeners.delete(listener) }
    },
  }
}

export const authState = createStore<AuthProblem>(null)

/**
 * Successful requests, so the session can be re-read after real activity
 * rather than on a timer (a timer that touches the session would keep an idle
 * tab signed in forever).
 */
const activityListeners = new Set<Listener>()
export function onActivity(listener: Listener) {
  activityListeners.add(listener)
  return () => { activityListeners.delete(listener) }
}

/* -------------------------------------------------------- step-up broker */

interface PendingStepUp {
  promise: Promise<void>
  resolve: () => void
  reject: (error: unknown) => void
}

let pendingStepUp: PendingStepUp | null = null
const stepUpOpen = createStore(false)

/**
 * The promise-based step-up broker.
 *
 * `request()` is called by the client on a 428 and resolves once a code is
 * accepted; every request that hits a 428 while the dialog is up waits on the
 * same promise, so one code covers them all. The dialog subscribes to `isOpen`
 * and calls `confirm(code)` or `cancel()`.
 */
export const stepUp = {
  isOpen: stepUpOpen.get,
  subscribe: stepUpOpen.subscribe,

  request(): Promise<void> {
    if (!pendingStepUp) {
      let resolve!: () => void
      let reject!: (error: unknown) => void
      const promise = new Promise<void>((res, rej) => { resolve = res; reject = rej })
      pendingStepUp = { promise, resolve, reject }
      stepUpOpen.set(true)
    }
    return pendingStepUp.promise
  },

  /**
   * Send the code. Resolves the waiting requests when it is accepted; throws
   * (and leaves the dialog open) when it is not, so the dialog can say why.
   */
  async confirm(code: string): Promise<{ stepped_up_until?: string }> {
    const result = await request<{ stepped_up_until?: string }>(
      '/api/admin/auth/confirm',
      { method: 'POST', body: JSON.stringify({ code }) },
      false,
    )
    const waiting = pendingStepUp
    pendingStepUp = null
    stepUpOpen.set(false)
    waiting?.resolve()
    return result
  },

  /** Give up: every waiting request fails with a "cancelled" error. */
  cancel() {
    const waiting = pendingStepUp
    pendingStepUp = null
    stepUpOpen.set(false)
    waiting?.reject(new ApiError(428, 'That needs your one-time code, so nothing was changed.', { error: 'confirm_cancelled' }))
  },
}

/* --------------------------------------------------------------- request */

function csrfToken(): string {
  if (typeof document === 'undefined') return ''
  const match = document.cookie.match(/(?:^|;\s*)csrf_token=([^;]*)/)
  return match ? decodeURIComponent(match[1]) : ''
}

const UNSAFE = /^(POST|PUT|PATCH|DELETE)$/i

async function readBody(res: Response): Promise<Record<string, unknown> | undefined> {
  const contentType = res.headers.get('content-type') ?? ''
  if (!contentType.includes('application/json')) return undefined
  try {
    return (await res.json()) as Record<string, unknown>
  } catch {
    return undefined
  }
}

async function request<T>(path: string, init: RequestInit = {}, allowStepUp = true): Promise<T> {
  const method = init.method ?? 'GET'

  let res: Response
  try {
    res = await fetch(path, {
      credentials: 'same-origin',
      ...init,
      headers: {
        'Content-Type': 'application/json',
        ...(UNSAFE.test(method) ? { 'X-CSRF-Token': csrfToken() } : {}),
        ...init.headers,
      },
    })
  } catch {
    throw new ApiError(0, 'Could not reach the admin server. Check your connection and retry.')
  }

  const body = await readBody(res)

  if (res.ok) {
    if (res.status === 204) return undefined as T
    if (body === undefined) {
      throw new ApiError(res.status, `Expected JSON from ${path} but got "${res.headers.get('content-type') ?? ''}".`)
    }
    if (!path.startsWith('/api/admin/auth/')) activityListeners.forEach((listener) => listener())
    return body as T
  }

  const code = typeof body?.error === 'string' ? body.error : undefined

  if (res.status === 401 && code === 'signed_out') {
    authState.set('signed_out')
  } else if (res.status === 403 && code === 'device_required') {
    authState.set('device_required')
  } else if (res.status === 428 && code === 'confirm_required' && allowStepUp) {
    await stepUp.request()
    return request<T>(path, init, false)
  }

  const message = typeof body?.message === 'string' ? body.message : code ?? `Request failed (${res.status}).`
  throw new ApiError(res.status, message, body)
}

const json = (body: unknown) => (body === undefined ? undefined : JSON.stringify(body))

export const api = {
  get: <T>(path: string) => request<T>(path),
  post: <T>(path: string, body?: unknown) => request<T>(path, { method: 'POST', body: json(body) }),
  put: <T>(path: string, body?: unknown) => request<T>(path, { method: 'PUT', body: json(body) }),
  delete: <T>(path: string) => request<T>(path, { method: 'DELETE' }),
}

/** A sentence for a failed action: the server's own words, or a fallback. */
export const failure = (error: unknown, fallback: string) =>
  error instanceof ApiError ? error.message : fallback
