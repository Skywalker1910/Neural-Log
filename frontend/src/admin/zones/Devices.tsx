import type { ReactNode } from 'react'
import { BadgeCheck, Ban, FileBadge, History, MonitorSmartphone, Terminal } from 'lucide-react'

import { Badge } from '../../components/ui/Badge'
import { Card } from '../../components/ui/Card'
import { DataTable } from '../../components/ui/DataTable'
import { QueryBoundary } from '../../components/ui/QueryBoundary'
import { SkeletonGrid } from '../../components/ui/Skeleton'
import { useDevices } from '../api/queries'
import type { DeviceCertificate, DevicesReport, EnrolledDevice, SeenDevice } from '../api/types'
import { dateLabel, plural, when } from '../lib/format'

/**
 * Devices: which device each admin is enrolled to, what this device's
 * certificate says, every device that has had a session, and sign-ins refused
 * for the wrong device.
 *
 * Read-only on purpose. Enrolling or moving a device is admin.cli over SSH: if
 * this page could do it, a stolen session could add a device of its own.
 */

/** A SHA-256 as two lines of eight groups of four, so two can be compared by eye. */
function Fingerprint({ value }: { value: string | null }) {
  if (!value) return <span className="text-ink-subtle">None</span>
  const groups = value.match(/.{1,4}/g) ?? [value]
  return (
    <code className="flex flex-col font-mono text-meta leading-relaxed text-ink-muted" title={value}>
      <span className="whitespace-nowrap">{groups.slice(0, 8).join(' ')}</span>
      {groups.length > 8 && <span className="whitespace-nowrap">{groups.slice(8).join(' ')}</span>}
    </code>
  )
}

function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="text-meta text-ink-subtle">{label}</dt>
      <dd className="mt-1 min-w-0 text-label text-ink">{children}</dd>
    </div>
  )
}

function CertificateFacts({ certificate }: { certificate: DeviceCertificate }) {
  const expiry = certificate.days_left < 0
    ? <Badge tone="danger">Expired</Badge>
    : <Badge tone={certificate.days_left < 30 ? 'warning' : 'success'}>{plural(certificate.days_left, 'day')} left</Badge>
  return (
    <dl className="grid gap-x-6 gap-y-4 sm:grid-cols-2">
      <Fact label="Issued to">{certificate.subject}</Fact>
      <Fact label="Issued by">{certificate.issuer}</Fact>
      <Fact label="Valid from">{dateLabel(certificate.not_before)}</Fact>
      <Fact label="Valid until"><span className="inline-flex flex-wrap items-center gap-2">{dateLabel(certificate.not_after)} {expiry}</span></Fact>
      <Fact label="Key">{certificate.key}{certificate.signature ? ` · signed with ${certificate.signature.toUpperCase()}` : ''}</Fact>
      <Fact label="Serial"><code className="break-all font-mono text-meta text-ink-muted">{certificate.serial}</code></Fact>
    </dl>
  )
}

function ThisDevice({ data }: { data: DevicesReport }) {
  const device = data.this_device
  return (
    <Card title="This device" subtitle={device.label ?? 'The device you are using now'} icon={MonitorSmartphone} accent="learning"
          action={device.enrolled
            ? <Badge tone="success">Enrolled</Badge>
            : <Badge tone={data.device_check ? 'danger' : 'neutral'}>{data.device_check ? 'Not enrolled' : 'Device check off'}</Badge>}>
      <div className="flex flex-col gap-4">
        <div>
          <p className="text-meta text-ink-subtle">Certificate fingerprint (SHA-256)</p>
          <div className="mt-1"><Fingerprint value={device.fingerprint} /></div>
        </div>
        {device.certificate ? (
          <CertificateFacts certificate={device.certificate} />
        ) : (
          <p className="text-label text-ink-subtle">
            {device.fingerprint
              ? 'The certificate itself was not passed along, so only its fingerprint is shown.'
              : 'No certificate came with this request. That happens only with the device check off, as in local development.'}
          </p>
        )}
        <p className="text-meta text-ink-subtle">
          The private key stays on the device: on Windows it is held by the TPM and cannot be exported. The server
          only ever sees the certificate.
        </p>
      </div>
    </Card>
  )
}

function Enrolled({ rows }: { rows: EnrolledDevice[] }) {
  return (
    <Card title="Enrolled devices" subtitle="The one device each admin can sign in from" icon={BadgeCheck} accent="learning" bodyClassName="px-3 py-2 sm:px-4">
      <ul className="flex flex-col divide-y divide-line" aria-label="Enrolled devices">
        {rows.map((row) => (
          <li key={row.admin} className="flex flex-col gap-2 px-2 py-3">
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-label font-semibold text-ink">{row.label ?? 'Unnamed device'}</span>
              <span className="text-meta text-ink-subtle">for {row.admin}</span>
              {row.you && <Badge tone="brand">You</Badge>}
              {row.disabled && <Badge tone="danger">Admin disabled</Badge>}
              {!row.fingerprint && <Badge tone="warning">No device</Badge>}
            </div>
            <Fingerprint value={row.fingerprint} />
            <dl className="grid grid-cols-2 gap-x-6 gap-y-2 sm:grid-cols-3">
              <Fact label="Enrolled">{row.enrolled_at ? when(row.enrolled_at) : 'Not recorded'}</Fact>
              <Fact label="Last sign-in">{row.last_login_at ? when(row.last_login_at) : 'Never'}</Fact>
              <Fact label="Active sessions">{row.active_sessions.toLocaleString()}</Fact>
            </dl>
          </li>
        ))}
      </ul>
    </Card>
  )
}

