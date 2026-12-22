import { useEffect, useState } from 'react'
import { FlaskConical, Inbox, Mail, MailX, PenLine, Plus, Send, Trash2 } from 'lucide-react'

import { ApiError } from '../api/client'
import {
  type Campaign,
  type EmailBackend,
  type NewsDraft,
  type OutboxMessage,
  type OutboxStatus,
  useAddSuppression,
  useCampaigns,
  useEmailOutbox,
  useNewsPreview,
  useNewsRecipients,
  useRemoveSuppression,
  useSendNews,
  useSendNewsTest,
  useSuppressions,
} from '../api/email'
import { Badge } from '../../components/ui/Badge'
import { Button } from '../../components/ui/Button'
import { Card } from '../../components/ui/Card'
import { ConfirmationDialog } from '../../components/ui/ConfirmationDialog'
import { DataTable } from '../../components/ui/DataTable'
import { Field, TextInput } from '../../components/ui/Field'

/**
 * The Email zone: is it sending, what went out, product news, and who never
 * gets mail (email_admin.py, mailer.py).
 *
 * Four cards. The status card says in plain words what the backend means -
 * "off" is the production default until SMTP is configured, and mail queued
 * meanwhile goes once it is. The composer previews the draft through the real
 * template in a sandboxed iframe (no scripts, no same-origin), sends a test to
 * the admin's own address (admins.email) only, and sends to everyone only after
 * a dialog naming a freshly counted number of people; the server refuses if
 * that number has moved. Sending to everyone also asks for a fresh one-time
 * code, which the client handles.
 */

const SUBJECT_MAX = 120
const BODY_MAX = 20_000

const BACKENDS: Record<string, { label: string; tone: 'success' | 'warning' | 'info'; text: string }> = {
  smtp: { label: 'Sending', tone: 'success', text: 'Email goes out through the SMTP server (Amazon SES).' },
  off: {
    label: 'Off', tone: 'warning',
    text: 'Email is queued, not sent. Set the SMTP settings to send it; what is queued goes then.',
  },
  file: { label: 'Files', tone: 'info', text: 'Email is written to .eml files on the server, not sent. For development.' },
  memory: { label: 'Memory', tone: 'info', text: 'Email is kept in memory, not sent. For tests.' },
}

const STATUS_TONE: Record<OutboxStatus, 'neutral' | 'success' | 'danger' | 'warning'> = {
  queued: 'neutral', sent: 'success', failed: 'danger', suppressed: 'warning',
}

const when = (value: string | null) =>
  value
    ? new Date(`${value.replace(' ', 'T')}Z`).toLocaleString(undefined, {
      month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit',
    })
    : 'Not yet'

const people = (count: number) => `${count.toLocaleString()} ${count === 1 ? 'person' : 'people'}`

function backendCopy(backend: EmailBackend) {
  return BACKENDS[backend] ?? { label: backend, tone: 'warning' as const, text: 'An unknown email backend.' }
}

function StatusCard() {
  const query = useEmailOutbox()
  const data = query.data
  if (!data) return null
  const copy = backendCopy(data.backend)

  return (
    <Card title="Email" subtitle={`Sent from ${data.domain}`} icon={Mail} accent="brand">
      <div className="flex flex-wrap items-start gap-3" data-testid="email-backend">
        <Badge tone={copy.tone}>{copy.label}</Badge>
        <p className="min-w-0 flex-1 text-label text-ink-muted">{copy.text}</p>
      </div>

      <dl className="mt-4 grid grid-cols-2 gap-x-6 gap-y-4 sm:grid-cols-4" aria-label="Outbox">
        {(['queued', 'sent', 'failed', 'suppressed'] as const).map((status) => (
          <div key={status}>
            <dt className="text-meta capitalize text-ink-subtle">{status}</dt>
            <dd className="mt-1 tabular text-section text-ink">{(data.counts[status] ?? 0).toLocaleString()}</dd>
          </div>
        ))}
      </dl>

      <div className="mt-4">
        <DataTable<OutboxMessage>
          caption="Recent email, newest first"
          rowKey={(row) => row.id}
          rows={data.recent.slice(0, 20)}
          empty={<p className="text-label text-ink-subtle">Nothing has been queued yet.</p>}
          columns={[
            { key: 'when', header: 'When', render: (row) => <span className="tabular text-meta">{when(row.created_at)}</span> },
            { key: 'kind', header: 'Kind', hideBelow: 'sm', render: (row) => row.kind.replace(/_/g, ' ') },
            { key: 'to', header: 'To', render: (row) => <span className="break-all">{row.to_address}</span> },
            { key: 'subject', header: 'Subject', hideBelow: 'md', render: (row) => row.subject },
            {
              key: 'status', header: 'Status', align: 'right',
              render: (row) => (
                <span title={row.last_error ?? undefined}>
                  <Badge tone={STATUS_TONE[row.status] ?? 'neutral'}>{row.status}</Badge>
                </span>
              ),
            },
          ]}
        />
      </div>
      <p className="mt-3 text-meta text-ink-subtle">
        From: {Object.values(data.senders).join(', ')}.
      </p>
    </Card>
  )
}

