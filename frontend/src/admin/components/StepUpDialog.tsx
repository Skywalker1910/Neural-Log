import { useState, type FormEvent } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { ShieldCheck } from 'lucide-react'

import { Button } from '../../components/ui/Button'
import { Field, TextInput } from '../../components/ui/Field'
import { Modal } from '../../components/ui/Modal'
import { ApiError, authState, stepUp } from '../api/client'
import { sessionKey, useStepUpOpen } from '../api/session'

/**
 * Asks for a fresh one-time code when a dangerous action needs one.
 *
 * Opened by the client's step-up broker on a 428; confirming resolves the
 * broker, and the action that asked is retried by itself. Cancelling fails
 * that action with a plain "nothing was changed".
 */
export function StepUpDialog() {
  const open = useStepUpOpen()
  // Remounted per request, so each one starts with an empty code.
  return open ? <StepUpForm /> : null
}

function StepUpForm() {
  const queryClient = useQueryClient()
  const [code, setCode] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const submit = async (event?: FormEvent) => {
    event?.preventDefault()
    if (!/^\d{6}$/.test(code) || busy) return
    setBusy(true)
    setError(null)
    try {
      await stepUp.confirm(code)
      void queryClient.invalidateQueries({ queryKey: sessionKey })
    } catch (err) {
      if (authState.get() !== null) {
        // Signed out or refused while asking: the waiting action cannot go on.
        stepUp.cancel()
        return
      }
      setCode('')
      setError(err instanceof ApiError && err.status === 429
        ? 'Too many attempts. Wait a minute and try again.'
        : 'That code did not work. Use the current one from your authenticator app.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <Modal
      open
      onClose={() => !busy && stepUp.cancel()}
      title="Confirm it is you"
      description="This action needs a fresh code from your authenticator app. It covers the next five minutes."
      size="sm"
      footer={
        <>
          <Button variant="ghost" disabled={busy} onClick={() => stepUp.cancel()}>Cancel</Button>
          <Button variant="primary" icon={ShieldCheck} loading={busy} disabled={!/^\d{6}$/.test(code)}
                  onClick={() => void submit()}>
            Confirm
          </Button>
        </>
      }
    >
      <form onSubmit={(event) => void submit(event)}>
        <Field label="One-time code" error={error ?? undefined}>
          {(id) => (
            <TextInput id={id} autoFocus inputMode="numeric" autoComplete="one-time-code" pattern="[0-9]*"
                       maxLength={6} className="tabular tracking-[0.3em]" value={code}
                       onChange={(event) => setCode(event.target.value.replace(/\D/g, '').slice(0, 6))} />
          )}
        </Field>
        <button type="submit" hidden aria-hidden tabIndex={-1} />
      </form>
    </Modal>
  )
}
