import { useState } from 'react'
import { BookOpen, Eye, PencilLine, PlugZap, Undo2, Unplug } from 'lucide-react'
import { useQueryClient } from '@tanstack/react-query'

import {
  connectionKeys, useConnections, useDisconnect, useUndoAppChange, type Connection,
} from '../../api/connections'
import { Badge } from '../ui/Badge'
import { Button } from '../ui/Button'
import { Card } from '../ui/Card'
import { ConfirmationDialog } from '../ui/ConfirmationDialog'
import { AppMark } from './AppMark'
import { ConnectAppGuide } from './ConnectAppGuide'
import { ConnectorAddress } from './ConnectorAddress'
import { GUIDES, sortConnections, when, type AppGuide } from './connectGuides'

/** What a connection may do, and when it was made and last used. */
function ConnectionMeta({ connection }: { connection: Connection }) {
  const Scope = connection.can_write ? PencilLine : Eye
  return (
    <span className="block min-w-0">
      <span className="flex items-center gap-1.5 text-label text-ink">
        <Scope size={14} className="shrink-0 text-ink-muted" aria-hidden />
        {connection.can_write ? 'Reads and logs' : 'Reads only'}
      </span>
      <span className="block text-meta text-ink-subtle">
        Connected {when(connection.connected_at)} · last used {when(connection.last_used_at)}
      </span>
    </span>
  )
}

/**
 * One app's card: its mark and a Connect button that opens the setup guide
 * while it is not connected; what it may do and Disconnect once it is.
 */
function AppCard({
  guide, connections, loading, onConnect, onDisconnect,
}: {
  guide: AppGuide
  connections: Connection[]
  loading: boolean
  onConnect: () => void
  onDisconnect: (connection: Connection) => void
}) {
  const connected = connections.length > 0

  return (
    <li
      className="flex min-w-0 flex-col gap-4 rounded-lg border border-line bg-surface-base p-4"
      aria-label={guide.app}
      data-state={connected ? 'connected' : 'not-connected'}
    >
      <div className="flex items-center gap-3">
        <AppMark app={guide.app} size="lg" />
        <div className="min-w-0 flex-1">
          <p className="truncate text-label font-semibold text-ink">{guide.app}</p>
          {loading ? (
            <p className="text-meta text-ink-subtle">Checking…</p>
          ) : connected ? (
            <Badge tone="success">
              <span className="size-1.5 rounded-full bg-success" aria-hidden /> Connected
            </Badge>
          ) : (
            <Badge tone="neutral">Not connected</Badge>
          )}
        </div>
      </div>

      {connected ? (
        <ul className="flex flex-1 flex-col gap-3" aria-label={`${guide.app} connections`}>
          {connections.map((connection, index) => (
            <li key={connection.id} className="flex flex-wrap items-center justify-between gap-x-3 gap-y-2">
              <ConnectionMeta connection={connection} />
              {/* One sign-in: Disconnect sits in the footer. Several: one each. */}
              {connections.length > 1 && (
                <Button
                  size="sm"
                  variant="danger"
                  icon={Unplug}
                  onClick={() => onDisconnect(connection)}
                  aria-label={index === 0 ? `Disconnect ${guide.app}` : `Disconnect ${guide.app} (${index + 1})`}
                >
                  Disconnect
                </Button>
              )}
            </li>
          ))}
        </ul>
      ) : (
        <div className="flex flex-1 flex-col gap-1">
          <p className="text-label text-ink-muted">{guide.pitch}</p>
          <p className="text-meta text-ink-subtle">{guide.availability}</p>
        </div>
      )}

      {connected ? (
        <div className="flex flex-wrap items-center gap-2">
          {connections.length === 1 && (
            <Button size="sm" variant="danger" icon={Unplug} onClick={() => onDisconnect(connections[0])}
                    aria-label={`Disconnect ${guide.app}`}>
              Disconnect
            </Button>
          )}
          <Button size="sm" variant="ghost" icon={BookOpen} onClick={onConnect}
                  aria-label={`How to connect ${guide.app}`}>
            Setup guide
          </Button>
        </div>
      ) : (
        <Button variant="primary" size="sm" icon={PlugZap} onClick={onConnect} disabled={loading}
                aria-label={`Connect ${guide.app}`}>
          Connect
        </Button>
      )}
    </li>
  )
}

/**
 * Claude and ChatGPT, connected to this account over MCP.
 *
 * Connecting happens in the app, not here: you paste the address, and the app
 * sends you through Neural Log's own sign-in and an Allow page. So "Connect"
 * opens a guide to doing that, and this card is the other half - what is
 * connected, what it can do, what it changed lately, and the button that cuts
 * it off.
 */
export function ConnectedApps() {
  const query = useConnections()
  const disconnect = useDisconnect()
  const undo = useUndoAppChange()
  const queryClient = useQueryClient()
  const [confirming, setConfirming] = useState<Connection | null>(null)
  const [guide, setGuide] = useState<AppGuide | null>(null)

  const data = query.data
  const url = data?.mcp_url ?? `${window.location.origin}/mcp`
  const { byApp, other } = sortConnections(data?.connections ?? [])

  return (
    <Card
      title="Connected apps"
      subtitle="Use Neural Log from Claude or ChatGPT"
      icon={PlugZap}
      accent="brand"
    >
      <div className="flex flex-col gap-5">
        {query.isError && (
          <p className="text-meta text-danger">Could not load your connections. Try again in a moment.</p>
        )}

        <ul className="grid gap-3 sm:grid-cols-2" aria-label="Apps">
          {GUIDES.map((item) => (
            <AppCard
              key={item.app}
              guide={item}
              connections={byApp[item.app]}
              loading={query.isPending}
              onConnect={() => setGuide(item)}
              onDisconnect={setConfirming}
            />
          ))}
        </ul>

        {other.length > 0 && (
          <div>
            <p className="text-label text-ink">Other connections</p>
            <ul className="mt-2 flex flex-col divide-y divide-line rounded-md border border-line" aria-label="Other connections">
              {other.map((connection) => (
                <li key={connection.id} className="flex flex-wrap items-center gap-3 px-3 py-2.5">
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-label font-semibold text-ink">{connection.app}</span>
                    <ConnectionMeta connection={connection} />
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
          </div>
        )}

        <div>
          <p className="text-label text-ink">Connector address</p>
          <p className="mb-2 text-meta text-ink-subtle">
            The same address works for both apps. Changing your password disconnects every app.
          </p>
          <ConnectorAddress url={url} testId="mcp-url" />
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

      {guide && (
        <ConnectAppGuide
          key={guide.app}
          guide={guide}
          url={url}
          onClose={() => {
            setGuide(null)
            // They may have just finished connecting in the other window.
            void queryClient.invalidateQueries({ queryKey: connectionKeys.all })
          }}
        />
      )}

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
