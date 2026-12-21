import { useState, type FormEvent } from 'react'
import { Check, Inbox, MailPlus, X } from 'lucide-react'

import {
  useAccountRequests,
  useApproveRequest,
  useDeclineRequest,
  useInviteByEmail,
  type AccountRequest,
  type InvitationResult,
} from '../../api/accountRequests'
import { ApiError } from '../../api/client'
import { Badge } from '../ui/Badge'
import { Button } from '../ui/Button'
import { Card } from '../ui/Card'
import { ConfirmationDialog } from '../ui/ConfirmationDialog'
import { Field, TextInput } from '../ui/Field'
import { Modal } from '../ui/Modal'
import { QueryBoundary } from '../ui/QueryBoundary'
import { SkeletonGrid } from '../ui/Skeleton'

/**
 * People asking for an account, and inviting someone by email.
 *
 * The public form at /request-access fills this queue (account_requests.py).
 * Approving creates a single-use invite code - it appears in the Invite codes
 * card too - and emails it with a link that opens the sign-up form already
 * filled in. Declining can send a short note with no reasons, or nothing.
 * "Invite by email" does the same for someone who never asked.
 */

type Notice = { tone: 'success' | 'error'; text: string }

const asked = (value: string) =>
  new Date(`${value.replace(' ', 'T')}Z`).toLocaleDateString(undefined, {
    month: 'short', day: 'numeric', year: 'numeric',
  })

const failure = (error: unknown, fallback: string) => (error instanceof ApiError ? error.message : fallback)

function invitedNotice(result: InvitationResult, who: string): Notice {
  return result.emailed
    ? { tone: 'success', text: `Invitation sent to ${who}.` }
    : { tone: 'error', text: `${result.message} Code: ${result.code}` }
}

function Outcome({ row }: { row: AccountRequest }) {
  if (row.status === 'declined') {
    return <Badge tone="neutral">Declined{row.decided_by ? ` by ${row.decided_by}` : ''}</Badge>
  }
  if (row.invite_used_by) return <Badge tone="success">Signed up as {row.invite_used_by}</Badge>
  if (row.invite_revoked) return <Badge tone="danger">Invite revoked</Badge>
  return <Badge tone="info">Invited{row.decided_by ? ` by ${row.decided_by}` : ''}, not used yet</Badge>
}

function InviteForm({ onDone }: { onDone: (notice: Notice) => void }) {
  const invite = useInviteByEmail()
  const [open, setOpen] = useState(false)
  const [name, setName] = useState('')
  const [email, setEmail] = useState('')
  const [error, setError] = useState<string | null>(null)

  const close = () => {
    if (invite.isPending) return
    setOpen(false)
    setError(null)
  }

  const submit = (event?: FormEvent) => {
    event?.preventDefault()
    setError(null)
    invite.mutate({ name: name.trim(), email: email.trim() }, {
      onSuccess: (result) => {
        onDone(invitedNotice(result, email.trim()))
        setOpen(false)
        setName('')
        setEmail('')
      },
      onError: (err) => setError(failure(err, 'Could not send that invitation.')),
    })
  }

  return (
    <>
      <Button size="sm" variant="primary" icon={MailPlus} onClick={() => setOpen(true)}>
        Invite by email
      </Button>
      <Modal
        open={open}
        onClose={close}
        title="Invite by email"
        description="They get a single-use invite code and a link that opens the sign-up form with it filled in."
        size="sm"
        footer={
          <>
            <Button variant="ghost" disabled={invite.isPending} onClick={close}>Cancel</Button>
            <Button
              variant="primary"
              icon={MailPlus}
              loading={invite.isPending}
              disabled={!name.trim() || !email.trim()}
              onClick={() => submit()}
            >
              Send invitation
            </Button>
          </>
        }
      >
        <form className="flex flex-col gap-3" onSubmit={submit}>
          <Field label="Name" hint="Used to greet them in the email">
            {(id) => (
              <TextInput id={id} value={name} maxLength={80} autoComplete="off"
                         onChange={(event) => setName(event.target.value)} />
            )}
          </Field>
          <Field label="Email" error={error ?? undefined}>
            {(id) => (
              <TextInput id={id} type="email" value={email} maxLength={254} autoComplete="off"
                         onChange={(event) => setEmail(event.target.value)} />
            )}
          </Field>
          {/* Enter submits; the visible button is in the footer. */}
          <button type="submit" hidden aria-hidden tabIndex={-1} />
        </form>
      </Modal>
    </>
  )
}

