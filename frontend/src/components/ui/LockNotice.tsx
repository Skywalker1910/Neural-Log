import { Lock } from 'lucide-react'

import { LOCK_DAYS } from '../../lib/lock'
import { cn } from '../../lib/cn'

/** Shown wherever a past day is open for reading but no longer for editing. */
export function LockNotice({ what = 'This day', className }: { what?: string; className?: string }) {
  return (
    <div
      role="note"
      className={cn('flex items-start gap-3 rounded-lg border border-line bg-surface-card px-4 py-3', className)}
    >
      <Lock size={16} className="mt-0.5 shrink-0 text-ink-subtle" aria-hidden />
      <p className="text-meta text-ink-muted">
        <span className="font-medium text-ink">{what} is locked.</span>{' '}
        Entries can be changed for {LOCK_DAYS} days after their date, then they are kept as recorded so
        your scores, streaks and weekly reviews stay true to what happened.
      </p>
    </div>
  )
}
