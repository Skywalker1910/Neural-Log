import { useState, type FormEvent } from 'react'
import { CircleCheck, Clock, Inbox, Mail, Send, ShieldCheck } from 'lucide-react'

import { ApiError } from '../../api/client'
import {
  useChangeEmail, useEmailState, useResendConfirmation, useSaveEmailPreferences,
  type WeeklyLetterMode,
} from '../../api/accountEmail'
import { Button } from '../ui/Button'
import { Card } from '../ui/Card'
import { ChoiceGroup, Field, TextInput } from '../ui/Field'
import { useZoneDraft } from './zoneDrafts'

type Status = { tone: 'ok' | 'error'; message: string } | null

const errorText = (error: unknown, fallback: string) =>
  error instanceof ApiError ? error.message : fallback

/**
 * The account's address: whether it is confirmed, Resend while it is not, and
 * changing it (which needs the password and sends a new link). These are
 * one-off actions, not zone drafts: they happen when pressed.
 */
export function EmailAddressSettings() {
  const query = useEmailState()
  const change = useChangeEmail()
  const resend = useResendConfirmation()
  const [editing, setEditing] = useState(false)
  const [address, setAddress] = useState('')
  const [password, setPassword] = useState('')
  const [status, setStatus] = useState<Status>(null)

  const state = query.data
  const hasAddress = Boolean(state?.email)
  const formOpen = editing || (state !== undefined && !hasAddress)

  const closeForm = () => {
    setEditing(false)
    setAddress('')
    setPassword('')
  }

  const submit = async (event: FormEvent) => {
    event.preventDefault()
    setStatus(null)
    try {
      const result = await change.mutateAsync({ email: address.trim(), password })
      setStatus({ tone: 'ok', message: `${result.message} Open it to confirm the address.` })
      closeForm()
    } catch (error) {
      setStatus({ tone: 'error', message: errorText(error, 'Could not change your email.') })
    }
  }

  const sendAgain = async () => {
    setStatus(null)
    try {
      const result = await resend.mutateAsync()
      setStatus({ tone: 'ok', message: result.message })
    } catch (error) {
      setStatus({ tone: 'error', message: errorText(error, 'Could not send a new link.') })
    }
  }

  return (
    <div data-testid="email-card" className="min-w-0">
      <Card title="Email" subtitle="Where account email and the emails you choose go" icon={Mail} accent="brand">
        {!state ? (
          query.isError
            ? <p className="text-label text-danger">Could not load your email settings.</p>
            : <p className="text-meta text-ink-subtle">Loading…</p>
        ) : (
          <div className="flex flex-col gap-4">
            {hasAddress ? (
              <div className="flex flex-col gap-2">
                <p className="break-all text-label text-ink" data-testid="email-address">{state.email}</p>
                {state.confirmed ? (
                  <p className="flex items-center gap-1.5 text-meta text-success" data-testid="email-status">
                    <CircleCheck size={16} aria-hidden /> Confirmed
                  </p>
                ) : (
                  <div className="flex flex-col gap-2">
                    <p className="flex items-center gap-1.5 text-meta text-warning" data-testid="email-status">
                      <Clock size={16} aria-hidden /> Waiting for confirmation
                    </p>
                    <p className="text-meta text-ink-subtle">
                      Open the link we emailed to this address. Until then it gets no email except
                      that link, and you cannot reset a forgotten password through it.
                    </p>
                    <div>
                      <Button size="sm" variant="secondary" icon={Send} loading={resend.isPending}
                              onClick={sendAgain}>
                        Resend the link
                      </Button>
                    </div>
                  </div>
                )}
              </div>
            ) : (
              <p className="text-meta text-ink-subtle">
                No email on this account yet. Add one so you can reset your password if you forget it.
              </p>
            )}

            {formOpen ? (
              <form onSubmit={submit} className="flex flex-col gap-4" aria-label="Change email address">
                {/* Side by side from small screens up, bottoms aligned so the two
                    boxes line up even when a label wraps. */}
                <div className="grid items-end gap-4 sm:grid-cols-2">
                  <Field label={hasAddress ? 'New email address' : 'Email address'}>
                    {(id) => (
                      <TextInput id={id} type="email" autoComplete="email" required
                                 value={address} onChange={(event) => setAddress(event.target.value)} />
                    )}
                  </Field>
                  <Field label="Your password">
                    {(id) => (
                      <TextInput id={id} type="password" autoComplete="current-password" required
                                 value={password} onChange={(event) => setPassword(event.target.value)} />
                    )}
                  </Field>
                </div>
                <p className="text-meta text-ink-subtle">
                  Use Gmail, Outlook, iCloud, Yahoo, Proton or a similar provider, or a school or government address. We send a confirmation link to the new address.
                  {state.confirmed && ' The old one gets a note that it changed, and stops getting email.'}
                </p>
                <div className="flex flex-wrap gap-2">
                  <Button type="submit" size="sm" variant="primary" loading={change.isPending}
                          disabled={!address.trim() || !password}>
                    Send confirmation link
                  </Button>
                  {hasAddress && (
                    <Button type="button" size="sm" variant="ghost" onClick={closeForm}>Cancel</Button>
                  )}
                </div>
              </form>
            ) : (
              <div>
                <Button size="sm" variant="secondary" onClick={() => { setStatus(null); setEditing(true) }}>
                  Change address
                </Button>
              </div>
            )}

            {status && (
              <p role="status" className={status.tone === 'ok' ? 'text-label text-success' : 'text-label text-danger'}>
                {status.message}
              </p>
            )}
          </div>
        )}
      </Card>
    </div>
  )
}

