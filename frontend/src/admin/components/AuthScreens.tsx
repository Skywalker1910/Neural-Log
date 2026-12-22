import { useEffect, useState, type FormEvent, type ReactNode } from 'react'
import { KeyRound, LogIn, MonitorX, RotateCw, ShieldCheck } from 'lucide-react'

import logoUrl from '../../assets/brand/logo.png'

import { Button } from '../../components/ui/Button'
import { Field, TextInput } from '../../components/ui/Field'
import { ApiError } from '../api/client'
import { useLogin } from '../api/session'
import { duration } from '../lib/format'

/**
 * The two screens shown instead of the admin center: sign in, and "this
 * device is not enrolled".
 *
 * Sign-in failures all read the same. Which of the username, password or code
 * was wrong is exactly what someone guessing would like to know.
 */

const GENERIC = 'That did not work. Check your username, password and code, and try again.'

function Frame({ children }: { children: ReactNode }) {
  return (
    <main id="main" className="admin-auth" data-page-theme="admin">
      <div className="w-full max-w-sm">
        {/* The Neural Log mark, the same one as the main app and the tab icon. */}
        <div className="mb-6 flex flex-col items-center gap-3 text-center" data-testid="admin-brand">
          <img src={logoUrl} alt="" aria-hidden className="size-14 object-contain" />
          <div>
            <p className="text-heading font-semibold tracking-tight text-ink">Neural Log</p>
            <p className="mt-1 inline-flex items-center gap-1.5 text-meta text-ink-muted">
              <ShieldCheck size={14} className="text-brand" aria-hidden />
              Admin center
            </p>
          </div>
        </div>
        <div className="rounded-xl border border-line bg-surface-card p-6 shadow-card">{children}</div>
      </div>
    </main>
  )
}

export function SignIn({ ended }: { ended?: boolean }) {
  const login = useLogin()
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [code, setCode] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [retryAt, setRetryAt] = useState<number | null>(null)
  const [now, setNow] = useState(() => Date.now())

  useEffect(() => {
    if (retryAt === null) return
    const timer = window.setInterval(() => {
      const current = Date.now()
      setNow(current)
      if (current >= retryAt) {
        setRetryAt(null)
        setError(null)
      }
    }, 1000)
    return () => window.clearInterval(timer)
  }, [retryAt])

  const waiting = retryAt !== null && retryAt > now
  const ready = username.trim() !== '' && password !== '' && /^\d{6}$/.test(code) && !waiting

  const submit = (event: FormEvent) => {
    event.preventDefault()
    if (!ready) return
    setError(null)
    login.mutate({ username: username.trim(), password, code }, {
      onError: (err) => {
        setCode('')
        if (err instanceof ApiError && err.status === 429) {
          const seconds = Number(err.body?.retry_after) || 60
          const at = Date.now() + seconds * 1000
          setNow(Date.now())
          setRetryAt(at)
          setError('Too many attempts.')
          return
        }
        if (err instanceof ApiError && err.status === 0) {
          setError(err.message)
          return
        }
        setError(GENERIC)
      },
    })
  }

  return (
    <Frame>
      <h1 className="text-heading text-ink">Sign in</h1>
      <p className="mt-1 text-meta text-ink-subtle">
        {ended ? 'Your session ended. Sign in again to carry on.' : 'Your password, then the code from your authenticator app.'}
      </p>

      <form className="mt-5 flex flex-col gap-4" onSubmit={submit} noValidate>
        <Field label="Username">
          {(id) => (
            <TextInput id={id} name="username" autoComplete="username" autoCapitalize="none" spellCheck={false}
                       value={username} onChange={(event) => setUsername(event.target.value)} />
          )}
        </Field>
        <Field label="Password">
          {(id) => (
            <TextInput id={id} name="password" type="password" autoComplete="current-password"
                       value={password} onChange={(event) => setPassword(event.target.value)} />
          )}
        </Field>
        <Field label="One-time code" hint="Six digits from your authenticator app">
          {(id) => (
            <TextInput id={id} name="code" inputMode="numeric" autoComplete="one-time-code" pattern="[0-9]*"
                       maxLength={6} className="tabular tracking-[0.3em]" value={code}
                       onChange={(event) => setCode(event.target.value.replace(/\D/g, '').slice(0, 6))} />
          )}
        </Field>

        {error && (
          <p role="alert" className="text-label text-danger">
            {error}
            {waiting && retryAt !== null && ` Try again in ${duration((retryAt - now) / 1000)}.`}
          </p>
        )}

        <Button type="submit" variant="primary" icon={LogIn} loading={login.isPending} disabled={!ready}>
          Sign in
        </Button>
      </form>
    </Frame>
  )
}

export function DeviceRequired() {
  return (
    <Frame>
      <MonitorX size={28} className="text-danger" aria-hidden />
      <h1 className="mt-3 text-heading text-ink">This device is not enrolled</h1>
      <p className="mt-2 text-label text-ink-muted">
        The admin center opens only on the one device enrolled for it, with its certificate installed.
        Nothing can be done from here.
      </p>
      <p className="mt-3 flex items-start gap-2 text-meta text-ink-subtle">
        <KeyRound size={14} className="mt-0.5 shrink-0" aria-hidden />
        <span>
          If this is your device, check that its certificate is installed and chosen when the browser asks.
          To move to a new device, use <code>admin.cli enroll-device</code> over SSH.
        </span>
      </p>
      <Button className="mt-5" icon={RotateCw} onClick={() => window.location.reload()}>Try again</Button>
    </Frame>
  )
}

export function Loading() {
  return (
    <main className="admin-auth" aria-busy="true">
      <p className="text-label text-ink-subtle">Checking your session…</p>
    </main>
  )
}
