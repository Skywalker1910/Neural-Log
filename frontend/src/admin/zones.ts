import {
  FileQuestion, Gauge, Inbox, Mail, MonitorSmartphone, Server, ShieldAlert, Sparkles, Users, type LucideIcon,
} from 'lucide-react'

import type { Accent } from '../navigation'
import { useOverview, useAiUsage, useCoreQuestions, useSignIns, useAdminSessions, useDevices, useSystem } from './api/queries'
import type { BackupStatus, DeviceCertificate } from './api/types'
import { bytes, plural } from './lib/format'
import type { ZoneId } from './lib/route'

/**
 * The admin center's zones: what each one holds, and the live summary its
 * tile shows on the home grid (docs/admin/ADMIN-CENTER.md, "Zones").
 */

export interface ZoneDef {
  id: ZoneId
  title: string
  description: string
  icon: LucideIcon
  accent: Accent
}

export const ZONES: ZoneDef[] = [
  { id: 'overview', title: 'Overview', icon: Gauge, accent: 'brand',
    description: 'Health, background jobs, and what needs attention' },
  { id: 'people', title: 'People', icon: Users, accent: 'lifestyle',
    description: 'Accounts: suspend, restore, reset, delete' },
  { id: 'access', title: 'Access', icon: Inbox, accent: 'goals',
    description: 'Account requests, invite codes, registration' },
  { id: 'email', title: 'Email', icon: Mail, accent: 'learning',
    description: 'Outbox, product news, the do-not-send list' },
  { id: 'pulse', title: 'Pulse', icon: Sparkles, accent: 'discipline',
    description: 'Spend, changes Pulse made, and traces' },
  { id: 'content', title: 'Content', icon: FileQuestion, accent: 'fitness',
    description: 'The shared daily survey questions' },
  { id: 'security', title: 'Security', icon: ShieldAlert, accent: 'brand',
    description: 'Audit log, sign-ins, connected apps, admin sessions' },
  { id: 'devices', title: 'Devices', icon: MonitorSmartphone, accent: 'learning',
    description: 'Enrolled devices, certificates, devices seen and refused' },
  { id: 'system', title: 'System', icon: Server, accent: 'recovery',
    description: 'Database, migrations, backups, configuration' },
]

export const zoneById = (id: ZoneId) => ZONES.find((zone) => zone.id === id)!

export interface SummaryLine {
  label: string
  value: string
  /** Dims a value that is a default, zero or simply fine. */
  muted?: boolean
  /** Draws the eye: something is wrong. */
  alert?: boolean
}

const LOADING = '…'

export function backupLine(backup: BackupStatus | undefined): SummaryLine {
  if (!backup) return { label: 'Backup', value: LOADING }
  if (!backup.known) return { label: 'Backup', value: 'Unknown', muted: true }
  if (!backup.ok) return { label: 'Backup', value: 'Last run failed', alert: true }
  if (backup.stale) return { label: 'Backup', value: 'Overdue', alert: true }
  const age = backup.age_hours == null ? '' : backup.age_hours < 48
    ? ` · ${Math.round(backup.age_hours)} h ago` : ` · ${Math.round(backup.age_hours / 24)} d ago`
  return { label: 'Backup', value: `${backup.offsite ? 'Off-instance' : 'On this instance only'}${age}`, alert: !backup.offsite }
}

/** This device's certificate: how long it has left. Unknown when Caddy did not pass it. */
export function certificateLine(certificate: DeviceCertificate | null | undefined): SummaryLine {
  if (certificate === undefined) return { label: 'Certificate', value: LOADING }
  if (certificate === null) return { label: 'Certificate', value: 'Not shown', muted: true }
  if (certificate.days_left < 0) return { label: 'Certificate', value: 'Expired', alert: true }
  return { label: 'Certificate', value: `${plural(certificate.days_left, 'day')} left`, alert: certificate.days_left < 30 }
}

