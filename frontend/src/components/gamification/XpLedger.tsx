import { useEffect, useRef, useState } from 'react'
import { LoaderCircle, X } from 'lucide-react'

import { useXpLedgerPages } from '../../api/queries'
import type { XpEntry } from '../../api/types'
import { todayISO } from '../../lib/date'
import { Badge } from '../ui/Badge'
import { Modal } from '../ui/Modal'

/** One award: when, why, whether it was capped or only claimed, and how much. */
export function LedgerRow({ entry }: { entry: XpEntry }) {
  return (
    <div className="flex min-w-0 items-center gap-3 border-b border-line py-2 last:border-0">
      <span className="tabular w-20 shrink-0 text-meta text-ink-subtle">{entry.date}</span>
      <span className="min-w-0 flex-1">
        <span className="block truncate text-meta text-ink">{entry.reason}</span>
        {entry.capped_from != null && (
          <span className="block text-caption text-warning">
            capped — would have been {entry.capped_from}
          </span>
        )}
      </span>
      {entry.evidence === 'claimed' && (
        <Badge tone="neutral" className="shrink-0 whitespace-nowrap">claimed</Badge>
      )}
      <span className="tabular w-12 shrink-0 text-right text-label text-ink">
        +{entry.xp}
      </span>
    </div>
  )
}

/**
 * The whole ledger in a locked window. It opens on the latest ten, reads the
 * next page from the server only as the reader nears the bottom, and can be
 * narrowed to a range of dates. Nothing loads until it is opened.
 */
export function XpLedgerDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  const [from, setFrom] = useState('')
  const [to, setTo] = useState('')
  const pages = useXpLedgerPages({ from, to }, open)
  const sentinel = useRef<HTMLDivElement>(null)
  const { hasNextPage, isFetchingNextPage, fetchNextPage } = pages
  const entries = pages.data?.pages.flatMap((page) => page.entries) ?? []
  const today = todayISO()

  useEffect(() => {
    const end = sentinel.current
    if (!open || !end || !hasNextPage) return
    const observer = new IntersectionObserver(([seen]) => {
      if (seen.isIntersecting && !isFetchingNextPage) void fetchNextPage()
    })
    observer.observe(end)
    return () => observer.disconnect()
  }, [open, hasNextPage, isFetchingNextPage, fetchNextPage, entries.length])

  return (
    <Modal open={open} onClose={onClose} title="XP ledger" description="Every award, and why" size="lg">
      <div className="sticky -top-4 z-10 -mx-5 -mt-4 mb-2 flex flex-wrap items-end gap-3 border-b border-line bg-surface-card px-5 py-3">
        <label className="flex min-w-0 flex-1 flex-col gap-1 text-caption text-ink-muted">
          From
          <input type="date" aria-label="From date" value={from} max={to || today}
                 onChange={(event) => setFrom(event.target.value)}
                 className="rounded-md border border-line bg-surface-base px-2 py-1.5 text-meta text-ink" />
        </label>
        <label className="flex min-w-0 flex-1 flex-col gap-1 text-caption text-ink-muted">
          To
          <input type="date" aria-label="To date" value={to} min={from || undefined} max={today}
                 onChange={(event) => setTo(event.target.value)}
                 className="rounded-md border border-line bg-surface-base px-2 py-1.5 text-meta text-ink" />
        </label>
        {(from || to) && (
          <button type="button" onClick={() => { setFrom(''); setTo('') }}
                  className="inline-flex h-9 items-center gap-1 rounded-md px-2 text-meta text-ink-muted hover:text-ink">
            <X size={14} aria-hidden /> Clear
          </button>
        )}
      </div>

      {pages.isPending ? (
        <p className="flex items-center gap-2 py-6 text-meta text-ink-subtle" role="status">
          <LoaderCircle size={14} className="animate-spin" aria-hidden /> Opening your ledger…
        </p>
      ) : pages.isError ? (
        <p role="alert" className="py-6 text-meta text-danger">{pages.error.message}</p>
      ) : entries.length === 0 ? (
        <p className="py-6 text-meta text-ink-subtle" role="status">
          {from || to ? 'No XP between these dates.' : 'Nothing earned yet.'}
        </p>
      ) : (
        <div className="flex flex-col" aria-label="XP entries">
          {entries.map((entry) => <LedgerRow key={entry.id} entry={entry} />)}
        </div>
      )}

      <div ref={sentinel} className="h-px" aria-hidden />
      {isFetchingNextPage && (
        <p className="flex items-center justify-center gap-2 py-3 text-meta text-ink-subtle" role="status">
          <LoaderCircle size={14} className="animate-spin" aria-hidden /> Loading more…
        </p>
      )}
      {!hasNextPage && entries.length > 0 && (
        <p className="py-3 text-center text-caption text-ink-subtle">
          {from || to ? 'That is everything in these dates.' : 'That is the start of your ledger.'}
        </p>
      )}
    </Modal>
  )
}
