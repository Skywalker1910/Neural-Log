import { Lock } from 'lucide-react'

import { LOCK_EXPLAINER } from '../../lib/lock'
import { cn } from '../../lib/cn'

/**
 * A small lock in the corner of a past day that can be read but no longer
 * changed. The explanation is in the tooltip and the accessible name, not in a
 * banner on every locked page.
 */
export function LockBadge({ what = 'This day', className }: { what?: string; className?: string }) {
  const label = `${what} is locked. ${LOCK_EXPLAINER}`
  return (
    <span
      role="img"
      aria-label={label}
      title={label}
      tabIndex={0}
      className={cn(
        'lock-badge inline-flex size-8 shrink-0 items-center justify-center rounded-full',
        'border border-line bg-surface-raised text-ink-muted',
        'outline-none focus-visible:ring-2 focus-visible:ring-brand',
        className,
      )}
    >
      <Lock size={14} aria-hidden />
    </span>
  )
}
