import { createContext, useContext, useEffect, useLayoutEffect, useRef } from 'react'

/*
  How a Settings zone saves.

  A zone's detail view holds several editors (targets, units, time zone...).
  Each edits a draft and registers it here: whether it has unsaved changes, and
  how to save them. The zone's "Save and close" saves every dirty draft at once;
  closing without saving asks before throwing them away.

  One-off actions - changing a password, disconnecting an app, downloading or
  deleting your data - are not drafts. They happen when you press them.
*/

export interface ZoneDraftRegistry {
  set: (id: string, dirty: boolean, save: () => Promise<unknown>) => void
  remove: (id: string) => void
}

export const ZoneDraftContext = createContext<ZoneDraftRegistry | null>(null)

/**
 * Register an editor's draft with the zone around it.
 *
 * `save` may change on every render; the latest one is used. Returns whether
 * the editor is inside a zone at all, so it can offer its own Save button when
 * it is not.
 */
export function useZoneDraft(id: string, dirty: boolean, save: () => Promise<unknown>): boolean {
  const registry = useContext(ZoneDraftContext)
  const latest = useRef(save)

  useLayoutEffect(() => {
    latest.current = save
  })

  // A layout effect, so the zone knows about a change before the next paint:
  // a quick Escape straight after an edit still asks before discarding it.
  useLayoutEffect(() => {
    registry?.set(id, dirty, () => latest.current())
  }, [registry, id, dirty])

  useEffect(() => () => registry?.remove(id), [registry, id])

  return registry !== null
}
