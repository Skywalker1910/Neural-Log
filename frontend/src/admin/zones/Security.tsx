import { useState } from 'react'
import { ChevronLeft, ChevronRight, KeyRound, LogOut, PlugZap, ScrollText, ShieldAlert, Unplug } from 'lucide-react'

import { Badge } from '../../components/ui/Badge'
import { Button } from '../../components/ui/Button'
import { Card } from '../../components/ui/Card'
import { ConfirmationDialog } from '../../components/ui/ConfirmationDialog'
import { DataTable } from '../../components/ui/DataTable'
import { QueryBoundary } from '../../components/ui/QueryBoundary'
import { SkeletonGrid } from '../../components/ui/Skeleton'
import { failure } from '../api/client'
import {
  useAccountConnections, useAdminSessions, useAudit, useRevokeConnection, useRevokeSession, useSignIns,
} from '../api/queries'
import type { AccountConnection, AdminSessionRow, AuditEntry } from '../api/types'
import { duration, when } from '../lib/format'

/**
 * Security: what admins did, who failed to sign in, which outside apps can
 * reach accounts, and where the admin center is signed in.
 */

type Notice = { tone: 'success' | 'error'; text: string }

const PAGE = 25

function NoticeLine({ notice }: { notice: Notice | null }) {
  if (!notice) return null
  return (
    <p role="status" className={notice.tone === 'success' ? 'mb-2 px-2 text-label text-success' : 'mb-2 px-2 text-label text-danger'}>
      {notice.text}
    </p>
  )
}

function detailText(detail: AuditEntry['detail']): string {
  if (detail === null || detail === undefined || detail === '') return ''
  if (typeof detail === 'string') return detail
  return Object.entries(detail).map(([key, value]) => `${key}: ${typeof value === 'object' ? JSON.stringify(value) : String(value)}`).join(', ')
}

function AuditLog() {
  // Cursors for the pages walked so far; the last one is the page on screen.
  const [cursors, setCursors] = useState<(number | null)[]>([null])
  const before = cursors[cursors.length - 1]
  const query = useAudit(PAGE, before)
  const entries = query.data?.entries ?? []
  // The server says where the next page starts; without that, a full page implies more.
  const older = query.data?.next_before !== undefined
    ? query.data.next_before
    : entries.length >= PAGE ? entries[entries.length - 1].id : null

  return (
    <Card title="Audit log" subtitle="Every admin action, newest first" icon={ScrollText} accent="brand" bodyClassName="px-3 py-2 sm:px-4">
      <QueryBoundary query={query} loading={<SkeletonGrid />}>
        {() => (
          <DataTable<AuditEntry>
            caption="Admin audit log"
            rowKey={(row) => row.id}
            rows={entries}
            empty={<p className="px-2 py-4 text-label text-ink-subtle">Nothing recorded yet.</p>}
            columns={[
              { key: 'when', header: 'When', render: (row) => <span className="tabular text-meta">{when(row.created_at)}</span> },
              { key: 'action', header: 'Action', render: (row) => (
                <div className="min-w-[9rem]">
                  <p className="text-label text-ink"><code>{row.action}</code></p>
                  <p className="text-meta text-ink-subtle">
                    {row.admin ?? 'unknown'}
                    {row.target_type ? ` → ${row.target_type}${row.target_id !== null && row.target_id !== undefined ? ` ${row.target_id}` : ''}` : ''}
                  </p>
                  {detailText(row.detail) && <p className="mt-0.5 break-words text-meta text-ink-subtle">{detailText(row.detail)}</p>}
                </div>
              ) },
              { key: 'ip', header: 'IP', hideBelow: 'md', render: (row) => <span className="tabular text-meta text-ink-muted">{row.ip ?? '—'}</span> },
              { key: 'outcome', header: 'Outcome', align: 'right', render: (row) => (
                <Badge tone={row.outcome === 'ok' || row.outcome === 'success' ? 'success' : row.outcome.startsWith('denied') || row.outcome.startsWith('fail') || row.outcome.startsWith('error') ? 'danger' : 'neutral'}>
                  {row.outcome}
                </Badge>
              ) },
            ]}
          />
        )}
      </QueryBoundary>
      <div className="mt-2 flex items-center justify-end gap-2 pb-1">
        <Button size="sm" variant="ghost" icon={ChevronLeft} disabled={cursors.length <= 1}
                onClick={() => setCursors((current) => current.slice(0, -1))}>
          Newer
        </Button>
        <Button size="sm" variant="ghost" icon={ChevronRight} iconPosition="end" disabled={older === null}
                onClick={() => older !== null && setCursors((current) => [...current, older])}>
          Older
        </Button>
      </div>
    </Card>
  )
}

