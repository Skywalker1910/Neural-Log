import { HardDriveDownload } from 'lucide-react'

import { Badge } from '../../components/ui/Badge'
import type { BackupStatus } from '../api/types'

/**
 * Whether the backups are actually happening.
 *
 * On the page an administrator already opens because of how backups fail:
 * silently. The timer stops firing, credentials expire, a bucket policy
 * changes - and nothing anywhere says so until the day somebody needs a
 * restore.
 *
 * Three states, deliberately distinguished:
 *
 * - **unknown** - no status file. A fresh instance, not a fault.
 * - **on the instance only** - backups succeed, on the same disk as the
 *   database. A warning, not a pass.
 * - **off-instance** - the only one that is actually a backup.
 */
export function BackupHealth({ backup }: { backup: BackupStatus }) {
  if (!backup.known) {
    return <Badge tone="neutral">Backups: {backup.reason ?? 'unknown'}</Badge>
  }

  const age =
    backup.age_hours === null || backup.age_hours === undefined
      ? 'unknown age'
      : backup.age_hours < 1
        ? 'just now'
        : backup.age_hours < 48
          ? `${Math.round(backup.age_hours)}h ago`
          : `${Math.round(backup.age_hours / 24)}d ago`

  if (!backup.ok) return <Badge tone="danger">Last backup FAILED — {age}</Badge>
  if (backup.stale) return <Badge tone="danger">Backup overdue — last succeeded {age}</Badge>

  return (
    <>
      <Badge tone={backup.offsite ? 'success' : 'warning'}>
        Backup: {age}
        {backup.offsite ? '' : ', on this instance only'}
      </Badge>
      {backup.local_copies ? <Badge tone="neutral">{backup.local_copies} local snapshots</Badge> : null}
    </>
  )
}

/** The one-line explanation that goes with "on this instance only". */
export function BackupNote({ backup }: { backup: BackupStatus }) {
  if (!backup.known || backup.offsite) return null
  return (
    <p className="mt-3 flex items-start gap-2 text-meta text-ink-subtle">
      <HardDriveDownload size={14} className="mt-0.5 shrink-0" aria-hidden />
      <span>
        Snapshots are being written next to the database, so losing the instance loses both.
        See <code>docs/operations/BACKUPS.md</code> to send them to S3.
      </span>
    </p>
  )
}
