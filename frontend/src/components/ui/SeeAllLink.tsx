import { Link } from 'react-router'
import { ArrowRight } from 'lucide-react'

import type { HistoryKind } from '../../api/types'

/** The workspaces show a few recent entries; this opens the rest in History. */
export function SeeAllLink({ kind, label = 'See all' }: { kind: HistoryKind; label?: string }) {
  return (
    <Link
      to={`/history/${kind}`}
      className="inline-flex h-8 items-center gap-1.5 rounded-md px-2.5 text-meta text-ink-muted transition-colors hover:bg-surface-raised hover:text-ink"
    >
      {label} <ArrowRight size={14} aria-hidden />
    </Link>
  )
}

/** How many recent entries a workspace shows before "See all". */
export const RECENT_ROWS = 6
