import { useEffect, useId, useLayoutEffect, useRef, useState } from 'react'
import { ArrowLeft, ArrowRight, Send, X } from 'lucide-react'

import { Button } from '../ui/Button'
import { cn } from '../../lib/cn'
import { PULSE_SAMPLES, type TourStep } from './steps'
import './tour.css'

interface Rect { left: number; top: number; width: number; height: number }

interface TourOverlayProps {
  step: TourStep
  index: number
  total: number
  pulseAvailable: boolean
  onBack: () => void
  onNext: () => void
  onSkipTour: () => void
  onPulseSend: (message: string) => void
}

/** How long to look for a step's element before showing the card centred. */
const SEARCH_MS = 1500
const PAD = 8
const GAP = 14
const EDGE = 12

function isVisible(element: HTMLElement): boolean {
  const rect = element.getBoundingClientRect()
  if (rect.width < 1 || rect.height < 1) return false
  return getComputedStyle(element).visibility !== 'hidden'
}

function findTarget(ids: string[] = []): HTMLElement | null {
  for (const id of ids) {
    for (const element of document.querySelectorAll<HTMLElement>(`[data-tour="${id}"]`)) {
      if (isVisible(element)) return element
    }
  }
  return null
}

/**
 * Where the step's element is, followed every frame.
 *
 * Every frame, because the page moves under the tour: page transitions slide
 * in, cards reveal, the window resizes, the person scrolls. One
 * getBoundingClientRect a frame is cheap, and state only changes when the box
 * does. `ready` turns true once found, or once the search gives up.
 */
function useTarget(step: TourStep): { rect: Rect | null; ready: boolean } {
  const [state, setState] = useState<{ rect: Rect | null; ready: boolean }>(
    { rect: null, ready: !step.targets?.length })

  useEffect(() => {
    if (!step.targets?.length) return
    const started = performance.now()
    let element: HTMLElement | null = null
    let scrolled = false
    let last = ''
    let frame = 0

    const tick = () => {
      if (!element || !element.isConnected || !isVisible(element)) element = findTarget(step.targets)
      if (element) {
        let box = element.getBoundingClientRect()
        if (!scrolled) {
          scrolled = true
          if (box.top < 64 || box.bottom > window.innerHeight - 24) {
            element.scrollIntoView({ block: 'center' })
            box = element.getBoundingClientRect()
          }
        }
        const rect = { left: box.left, top: box.top, width: box.width, height: box.height }
        const key = [rect.left, rect.top, rect.width, rect.height].map(Math.round).join()
        if (key !== last) {
          last = key
          setState({ rect, ready: true })
        }
      } else if (last !== 'none' && (last !== '' || performance.now() - started > SEARCH_MS)) {
        last = 'none'
        setState({ rect: null, ready: true })
      }
      frame = requestAnimationFrame(tick)
    }
    frame = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(frame)
  }, [step])

  return state
}

/** Below, above, right, left - the first side the card fits on - else docked low. */
function place(target: Rect, card: { width: number; height: number }) {
  const vw = window.innerWidth
  const vh = window.innerHeight
  const clampX = (x: number) => Math.min(Math.max(x, EDGE), vw - card.width - EDGE)
  const clampY = (y: number) => Math.min(Math.max(y, EDGE), vh - card.height - EDGE)
  const midX = target.left + target.width / 2 - card.width / 2
  const midY = target.top + target.height / 2 - card.height / 2

  const below = target.top + target.height + PAD + GAP
  if (below + card.height <= vh - EDGE) return { left: clampX(midX), top: below }
  const above = target.top - PAD - GAP - card.height
  if (above >= EDGE) return { left: clampX(midX), top: above }
  const right = target.left + target.width + PAD + GAP
  if (right + card.width <= vw - EDGE) return { left: right, top: clampY(midY) }
  const left = target.left - PAD - GAP - card.width
  if (left >= EDGE) return { left, top: clampY(midY) }
  return { left: clampX(midX), top: vh - card.height - EDGE }
}

/**
 * The walkthrough's overlay: a dimmed page, a spotlight on the real element,
 * and a card that explains it.
 *
 * Never a trap. Skip tour and Skip step are on every card, Escape ends the tour
 * from anywhere, and a step whose element is not on screen (the sidebar on a
 * phone, Pulse switched off) falls back to a centred card rather than waiting.
 * The dim layer swallows clicks, so the page cannot change under a step, but
 * nothing else is held: there is no focus trap and no scroll lock.
 */