function SignIns() {
  const query = useSignIns()
  return (
    <Card title="Sign-ins" subtitle="Failures in the last 24 hours, and who is locked out" icon={KeyRound} accent="brand">
      <QueryBoundary query={query} loading={<SkeletonGrid count={2} />}>
        {(data) => (
          <div className="flex flex-col gap-5">
            <section aria-label="Locked out">
              <h3 className="mb-2 text-label font-medium text-ink">Locked out now</h3>
              {data.locked.length === 0 ? (
                <p className="text-meta text-ink-subtle">Nobody.</p>
              ) : (
                <div className="flex flex-wrap gap-1.5">
                  {data.locked.map((row, index) => (
                    <Badge key={index} tone="danger">
                      {row.username ?? row.ip ?? 'unknown'} · {duration(row.retry_after)} left
                    </Badge>
                  ))}
                </div>
              )}
            </section>
            <section aria-label="App sign-in failures">
              <h3 className="mb-1 text-label font-medium text-ink">App sign-in failures</h3>
              <DataTable
                caption="App sign-in failures, last 24 hours"
                rowKey={(row) => `${row.username}-${row.ip}`}
                rows={data.app_failures}
                empty={<p className="text-meta text-ink-subtle">None.</p>}
                columns={[
                  { key: 'who', header: 'Username', render: (row) => row.username ?? '—' },
                  { key: 'ip', header: 'IP', hideBelow: 'sm', render: (row) => <span className="tabular text-meta">{row.ip ?? '—'}</span> },
                  { key: 'attempts', header: 'Tries', align: 'right', render: (row) => row.attempts },
                  { key: 'last', header: 'Last', align: 'right', hideBelow: 'sm', render: (row) => <span className="text-meta">{when(row.last_at)}</span> },
                ]}
              />
            </section>
            <section aria-label="Admin sign-in failures">
              <h3 className="mb-1 text-label font-medium text-ink">Admin sign-in failures</h3>
              <DataTable
                caption="Admin sign-in failures"
                rowKey={(row) => `${row.created_at}-${row.username}-${row.ip}`}
                rows={data.admin_failures}
                empty={<p className="text-meta text-ink-subtle">None.</p>}
                columns={[
                  { key: 'when', header: 'When', render: (row) => <span className="tabular text-meta">{when(row.created_at)}</span> },
                  { key: 'who', header: 'Username', render: (row) => row.username ?? '—' },
                  { key: 'reason', header: 'Why', hideBelow: 'sm', render: (row) => <Badge tone="warning">{row.reason}</Badge> },
                  { key: 'ip', header: 'IP', align: 'right', hideBelow: 'md', render: (row) => <span className="tabular text-meta">{row.ip ?? '—'}</span> },
                ]}
              />
            </section>
          </div>
        )}
      </QueryBoundary>
    </Card>
  )
}

function Connections() {
  const query = useAccountConnections()
  const revoke = useRevokeConnection()
  const [target, setTarget] = useState<AccountConnection | null>(null)
  const [notice, setNotice] = useState<Notice | null>(null)

  const confirm = () => {
    if (!target) return
    const row = target
    revoke.mutate(row.id, {
      onSuccess: () => { setTarget(null); setNotice({ tone: 'success', text: `${row.client_name} can no longer reach ${row.username}'s account.` }) },
      onError: (error) => { setTarget(null); setNotice({ tone: 'error', text: failure(error, 'That connection could not be revoked.') }) },
    })
  }

  return (
    <Card title="Connected apps" subtitle="Claude, ChatGPT and other apps people allowed in, across every account" icon={PlugZap} accent="brand" bodyClassName="px-3 py-2 sm:px-4">
      <NoticeLine notice={notice} />
      <QueryBoundary query={query} loading={<SkeletonGrid count={2} />}>
        {(data) => (
          <DataTable<AccountConnection>
            caption="Connected apps across accounts"
            rowKey={(row) => row.id}
            rows={data.connections}
            empty={<p className="px-2 py-4 text-label text-ink-subtle">No account has connected an app.</p>}
            columns={[
              { key: 'app', header: 'App', render: (row) => (
                <div>
                  <p className="text-label text-ink">{row.client_name}</p>
                  <p className="text-meta text-ink-subtle">{row.username}</p>
                </div>
              ) },
              { key: 'since', header: 'Since', hideBelow: 'sm', render: (row) => <span className="text-meta">{when(row.created_at)}</span> },
              { key: 'used', header: 'Last used', hideBelow: 'md', render: (row) => <span className="text-meta">{when(row.last_used_at)}</span> },
              { key: 'revoke', header: <span className="sr-only">Revoke</span>, align: 'right', render: (row) => (
                <Button size="sm" variant="danger" icon={Unplug} aria-label={`Revoke ${row.client_name} for ${row.username}`} onClick={() => setTarget(row)}>
                  <span className="hidden sm:inline">Revoke</span>
                </Button>
              ) },
            ]}
          />
        )}
      </QueryBoundary>
      <ConfirmationDialog
        open={target !== null}
        onCancel={() => !revoke.isPending && setTarget(null)}
        onConfirm={confirm}
        busy={revoke.isPending}
        destructive
        title={target ? `Disconnect ${target.client_name} from ${target.username}?` : 'Disconnect?'}
        description="The app's access ends at once. They can connect it again from their own settings."
        confirmLabel="Revoke access"
      />
    </Card>
  )
}

