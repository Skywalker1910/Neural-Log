import { useEffect, useId, useLayoutEffect, useRef, useState } from 'react'
import { ArrowLeft, ArrowRight, ChevronDown, ChevronUp, CircleCheck, Hand, Sparkles, Undo2, X } from 'lucide-react'

import { Button } from '../ui/Button'
import { onAssistantClosed } from '../../lib/assistantBus'
import { cn } from '../../lib/cn'
import { onPractice } from '../../lib/practiceBus'
import { PULSE_SAMPLES, type TourStep } from './steps'
import './tour.css'

interface Rect { left: number; top: number; width: number; height: number }

interface TourOverlayProps {
  step: TourStep
  index: number
  total: number
  /** The current address, for a practice step that ends on arriving at a page. */
  pathname: string
  pulseAvailable: boolean
  onBack: () => void
  onNext: () => void
  onSkipTour: () => void
  /** Opens Pulse with the message typed in, not sent: Pulse's own Send sends it. */
  onPulseOpen: (draft: string) => void
  /** A practice step saw its thing happen. Called once. */
  onPracticeDone: () => void
}

/**
 * A practice step's progress. `compose` is the Pulse step before Send; every
 * other practice step starts at `waiting`. Plain steps never leave `waiting`.
 */
type Phase = 'compose' | 'waiting' | 'done'

/** How long to look for a step's element before showing the card centred. */
const SEARCH_MS = 1500
const PAD = 8
const GAP = 14
const EDGE = 12
/** Below this width the layout is the phone's: practice cards dock to the top. */
const PHONE = 640

function isVisible(element: Element): boolean {
  const rect = element.getBoundingClientRect()
  if (rect.width < 1 || rect.height < 1) return false
  return getComputedStyle(element).visibility !== 'hidden'
}

function findTarget(ids: string[]): HTMLElement | null {
  for (const id of ids) {
    for (const element of document.querySelectorAll<HTMLElement>(`[data-tour="${id}"]`)) {
      if (isVisible(element)) return element
    }
  }
  return null
}

/**
 * Something still open on top of the page that the step is not about: the
 * Pulse panel sliding out, a dialog not yet closed. The tour closes them before
 * every step; this waits out the moment until they are gone, so the spotlight
 * never lands on an element that is covered. A panel that holds the target, or
 * is the target, is the step's own and does not count.
 */
function coveredBy(element: HTMLElement): boolean {
  for (const cover of document.querySelectorAll('.assistant-panel, [aria-modal="true"]')) {
    if (cover.closest('.tour-root')) continue
    if (cover.contains(element) || element.contains(cover)) continue
    if (isVisible(cover)) return true
  }
  return false
}

/**
 * Where the step's element is, followed every frame.
 *
 * Every frame, because the page moves under the tour: page transitions slide
 * in, cards reveal, the window resizes, the person scrolls. One
 * getBoundingClientRect a frame is cheap, and state only changes when the box
 * does. `ready` turns true once found, or once the search gives up.
 */
interface TargetState {
  key: string
  rect: Rect | null
  ready: boolean
  /** Where `[data-tour-keep-clear]` elements are: buttons a practice card must not hide. */
  keepClear: Rect[]
}

function boxOf(element: Element): Rect {
  const box = element.getBoundingClientRect()
  return { left: box.left, top: box.top, width: box.width, height: box.height }
}

