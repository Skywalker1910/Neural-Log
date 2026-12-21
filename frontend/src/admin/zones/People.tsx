import { useMemo, useState, type ReactNode } from 'react'
import {
  Ban, ExternalLink, KeyRound, Mail, PlugZap, RefreshCw, Search, ShieldAlert, Trash2, Undo2, UserCheck, UserX, Users,
} from 'lucide-react'

import { Badge } from '../../components/ui/Badge'
import { Button } from '../../components/ui/Button'
import { Card } from '../../components/ui/Card'
import { ConfirmationDialog } from '../../components/ui/ConfirmationDialog'
import { DataTable, type Column } from '../../components/ui/DataTable'
import { Field, TextInput } from '../../components/ui/Field'
import { Modal } from '../../components/ui/Modal'
import { QueryBoundary } from '../../components/ui/QueryBoundary'
import { SkeletonGrid } from '../../components/ui/Skeleton'
import { cn } from '../../lib/cn'
import { failure } from '../api/client'
import {
  useDeleteUser, usePendingDeletions, useRestoreAccount, useSendReset, useSetPassword, useToggleActive, useUserDetail, useUsers,
} from '../api/queries'
import type { AdminUser, PendingDeletion, UserDetail } from '../api/types'
import { dateLabel, when } from '../lib/format'
import { navigate } from '../lib/route'

/**
 * People: every account, a person's state at a glance, and what can be done
 * about it.
 *
 * There is no "make admin" here any more. Admins are their own accounts on
 * their own table (docs/admin/ADMIN-CENTER.md), so an app account can never be
 * promoted into one. Suspending and deleting ask for a fresh one-time code;
 * the client asks for it when the server says so.
 */

type Filter = 'all' | 'active' | 'suspended' | 'synthetic' | 'pending'
type Notice = { tone: 'success' | 'error'; text: string }

/** The row's own flag when the server sends it, else the pending-deletion list. */
const isPending = (user: AdminUser, pendingIds: Set<number>) => user.pending_deletion ?? pendingIds.has(user.id)

const FILTERS: { id: Filter; label: string }[] = [
  { id: 'all', label: 'All' },
  { id: 'active', label: 'Active' },
  { id: 'suspended', label: 'Suspended' },
  { id: 'synthetic', label: 'Synthetic' },
  { id: 'pending', label: 'Pending deletion' },
]

function NoticeLine({ notice }: { notice: Notice | null }) {
  if (!notice) return null
  return (
    <p role="status" className={notice.tone === 'success' ? 'mb-2 px-2 text-label text-success' : 'mb-2 px-2 text-label text-danger'}>
      {notice.text}
    </p>
  )
}

function StatusBadges({ user, pending }: { user: AdminUser; pending: boolean }) {
  return (
    <div className="flex flex-wrap gap-1.5">
      {pending
        ? <Badge tone="danger">Pending deletion</Badge>
        : <Badge tone={user.is_active ? 'success' : 'danger'}>{user.is_active ? 'Active' : 'Suspended'}</Badge>}
      {user.is_synthetic && <Badge tone="warning">Synthetic</Badge>}
    </div>
  )
}

/* ------------------------------------------------------------ the list */