function Sessions() {
  const query = useAdminSessions()
  const revoke = useRevokeSession()
  const [target, setTarget] = useState<AdminSessionRow | null>(null)
  const [notice, setNotice] = useState<Notice | null>(null)

  const confirm = () => {
    if (!target) return
    revoke.mutate(target.id, {
      onSuccess: () => { setTarget(null); setNotice({ tone: 'success', text: 'Session ended.' }) },
      onError: (error) => { setTarget(null); setNotice({ tone: 'error', text: failure(error, 'That session could not be ended.') }) },
    })
  }

  return (
    <Card title="Admin sessions" subtitle="Where the admin center is signed in" icon={ShieldAlert} accent="brand" bodyClassName="px-3 py-2 sm:px-4">
      <NoticeLine notice={notice} />
      <QueryBoundary query={query} loading={<SkeletonGrid count={2} />}>
        {(data) => (
          <DataTable<AdminSessionRow>
            caption="Admin sessions"
            rowKey={(row) => row.id}
            rows={data.sessions}
            isHighlighted={(row) => row.current}
            empty={<p className="px-2 py-4 text-label text-ink-subtle">No sessions.</p>}
            columns={[
              { key: 'who', header: 'Admin', render: (row) => (
                <div className="min-w-[8rem]">
                  <p className="flex flex-wrap items-center gap-1.5 text-label text-ink">
                    {row.admin}
                    {row.current && <Badge tone="success">This session</Badge>}
                  </p>
                  <p className="text-meta text-ink-subtle">
                    {row.device_label ?? 'Device'}{row.fingerprint_tail ? ` …${row.fingerprint_tail}` : ''}
                  </p>
                </div>
              ) },
              { key: 'ip', header: 'IP', hideBelow: 'md', render: (row) => (
                <span className="text-meta text-ink-muted" title={row.user_agent ?? undefined}>{row.ip ?? '—'}</span>
              ) },
              { key: 'seen', header: 'Last seen', hideBelow: 'sm', render: (row) => <span className="text-meta">{when(row.last_seen_at ?? row.created_at)}</span> },
              { key: 'revoke', header: <span className="sr-only">End</span>, align: 'right', render: (row) => (
                <Button size="sm" variant="danger" icon={LogOut} aria-label={`End session ${row.id}`} onClick={() => setTarget(row)}>
                  <span className="hidden sm:inline">End</span>
                </Button>
              ) },
            ]}
          />
        )}
      </QueryBoundary>
      <ConfirmationDialog
        open={target !== null}
        onCancel={() => !revoke.isPending && setTarget(null)}
        onConfirm={confirm}
        busy={revoke.isPending}
        destructive
        title={target?.current ? 'End this session?' : 'End that session?'}
        description={target?.current ? 'You are signed out here straight away.' : 'Whoever is using it is signed out straight away.'}
        confirmLabel="End session"
      />
    </Card>
  )
}

export function Security() {
  return (
    <div className="flex flex-col gap-4">
      <div className="grid items-start gap-4 lg:grid-cols-2">
        <Sessions />
        <SignIns />
      </div>
      <Connections />
      <AuditLog />
    </div>
  )
}
