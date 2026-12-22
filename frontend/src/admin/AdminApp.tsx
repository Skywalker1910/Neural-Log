import { useEffect } from 'react'
import { useQueryClient } from '@tanstack/react-query'

import { authState } from './api/client'
import {
  forgetAdminData, sessionKey, useAuthProblem, useSession, useSessionRefreshOnActivity,
} from './api/session'
import type { AdminSession, SignedInSession } from './api/types'
import { DeviceRequired, Loading, SignIn } from './components/AuthScreens'
import { Shell, ZoneHeader, ZoneTile } from './components/Shell'
import { StepUpDialog } from './components/StepUpDialog'
import { parseTime } from './lib/format'
import { useRoute, type ZoneId } from './lib/route'
import { ZONES, useZoneSummaries, zoneById } from './zones'
import { Access } from './zones/Access'
import { Content } from './zones/Content'
import { Devices } from './zones/Devices'
import { EmailConsole } from './zones/EmailConsole'
import { Overview } from './zones/Overview'
import { People } from './zones/People'
import { Pulse } from './zones/Pulse'
import { Security } from './zones/Security'
import { System } from './zones/System'

/**
 * The admin center: a gate, then the zones.
 *
 * What shows depends on two things - the session the server reports, and the
 * last refusal the client saw (see api/client.ts). A device refusal wins over
 * everything; a sign-out wins over a cached session.
 */

function deadline(session: SignedInSession): number | null {
  const times = [parseTime(session.idle_expires_at), parseTime(session.expires_at)]
    .filter((date): date is Date => date !== null)
    .map((date) => date.getTime())
  return times.length ? Math.min(...times) : null
}

/**
 * Sign out on screen when the session runs out. At the deadline the session is
 * read again first - activity elsewhere may have moved it - and only a server
 * that agrees it ended (or a deadline still in the past) signs out.
 */
function useExpiry(session: SignedInSession | null, refetch: () => Promise<{ data?: AdminSession }>) {
  const queryClient = useQueryClient()
  useEffect(() => {
    if (!session) return
    const at = deadline(session)
    if (at === null) return
    const end = () => {
      forgetAdminData(queryClient)
      queryClient.setQueryData<AdminSession>(sessionKey, { signed_in: false })
      authState.set('signed_out')
    }
    const timer = window.setTimeout(async () => {
      const fresh = (await refetch().catch(() => ({ data: undefined }))).data
      const freshDeadline = fresh?.signed_in ? deadline(fresh) : null
      if (!fresh?.signed_in || (freshDeadline !== null && freshDeadline <= Date.now())) end()
    }, Math.max(0, at - Date.now()) + 1000)
    return () => window.clearTimeout(timer)
  }, [session, refetch, queryClient])
}

function Home() {
  const summaries = useZoneSummaries()
  return (
    <>
      <div className="mb-5">
        <h1 className="text-heading text-ink">Admin center</h1>
        <p className="text-meta text-ink-subtle">Pick a zone to see and manage everything in it.</p>
      </div>
      <div className="grid auto-rows-fr gap-4 sm:grid-cols-2 lg:grid-cols-3" data-testid="zone-grid">
        {ZONES.map((zone) => <ZoneTile key={zone.id} zone={zone} lines={summaries[zone.id]} />)}
      </div>
    </>
  )
}

function ZoneBody({ zone, item }: { zone: ZoneId; item: string | null }) {
  switch (zone) {
    case 'overview': return <Overview />
    case 'people': return <People item={item} />
    case 'access': return <Access />
    case 'email': return <EmailConsole />
    case 'pulse': return <Pulse />
    case 'content': return <Content />
    case 'security': return <Security />
    case 'devices': return <Devices />
    case 'system': return <System />
  }
}

function Center({ session }: { session: SignedInSession }) {
  const route = useRoute()
  useEffect(() => {
    document.title = route.zone ? `${zoneById(route.zone).title} · Neural Log admin` : 'Neural Log admin'
  }, [route.zone])

  return (
    <Shell session={session} zone={route.zone}>
      {route.zone ? (
        <div data-zone-view={route.zone}>
          <ZoneHeader zone={zoneById(route.zone)} />
          <ZoneBody zone={route.zone} item={route.item} />
        </div>
      ) : (
        <Home />
      )}
    </Shell>
  )
}

export function AdminApp() {
  const problem = useAuthProblem()
  const session = useSession()
  useSessionRefreshOnActivity()
  const signedIn = session.data?.signed_in && problem !== 'signed_out' ? session.data : null
  useExpiry(signedIn, session.refetch)

  let screen
  if (problem === 'device_required') screen = <DeviceRequired />
  else if (signedIn) screen = <Center session={signedIn} />
  else if (session.isPending) screen = <Loading />
  else screen = <SignIn ended={problem === 'signed_out'} />

  return (
    <>
      {screen}
      <StepUpDialog />
    </>
  )
}
