import { Sparkles } from 'lucide-react'

import { cn } from '../../lib/cn'

/**
 * Marks a row that was entered or last changed through the assistant.
 *
 * Small on purpose: it answers "where did this come from" when someone looks,
 * and should not make an assistant-logged day look different from a typed one.
 */
export function ViaAssistant({ className }: { className?: string }) {
  return (
    <span
      title="Added by the assistant"
      className={cn('inline-flex shrink-0 items-center text-brand-hover', className)}
    >
      <Sparkles size={12} aria-hidden />
      <span className="sr-only">Added by the assistant</span>
    </span>
  )
}
