import { Activity, Database, GitBranch, HardDrive, Settings2, Table2 } from 'lucide-react'

import { Badge } from '../../components/ui/Badge'
import { Card } from '../../components/ui/Card'
import { DataTable } from '../../components/ui/DataTable'
import { QueryBoundary } from '../../components/ui/QueryBoundary'
import { SkeletonGrid } from '../../components/ui/Skeleton'
import { useStats, useSystem } from '../api/queries'
import type { SystemReport } from '../api/types'
import { BackupHealth, BackupNote } from '../components/BackupHealth'
import { bytes } from '../lib/format'

/**
 * System: the database, the migrations, the backups, which settings are
 * configured (names only - a value never leaves the server), and what the app
 * is holding.
 */

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div className="min-w-0">
      <dt className="text-meta text-ink-subtle">{label}</dt>
      <dd className="mt-1 truncate tabular text-section text-ink">{value}</dd>
    </div>
  )
}

function WorkspacePulse() {
  const stats = useStats()
  return (
    <Card title="Workspace pulse" subtitle="Records currently stored across the app" icon={Activity} accent="learning">
      <QueryBoundary query={stats} loading={<SkeletonGrid count={2} />}>
        {(data) => (
          <dl className="grid grid-cols-2 gap-x-6 gap-y-4 sm:grid-cols-4 lg:grid-cols-7">
            {[
              ['Logged days', data.logging.days],
              ['Check-in rows', data.logging.activities],
              ['Workouts', data.features.workouts],
              ['Meals', data.features.meals],
              ['Study sessions', data.features.learning_sessions],
              ['Goals', data.features.goals],
              ['Personal habits', data.features.habits],
            ].map(([label, value]) => <Stat key={label as string} label={label as string} value={Number(value).toLocaleString()} />)}
          </dl>
        )}
      </QueryBoundary>
    </Card>
  )
}

function SystemBody({ data }: { data: SystemReport }) {
  const commit = data.commit && data.commit !== 'unknown' ? data.commit.slice(0, 7) : 'unknown'
  const unset = data.config.filter((row) => !row.set).length

  return (
    <div className="flex flex-col gap-4">
      <div className="grid items-start gap-4 lg:grid-cols-2">
        <Card title="Database" subtitle="SQLite, in ./data" icon={Database} accent="recovery">
          <dl className="grid grid-cols-2 gap-x-6 gap-y-4 sm:grid-cols-3">
            <Stat label="Size" value={bytes(data.database.size_bytes)} />
            <Stat label="Write-ahead log" value={bytes(data.database.wal_bytes)} />
            <Stat label="SQLite" value={data.sqlite} />
          </dl>
          <div className="mt-4 flex flex-wrap gap-2">
            <Badge tone={data.database.integrity === 'ok' ? 'success' : 'danger'}>
              Integrity: {data.database.integrity === 'ok' ? 'ok' : data.database.integrity}
            </Badge>
            <Badge tone="neutral">v{data.version} · {commit}</Badge>
            <Badge tone="neutral">Python {data.python}</Badge>
          </div>
        </Card>

        <Card title="Migrations" subtitle={data.migrations.latest ? `Latest: ${data.migrations.latest}` : 'None applied'} icon={GitBranch} accent="recovery">
          <dl className="grid grid-cols-2 gap-x-6 gap-y-4">
            <Stat label="Applied" value={data.migrations.applied.toLocaleString()} />
            <Stat label="Pending" value={data.migrations.pending.length.toLocaleString()} />
          </dl>
          {data.migrations.pending.length > 0 ? (
            <ul className="mt-3 flex flex-col gap-1" aria-label="Pending migrations">
              {data.migrations.pending.map((name) => (
                <li key={name}><Badge tone="warning">{name}</Badge></li>
              ))}
            </ul>
          ) : (
            <p className="mt-3 text-meta text-ink-subtle">The schema is up to date.</p>
          )}
        </Card>
      </div>

      <div className="grid items-start gap-4 lg:grid-cols-2">
        <Card title="Backups" subtitle="From the nightly backup's own status file" icon={HardDrive} accent="recovery">
          <div className="flex flex-wrap gap-2"><BackupHealth backup={data.backup} /></div>
          {data.backup.message && <p className="mt-3 text-meta text-ink-muted">{data.backup.message}</p>}
          <BackupNote backup={data.backup} />
        </Card>

        <Card title="Configuration" subtitle={unset ? `${unset} not set` : 'Every setting is set'} icon={Settings2} accent="recovery">
          <ul className="flex flex-col divide-y divide-line" aria-label="Configuration">
            {data.config.map((row) => (
              <li key={row.name} className="flex items-center justify-between gap-3 py-1.5">
                <code className="min-w-0 break-all text-meta text-ink">{row.name}</code>
                <Badge tone={row.set ? 'success' : 'neutral'}>{row.set ? 'Set' : 'Not set'}</Badge>
              </li>
            ))}
          </ul>
          <p className="mt-3 text-meta text-ink-subtle">Names only. Values never leave the server.</p>
        </Card>
      </div>

      <WorkspacePulse />

      <Card title="Tables" subtitle="Rows in each table" icon={Table2} accent="recovery" bodyClassName="px-3 py-2 sm:px-4">
        <DataTable
          caption="Table row counts"
          rowKey={(row) => row.name}
          rows={[...data.tables].sort((a, b) => b.rows - a.rows)}
          columns={[
            { key: 'name', header: 'Table', render: (row) => <code className="break-all text-meta">{row.name}</code> },
            { key: 'rows', header: 'Rows', align: 'right', render: (row) => row.rows.toLocaleString() },
          ]}
        />
      </Card>
    </div>
  )
}

export function System() {
  const system = useSystem()
  return (
    <QueryBoundary query={system} loading={<SkeletonGrid />}>
      {(data) => <SystemBody data={data} />}
    </QueryBoundary>
  )
}
