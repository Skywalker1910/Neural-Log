import { useState } from 'react'
import { EyeOff, KeyRound } from 'lucide-react'

import { ApiError, api } from '../../api/client'
import { useCurrentUser, useSetLeaderboardVisibility } from '../../api/queries'
import { Button } from '../ui/Button'
import { Card } from '../ui/Card'
import { Field, TextInput } from '../ui/Field'
import { useZoneDraft } from './zoneDrafts'

export function PasswordSettings() {
  const [current, setCurrent] = useState('')
  const [next, setNext] = useState('')
  const [confirm, setConfirm] = useState('')
  const [status, setStatus] = useState<{ tone: 'ok' | 'error'; message: string } | null>(null)
  const [saving, setSaving] = useState(false)

  const submit = async () => {
    setStatus(null)

    // Checked here as well as on the server, because a mismatch is the one error
    // the client can be certain about, and a round trip to be told you typed it
    // twice differently is a poor use of anyone's time.
    if (next !== confirm) {
      setStatus({ tone: 'error', message: 'The new passwords do not match.' })
      return
    }

    setSaving(true)
    try {
      await api.post('/api/user/reset-password', {
        current_password: current,
        new_password: next,
      })
      setStatus({ tone: 'ok', message: 'Password changed.' })
      setCurrent('')
      setNext('')
      setConfirm('')
    } catch (error) {
      setStatus({
        tone: 'error',
        message: error instanceof ApiError ? error.message : 'Could not change your password.',
      })
    } finally {
      setSaving(false)
    }
  }

  return (
    <Card
      title="Password"
      subtitle="At least six characters"
      icon={KeyRound}
      accent="brand"
      action={
        <Button
          variant="primary"
          size="sm"
          loading={saving}
          disabled={!current || !next || !confirm}
          onClick={submit}
        >
          Change
        </Button>
      }
    >
      {/* Current on its own row, then new and confirm side by side: three in a
          row squeezed "Confirm new password" onto two lines and pushed its box
          below the others. */}
      <div className="grid items-end gap-4 sm:grid-cols-2">
        <div className="sm:col-span-2">
          <Field label="Current password">
            {(id) => (
              <TextInput
                id={id} type="password" autoComplete="current-password"
                value={current} onChange={(event) => setCurrent(event.target.value)}
              />
            )}
          </Field>
        </div>
        <Field label="New password">
          {(id) => (
            <TextInput
              id={id} type="password" autoComplete="new-password" minLength={6}
              value={next} onChange={(event) => setNext(event.target.value)}
            />
          )}
        </Field>
        <Field label="Confirm new password">
          {(id) => (
            <TextInput
              id={id} type="password" autoComplete="new-password" minLength={6}
              value={confirm} onChange={(event) => setConfirm(event.target.value)}
            />
          )}
        </Field>
      </div>

      {status && (
        <p className={status.tone === 'ok' ? 'mt-3 text-label text-success' : 'mt-3 text-label text-danger'}>
          {status.message}
        </p>
      )}
    </Card>
  )
}

/**
 * A way off the leaderboard.
 *
 * It lists every account's name, XP and current streak to every other account,
 * and until now there was no way to decline - which is defensible among friends
 * who all opted into a shared tracker, and is still not something anyone agreed
 * to. "You can stop using the app" is not consent.
 *
 * Opting out removes the row rather than anonymising it. Among five people a
 * blanked-out entry between two named ones is not anonymous; everyone can name
 * you by elimination.
 */
export function PrivacySettings() {
  const user = useCurrentUser()
  const setVisibility = useSetLeaderboardVisibility()

  const saved = user.data?.leaderboard_opt_out ?? false
  const [choice, setChoice] = useState<boolean | null>(null)
  const hidden = choice ?? saved
  const inZone = useZoneDraft('leaderboard', choice !== null && choice !== saved, async () => {
    if (choice !== null) await setVisibility.mutateAsync(choice)
    setChoice(null)
  })

  return (
    <Card
      title="Privacy"
      subtitle="What other people can see about you"
      icon={EyeOff}
      accent="brand"
    >
      <label className="flex items-start gap-3">
        <input
          type="checkbox"
          checked={hidden}
          disabled={user.isPending || setVisibility.isPending}
          onChange={(event) => (inZone ? setChoice(event.target.checked) : setVisibility.mutate(event.target.checked))}
          className="mt-0.5 size-4 shrink-0 accent-[var(--color-brand)]"
        />
        <span className="min-w-0">
          <span className="block text-label text-ink">Hide me from the leaderboard</span>
          <span className="block text-meta text-ink-subtle">
            Your name, level, XP and streak stop appearing for everyone else. Nothing you have
            logged changes, and your own scores carry on exactly as before.
          </span>
        </span>
      </label>

      {setVisibility.isError && (
        <p className="mt-3 text-label text-danger">
          Could not save that. Check your connection and try again.
        </p>
      )}
    </Card>
  )
}
