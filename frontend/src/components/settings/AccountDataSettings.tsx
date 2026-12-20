import { useState, type FormEvent } from 'react'
import {
  Archive,
  Check,
  Download,
  FileJson,
  FileSpreadsheet,
  FileText,
  Globe,
  LifeBuoy,
  ShieldAlert,
  Trash2,
  UserCog,
} from 'lucide-react'

import { useDeleteAccount, useDownloadMyData } from '../../api/account'
import { ApiError } from '../../api/client'
import { useCurrentUser } from '../../api/queries'
import { Button } from '../ui/Button'
import { Card } from '../ui/Card'
import { Field, TextInput } from '../ui/Field'

const ARCHIVE_CONTENTS = [
  { icon: Globe, name: 'report.html', what: 'An interactive report you can search, styled like the app. Opens offline.' },
  { icon: FileText, name: 'report.pdf', what: 'A printable summary: overview, counts per area, and a guide to the files.' },
  { icon: FileJson, name: 'data.json', what: 'Every row of yours, grouped by table, for programs.' },
  { icon: FileSpreadsheet, name: 'csv/', what: 'One spreadsheet-ready file per table.' },
] as const

/** "2027-01-19 10:00:00" (UTC) as a local date people read. */
function longDate(stamp: string): string {
  const moment = new Date(stamp.replace(' ', 'T') + 'Z')
  if (Number.isNaN(moment.getTime())) return stamp.slice(0, 10)
  return moment.toLocaleDateString(undefined, { year: 'numeric', month: 'long', day: 'numeric' })
}

function errorText(error: unknown, fallback: string): string {
  return error instanceof ApiError ? error.message : fallback
}

/**
 * Your account and your data: take a full copy, or delete the account.
 *
 * Self-contained, no props: it reads the username itself and talks to
 * /api/account/*. Deleting is deliberately slow to reach - the password, the
 * username typed out, and a clear statement of the 30 days - and recommends
 * downloading first, because after the 30 days there is nothing to download.
 */