function Seen({ rows }: { rows: SeenDevice[] }) {
  return (
    <Card title="Devices seen" subtitle="Every device that has had an admin session, latest first" icon={History} accent="learning" bodyClassName="px-3 py-2 sm:px-4">
      <DataTable<SeenDevice>
        caption="Devices seen"
        rowKey={(row) => row.fingerprint}
        rows={rows}
        isHighlighted={(row) => row.current}
        empty={<p className="px-2 py-4 text-label text-ink-subtle">No sessions yet.</p>}
        columns={[
          { key: 'device', header: 'Device', render: (row) => (
            <span className="inline-flex flex-wrap items-center gap-2">
              <span className="text-ink">{row.label ?? 'Unknown'}</span>
              <code className="font-mono text-meta text-ink-subtle">…{row.fingerprint_tail}</code>
              {row.current && <Badge tone="brand">This device</Badge>}
              {row.enrolled_for ? <Badge tone="success">Enrolled</Badge> : <Badge tone="neutral">No longer enrolled</Badge>}
            </span>
          ) },
          { key: 'last', header: 'Last seen', render: (row) => <span className="tabular text-meta">{when(row.last_seen)}</span> },
          { key: 'first', header: 'First seen', hideBelow: 'md', render: (row) => <span className="tabular text-meta">{when(row.first_seen)}</span> },
          { key: 'sessions', header: 'Sessions', align: 'right', hideBelow: 'sm', render: (row) => <span className="tabular">{row.sessions}</span> },
          { key: 'ip', header: 'Last address', hideBelow: 'md', render: (row) => (
            <span className="block max-w-56 truncate text-meta text-ink-muted" title={row.last_user_agent ?? undefined}>{row.last_ip ?? '—'}</span>
          ) },
        ]}
      />
    </Card>
  )
}

function Refused({ refused }: { refused: DevicesReport['refused'] }) {
  return (
    <Card title="Refused for the wrong device" subtitle={`${plural(refused.last_30_days, 'sign-in')} in the last 30 days`} icon={Ban} accent="brand" bodyClassName="px-3 py-2 sm:px-4">
      <p className="px-2 pb-2 text-meta text-ink-subtle">
        A right password from a certificate that is not that admin's enrolled device. A request with no certificate
        at all never gets this far: the connection is refused before any page loads.
      </p>
      <DataTable<DevicesReport['refused']['recent'][number]>
        caption="Sign-ins refused for the wrong device"
        rowKey={(row) => `${row.at}-${row.ip}-${row.username}`}
        rows={refused.recent}
        empty={<p className="px-2 py-4 text-label text-ink-subtle">None. Good.</p>}
        columns={[
          { key: 'when', header: 'When', render: (row) => <span className="tabular text-meta">{when(row.at)}</span> },
          { key: 'who', header: 'Username tried', render: (row) => row.username ?? '—' },
          { key: 'ip', header: 'Address', hideBelow: 'sm', render: (row) => <span className="text-meta text-ink-muted">{row.ip ?? '—'}</span> },
        ]}
      />
    </Card>
  )
}

function Changing() {
  return (
    <Card title="Adding or moving a device" subtitle="Only over SSH, never from this page" icon={Terminal} accent="recovery">
      <div className="flex flex-col gap-3 text-label text-ink-muted">
        <p>
          Make a certificate on the new device with <code>scripts/admin_device_cert.py</code>, then enroll its
          fingerprint on the server. Enrolling ends every session on the old device.
        </p>
        <pre className="overflow-x-auto rounded-lg border border-line bg-surface-raised p-3 font-mono text-meta text-ink">
          {'sudo docker compose exec admin python -m admin.cli enroll-device \\\n  --username <admin> --device <fingerprint> --label "<name>"'}
        </pre>
        <p className="inline-flex items-start gap-2 text-meta text-ink-subtle">
          <FileBadge size={14} className="mt-0.5 shrink-0" aria-hidden />
          A device certificate lasts two years. Before it runs out, make a new one with the same CA and enroll it the same way.
        </p>
      </div>
    </Card>
  )
}

export function Devices() {
  const query = useDevices()
  return (
    <QueryBoundary query={query} loading={<SkeletonGrid />}>
      {(data) => (
        <div className="flex flex-col gap-4" data-testid="devices-zone">
          <div className="grid items-start gap-4 lg:grid-cols-2">
            <ThisDevice data={data} />
            <Enrolled rows={data.enrolled} />
          </div>
          <Seen rows={data.seen} />
          <div className="grid items-start gap-4 lg:grid-cols-2">
            <Refused refused={data.refused} />
            <Changing />
          </div>
        </div>
      )}
    </QueryBoundary>
  )
}