const LETTER_OPTIONS: { value: WeeklyLetterMode; label: string; hint: string }[] = [
  { value: 'off', label: 'Off', hint: 'No email. The letter is still in Feed.' },
  { value: 'notice', label: 'Link only', hint: 'A short email with a link to read it in the app.' },
  { value: 'full', label: 'Full letter', hint: 'The whole letter, with your health and habit notes, in your inbox.' },
]

/**
 * The two optional emails. Inside a Settings zone the choices are a draft
 * saved by "Save and close"; on their own they save as soon as they change.
 */
export function EmailPreferencesSettings() {
  const query = useEmailState()
  const save = useSaveEmailPreferences()
  const [letter, setLetter] = useState<WeeklyLetterMode | null>(null)
  const [news, setNews] = useState<boolean | null>(null)

  const stored = query.data
  const letterValue = letter ?? stored?.weekly_letter ?? 'notice'
  const newsValue = news ?? stored?.product_news ?? true
  const dirty = stored !== undefined
    && ((letter !== null && letter !== stored.weekly_letter) || (news !== null && news !== stored.product_news))

  const inZone = useZoneDraft('email-preferences', dirty, async () => {
    await save.mutateAsync({ weekly_letter: letterValue, product_news: newsValue })
    setLetter(null)
    setNews(null)
  })

  const chooseLetter = (value: WeeklyLetterMode) => {
    if (inZone) setLetter(value)
    else save.mutate({ weekly_letter: value })
  }
  const chooseNews = (value: boolean) => {
    if (inZone) setNews(value)
    else save.mutate({ product_news: value })
  }

  return (
    <div data-testid="email-preferences" className="min-w-0">
      <Card title="Emails you get" subtitle="The weekly letter and product news" icon={Inbox} accent="brand">
        {!stored ? (
          query.isError
            ? <p className="text-label text-danger">Could not load your email settings.</p>
            : <p className="text-meta text-ink-subtle">Loading…</p>
        ) : (
          <div className="flex flex-col gap-5">
            <div className="flex flex-col gap-2">
              <p className="text-label font-medium text-ink">Weekly letter by email</p>
              <p className="text-meta text-ink-subtle">
                Your letter about the week arrives on Sunday morning. The full letter puts your health and
                habit notes in your inbox, where your email provider keeps them too.
              </p>
              <ChoiceGroup name="Weekly letter by email" value={letterValue} options={LETTER_OPTIONS}
                           onChange={chooseLetter} />
            </div>

            <label className="flex items-start gap-3">
              <input
                type="checkbox"
                checked={newsValue}
                disabled={save.isPending}
                onChange={(event) => chooseNews(event.target.checked)}
                className="mt-0.5 size-4 shrink-0 accent-[var(--color-brand)]"
              />
              <span className="min-w-0">
                <span className="block text-label text-ink">Product news</span>
                <span className="block text-meta text-ink-subtle">
                  Now and then, what is new in Neural Log. Never ads, and never anyone else’s.
                </span>
              </span>
            </label>

            <p className="flex gap-2 text-meta text-ink-muted">
              <ShieldCheck size={16} className="mt-0.5 shrink-0 text-success" aria-hidden />
              <span>
                Account and security emails always come: confirming your address, password resets and
                changes, and notices about your account.
                {!stored.confirmed && ' Until your address is confirmed, the only email it gets is the link to confirm it.'}
              </span>
            </p>

            {dirty && <p className="text-meta text-ink-subtle">Saves when you press Save and close.</p>}
            {save.isError && (
              <p role="alert" className="text-label text-danger">
                {errorText(save.error, 'Could not save that. Try again.')}
              </p>
            )}
          </div>
        )}
      </Card>
    </div>
  )
}
