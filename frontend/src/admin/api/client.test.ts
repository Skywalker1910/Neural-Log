import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiError, api, authState, stepUp } from './client'

/**
 * The admin client turns the admin API's three refusals into app state
 * (signed out, wrong device) or a step-up prompt, and never navigates.
 */

type Reply = { status: number; body?: unknown }

function reply({ status, body }: Reply): Response {
  return new Response(body === undefined ? null : JSON.stringify(body), {
    status,
    headers: body === undefined ? {} : { 'Content-Type': 'application/json' },
  })
}

let fetchMock: ReturnType<typeof vi.fn>

function queue(...replies: Reply[]) {
  for (const next of replies) fetchMock.mockResolvedValueOnce(reply(next))
}

const calls = () => fetchMock.mock.calls.map(([path, init]) => `${(init as RequestInit | undefined)?.method ?? 'GET'} ${path}`)

beforeEach(() => {
  fetchMock = vi.fn()
  vi.stubGlobal('fetch', fetchMock)
  vi.stubGlobal('document', { cookie: 'other=1; csrf_token=tok%2Den' })
  vi.stubGlobal('window', { location: { href: 'https://admin.example/' } })
  authState.set(null)
})

afterEach(() => {
  stepUp.cancel()
  vi.unstubAllGlobals()
})

describe('admin api client', () => {
  it('returns JSON and echoes the CSRF cookie on writes only', async () => {
    queue({ status: 200, body: { ok: 1 } }, { status: 200, body: { ok: 2 } })
    expect(await api.get('/api/admin/overview')).toEqual({ ok: 1 })
    expect(await api.post('/api/admin/invite-codes', { label: 'x' })).toEqual({ ok: 2 })

    const [, getInit] = fetchMock.mock.calls[0] as [string, RequestInit]
    const [, postInit] = fetchMock.mock.calls[1] as [string, RequestInit]
    expect(getInit.credentials).toBe('same-origin')
    expect((getInit.headers as Record<string, string>)['X-CSRF-Token']).toBeUndefined()
    expect((postInit.headers as Record<string, string>)['X-CSRF-Token']).toBe('tok-en')
    expect(postInit.body).toBe(JSON.stringify({ label: 'x' }))
  })

  it('401 signed_out shows the sign-in screen and never redirects', async () => {
    queue({ status: 401, body: { error: 'signed_out', message: 'Sign in again.' } })
    const error = await api.get('/api/admin/users').catch((err: unknown) => err)
    expect(error).toBeInstanceOf(ApiError)
    expect((error as ApiError).status).toBe(401)
    expect((error as ApiError).code).toBe('signed_out')
    expect(authState.get()).toBe('signed_out')
    expect(window.location.href).toBe('https://admin.example/')
  })

  it('403 device_required shows the device screen', async () => {
    queue({ status: 403, body: { error: 'device_required', message: 'No enrolled device.' } })
    await expect(api.get('/api/admin/auth/session')).rejects.toMatchObject({ status: 403, code: 'device_required' })
    expect(authState.get()).toBe('device_required')
  })

  it('other errors change no auth state', async () => {
    queue({ status: 401, body: { error: 'invalid', message: 'That did not work.' } }, { status: 403, body: { error: 'forbidden' } })
    await expect(api.post('/api/admin/auth/login', {})).rejects.toMatchObject({ status: 401, message: 'That did not work.' })
    await expect(api.get('/api/admin/x')).rejects.toMatchObject({ status: 403, message: 'forbidden' })
    expect(authState.get()).toBe(null)
  })

  it('428 asks for a code, confirms it, and retries the request once', async () => {
    queue(
      { status: 428, body: { error: 'confirm_required' } },
      { status: 200, body: { stepped_up_until: '2026-12-21 20:05:00' } },
      { status: 200, body: { success: true } },
    )
    const pending = api.delete('/api/admin/users/7')
    await vi.waitFor(() => expect(stepUp.isOpen()).toBe(true))

    await expect(stepUp.confirm('123456')).resolves.toEqual({ stepped_up_until: '2026-12-21 20:05:00' })
    await expect(pending).resolves.toEqual({ success: true })
    expect(stepUp.isOpen()).toBe(false)
    expect(calls()).toEqual(['DELETE /api/admin/users/7', 'POST /api/admin/auth/confirm', 'DELETE /api/admin/users/7'])
    expect((fetchMock.mock.calls[1] as [string, RequestInit])[1].body).toBe(JSON.stringify({ code: '123456' }))
  })

  it('a wrong code keeps the dialog open; the right one then goes through', async () => {
    queue(
      { status: 428, body: { error: 'confirm_required' } },
      { status: 400, body: { error: 'invalid_code', message: 'That code did not work.' } },
      { status: 200, body: {} },
      { status: 200, body: { success: true } },
    )
    const pending = api.post('/api/admin/users/7/toggle-active')
    await vi.waitFor(() => expect(stepUp.isOpen()).toBe(true))
    await expect(stepUp.confirm('000000')).rejects.toMatchObject({ status: 400 })
    expect(stepUp.isOpen()).toBe(true)
    await stepUp.confirm('123456')
    await expect(pending).resolves.toEqual({ success: true })
  })

  it('one code covers every request waiting on it', async () => {
    queue(
      { status: 428, body: { error: 'confirm_required' } },
      { status: 428, body: { error: 'confirm_required' } },
    )
    const first = api.delete('/api/admin/users/1')
    const second = api.delete('/api/admin/users/2')
    await vi.waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2))
    queue({ status: 200, body: {} }, { status: 200, body: { n: 1 } }, { status: 200, body: { n: 2 } })
    await stepUp.confirm('123456')
    expect(await Promise.all([first, second])).toEqual([{ n: 1 }, { n: 2 }])
    expect(calls().filter((call) => call.includes('confirm'))).toHaveLength(1)
  })

  it('retries only once: a second 428 is an error', async () => {
    queue(
      { status: 428, body: { error: 'confirm_required' } },
      { status: 200, body: {} },
      { status: 428, body: { error: 'confirm_required', message: 'Still needs a code.' } },
    )
    const pending = api.delete('/api/admin/users/7')
    await vi.waitFor(() => expect(stepUp.isOpen()).toBe(true))
    await stepUp.confirm('123456')
    await expect(pending).rejects.toMatchObject({ status: 428, message: 'Still needs a code.' })
    expect(stepUp.isOpen()).toBe(false)
    expect(fetchMock).toHaveBeenCalledTimes(3)
  })

  it('cancelling the step-up fails the action without retrying', async () => {
    queue({ status: 428, body: { error: 'confirm_required' } })
    const pending = api.delete('/api/admin/users/7')
    await vi.waitFor(() => expect(stepUp.isOpen()).toBe(true))
    stepUp.cancel()
    await expect(pending).rejects.toMatchObject({ status: 428, code: 'confirm_cancelled' })
    expect(fetchMock).toHaveBeenCalledTimes(1)
  })

  it('a network failure is a plain error', async () => {
    fetchMock.mockRejectedValueOnce(new TypeError('Failed to fetch'))
    await expect(api.get('/api/admin/overview')).rejects.toMatchObject({ status: 0 })
  })
})