export function AccountRequests() {
  const [showDecided, setShowDecided] = useState(false)
  const query = useAccountRequests(showDecided)
  const approve = useApproveRequest()
  const decline = useDeclineRequest()
  const [approving, setApproving] = useState<AccountRequest | null>(null)
  const [declining, setDeclining] = useState<AccountRequest | null>(null)
  const [politeNote, setPoliteNote] = useState(true)
  const [notice, setNotice] = useState<Notice | null>(null)

  const confirmApprove = () => {
    if (!approving) return
    const row = approving
    setNotice(null)
    approve.mutate(row.id, {
      onSuccess: (result) => {
        setNotice(invitedNotice(result, row.email))
        setApproving(null)
      },
      onError: (error) => {
        setNotice({ tone: 'error', text: failure(error, 'Could not approve that request.') })
        setApproving(null)
      },
    })
  }

  const confirmDecline = () => {
    if (!declining) return
    const row = declining
    setNotice(null)
    decline.mutate({ id: row.id, notify: politeNote }, {
      onSuccess: (result) => {
        setNotice({
          tone: 'success',
          text: result.emailed ? `Declined, and a short note is on its way to ${row.email}.` : `Declined ${row.name}'s request.`,
        })
        setDeclining(null)
      },
      onError: (error) => {
        setNotice({ tone: 'error', text: failure(error, 'Could not decline that request.') })
        setDeclining(null)
      },
    })
  }

  const pendingCount = query.data?.pending ?? 0

  return (
    <Card
      title="Account requests"
      subtitle={pendingCount > 0 ? `${pendingCount} waiting` : 'Approving emails a single-use invite code'}
      icon={Inbox}
      accent="brand"
      action={<InviteForm onDone={setNotice} />}
      bodyClassName="px-3 py-2 sm:px-4"
    >
      {notice && (
        <p role="status" className={notice.tone === 'success' ? 'mb-2 px-2 text-label text-success' : 'mb-2 px-2 text-label text-danger'}>
          {notice.text}
        </p>
      )}

      <label className="mb-1 flex items-center gap-2 px-2 py-1 text-label text-ink-muted">
        <input
          type="checkbox"
          checked={showDecided}
          onChange={(event) => setShowDecided(event.target.checked)}
          className="size-4 shrink-0 accent-[var(--color-brand)]"
        />
        Show decided requests
      </label>

      <QueryBoundary query={query} loading={<SkeletonGrid />}>
        {(data) => data.requests.length === 0 ? (
          <p className="px-2 py-4 text-label text-ink-subtle">
            {showDecided ? 'No requests in the last ' + data.retention_days + ' days.' : 'No requests waiting.'}
          </p>
        ) : (
          <ul className="flex flex-col divide-y divide-line" aria-label="Account requests">
            {data.requests.map((row) => (
              <li key={row.id} aria-label={row.name} data-status={row.status}
                  className="flex flex-wrap items-start gap-3 px-2 py-3">
                <div className="min-w-0 flex-1 basis-56">
                  <p className="text-label font-medium text-ink">{row.name}</p>
                  <p className="truncate text-meta text-ink-muted">{row.email}</p>
                  {row.note && (
                    <p className="mt-1 whitespace-pre-line break-words text-meta text-ink-subtle">“{row.note}”</p>
                  )}
                  <p className="mt-1 tabular text-meta text-ink-subtle">Asked {asked(row.created_at)}</p>
                </div>
                {row.status === 'pending' ? (
                  <div className="flex shrink-0 flex-wrap items-center gap-1.5">
                    {row.has_account && <Badge tone="warning">Has an account</Badge>}
                    <Button size="sm" variant="secondary" icon={Check} aria-label={`Approve ${row.name}`}
                            disabled={row.has_account} onClick={() => setApproving(row)}>
                      Approve
                    </Button>
                    <Button size="sm" variant="ghost" icon={X} aria-label={`Decline ${row.name}`}
                            onClick={() => { setPoliteNote(true); setDeclining(row) }}>
                      Decline
                    </Button>
                  </div>
                ) : (
                  <div className="shrink-0"><Outcome row={row} /></div>
                )}
              </li>
            ))}
          </ul>
        )}
      </QueryBoundary>

      <p className="mt-2 px-2 pb-1 text-meta text-ink-subtle">
        Requests are deleted {query.data?.retention_days ?? 90} days after they are decided, or after they
        were made if nobody decides.
      </p>

      <ConfirmationDialog
        open={approving !== null}
        onCancel={() => !approve.isPending && setApproving(null)}
        onConfirm={confirmApprove}
        busy={approve.isPending}
        title={approving ? `Invite ${approving.name}?` : 'Invite?'}
        description={approving
          ? `${approving.email} gets a single-use invite code and a link that opens the sign-up form with it filled in.`
          : ''}
        confirmLabel="Send invitation"
      />

      <Modal
        open={declining !== null}
        onClose={() => !decline.isPending && setDeclining(null)}
        title={declining ? `Decline ${declining.name}?` : 'Decline?'}
        description="The request is closed. Nothing is said about why."
        size="sm"
        footer={
          <>
            <Button variant="ghost" disabled={decline.isPending} onClick={() => setDeclining(null)}>Cancel</Button>
            <Button variant="danger" icon={X} loading={decline.isPending} onClick={confirmDecline}>Decline</Button>
          </>
        }
      >
        <label className="flex items-start gap-3">
          <input
            type="checkbox"
            checked={politeNote}
            onChange={(event) => setPoliteNote(event.target.checked)}
            className="mt-0.5 size-4 shrink-0 accent-[var(--color-brand)]"
          />
          <span className="min-w-0">
            <span className="block text-label text-ink">Send a polite note</span>
            <span className="block text-meta text-ink-subtle">
              A short email saying we can't offer an account right now, with no reasons given.
            </span>
          </span>
        </label>
      </Modal>
    </Card>
  )
}
