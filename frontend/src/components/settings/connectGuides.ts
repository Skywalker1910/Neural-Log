import type { Connection } from '../../api/connections'

/**
 * The apps Neural Log can be connected to over MCP, and how to connect each.
 *
 * The steps are written from what each app documents, and menu names are
 * kept general where the exact label is not ours to promise: Claude's
 * Settings → Connectors is stable, ChatGPT's admin pages are renamed often,
 * so they are described rather than quoted.
 */

export type SupportedApp = 'Claude' | 'ChatGPT'

export interface GuideStep {
  title: string
  body: string
  /** Show the connector address with a Copy button under the body. */
  address?: boolean
  /** Prompts to try, shown as quotes. */
  examples?: string[]
}

export interface AppGuide {
  app: SupportedApp
  /** One line under the name while not connected. */
  pitch: string
  /** Who can set it up - shown under the pitch. */
  availability: string
  steps: GuideStep[]
}

export const GUIDES: AppGuide[] = [
  {
    app: 'Claude',
    pitch: 'Ask Claude about your days, and let it log for you.',
    availability: 'Any Claude plan. The Free plan allows one custom connector.',
    steps: [
      {
        title: 'Open Connectors in Claude',
        body: 'In Claude on the web or the desktop app, open Settings, then Connectors, and choose Add custom connector.',
      },
      {
        title: 'Name it and paste the address',
        body: 'Call it "Neural Log" and paste this address into the URL field.',
        address: true,
      },
      {
        title: 'Press Connect',
        body: 'Claude opens Neural Log in a new window so you can sign in. Nothing is shared until you allow it.',
      },
      {
        title: 'Sign in and allow',
        body: 'Sign in with your Neural Log account and press Allow. Untick logging first if you want Claude to read only. You can disconnect it here at any time.',
      },
      {
        title: 'Try it',
        body: 'Start a chat in Claude and ask about your log. Anything Claude logs appears here under Recent changes, with Undo.',
        examples: ['What did I log yesterday?', 'Log 500 ml of water for today.'],
      },
    ],
  },
  {
    app: 'ChatGPT',
    pitch: 'Bring your log into ChatGPT to read and log by chat.',
    availability: 'A ChatGPT Business, Enterprise or Edu workspace, set up by an admin on the web.',
    steps: [
      {
        title: 'Check your workspace',
        body: 'Custom MCP connectors are added by an admin of a ChatGPT Business, Enterprise or Edu workspace, on chatgpt.com. Individual Plus and Pro accounts cannot add one themselves.',
      },
      {
        title: 'Add a custom connector',
        body: 'In the workspace\u2019s apps or connectors settings, add a custom MCP server. Call it "Neural Log", paste this address, and choose OAuth for authentication.',
        address: true,
      },
      {
        title: 'Connect, sign in and allow',
        body: 'Connect it, and Neural Log opens. Sign in with your Neural Log account and press Allow. Untick logging first if you want ChatGPT to read only.',
      },
      {
        title: 'Use it in a chat',
        body: 'Turn on Neural Log for a chat and ask about your log. Anything ChatGPT logs appears here under Recent changes, with Undo.',
        examples: ['What did I log yesterday?', 'Log 500 ml of water for today.'],
      },
    ],
  },
]

export interface SortedConnections {
  /** Connections for each supported app, newest first as the server sends them. */
  byApp: Record<SupportedApp, Connection[]>
  /** Anything else: a program on your own computer, named by itself. */
  other: Connection[]
}

/** Split the server's connections into the two app cards and "Other connections". */
export function sortConnections(connections: Connection[]): SortedConnections {
  const byApp: Record<SupportedApp, Connection[]> = { Claude: [], ChatGPT: [] }
  const other: Connection[] = []
  for (const connection of connections) {
    if (connection.app === 'Claude' || connection.app === 'ChatGPT') byApp[connection.app].push(connection)
    else other.push(connection)
  }
  return { byApp, other }
}

/** The server's UTC "YYYY-MM-DD HH:MM:SS", read as UTC and shown relative to now. */
export function when(stamp: string | null, now: number = Date.now()): string {
  if (!stamp) return 'not yet'
  const moment = new Date(stamp.replace(' ', 'T') + 'Z')
  if (Number.isNaN(moment.getTime())) return stamp
  const minutes = Math.round((now - moment.getTime()) / 60000)
  if (minutes < 1) return 'just now'
  if (minutes < 60) return `${minutes} min ago`
  if (minutes < 60 * 24) return `${Math.round(minutes / 60)} h ago`
  return moment.toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
}