function useTarget(ids: string[] | undefined): TargetState {
  const key = ids?.join(' ') ?? ''
  const [state, setState] = useState<TargetState>({ key, rect: null, ready: !key, keepClear: [] })
  // A new set of targets (the Pulse step after Send) starts a new search.
  if (state.key !== key) setState({ key, rect: null, ready: !key, keepClear: [] })

  useEffect(() => {
    if (!key) return
    const targets = key.split(' ')
    const started = performance.now()
    let element: HTMLElement | null = null
    let scrolled = false
    let last = ''
    let frame = 0

    const tick = () => {
      const searching = performance.now() - started <= SEARCH_MS
      if (!element || !element.isConnected || !isVisible(element)) element = findTarget(targets)
      // Wait for whatever the tidy-up is closing, but not for ever.
      const usable = element && !(searching && last === '' && coveredBy(element)) ? element : null
      if (usable) {
        let box = usable.getBoundingClientRect()
        if (!scrolled) {
          scrolled = true
          if (box.top < 64 || box.bottom > window.innerHeight - 24) {
            const tall = box.height > window.innerHeight - 160
            usable.scrollIntoView({ block: tall ? 'start' : 'center' })
            box = usable.getBoundingClientRect()
          }
        }
        const rect = { left: box.left, top: box.top, width: box.width, height: box.height }
        const keepClear = [...document.querySelectorAll('[data-tour-keep-clear]')].filter(isVisible).map(boxOf)
        const next = [rect, ...keepClear].flatMap((r) => [r.left, r.top, r.width, r.height]).map(Math.round).join()
        if (next !== last) {
          last = next
          setState({ key, rect, ready: true, keepClear })
        }
      } else if (last !== 'none' && (last !== '' || !searching)) {
        last = 'none'
        setState({ key, rect: null, ready: true, keepClear: [] })
      }
      frame = requestAnimationFrame(tick)
    }
    frame = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(frame)
  }, [key])

  return state.key === key ? state : { key, rect: null, ready: !key, keepClear: [] }
}

type Size = { width: number; height: number }

/** Below, above, right, left: the first side of the target the card fits on. */
function beside(target: Rect, card: Size) {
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
  return null
}

/** A plain step's card: beside the target, else docked low. */
function place(target: Rect, card: Size) {
  return beside(target, card) ?? {
    left: Math.min(Math.max(target.left + target.width / 2 - card.width / 2, EDGE), window.innerWidth - card.width - EDGE),
    top: window.innerHeight - card.height - EDGE,
  }
}

/**
 * A practice step's card: beside the target if it fits, else docked where it
 * covers the least of what the person is using - the top on a phone (the
 * buttons that finish a task sit low: Save day, Save and close, the composer),
 * and on a desktop the bottom corner away from the target. Never on top of a
 * `[data-tour-keep-clear]` element: Settings' Save and close, Pulse's composer.
 */
function placePractice(target: Rect, card: Size, keepClear: Rect[]) {
  const hides = (at: { left: number; top: number }) => keepClear.some((r) =>
    at.left < r.left + r.width && r.left < at.left + card.width && at.top < r.top + r.height && r.top < at.top + card.height)
  const found = beside(target, card)
  if (found && !hides(found)) return found
  const vw = window.innerWidth
  if (vw < PHONE) return { left: EDGE, top: EDGE }
  const rightHalf = target.left + target.width / 2 > vw / 2
  const low = { left: rightHalf ? EDGE : vw - card.width - EDGE, top: window.innerHeight - card.height - EDGE }
  return hides(low) ? { left: low.left, top: EDGE } : low
}

/**
 * The walkthrough's overlay: a card that explains a step, and either a
 * spotlight on the real element (a plain step) or a ring around it (a
 * practice step, where the page stays usable).
 *
 * Never a trap. Skip tour and Skip step are on every card, Escape ends the tour
 * from anywhere, and a step whose element is not on screen (the sidebar on a
 * phone, Pulse switched off) falls back to a centred card rather than waiting.
 * On a plain step the dim layer swallows clicks, so the page cannot change
 * under it; on a practice step nothing is held at all. There is no focus trap
 * and no scroll lock either way.
 */