export default function TourOverlay({
  step, index, total, pulseAvailable, onBack, onNext, onSkipTour, onPulseSend,
}: TourOverlayProps) {
  const { rect, ready } = useTarget(step)
  const cardRef = useRef<HTMLDivElement>(null)
  const [cardSize, setCardSize] = useState({ width: 360, height: 240 })
  const [message, setMessage] = useState(PULSE_SAMPLES[0])
  const titleId = useId()
  const bodyId = useId()
  const isPulse = step.kind === 'pulse'
  const isLast = index === total - 1
  const Icon = step.icon

  useLayoutEffect(() => {
    const card = cardRef.current
    if (!card) return
    const measure = () => setCardSize({ width: card.offsetWidth, height: card.offsetHeight })
    measure()
    const observer = new ResizeObserver(measure)
    observer.observe(card)
    return () => observer.disconnect()
  }, [ready])

  useEffect(() => {
    if (ready) cardRef.current?.querySelector<HTMLElement>('[data-tour-primary]')?.focus({ preventScroll: true })
  }, [ready])

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault()
        onSkipTour()
      }
    }
    document.addEventListener('keydown', onKeyDown)
    return () => document.removeEventListener('keydown', onKeyDown)
  }, [onSkipTour])

  const position = rect ? place(rect, cardSize) : null
  const pulseOff = isPulse && !pulseAvailable

  return (
    <div className="tour-root fixed inset-0 z-[60]" data-testid="tour">
      {/* The click shield: the page stays put while a step points at it. */}
      <div className={cn('absolute inset-0', !rect && 'bg-black/70')} aria-hidden />

      {rect && (
        <div
          className="tour-spotlight pointer-events-none absolute rounded-lg"
          style={{
            left: rect.left - PAD,
            top: rect.top - PAD,
            width: rect.width + PAD * 2,
            height: rect.height + PAD * 2,
          }}
          aria-hidden
        />
      )}

      <p className="sr-only" aria-live="polite">{ready ? `Step ${index + 1} of ${total}: ${step.title}` : ''}</p>

      {ready && (
        <div
          ref={cardRef}
          role="dialog"
          aria-modal="true"
          aria-labelledby={titleId}
          aria-describedby={bodyId}
          className={cn(
            'tour-card absolute w-[min(400px,calc(100vw-24px))] rounded-xl border border-line-strong bg-surface-card p-5 shadow-2xl',
            !position && 'left-1/2 top-1/2 -translate-x-1/2 -translate-y-1/2',
          )}
          style={position ? { left: position.left, top: position.top } : undefined}
        >
          <div className="flex items-center gap-2.5">
            <span className="flex size-8 shrink-0 items-center justify-center rounded-pill bg-brand/14 text-brand">
              <Icon size={16} aria-hidden />
            </span>
            <p className="tabular flex-1 text-meta text-ink-subtle">Step {index + 1} of {total}</p>
            <a href="/privacy" target="_blank" rel="noopener" className="text-meta text-ink-subtle underline-offset-2 hover:text-ink hover:underline">
              Privacy
            </a>
            <button
              type="button"
              onClick={onSkipTour}
              aria-label="Close tour"
              title="Close tour (Esc)"
              className="flex size-7 items-center justify-center rounded-pill text-ink-subtle transition-colors hover:bg-surface-raised hover:text-ink"
            >
              <X size={15} aria-hidden />
            </button>
          </div>

          <h2 id={titleId} className="mt-3 text-section text-ink">{step.title}</h2>
          <p id={bodyId} className="mt-1.5 text-label font-normal leading-relaxed text-ink-muted">{step.body}</p>

          {isPulse && (
            <div className="mt-4">
              {pulseOff ? (
                <p className="rounded-md border border-line bg-surface-base px-3 py-2.5 text-meta text-ink-muted">
                  Pulse is not switched on for this Neural Log yet, so there is nothing to send. Skip this step for now.
                </p>
              ) : (
                <>
                  <label htmlFor={`${titleId}-message`} className="text-meta font-medium text-ink-muted">Message to Pulse</label>
                  <textarea
                    id={`${titleId}-message`}
                    value={message}
                    onChange={(event) => setMessage(event.target.value)}
                    rows={2}
                    maxLength={300}
                    className="mt-1.5 w-full resize-none rounded-md border border-line bg-surface-base px-3 py-2 text-label text-ink outline-none transition-colors focus:border-brand"
                  />
                  <div className="mt-2 flex flex-wrap gap-1.5" aria-label="Other examples">
                    {PULSE_SAMPLES.map((sample) => (
                      <button
                        key={sample}
                        type="button"
                        onClick={() => setMessage(sample)}
                        aria-pressed={message === sample}
                        className={cn(
                          'rounded-pill border px-2.5 py-1 text-meta transition-colors',
                          message === sample ? 'border-brand/50 bg-brand/10 text-ink' : 'border-line text-ink-muted hover:border-line-strong hover:text-ink',
                        )}
                      >
                        {sample}
                      </button>
                    ))}
                  </div>
                </>
              )}
            </div>
          )}

          <div className="mt-4 flex justify-center gap-1.5" aria-hidden>
            {Array.from({ length: total }, (_, dot) => (
              <span
                key={dot}
                className={cn('h-1.5 rounded-pill transition-all', dot === index ? 'w-4 bg-brand' : 'w-1.5 bg-surface-overlay')}
              />
            ))}
          </div>

          <div className="mt-4 flex flex-wrap items-center justify-between gap-2">
            <Button variant="ghost" size="sm" onClick={onSkipTour}>Skip tour</Button>
            <div className="flex flex-wrap items-center justify-end gap-1.5">
              {index > 0 && (
                <Button variant="ghost" size="sm" icon={ArrowLeft} onClick={onBack} aria-label="Back">Back</Button>
              )}
              <Button variant="secondary" size="sm" onClick={onNext}>Skip step</Button>
              {isPulse ? (
                <Button
                  data-tour-primary
                  variant="primary"
                  size="sm"
                  icon={Send}
                  iconPosition="end"
                  disabled={pulseOff || !message.trim()}
                  onClick={() => onPulseSend(message.trim())}
                >
                  Send to Pulse
                </Button>
              ) : (
                <Button data-tour-primary variant="primary" size="sm" icon={ArrowRight} iconPosition="end" onClick={onNext}>
                  {isLast ? 'Finish' : 'Next'}
                </Button>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