function useDebounced<T>(value: T, ms: number): T {
  const [settled, setSettled] = useState(value)
  useEffect(() => {
    const timer = window.setTimeout(() => setSettled(value), ms)
    return () => window.clearTimeout(timer)
  }, [value, ms])
  return settled
}

function Composer() {
  const [subject, setSubject] = useState('')
  const [body, setBody] = useState('')
  const [confirming, setConfirming] = useState<number | null>(null)
  const [notice, setNotice] = useState<{ tone: 'success' | 'error'; text: string } | null>(null)
  const draft: NewsDraft = { subject, body }
  const settledSubject = useDebounced(subject, 400)
  const settledBody = useDebounced(body, 400)
  const preview = useNewsPreview({ subject: settledSubject, body: settledBody })
  const recipients = useNewsRecipients()
  const test = useSendNewsTest()
  const send = useSendNews()

  const complete = subject.trim() !== '' && body.trim() !== ''
  const tooLong = subject.length > SUBJECT_MAX || body.length > BODY_MAX
  const count = recipients.data?.count ?? 0

  const fail = (error: unknown) =>
    setNotice({ tone: 'error', text: error instanceof ApiError ? error.message : 'That did not work. Try again.' })

  const sendTest = () => {
    setNotice(null)
    test.mutate(draft, {
      onSuccess: (result) => setNotice({ tone: 'success', text: `Test queued for ${result.to}.` }),
      onError: fail,
    })
  }

  const askToSend = async () => {
    setNotice(null)
    const fresh = await recipients.refetch()
    const number = fresh.data?.count ?? 0
    if (!number) {
      setNotice({ tone: 'error', text: 'Nobody can receive product news yet.' })
      return
    }
    setConfirming(number)
  }

  const confirmSend = () => {
    if (confirming === null) return
    send.mutate({ ...draft, confirm_count: confirming }, {
      onSuccess: (result) => {
        setConfirming(null)
        setSubject('')
        setBody('')
        setNotice({ tone: 'success', text: `Queued for ${people(result.queued)}.` })
      },
      onError: (error) => {
        setConfirming(null)
        fail(error)
      },
    })
  }

  return (
    <Card
      title="Write an update"
      subtitle="Product news from news@, to everyone who has it switched on"
      icon={PenLine}
      accent="brand"
    >
      <div className="grid min-w-0 gap-5 lg:grid-cols-2">
        <div className="flex min-w-0 flex-col gap-4">
          <Field label="Subject" error={subject.length > SUBJECT_MAX ? `Keep it to ${SUBJECT_MAX} characters.` : undefined}>
            {(id) => (
              <TextInput id={id} value={subject} maxLength={SUBJECT_MAX + 20}
                         onChange={(event) => setSubject(event.target.value)} placeholder="What's new in Neural Log" />
            )}
          </Field>
          <Field
            label="Update"
            hint="Blank lines make paragraphs. **bold**, lines starting with - for a list, and https:// links work. A line starting ## starts a section; ## New, ## Improvements and ## Fixes get their icons. Anything else shows as typed."
            error={body.length > BODY_MAX ? `Keep it to ${BODY_MAX.toLocaleString()} characters.` : undefined}
          >
            {(id) => (
              <textarea
                id={id} value={body} rows={12}
                onChange={(event) => setBody(event.target.value)}
                className="w-full resize-y rounded-md border border-line bg-surface-base px-3 py-2 text-label text-ink outline-none transition-colors duration-200 ease-apple hover:border-line-strong focus:border-brand"
              />
            )}
          </Field>
          <div className="flex flex-wrap items-center gap-2">
            <Button icon={FlaskConical} disabled={!complete || tooLong} loading={test.isPending} onClick={sendTest}
                    title="Goes to your admin email address">
              Send test to me
            </Button>
            <Button variant="primary" icon={Send} disabled={!complete || tooLong || send.isPending}
                    onClick={() => void askToSend()}>
              Send to {people(count)}
            </Button>
          </div>
          <p className="text-meta text-ink-subtle">
            A test goes only to your own admin address. Sending to everyone asks for your one-time code.
          </p>
          {notice && (
            <p role="status" className={notice.tone === 'error' ? 'text-label text-danger' : 'text-label text-success'}>
              {notice.text}
            </p>
          )}
        </div>

        <div className="flex min-w-0 flex-col gap-2">
          <span className="text-label font-medium text-ink">Preview</span>
          {preview.data && complete ? (
            <>
              <p className="text-meta text-ink-subtle">
                From {preview.data.from}. Subject: <span className="text-ink-muted">{preview.data.subject}</span>
              </p>
              <iframe
                title="Email preview"
                sandbox=""
                srcDoc={preview.data.html}
                className="h-[28rem] w-full rounded-md border border-line bg-surface-base"
              />
            </>
          ) : (
            <div className="flex h-[28rem] items-center justify-center rounded-md border border-dashed border-line px-6 text-center text-label text-ink-subtle">
              {preview.error instanceof ApiError ? preview.error.message : 'Write a subject and an update to see the email.'}
            </div>
          )}
        </div>
      </div>

      <ConfirmationDialog
        open={confirming !== null}
        title={`Send to ${people(confirming ?? 0)}?`}
        description={`“${subject.trim()}” goes to ${people(confirming ?? 0)} with a confirmed address and product news switched on. It cannot be unsent.`}
        confirmLabel={`Send to ${people(confirming ?? 0)}`}
        busy={send.isPending}
        onConfirm={confirmSend}
        onCancel={() => setConfirming(null)}
      />
    </Card>
  )
}