function PeopleTable({ pendingIds }: { pendingIds: Set<number> }) {
  const users = useUsers()
  const [search, setSearch] = useState('')
  const [filter, setFilter] = useState<Filter>('all')

  const columns = useMemo<Column<AdminUser>[]>(() => [
    {
      key: 'account', header: 'Account',
      render: (user) => (
        <div className="min-w-[9rem]">
          <p className="font-medium text-ink">{user.username}</p>
          <p className="mt-0.5 truncate text-meta text-ink-subtle">{user.email || 'No email'}</p>
          <div className="mt-1 sm:hidden"><StatusBadges user={user} pending={isPending(user, pendingIds)} /></div>
        </div>
      ),
    },
    { key: 'status', header: 'Status', hideBelow: 'sm', render: (user) => <StatusBadges user={user} pending={isPending(user, pendingIds)} /> },
    {
      key: 'activity', header: 'Activity', hideBelow: 'md',
      render: (user) => (
        <div className="min-w-[8rem] text-meta text-ink-muted">
          <p className="tabular text-label text-ink">{user.logged_days} logged days</p>
          <p className="mt-0.5">Last: {dateLabel(user.last_logged_on)}</p>
        </div>
      ),
    },
    {
      key: 'progress', header: 'Progress', align: 'right', hideBelow: 'md',
      render: (user) => (
        <div className="min-w-[5rem]">
          <p className="tabular text-label text-ink">{user.total_xp.toLocaleString()} XP</p>
          <p className="mt-0.5 text-meta text-ink-subtle">{user.activity_count} entries</p>
        </div>
      ),
    },
    {
      key: 'open', header: <span className="sr-only">Open</span>, align: 'right',
      render: (user) => (
        <Button size="sm" variant="secondary" icon={ExternalLink} aria-label={`Open ${user.username}`}
                onClick={() => navigate('people', user.id)}>
          <span className="hidden sm:inline">Open</span>
        </Button>
      ),
    },
  ], [pendingIds])

  const visible = (rows: AdminUser[]) => {
    const needle = search.trim().toLowerCase()
    return rows.filter((user) => {
      if (needle && !user.username.toLowerCase().includes(needle) && !(user.email ?? '').toLowerCase().includes(needle)) return false
      const pending = isPending(user, pendingIds)
      switch (filter) {
        case 'active': return user.is_active && !pending
        case 'suspended': return !user.is_active && !pending
        case 'synthetic': return user.is_synthetic
        case 'pending': return pending
        default: return true
      }
    })
  }

  return (
    <Card
      title="Accounts"
      subtitle={users.data ? `${users.data.length.toLocaleString()} in all` : 'Loading…'}
      icon={Users}
      accent="lifestyle"
      action={
        <Button size="sm" variant="ghost" icon={RefreshCw} loading={users.isFetching} aria-label="Refresh accounts"
                onClick={() => void users.refetch()} />
      }
      bodyClassName="px-3 py-3 sm:px-4"
    >
      <div className="mb-3 flex flex-col gap-3 px-1 sm:flex-row sm:items-center">
        <label className="relative min-w-0 flex-1">
          <span className="sr-only">Search accounts</span>
          <Search size={15} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-ink-subtle" aria-hidden />
          <TextInput type="search" value={search} placeholder="Search by username or email" className="pl-9"
                     onChange={(event) => setSearch(event.target.value)} />
        </label>
        <div role="group" aria-label="Filter accounts" className="flex flex-wrap gap-1.5">
          {FILTERS.map((option) => (
            <button key={option.id} type="button" aria-pressed={filter === option.id} onClick={() => setFilter(option.id)}
                    className={cn('rounded-full border px-3 py-1 text-meta transition-colors',
                      filter === option.id ? 'border-brand bg-brand/12 text-ink' : 'border-line text-ink-muted hover:border-line-strong hover:text-ink')}>
              {option.label}
            </button>
          ))}
        </div>
      </div>
      <QueryBoundary query={users} loading={<SkeletonGrid />}>
        {(data) => (
          <DataTable columns={columns} rows={visible(data)} rowKey={(user) => user.id} caption="User accounts"
                     empty={<p className="px-2 py-4 text-label text-ink-subtle">No account matches.</p>} />
        )}
      </QueryBoundary>
    </Card>
  )
}

/* ---------------------------------------------------- pending deletion */

/**
 * Accounts their owners asked to delete, waiting out the 30 days.
 *
 * Restoring here is for the person who writes to say they changed their mind
 * but cannot sign in; anyone who can sign in restores it themselves.
 */