export default function TourOverlay({
  step, index, total, pathname, pulseAvailable, onBack, onNext, onSkipTour, onPulseOpen, onPracticeDone,
}: TourOverlayProps) {
  const practice = step.practice
  const isPulse = step.kind === 'pulse'
  const [phase, setPhase] = useState<Phase>(isPulse ? 'compose' : 'waiting')
  const [startPath] = useState(pathname)
  const [message, setMessage] = useState(PULSE_SAMPLES[0])

  // Arriving at the step's page finishes a "go and look" practice. Set during
  // render (the documented way to derive state from props), and latched: going
  // back afterwards does not undo it.
  const until = practice?.until
  if (phase !== 'done' && until && 'path' in until && pathname !== startPath && pathname.startsWith(until.path)) {
    setPhase('done')
  }

  // A success handler somewhere in the app reports the thing was done.
  useEffect(() => {
    if (!until || !('signal' in until)) return
    return onPractice((signal) => {
      if (signal === until.signal) setPhase('done')
    })
  }, [until])

  // Pulse closed before its card was saved: back to the composer.
  useEffect(() => {
    if (!isPulse || phase !== 'waiting') return
    return onAssistantClosed(() => setPhase('compose'))
  }, [isPulse, phase])

  const reported = useRef(onPracticeDone)
  useEffect(() => { reported.current = onPracticeDone })
  useEffect(() => {
    if (practice && phase === 'done') reported.current()
  }, [practice, phase])

  const targets = isPulse && phase !== 'compose' ? ['pulse-panel'] : step.targets
  const { rect, ready, keepClear } = useTarget(targets)
  const cardRef = useRef<HTMLDivElement>(null)
  const [cardSize, setCardSize] = useState({ width: 360, height: 240 })
  const titleId = useId()
  const bodyId = useId()
  const isLast = index === total - 1
  const done = phase === 'done'
  // While the person works, the card can fold to one line, for a phone where
  // it has to sit over part of what they are using.
  const [folded, setFolded] = useState(false)
  const canCollapse = Boolean(practice) && phase === 'waiting'
  const collapsed = canCollapse && folded
  const Icon = practice && done ? CircleCheck : step.icon

  useLayoutEffect(() => {
    const card = cardRef.current
    if (!card) return
    const measure = () => setCardSize({ width: card.offsetWidth, height: card.offsetHeight })
    measure()
    const observer = new ResizeObserver(measure)
    observer.observe(card)
    return () => observer.disconnect()
    // Re-measured in the same frame when the content changes (done swaps the
    // text), so the card is never placed by its old height.
  }, [ready, phase, collapsed])

  // Focus the card's main button, but never pull focus off the page while the
  // person is busy doing the practice task: there is no main button then.
  useEffect(() => {
    if (ready) cardRef.current?.querySelector<HTMLElement>('[data-tour-primary]')?.focus({ preventScroll: true })
  }, [ready, phase])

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

  const position = rect ? (practice ? placePractice(rect, cardSize, keepClear) : place(rect, cardSize)) : null
  const pulseOff = isPulse && !pulseAvailable

  const title = practice && done ? practice.doneTitle : step.title
  const body = practice && done
    ? practice.doneBody
    : isPulse && phase === 'waiting' && practice?.waiting ? practice.waiting : step.body

  return (
    <div
      className={cn('tour-root fixed inset-0 z-[60]', practice && 'pointer-events-none')}
      data-testid="tour"
      data-phase={practice ? phase : undefined}
    >
      {/* A plain step's click shield: the page stays put while it is explained. */}
      {!practice && <div className={cn('absolute inset-0', !rect && 'bg-black/70')} aria-hidden />}

      {rect && (
        <div
          className={cn('pointer-events-none absolute rounded-lg', practice ? 'tour-ring' : 'tour-spotlight')}
          style={{
            left: rect.left - PAD,
            top: rect.top - PAD,
            width: rect.width + PAD * 2,
            height: rect.height + PAD * 2,
          }}
          aria-hidden
        />
      )}

      <p className="sr-only" aria-live="polite">{ready ? `Step ${index + 1} of ${total}: ${title}` : ''}</p>

      {ready && (
        <div
          ref={cardRef}
          role="dialog"
          aria-modal={practice ? 'false' : 'true'}
          aria-labelledby={titleId}
          aria-describedby={collapsed ? undefined : bodyId}
          className={cn(
            'tour-card pointer-events-auto absolute w-[min(400px,calc(100vw-24px))] rounded-xl border border-line-strong bg-surface-card shadow-2xl',
            practice ? 'p-4' : 'p-5',
            !position && 'left-1/2 top-1/2 -translate-x-1/2 -translate-y-1/2',
          )}
          style={position ? { left: position.left, top: position.top } : undefined}
        >
          <div className="flex items-center gap-2.5">
            <span className={cn(
              'flex size-8 shrink-0 items-center justify-center rounded-pill',
              practice && done ? 'bg-success/14 text-success' : 'bg-brand/14 text-brand',
            )}>
              <Icon size={16} aria-hidden />
            </span>
            {collapsed ? (
              <p id={titleId} className="min-w-0 flex-1 truncate text-label font-medium text-ink">{title}</p>
            ) : (
              <p className="tabular flex-1 text-meta text-ink-subtle">
                Step {index + 1} of {total}{practice && !done && phase !== 'compose' ? ' · your turn' : ''}
              </p>
            )}
            {canCollapse && (
              <button
                type="button"
                onClick={() => setFolded(!collapsed)}
                aria-expanded={!collapsed}
                aria-label={collapsed ? 'Show the instructions' : 'Hide the instructions'}
                title={collapsed ? 'Show the instructions' : 'Hide the instructions'}
                className="flex size-7 items-center justify-center rounded-pill text-ink-subtle transition-colors hover:bg-surface-raised hover:text-ink"
              >
                {collapsed ? <ChevronDown size={15} aria-hidden /> : <ChevronUp size={15} aria-hidden />}
              </button>
            )}
            {!collapsed && <a href="/privacy" target="_blank" rel="noopener" className="text-meta text-ink-subtle underline-offset-2 hover:text-ink hover:underline">
              Privacy
            </a>}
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

          {!collapsed && <>
          <h2 id={titleId} className="mt-3 text-section text-ink">{title}</h2>
          <p id={bodyId} className="mt-1.5 text-label font-normal leading-relaxed text-ink-muted">{body}</p>

          {practice && done && (
            <p className="mt-3 flex gap-2 rounded-md border border-line bg-surface-base px-3 py-2.5 text-meta text-ink-muted">
              <Undo2 size={14} className="mt-0.5 shrink-0 text-ink-subtle" aria-hidden />
              <span>{practice.undo}</span>
            </p>
          )}

          {practice && phase === 'waiting' && !(isPulse && pulseOff) && (
            <p role="status" className="mt-3 flex items-center gap-2 text-meta text-ink-subtle">
              <Hand size={14} className="shrink-0 text-brand" aria-hidden />
              Do it on the page. This card follows along.
            </p>
          )}

          {isPulse && phase === 'compose' && (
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

          {!practice && (
            <div className="mt-4 flex justify-center gap-1.5" aria-hidden>
              {Array.from({ length: total }, (_, dot) => (
                <span
                  key={dot}
                  className={cn('h-1.5 rounded-pill transition-all', dot === index ? 'w-4 bg-brand' : 'w-1.5 bg-surface-overlay')}
                />
              ))}
            </div>
          )}

          <div className="mt-4 flex flex-wrap items-center justify-between gap-2">
            <Button variant="ghost" size="sm" onClick={onSkipTour}>Skip tour</Button>
            <div className="flex flex-wrap items-center justify-end gap-1.5">
              {index > 0 && (
                <Button variant="ghost" size="sm" icon={ArrowLeft} onClick={onBack} aria-label="Back">Back</Button>
              )}
              {!(practice && done) && (
                <Button variant="secondary" size="sm" onClick={onNext}>Skip step</Button>
              )}
              {isPulse && phase === 'compose' ? (
                <Button
                  data-tour-primary
                  variant="primary"
                  size="sm"
                  icon={Sparkles}
                  iconPosition="end"
                  disabled={pulseOff || !message.trim()}
                  onClick={() => {
                    setPhase('waiting')
                    onPulseOpen(message.trim())
                  }}
                >
                  Open in Pulse
                </Button>
              ) : (!practice || done) && (
                <Button data-tour-primary variant="primary" size="sm" icon={ArrowRight} iconPosition="end" onClick={onNext}>
                  {isLast ? 'Finish' : 'Next'}
                </Button>
              )}
            </div>
          </div>
          </>}
        </div>
      )}
    </div>
  )
}
