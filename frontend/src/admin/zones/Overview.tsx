import { AlertTriangle, ArrowRight, CheckCircle2, Clock, Database, Inbox, MailWarning, UserCheck, UserX, Users, Workflow } from 'lucide-react'
import type { LucideIcon } from 'lucide-react'

import { Badge } from '../../components/ui/Badge'
import { Card } from '../../components/ui/Card'
import { DataTable } from '../../components/ui/DataTable'
import { QueryBoundary } from '../../components/ui/QueryBoundary'
import { SkeletonGrid } from '../../components/ui/Skeleton'
import { StatCard } from '../../components/ui/StatCard'
import { useOverview } from '../api/queries'
import { useNow } from '../api/session'
import type { AdminOverview, JobLease } from '../api/types'
import { BackupHealth, BackupNote } from '../components/BackupHealth'
import { parseTime, plural, relative } from '../lib/format'
import { hrefFor, type ZoneId } from '../lib/route'
import { backupLine } from '../zones'

/**
 * Overview: is it healthy, is it running, and what wants a look.
 *
 * Every attention item links into the zone where it is dealt with, so this
 * page is a list of next steps rather than a second copy of the others.
 */

interface AttentionItem {
  key: string
  icon: LucideIcon
  text: string
  zone: ZoneId
  tone: 'warning' | 'danger'
}

function attentionItems(data: AdminOverview): AttentionItem[] {
  const { attention } = data
  const items: AttentionItem[] = []
  if (attention.pending_requests > 0) {
    items.push({ key: 'requests', icon: Inbox, zone: 'access', tone: 'warning',
      text: `${plural(attention.pending_requests, 'account request')} waiting for a decision` })
  }
  if (attention.failed_email > 0) {
    items.push({ key: 'failed', icon: MailWarning, zone: 'email', tone: 'danger',
      text: `${plural(attention.failed_email, 'email')} failed to send` })
  }
  if (attention.purging_within_7_days > 0) {
    items.push({ key: 'purge', icon: UserX, zone: 'people', tone: 'warning',
      text: `${plural(attention.purging_within_7_days, 'account')} purged for good within 7 days` })
  }
  const backup = backupLine(attention.backup)
  if (backup.alert) {
    items.push({ key: 'backup', icon: Database, zone: 'system', tone: attention.backup.ok === false || attention.backup.stale ? 'danger' : 'warning',
      text: `Backups: ${backup.value.toLowerCase()}` })
  }
  if (data.database_integrity !== 'ok') {
    items.push({ key: 'integrity', icon: AlertTriangle, zone: 'system', tone: 'danger',
      text: `Database integrity check says: ${data.database_integrity}` })
  }
  return items
}

function jobState(job: JobLease, now: number) {
  const until = parseTime(job.expires_at)
  if (job.holder && until && until.getTime() > now) {
    return <Badge tone="info">Running · lease {relative(job.expires_at, now)}</Badge>
  }
  return <Badge tone="neutral">Idle{until ? ` · last lease ended ${relative(job.expires_at, now)}` : ''}</Badge>
}

function OverviewBody({ data }: { data: AdminOverview }) {
  const items = attentionItems(data)
  const now = useNow(30_000)
  const commit = data.commit && data.commit !== 'unknown' ? data.commit.slice(0, 7) : null

  return (
    <div className="flex flex-col gap-4">
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <StatCard label="Accounts" value={data.accounts.total.toLocaleString()} icon={Users} accent="lifestyle"
                  hint={data.accounts.synthetic
                    ? `${data.accounts.total - data.accounts.synthetic} real · ${data.accounts.synthetic} synthetic`
                    : `${data.accounts.active} active`} />
        <StatCard label="Active this week" value={data.accounts.active_this_week.toLocaleString()} icon={UserCheck}
                  accent="discipline" hint="Logged a daily check-in" />
        <StatCard label="Pending deletion" value={data.accounts.pending_deletion.toLocaleString()} icon={UserX}
                  accent="goals" hint="Within their 30 days" />
        <StatCard label="Running" value={`v${data.version}`} icon={Workflow} accent="recovery"
                  hint={commit ? `Commit ${commit}` : 'Built outside CI'} />
      </div>

      <div className="grid items-start gap-4 lg:grid-cols-[3fr_2fr]">
        <Card title="Needs attention" subtitle={items.length ? plural(items.length, 'item') : 'Nothing right now'}
              icon={AlertTriangle} accent="brand" bodyClassName="px-3 py-2 sm:px-4">
          {items.length === 0 ? (
            <p className="flex items-center gap-2 px-2 py-3 text-label text-ink-muted">
              <CheckCircle2 size={16} className="text-success" aria-hidden /> All clear.
            </p>
          ) : (
            <ul className="flex flex-col divide-y divide-line" aria-label="Needs attention">
              {items.map((item) => {
                const Icon = item.icon
                return (
                  <li key={item.key}>
                    <a href={hrefFor(item.zone)}
                       className="flex items-center gap-3 rounded-md px-2 py-3 transition-colors hover:bg-surface-raised">
                      <Icon size={18} className={item.tone === 'danger' ? 'shrink-0 text-danger' : 'shrink-0 text-warning'} aria-hidden />
                      <span className="min-w-0 flex-1 text-label text-ink">{item.text}</span>
                      <ArrowRight size={16} className="shrink-0 text-ink-subtle" aria-hidden />
                    </a>
                  </li>
                )
              })}
            </ul>
          )}
        </Card>

        <Card title="Health" subtitle="Read-only production checks" icon={Database} accent="recovery">
          <div className="flex flex-wrap gap-2">
            <Badge tone={data.database_integrity === 'ok' ? 'success' : 'danger'}>
              Database: {data.database_integrity === 'ok' ? 'Healthy' : data.database_integrity}
            </Badge>
            <Badge tone="info">Registration: {data.registration_mode}</Badge>
            <Badge tone="neutral">{data.attention.queued_email.toLocaleString()} email queued</Badge>
            <BackupHealth backup={data.attention.backup} />
          </div>
          <BackupNote backup={data.attention.backup} />
        </Card>
      </div>

      <Card title="Background jobs" subtitle="Who holds each job's lease, from job_leases" icon={Clock} accent="brand">
        <DataTable<JobLease>
          caption="Background jobs"
          rowKey={(row) => row.name}
          rows={data.jobs}
          empty={<p className="text-label text-ink-subtle">No background job has run on this instance yet.</p>}
          columns={[
            { key: 'job', header: 'Job', render: (row) => (
              <div className="min-w-0">
                <p className="text-label text-ink">{row.label}</p>
                <p className="text-meta text-ink-subtle"><code>{row.name}</code></p>
              </div>
            ) },
            { key: 'holder', header: 'Holder', hideBelow: 'md',
              render: (row) => <span className="text-meta text-ink-muted">{row.holder ?? '—'}</span> },
            { key: 'state', header: 'State', align: 'right', render: (row) => jobState(row, now) },
          ]}
        />
      </Card>
    </div>
  )
}

export function Overview() {
  const overview = useOverview()
  return (
    <QueryBoundary query={overview} loading={<SkeletonGrid />}>
      {(data) => <OverviewBody data={data} />}
    </QueryBoundary>
  )
}