function Campaigns() {
  const query = useCampaigns()
  const rows = query.data?.campaigns ?? []
  if (!query.data) return null

  return (
    <Card title="Past updates" icon={Inbox} accent="brand">
      <DataTable<Campaign>
        caption="Product news sent, newest first"
        rowKey={(row) => row.id}
        rows={rows}
        empty={<p className="text-label text-ink-subtle">No updates sent yet.</p>}
        columns={[
          { key: 'when', header: 'Sent', render: (row) => <span className="tabular text-meta">{when(row.sent_at ?? row.created_at)}</span> },
          { key: 'subject', header: 'Subject', render: (row) => row.subject },
          { key: 'to', header: 'People', align: 'right', render: (row) => <span className="tabular">{row.recipients}</span> },
          { key: 'sent', header: 'Sent', align: 'right', hideBelow: 'sm', render: (row) => <span className="tabular">{row.counts.sent}</span> },
          { key: 'queued', header: 'Queued', align: 'right', hideBelow: 'sm', render: (row) => <span className="tabular">{row.counts.queued}</span> },
          {
            key: 'problems', header: 'Failed', align: 'right', hideBelow: 'md',
            render: (row) => (
              <span className={row.counts.failed ? 'tabular text-danger' : 'tabular'}>
                {row.counts.failed}{row.counts.suppressed ? ` (+${row.counts.suppressed} blocked)` : ''}
              </span>
            ),
          },
        ]}
      />
    </Card>
  )
}

function Suppressions() {
  const query = useSuppressions()
  const add = useAddSuppression()
  const remove = useRemoveSuppression()
  const [address, setAddress] = useState('')
  const [error, setError] = useState<string | undefined>()
  if (!query.data) return null

  const submit = () => {
    setError(undefined)
    add.mutate(address.trim(), {
      onSuccess: () => setAddress(''),
      onError: (err) => setError(err instanceof ApiError ? err.message : 'That did not work.'),
    })
  }

  return (
    <Card
      title="Do-not-send list"
      subtitle="Addresses that bounced, complained, or that you blocked. Nothing is sent to them."
      icon={MailX}
      accent="brand"
    >
      <form
        className="flex flex-wrap items-end gap-2"
        onSubmit={(event) => { event.preventDefault(); submit() }}
      >
        <Field label="Block an address" error={error} className="min-w-0 flex-1">
          {(id) => (
            <TextInput id={id} type="email" value={address} placeholder="name@example.com"
                       onChange={(event) => setAddress(event.target.value)} />
          )}
        </Field>
        <Button type="submit" icon={Plus} disabled={!address.trim()} loading={add.isPending}>Block</Button>
      </form>
      <div className="mt-4">
        <DataTable
          caption="Blocked addresses"
          rowKey={(row) => row.address}
          rows={query.data.suppressions}
          empty={<p className="text-label text-ink-subtle">No addresses are blocked.</p>}
          columns={[
            { key: 'address', header: 'Address', render: (row) => <span className="break-all">{row.address}</span> },
            { key: 'reason', header: 'Why', render: (row) => <Badge tone={row.reason === 'admin' ? 'neutral' : 'warning'}>{row.reason}</Badge> },
            { key: 'when', header: 'Since', hideBelow: 'sm', render: (row) => <span className="tabular text-meta">{when(row.created_at)}</span> },
            {
              key: 'remove', header: <span className="sr-only">Remove</span>, align: 'right',
              render: (row) => (
                <Button size="sm" variant="ghost" icon={Trash2} aria-label={`Unblock ${row.address}`}
                        disabled={remove.isPending} onClick={() => remove.mutate(row.address)} />
              ),
            },
          ]}
        />
      </div>
    </Card>
  )
}

export function EmailConsole() {
  return (
    <div className="flex min-w-0 flex-col gap-4" data-testid="email-console">
      <StatusCard />
      <Composer />
      <Campaigns />
      <Suppressions />
    </div>
  )
}
