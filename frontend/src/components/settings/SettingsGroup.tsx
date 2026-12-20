import type { ReactNode } from 'react'
import type { LucideIcon } from 'lucide-react'

import { cn } from '../../lib/cn'
import { accentText, type Accent } from '../../navigation'
import { RevealGroup } from '../ui/Reveal'

interface SettingsGroupProps {
  /** Anchor for the jump links at the top of Settings, e.g. "account". */
  id: string
  title: string
  description: string
  icon: LucideIcon
  accent?: Accent
  /**
   * Cards, each wrapped in its own <Reveal>. In a "wide" group they sit in a
   * two-column grid; otherwise they stack.
   */
  children: ReactNode
  /** Span the whole page, cards side by side on a desktop. */
  wide?: boolean
}

/**
 * One quadrant of Settings: a small heading, then its cards.
 *
 * A labelled region rather than a <section>: every Card is already a
 * <section>, and anything looking for "the section holding this heading"
 * should find the card, not the group around it. The group heading is an
 * <h2>, as are the card titles inside, so they read in order.
 */
export function SettingsGroup({
  id, title, description, icon: Icon, accent = 'brand', children, wide = false,
}: SettingsGroupProps) {
  const headingId = `settings-${id}-heading`
  return (
    <div id={`settings-${id}`} role="region" aria-labelledby={headingId} className="min-w-0 scroll-mt-6">
      <div className="mb-3 flex items-center gap-2.5 px-1">
        <Icon size={16} className={cn('shrink-0', accentText[accent])} aria-hidden />
        <div className="min-w-0">
          <h2 id={headingId} className="text-label font-semibold uppercase tracking-wide text-ink-muted">
            {title}
          </h2>
          <p className="text-meta text-ink-subtle">{description}</p>
        </div>
      </div>
      <RevealGroup className={wide ? 'grid items-start gap-4 lg:grid-cols-2 lg:gap-6' : 'flex flex-col gap-4'} step={0.05}>
        {children}
      </RevealGroup>
    </div>
  )
}