/** How many things on the overview want a look. */
export function attentionCount(attention: { pending_requests: number; failed_email: number; purging_within_7_days: number; backup: BackupStatus } | undefined) {
  if (!attention) return 0
  const backup = backupLine(attention.backup)
  return (attention.pending_requests > 0 ? 1 : 0)
    + (attention.failed_email > 0 ? 1 : 0)
    + (attention.purging_within_7_days > 0 ? 1 : 0)
    + (backup.alert ? 1 : 0)
}

export function useZoneSummaries(): Record<ZoneId, SummaryLine[]> {
  const overview = useOverview().data
  const usage = useAiUsage(30).data
  const survey = useCoreQuestions().data
  const signIns = useSignIns().data
  const sessions = useAdminSessions().data
  const system = useSystem().data
  const devices = useDevices().data

  const commit = overview?.commit && overview.commit !== 'unknown' ? ` · ${overview.commit.slice(0, 7)}` : ''
  const attention = attentionCount(overview?.attention)
  const failedSignIns = signIns
    ? signIns.app_failures.reduce((sum, row) => sum + row.attempts, 0) + signIns.admin_failures.length
    : null
  const money = (value: number) => (value > 0 && value < 0.01 ? '<$0.01' : `$${value.toFixed(2)}`)

  return {
    overview: [
      { label: 'Running', value: overview ? `v${overview.version}${commit}` : LOADING },
      { label: 'Needs attention', value: overview ? (attention ? plural(attention, 'item') : 'Nothing') : LOADING,
        muted: attention === 0, alert: attention > 0 },
    ],
    people: [
      { label: 'Accounts', value: overview
        ? `${overview.accounts.total.toLocaleString()}${overview.accounts.synthetic ? ` · ${overview.accounts.synthetic} synthetic` : ''}`
        : LOADING },
      { label: 'Pending deletion', value: overview ? overview.accounts.pending_deletion.toLocaleString() : LOADING,
        muted: overview?.accounts.pending_deletion === 0 },
    ],
    access: [
      { label: 'Requests waiting', value: overview ? overview.attention.pending_requests.toLocaleString() : LOADING,
        muted: overview?.attention.pending_requests === 0, alert: (overview?.attention.pending_requests ?? 0) > 0 },
      { label: 'Registration', value: overview ? overview.registration_mode : LOADING },
    ],
    email: [
      { label: 'Failed', value: overview ? overview.attention.failed_email.toLocaleString() : LOADING,
        muted: overview?.attention.failed_email === 0, alert: (overview?.attention.failed_email ?? 0) > 0 },
      { label: 'Queued', value: overview ? overview.attention.queued_email.toLocaleString() : LOADING,
        muted: overview?.attention.queued_email === 0 },
    ],
    pulse: [
      { label: 'Spend, 30 days', value: usage ? `${money(usage.totals.estimated_cost_usd)} estimated` : LOADING },
      { label: 'Requests', value: usage ? usage.totals.calls.toLocaleString() : LOADING, muted: usage?.totals.calls === 0 },
    ],
    content: [
      { label: 'Core questions', value: survey ? survey.questions.length.toLocaleString() : LOADING },
      { label: 'Changes apply to', value: 'Everyone', muted: true },
    ],
    security: [
      { label: 'Failed sign-ins, 24 h', value: failedSignIns === null ? LOADING : failedSignIns.toLocaleString(),
        muted: failedSignIns === 0, alert: (failedSignIns ?? 0) > 0 },
      { label: 'Admin sessions', value: sessions ? `${sessions.sessions.length} active` : LOADING },
    ],
    devices: [
      { label: 'Enrolled', value: devices ? plural(devices.enrolled.filter((row) => row.fingerprint).length, 'device') : LOADING },
      certificateLine(devices?.this_device.certificate),
    ],
    system: [
      { label: 'Database', value: system ? `${bytes(system.database.size_bytes)} · ${system.database.integrity === 'ok' ? 'healthy' : system.database.integrity}` : LOADING,
        alert: system ? system.database.integrity !== 'ok' : false },
      { label: 'Migrations', value: system
        ? (system.migrations.pending.length ? `${system.migrations.pending.length} pending` : `${system.migrations.applied} applied`)
        : LOADING, alert: (system?.migrations.pending.length ?? 0) > 0 },
    ],
  }
}