export function AccountDataSettings() {
  const user = useCurrentUser()
  const download = useDownloadMyData()
  const remove = useDeleteAccount()

  const [downloaded, setDownloaded] = useState<string | null>(null)
  const [deleting, setDeleting] = useState(false)
  const [password, setPassword] = useState('')
  const [confirm, setConfirm] = useState('')

  const username = user.data?.username ?? ''
  const confirmed = username !== '' && confirm.trim().toLowerCase() === username.toLowerCase()
  const canDelete = confirmed && password.length > 0 && !remove.isPending

  const takeCopy = () => {
    setDownloaded(null)
    download.mutate(undefined, { onSuccess: (name) => setDownloaded(name) })
  }

  const submitDelete = (event: FormEvent) => {
    event.preventDefault()
    if (!canDelete) return
    remove.mutate(
      { password, confirm: confirm.trim() },
      { onSuccess: (result) => { window.location.href = result.redirect } },
    )
  }

  const cancelDelete = () => {
    setDeleting(false)
    setPassword('')
    setConfirm('')
    remove.reset()
  }

  return (
    <Card title="Your account and data" subtitle="Take a copy, or leave" icon={UserCog} accent="brand">
      <div className="flex flex-col gap-6">
        {/* --- Download my data --- */}
        <section aria-labelledby="account-data-download" className="flex flex-col gap-3">
          <div className="flex items-start gap-3">
            <Archive size={18} className="mt-0.5 shrink-0 text-ink-muted" aria-hidden />
            <div className="min-w-0">
              <h3 id="account-data-download" className="text-label font-medium text-ink">Download my data</h3>
              <p className="mt-0.5 text-meta text-ink-subtle">
                Everything Neural Log stores about you, as one ZIP: check-ins, training, meals, sleep,
                learning, goals, habits, achievements, Pulse conversations and memories, your journal
                and connected apps. Passwords and app tokens are never included.
              </p>
            </div>
          </div>

          <ul className="grid gap-2 sm:grid-cols-2" aria-label="What the download contains">
            {ARCHIVE_CONTENTS.map(({ icon: Icon, name, what }) => (
              <li key={name} className="flex items-start gap-2.5 rounded-md border border-line bg-surface-base px-3 py-2.5">
                <Icon size={16} className="mt-0.5 shrink-0 text-ink-muted" aria-hidden />
                <span className="min-w-0">
                  <code className="block text-label text-ink">{name}</code>
                  <span className="block text-meta text-ink-subtle">{what}</span>
                </span>
              </li>
            ))}
          </ul>

          <div className="flex flex-wrap items-center gap-3">
            <Button variant="primary" icon={Download} loading={download.isPending} onClick={takeCopy}>
              {download.isPending ? 'Preparing…' : 'Download my data'}
            </Button>
            <p className="text-meta text-ink-subtle" role="status" aria-live="polite">
              {download.isError
                ? <span className="text-danger">{errorText(download.error, 'The download failed. Try again.')}</span>
                : downloaded
                  ? <span className="inline-flex items-center gap-1 text-success"><Check size={14} aria-hidden /> Saved {downloaded}</span>
                  : 'One download every few minutes.'}
            </p>
          </div>
        </section>

        {/* --- Delete my account --- */}
        <section
          aria-labelledby="account-data-delete"
          className="flex flex-col gap-3 rounded-md border border-danger/40 bg-danger/5 p-4"
        >
          <div className="flex items-start gap-3">
            <ShieldAlert size={18} className="mt-0.5 shrink-0 text-danger" aria-hidden />
            <div className="min-w-0">
              <h3 id="account-data-delete" className="text-label font-medium text-danger">Delete my account</h3>
              <p className="mt-0.5 text-meta text-ink-muted">
                You are signed out everywhere and Claude or ChatGPT are disconnected straight away.
                Your data is kept, untouched, for <strong className="text-ink">30 days</strong>: sign in
                during that time to restore the account or download your data. After 30 days the account
                and everything in it is permanently deleted and cannot be recovered.
              </p>
            </div>
          </div>

          {!deleting ? (
            <div>
              <Button variant="danger" icon={Trash2} onClick={() => setDeleting(true)}>
                Delete my account…
              </Button>
            </div>
          ) : (
            <form className="flex flex-col gap-3" onSubmit={submitDelete} aria-label="Confirm account deletion">
              <div className="flex items-start gap-2.5 rounded-md border border-line bg-surface-base px-3 py-2.5">
                <LifeBuoy size={16} className="mt-0.5 shrink-0 text-warning" aria-hidden />
                <p className="min-w-0 text-meta text-ink-muted">
                  <span className="text-ink">Download your data first.</span> It is the only copy you can
                  keep once the 30 days are up.{' '}
                  <button
                    type="button"
                    className="font-medium text-brand underline-offset-2 hover:underline disabled:opacity-50"
                    onClick={takeCopy}
                    disabled={download.isPending}
                  >
                    {download.isPending ? 'Preparing…' : downloaded ? 'Downloaded - again' : 'Download now'}
                  </button>
                </p>
              </div>

              <Field label="Your password">
                {(id) => (
                  <TextInput
                    id={id}
                    type="password"
                    autoComplete="current-password"
                    value={password}
                    onChange={(event) => setPassword(event.target.value)}
                  />
                )}
              </Field>
              <Field
                label={username ? `Type your username, ${username}, to confirm` : 'Type your username to confirm'}
              >
                {(id) => (
                  <TextInput
                    id={id}
                    autoComplete="off"
                    spellCheck={false}
                    value={confirm}
                    placeholder={username}
                    onChange={(event) => setConfirm(event.target.value)}
                  />
                )}
              </Field>

              {remove.isError && (
                <p className="text-meta text-danger" role="alert">
                  {errorText(remove.error, 'The account could not be deleted. Try again.')}
                </p>
              )}
              {remove.isSuccess && (
                <p className="text-meta text-ink-muted" role="status">
                  Scheduled for deletion on {longDate(remove.data.purge_after)}. Signing you out…
                </p>
              )}

              <div className="flex flex-wrap gap-2">
                <Button type="submit" variant="danger" icon={Trash2} loading={remove.isPending} disabled={!canDelete}>
                  Delete my account
                </Button>
                <Button variant="ghost" onClick={cancelDelete} disabled={remove.isPending}>
                  Cancel
                </Button>
              </div>
            </form>
          )}
        </section>
      </div>
    </Card>
  )
}
