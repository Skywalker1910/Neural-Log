import { useMemo, useState } from 'react'
import { Check, Copy, DoorOpen, Plus, Ticket, X } from 'lucide-react'

import { Badge } from '../../components/ui/Badge'
import { Button } from '../../components/ui/Button'
import { Card } from '../../components/ui/Card'
import { DataTable, type Column } from '../../components/ui/DataTable'
import { Field, TextInput } from '../../components/ui/Field'
import { Modal } from '../../components/ui/Modal'
import { QueryBoundary } from '../../components/ui/QueryBoundary'
import { SkeletonGrid } from '../../components/ui/Skeleton'
import { failure } from '../api/client'
import { useCreateInviteCode, useInviteCodes, useRegistration, useRevokeInviteCode } from '../api/queries'
import type { InviteCode } from '../api/types'
import { dateLabel } from '../lib/format'
import { AccountRequests } from './AccountRequests'

/**
 * Access: who can get an account. Requests to decide, single-use invite codes,
 * and the registration mode the server is running with.
 */

type Notice = { tone: 'success' | 'error'; text: string }

const MODES: Record<string, string> = {
  open: 'Anyone can create an account.',
  invite: 'An account needs a single-use invite code. Without one, people can ask for access.',
  closed: 'Nobody can create an account.',
}

function RegistrationMode() {
  const registration = useRegistration()
  const mode = registration.data?.mode
  return (
    <Card title="Registration" subtitle="Set on the server (REGISTRATION_MODE); read-only here" icon={DoorOpen} accent="goals">
      {mode ? (
        <div className="flex flex-wrap items-start gap-3" data-testid="registration-mode">
          <Badge tone={mode === 'open' ? 'warning' : mode === 'closed' ? 'danger' : 'info'}>{mode}</Badge>
          <p className="min-w-0 flex-1 text-label text-ink-muted">{MODES[mode] ?? 'An unknown mode.'}</p>
        </div>
      ) : (
        <p className="text-label text-ink-subtle">Loading…</p>
      )}
    </Card>
  )
}

function InviteCodes() {
  const codes = useInviteCodes()
  const create = useCreateInviteCode()
  const revoke = useRevokeInviteCode()
  const [creating, setCreating] = useState(false)
  const [label, setLabel] = useState('')
  const [copied, setCopied] = useState<number | null>(null)
  const [notice, setNotice] = useState<Notice | null>(null)

  const submit = () => {
    setNotice(null)
    create.mutate(label, {
      onSuccess: (result) => {
        setNotice({ tone: 'success', text: `Code created: ${result.code}` })
        setCreating(false)
        setLabel('')
      },
      onError: (error) => setNotice({ tone: 'error', text: failure(error, 'Could not create a code.') }),
    })
  }

  const columns = useMemo<Column<InviteCode>[]>(() => {
    const copyCode = (code: InviteCode) => {
      void navigator.clipboard?.writeText(code.code)
      setCopied(code.id)
      window.setTimeout(() => setCopied(null), 2000)
    }
    const revokeCode = (code: InviteCode) => {
      setNotice(null)
      revoke.mutate(code.id, {
        onSuccess: () => setNotice({ tone: 'success', text: 'Code revoked.' }),
        onError: (error) => setNotice({ tone: 'error', text: failure(error, 'Could not revoke that code.') }),
      })
    }
    return [
      {
        key: 'code', header: 'Code',
        render: (row) => (
          <div className="flex items-center gap-2">
            <code className="break-all text-label text-ink">{row.code}</code>
            <button type="button" className="shrink-0 text-ink-subtle hover:text-ink" onClick={() => copyCode(row)}
                    aria-label={`Copy code ${row.code}`}>
              {copied === row.id ? <Check size={14} aria-hidden /> : <Copy size={14} aria-hidden />}
            </button>
          </div>
        ),
      },
      { key: 'label', header: 'Label', hideBelow: 'sm', render: (row) => <span className="text-ink-muted">{row.label || '—'}</span> },
      {
        key: 'status', header: 'Status',
        render: (row) => row.used_by
          ? <Badge tone="success">Used by {row.used_by}</Badge>
          : row.revoked ? <Badge tone="danger">Revoked</Badge> : <Badge tone="info">Available</Badge>,
      },
      {
        key: 'created', header: 'Created', hideBelow: 'md',
        render: (row) => <span className="text-meta text-ink-muted">{dateLabel(row.created_at)} by {row.created_by}</span>,
      },
      {
        key: 'actions', header: <span className="sr-only">Actions</span>, align: 'right',
        render: (row) => !row.used_by && !row.revoked ? (
          <Button size="sm" variant="danger" icon={X} aria-label={`Revoke ${row.code}`}
                  loading={revoke.isPending && revoke.variables === row.id} onClick={() => revokeCode(row)}>
            <span className="hidden sm:inline">Revoke</span>
          </Button>
        ) : null,
      },
    ]
  }, [copied, revoke])

  return (
    <Card
      title="Invite codes"
      subtitle="Single-use codes to share with new people"
      icon={Ticket}
      accent="goals"
      action={<Button size="sm" variant="primary" icon={Plus} onClick={() => setCreating(true)}>New code</Button>}
      bodyClassName="px-3 py-2 sm:px-4"
    >
      {notice && (
        <p role="status" className={notice.tone === 'success' ? 'mb-2 px-2 text-label text-success' : 'mb-2 px-2 text-label text-danger'}>
          {notice.text}
        </p>
      )}
      <QueryBoundary query={codes} loading={<SkeletonGrid />}>
        {(data) => data.length === 0
          ? <p className="px-2 py-4 text-label text-ink-subtle">No invite codes yet. Create one to invite someone.</p>
          : <DataTable columns={columns} rows={data} rowKey={(row) => row.id} caption="Invite codes" />}
      </QueryBoundary>

      <Modal
        open={creating}
        onClose={() => !create.isPending && setCreating(false)}
        title="Create invite code"
        description="The code is generated for you. Add a label to remember who it is for."
        size="sm"
        footer={
          <>
            <Button variant="ghost" disabled={create.isPending} onClick={() => setCreating(false)}>Cancel</Button>
            <Button variant="primary" loading={create.isPending} onClick={submit}>Create code</Button>
          </>
        }
      >
        <Field label="Label (optional)" hint="For example, “For Alice”">
          {(id) => (
            <TextInput id={id} value={label} maxLength={80} placeholder="Who is this code for?"
                       onChange={(event) => setLabel(event.target.value)} />
          )}
        </Field>
      </Modal>
    </Card>
  )
}

export function Access() {
  return (
    <div className="flex flex-col gap-4">
      <AccountRequests />
      <div className="grid items-start gap-4 lg:grid-cols-[3fr_2fr]">
        <InviteCodes />
        <RegistrationMode />
      </div>
    </div>
  )
}