function PendingDeletions({ rows }: { rows: PendingDeletion[] }) {
  const restore = useRestoreAccount()
  const [notice, setNotice] = useState<Notice | null>(null)

  const restoreAccount = (row: PendingDeletion) => {
    setNotice(null)
    restore.mutate(row.id, {
      onSuccess: () => setNotice({ tone: 'success', text: `${row.username} is restored and can sign in again.` }),
      onError: (error) => setNotice({ tone: 'error', text: failure(error, 'Could not restore that account.') }),
    })
  }

  return (
    <Card title="Pending deletion" subtitle="Deleted by their owners; purged automatically on the date shown"
          icon={UserX} accent="goals" bodyClassName="px-3 py-2 sm:px-4">
      <NoticeLine notice={notice} />
      {rows.length === 0 ? (
        <p className="px-2 py-3 text-label text-ink-subtle">No account is waiting to be deleted.</p>
      ) : (
        <ul className="flex flex-col divide-y divide-line" aria-label="Accounts pending deletion">
          {rows.map((row) => (
            <li key={row.id} className="flex flex-wrap items-center gap-3 px-2 py-2.5">
              <span className="min-w-0 flex-1 basis-48">
                <span className="block text-label text-ink">{row.username}</span>
                <span className="block text-meta text-ink-subtle">
                  Requested {dateLabel(row.deletion_requested_at)} · purged {dateLabel(row.purge_after)}
                </span>
              </span>
              <Button size="sm" icon={Undo2} loading={restore.isPending && restore.variables === row.id}
                      onClick={() => restoreAccount(row)} aria-label={`Restore ${row.username}`}>
                Restore
              </Button>
            </li>
          ))}
        </ul>
      )}
    </Card>
  )
}

/* ------------------------------------------------------------- a person */

type Pending = 'toggle' | 'restore' | 'reset' | 'password' | 'delete' | null

function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="text-meta text-ink-subtle">{label}</dt>
      <dd className="mt-0.5 break-words text-label text-ink">{children}</dd>
    </div>
  )
}

