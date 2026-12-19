import { useState } from 'react'
import { Check, Copy, PlugZap, Undo2, Unplug } from 'lucide-react'

import { useConnections, useDisconnect, useUndoAppChange, type Connection } from '../../api/connections'
import { Button } from '../ui/Button'
import { Card } from '../ui/Card'
import { ConfirmationDialog } from '../ui/ConfirmationDialog'

/** The server's UTC "YYYY-MM-DD HH:MM:SS", read as UTC and shown in local time. */
function when(stamp: string | null): string {
  if (!stamp) return 'not yet'
  const moment = new Date(stamp.replace(' ', 'T') + 'Z')
  if (Number.isNaN(moment.getTime())) return stamp
  const minutes = Math.round((Date.now() - moment.getTime()) / 60000)
  if (minutes < 1) return 'just now'
  if (minutes < 60) return `${minutes} min ago`
  if (minutes < 60 * 24) return `${Math.round(minutes / 60)} h ago`
  return moment.toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
}

/**
 * Claude and ChatGPT, connected to this account over MCP.
 *
 * Connecting happens in the app, not here: you paste the address, and the app
 * sends you through Neural Log's own sign-in and an Allow page. This section is
 * the other half - what is connected, what it can do, what it changed lately,
 * and the button that cuts it off.
 */
export function ConnectedApps() {
  const query = useConnections()
  const disconnect = useDisconnect()
  const undo = useUndoAppChange()
  const [copied, setCopied] = useState(false)
  const [confirming, setConfirming] = useState<Connection | null>(null)

  const data = query.data
  const url = data?.mcp_url ?? `${window.location.origin}/mcp`

  const copy = () => {
    void navigator.clipboard.writeText(url).then(() => {
      setCopied(true)
      window.setTimeout(() => setCopied(false), 1500)
    })
  }

  return (
    <Card
      title="Connected apps"
      subtitle="Use Neural Log from Claude or ChatGPT"
      icon={PlugZap}
      accent="brand"
    >
      <div className="flex flex-col gap-4">
        <div>
          <p className="text-label text-ink">Add Neural Log as a connector</p>
          <p className="mt-1 text-meta text-ink-subtle">
            In Claude, open Settings, then Connectors, then Add custom connector. In ChatGPT,
            a workspace admin adds it as a custom MCP server. Paste this address, then sign in
            here and choose what it may do.
          </p>
          <div className="mt-2 flex items-center gap-2">
            <code
              className="min-w-0 flex-1 truncate rounded-md border border-line bg-surface-base px-3 py-2 text-label text-ink"
              data-testid="mcp-url"
            >
              {url}
            </code>
            <Button size="sm" icon={copied ? Check : Copy} onClick={copy} aria-label="Copy the connector address">
              {copied ? 'Copied' : 'Copy'}
            </Button>
          </div>
        </div>

        <div>
          <p className="text-label text-ink">Connected</p>
          {query.isPending ? (
            <p className="mt-1 text-meta text-ink-subtle">Loading…</p>
          ) : query.isError ? (
            <p className="mt-1 text-meta text-danger">Could not load your connections.</p>
          ) : data && data.connections.length > 0 ? (
            <ul className="mt-2 flex flex-col divide-y divide-line rounded-md border border-line" aria-label="Connected apps">
              {data.connections.map((connection) => (
                <li key={connection.id} className="flex items-center gap-3 px-3 py-2.5">
                  <span className="min-w-0 flex-1">
                    <span className="block text-label text-ink">{connection.app}</span>
                    <span className="block text-meta text-ink-subtle">
                      {connection.can_write ? 'Reads and logs' : 'Reads only'} · connected {when(connection.connected_at)} ·
                      last used {when(connection.last_used_at)}
                    </span>
                  </span>
                  <Button
                    size="sm"
                    variant="danger"
                    icon={Unplug}
                    onClick={() => setConfirming(connection)}
                    aria-label={`Disconnect ${connection.app}`}
                  >
                    Disconnect
                  </Button>
                </li>
              ))}
            </ul>
          ) : (
            <p className="mt-1 text-meta text-ink-subtle">No apps connected.</p>
          )}
          <p className="mt-2 text-meta text-ink-subtle">
            Changing your password disconnects every app.
          </p>
        </div>

        {data && data.recent_changes.length > 0 && (
          <div>
            <p className="text-label text-ink">Recent changes from apps</p>
            <ul className="mt-2 flex flex-col gap-1.5" aria-label="Recent changes from apps">
              {data.recent_changes.map((change) => (
                <li key={change.id} className="flex items-center gap-3 text-label">
                  <span className="min-w-0 flex-1">
                    <span className={change.status === 'undone' ? 'text-ink-subtle line-through' : 'text-ink'}>
                      {change.summary ?? change.type}
                    </span>
                    <span className="text-meta text-ink-subtle"> · via {change.via} · {when(change.created_at)}</span>
                  </span>
                  {change.undoable && (
                    <Button
                      size="sm"
                      variant="ghost"
                      icon={Undo2}
                      loading={undo.isPending && undo.variables === change.id}
                      onClick={() => undo.mutate(change.id)}
                      aria-label={`Undo ${change.summary ?? change.type}`}
                    >
                      Undo
                    </Button>
                  )}
                </li>
              ))}
            </ul>
            {undo.isError && (
              <p className="mt-2 text-meta text-danger">
                {undo.error instanceof Error ? undo.error.message : 'Could not undo that.'}
              </p>
            )}
          </div>
        )}
      </div>

      <ConfirmationDialog
        open={confirming !== null}
        title={`Disconnect ${confirming?.app ?? 'this app'}?`}
        description="It stops being able to read or log for you straight away. You can connect it again from the app."
        confirmLabel="Disconnect"
        destructive
        busy={disconnect.isPending}
        onConfirm={() => {
          if (confirming) {
            disconnect.mutate(confirming.id, { onSettled: () => setConfirming(null) })
          }
        }}
        onCancel={() => setConfirming(null)}
      />
    </Card>
  )
}
