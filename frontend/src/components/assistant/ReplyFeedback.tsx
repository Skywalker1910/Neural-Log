import { useState } from 'react'
import { ThumbsDown, ThumbsUp } from 'lucide-react'

import { rateReply } from '../../api/assistant'
import { cn } from '../../lib/cn'

/**
 * Thumbs up or down under one of Pulse's replies.
 *
 * Stored against the turn's trace, next to the model and route it ran on - so
 * the Admin traces view can answer "are the cheap-model turns worse?" with
 * something better than a guess. Quiet on purpose: two small icons that are
 * easy to ignore, because rating every reply is not the job.
 *
 * Optimistic: the icon fills at once and goes back if the request fails.
 * Pressing the active one again takes the vote back.
 */
export function ReplyFeedback({ traceId }: { traceId: number }) {
  const [value, setValue] = useState<1 | -1 | 0>(0)
  const [saving, setSaving] = useState(false)

  async function vote(next: 1 | -1) {
    const previous = value
    const sent = previous === next ? 0 : next
    setValue(sent)
    setSaving(true)
    try {
      await rateReply(traceId, sent)
    } catch {
      setValue(previous)
    } finally {
      setSaving(false)
    }
  }

  const button = (direction: 1 | -1) => {
    const Icon = direction === 1 ? ThumbsUp : ThumbsDown
    const active = value === direction
    const label = direction === 1 ? 'Good reply' : 'Bad reply'
    return (
      <button
        type="button"
        onClick={() => void vote(direction)}
        disabled={saving}
        aria-pressed={active}
        aria-label={label}
        title={label}
        className={cn(
          'flex size-6 items-center justify-center rounded-full transition-colors duration-200 ease-apple',
          'disabled:opacity-60',
          active ? 'text-ink' : 'text-ink-subtle hover:text-ink-muted',
        )}
      >
        <Icon size={13} aria-hidden fill={active ? 'currentColor' : 'none'} />
      </button>
    )
  }

  return (
    <div className="assistant-feedback ml-9 flex items-center gap-0.5" role="group" aria-label="Rate this reply">
      {button(1)}
      {button(-1)}
    </div>
  )
}