function PersonBody({ detail, onNotice }: { detail: UserDetail; onNotice: (notice: Notice) => void }) {
  const { user, email, deletion, connections, counts } = detail
  const toggle = useToggleActive()
  const restore = useRestoreAccount()
  const sendReset = useSendReset()
  const setPassword = useSetPassword()
  const remove = useDeleteUser()
  const [pending, setPending] = useState<Pending>(null)
  const [password, setPasswordValue] = useState('')
  const [typed, setTyped] = useState('')
  const confirmed = Boolean(email.address && email.verified_at)

  const done = (text: string) => { setPending(null); onNotice({ tone: 'success', text }) }
  const fail = (fallback: string) => (error: unknown) => { setPending(null); onNotice({ tone: 'error', text: failure(error, fallback) }) }

  const run = () => {
    switch (pending) {
      case 'toggle':
        toggle.mutate(user.id, {
          onSuccess: () => done(`${user.username} is ${user.is_active ? 'suspended' : 'active again'}.`),
          onError: fail('That account change could not be made.'),
        })
        break
      case 'restore':
        restore.mutate(user.id, {
          onSuccess: () => done(`${user.username} is restored and can sign in again.`),
          onError: fail('Could not restore that account.'),
        })
        break
      case 'reset':
        sendReset.mutate(user.id, {
          onSuccess: (result) => done(`A password reset link is on its way to ${result.to ?? email.address}.`),
          onError: fail('The reset email could not be sent.'),
        })
        break
    }
  }

  const savePassword = () => {
    setPassword.mutate({ id: user.id, password }, {
      onSuccess: () => { setPasswordValue(''); done(`A new password is set for ${user.username}. Give it to them privately.`) },
      onError: fail('The password could not be set.'),
    })
  }

  const deleteAccount = () => {
    remove.mutate(user.id, {
      onSuccess: () => {
        setTyped('')
        done(`${user.username}'s account was deleted.`)
        navigate('people')
      },
      onError: fail('The account could not be deleted.'),
    })
  }

  const busy = toggle.isPending || restore.isPending || sendReset.isPending || setPassword.isPending || remove.isPending

  const confirmCopy = pending === 'toggle'
    ? user.is_active
      ? { title: `Suspend ${user.username}?`, description: 'Their sessions stop working at once. Their history stays and you can reactivate the account later.', confirmLabel: 'Suspend account', destructive: true }
      : { title: `Reactivate ${user.username}?`, description: 'They can sign in and use the app again straight away.', confirmLabel: 'Reactivate', destructive: false }
    : pending === 'restore'
      ? { title: `Restore ${user.username}?`, description: 'The deletion is cancelled and they can sign in again.', confirmLabel: 'Restore account', destructive: false }
      : { title: `Email ${user.username} a reset link?`, description: `A single-use link to choose a new password goes to ${email.address ?? 'their confirmed address'}. You never see or set it.`, confirmLabel: 'Send reset email', destructive: false }

  return (
    <div className="flex flex-col gap-5" data-testid="person-detail">
      <div className="flex flex-wrap items-center gap-2">
        {deletion
          ? <Badge tone="danger">Pending deletion · purged {dateLabel(deletion.scheduled_for)}</Badge>
          : <Badge tone={user.is_active ? 'success' : 'danger'}>{user.is_active ? 'Active' : 'Suspended'}</Badge>}
        {user.is_synthetic && <Badge tone="warning">Synthetic</Badge>}
        {user.leaderboard_opt_out && <Badge tone="neutral">Hidden from leaderboard</Badge>}
        {detail.failed_sign_ins_24h > 0 && (
          <Badge tone="warning"><ShieldAlert size={12} aria-hidden /> {detail.failed_sign_ins_24h} failed sign-ins, 24 h</Badge>
        )}
      </div>

      <dl className="grid grid-cols-2 gap-x-6 gap-y-4 sm:grid-cols-4">
        <Fact label="Joined">{dateLabel(user.created_at)}</Fact>
        <Fact label="Last logged">{dateLabel(user.last_logged_on)}</Fact>
        <Fact label="Logged days"><span className="tabular">{counts.logged_days.toLocaleString()}</span></Fact>
        <Fact label="Check-in rows"><span className="tabular">{counts.activities.toLocaleString()}</span></Fact>
        <Fact label="Workouts"><span className="tabular">{counts.workouts.toLocaleString()}</span></Fact>
        <Fact label="Meals"><span className="tabular">{counts.meals.toLocaleString()}</span></Fact>
        <Fact label="XP"><span className="tabular">{user.total_xp.toLocaleString()}</span></Fact>
        <Fact label="Failed sign-ins, 24 h"><span className="tabular">{detail.failed_sign_ins_24h}</span></Fact>
      </dl>

      <section aria-label="Email" className="rounded-lg border border-line p-4">
        <h3 className="flex items-center gap-2 text-label font-medium text-ink"><Mail size={15} aria-hidden /> Email</h3>
        <p className="mt-1 break-all text-label text-ink-muted">{email.address ?? 'No address added'}</p>
        <p className="mt-0.5 text-meta text-ink-subtle">
          {!email.address ? 'They cannot reset a forgotten password by email.'
            : email.verified_at ? `Confirmed ${dateLabel(email.verified_at)}` : 'Not confirmed yet'}
        </p>
        {email.preferences && Object.keys(email.preferences).length > 0 && (
          <div className="mt-2 flex flex-wrap gap-1.5">
            {Object.entries(email.preferences).map(([key, value]) => (
              <Badge key={key} tone={value === false || value === 0 ? 'neutral' : 'info'}>
                {key.replace(/_/g, ' ')}: {value === true || value === 1 ? 'on' : value === false || value === 0 ? 'off' : String(value)}
              </Badge>
            ))}
          </div>
        )}
      </section>

      <section aria-label="Connected apps" className="rounded-lg border border-line p-4">
        <h3 className="flex items-center gap-2 text-label font-medium text-ink"><PlugZap size={15} aria-hidden /> Connected apps</h3>
        {connections.length === 0 ? (
          <p className="mt-1 text-meta text-ink-subtle">None. Revoke connections from Security.</p>
        ) : (
          <ul className="mt-1 flex flex-col gap-1">
            {connections.map((connection) => (
              <li key={connection.id} className="flex flex-wrap justify-between gap-2 text-label">
                <span className="text-ink">{connection.client_name}</span>
                <span className="text-meta text-ink-subtle">Last used {when(connection.last_used_at)}</span>
              </li>
            ))}
          </ul>
        )}
      </section>

      <div className="flex flex-wrap gap-2 border-t border-line pt-4">
        {deletion ? (
          <Button icon={Undo2} disabled={busy} onClick={() => setPending('restore')}>Restore</Button>
        ) : (
          <Button icon={user.is_active ? Ban : UserCheck} disabled={busy} onClick={() => setPending('toggle')}>
            {user.is_active ? 'Suspend' : 'Reactivate'}
          </Button>
        )}
        {confirmed ? (
          <Button icon={Mail} disabled={busy} onClick={() => setPending('reset')}>Send reset email</Button>
        ) : (
          <Button icon={KeyRound} disabled={busy} onClick={() => setPending('password')}
                  title="Only for accounts with no confirmed email address">
            Set a password
          </Button>
        )}
        <Button variant="danger" icon={Trash2} disabled={busy} onClick={() => setPending('delete')}>Delete</Button>
      </div>

      <ConfirmationDialog
        open={pending === 'toggle' || pending === 'restore' || pending === 'reset'}
        onCancel={() => !busy && setPending(null)}
        onConfirm={run}
        busy={busy}
        {...confirmCopy}
      />

      <Modal
        open={pending === 'password'}
        onClose={() => !busy && setPending(null)}
        title={`Set a password for ${user.username}`}
        description="Only for an account with no confirmed email, which cannot reset its own. Send it to them through a private channel."
        size="sm"
        footer={
          <>
            <Button variant="ghost" disabled={busy} onClick={() => setPending(null)}>Cancel</Button>
            <Button variant="primary" loading={setPassword.isPending} disabled={password.length < 6} onClick={savePassword}>
              Set password
            </Button>
          </>
        }
      >
        <Field label="New password" hint="At least six characters">
          {(id) => (
            <TextInput id={id} type="password" autoComplete="new-password" minLength={6} value={password}
                       onChange={(event) => setPasswordValue(event.target.value)} />
          )}
        </Field>
      </Modal>

      <Modal
        open={pending === 'delete'}
        onClose={() => { if (!busy) { setPending(null); setTyped('') } }}
        title={`Delete ${user.username}?`}
        description="This permanently removes the account and every log, goal, habit, workout, meal and learning record it owns. It cannot be undone."
        size="sm"
        footer={
          <>
            <Button variant="ghost" disabled={busy} onClick={() => { setPending(null); setTyped('') }}>Cancel</Button>
            <Button variant="danger" icon={Trash2} loading={remove.isPending} disabled={typed !== user.username}
                    onClick={deleteAccount}>
              Delete account
            </Button>
          </>
        }
      >
        <Field label={`Type ${user.username} to confirm`}>
          {(id) => (
            <TextInput id={id} autoComplete="off" autoCapitalize="none" spellCheck={false} value={typed}
                       onChange={(event) => setTyped(event.target.value)} />
          )}
        </Field>
      </Modal>
    </div>
  )
}

function PersonModal({ id, onNotice }: { id: number; onNotice: (notice: Notice) => void }) {
  const detail = useUserDetail(id)
  const name = detail.data?.user.username
  return (
    <Modal open onClose={() => navigate('people')} title={name ?? 'Account'} size="lg"
           description={detail.data?.user.email ?? undefined}>
      <QueryBoundary query={detail} loading={<SkeletonGrid count={2} />}>
        {(data) => <PersonBody detail={data} onNotice={onNotice} />}
      </QueryBoundary>
    </Modal>
  )
}

/* ---------------------------------------------------------------- zone */

export function People({ item }: { item: string | null }) {
  const deletions = usePendingDeletions()
  const [notice, setNotice] = useState<Notice | null>(null)
  const pendingIds = useMemo(() => new Set((deletions.data ?? []).map((row) => row.id)), [deletions.data])
  const openId = item && /^\d+$/.test(item) ? Number(item) : null

  return (
    <div className="flex flex-col gap-4">
      <NoticeLine notice={notice} />
      <PeopleTable pendingIds={pendingIds} />
      {deletions.data && <PendingDeletions rows={deletions.data} />}
      {openId !== null && <PersonModal key={openId} id={openId} onNotice={setNotice} />}
    </div>
  )
}
