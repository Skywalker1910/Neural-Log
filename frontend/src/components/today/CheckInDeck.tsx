import { useCallback, useEffect, useMemo, useState } from 'react'
import { AnimatePresence, m, useMotionValue, useTransform, type PanInfo } from 'motion/react'
import { ArrowLeft, ArrowRight, Check, CornerUpLeft, List, SkipForward, X } from 'lucide-react'

import type { ChecklistItem } from '../../api/types'
import { cn } from '../../lib/cn'
import { useMediaQuery } from '../../lib/useMediaQuery'
import { usePrefersReducedMotion } from '../../lib/usePrefersReducedMotion'
import { EASE, spring } from '../../lib/motion'
import { iconForItem } from '../../lib/itemIcons'
import { AnimatedNumber } from '../ui/AnimatedNumber'
import { Button } from '../ui/Button'
import { Card } from '../ui/Card'
import { ItemIcon } from '../ui/ItemIcon'
import { ProgressRing } from '../ui/ProgressRing'

/*
  One question at a time.

  The list asked ten questions at once, which is a form; a deck asks one, which
  is a conversation. Answering moves on by itself. Swiping (or dragging, with a
  mouse) a card to the left skips it, to the right goes back a card - the
  gesture people already know from every card stack on a phone. The buttons
  under the card and the keyboard do the same things, because a gesture can be
  the fast path but must never be the only one.
*/

/** How far, or how fast, a card has to travel before letting go counts. */
const SWIPE_DISTANCE = 110
const SWIPE_VELOCITY = 500
/** Long enough to see the choice land before the next card arrives. */
const ADVANCE_DELAY_MS = 220

interface CheckInDeckProps {
  items: ChecklistItem[]
  answers: Record<string, string>
  onAnswer: (name: string, value: string) => void
  completion: number
  answered: number
  scorable: number
  logged: boolean
  saving: boolean
  onSave: () => void
  onShowList: () => void
}

function optionsFor(item: ChecklistItem): string[] {
  if (item.type === 'yes-no') return ['No', 'Yes']
  if (item.type === 'rating') return ['1', '2', '3', '4', '5']
  if (item.type === 'time') return item.options ?? []
  return []
}

export function CheckInDeck(props: CheckInDeckProps) {
  const { items, answers, onAnswer } = props
  const reducedMotion = usePrefersReducedMotion()
  const coarse = useMediaQuery('(pointer: coarse)')

  // Start at the first unanswered question, or the summary when the day is
  // already complete - reopening a finished day should not make you re-swipe it.
  const [index, setIndex] = useState(() => {
    const first = items.findIndex((item) => !answers[item.name])
    return first === -1 ? items.length : first
  })
  const [direction, setDirection] = useState(1)
  const [skipped, setSkipped] = useState<string[]>([])

  const atSummary = index >= items.length
  const item = atSummary ? undefined : items[index]

  const go = useCallback((next: number) => {
    setDirection(next >= index ? 1 : -1)
    setIndex(Math.max(0, Math.min(items.length, next)))
  }, [index, items.length])

  const skip = useCallback(() => {
    if (!item) return
    if (!answers[item.name]) setSkipped((s) => (s.includes(item.name) ? s : [...s, item.name]))
    go(index + 1)
  }, [answers, go, index, item])

  const back = useCallback(() => go(index - 1), [go, index])

  const answer = useCallback((value: string) => {
    if (!item) return
    onAnswer(item.name, value)
    setSkipped((s) => s.filter((name) => name !== item.name))
    // Text is typed, so it waits for Next; a tap is a whole answer. Only if the
    // card is still showing when the delay ends: a swipe in the meantime has
    // already moved on, and advancing again would skip a question unseen.
    if (item.type !== 'text') {
      const from = index
      window.setTimeout(() => {
        setDirection(1)
        setIndex((current) => (current === from ? Math.min(items.length, from + 1) : current))
      }, ADVANCE_DELAY_MS)
    }
  }, [index, item, items.length, onAnswer])

  // Keyboard: arrows move, Y/N answer yes-no, digits pick an option.
  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      const target = event.target as HTMLElement | null
      if (target && (target.tagName === 'INPUT' || target.tagName === 'TEXTAREA' || target.isContentEditable)) return
      if (event.metaKey || event.ctrlKey || event.altKey) return
      if (event.key === 'ArrowRight') { event.preventDefault(); skip(); return }
      if (event.key === 'ArrowLeft') { event.preventDefault(); back(); return }
      if (!item) return
      const options = optionsFor(item)
      if (item.type === 'yes-no' && /^[yn]$/i.test(event.key)) answer(event.key.toLowerCase() === 'y' ? 'Yes' : 'No')
      const digit = Number(event.key)
      if (item.type !== 'yes-no' && digit >= 1 && digit <= options.length) answer(options[digit - 1])
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [answer, back, item, skip])

  const pending = useMemo(
    () => skipped.filter((name) => !answers[name]).map((name) => items.findIndex((i) => i.name === name)).filter((i) => i >= 0),
    [answers, items, skipped],
  )

  return (
    <div className="mx-auto flex w-full max-w-xl flex-col gap-4">
      <DeckProgress items={items} answers={answers} index={index} onJump={go} />

      <div className="relative min-h-[22rem]" aria-live="polite">
        <AnimatePresence mode="popLayout" initial={false} custom={direction}>
          {item ? (
            <QuestionCard
              key={item.id}
              item={item}
              position={`${index + 1} of ${items.length}`}
              answer={answers[item.name]}
              onAnswer={answer}
              onNext={() => go(index + 1)}
              onSwipe={(dir) => (dir === 'left' ? skip() : back())}
              direction={direction}
              reducedMotion={reducedMotion}
            />
          ) : (
            <SummaryCard
              key="summary"
              {...props}
              pending={pending.map((i) => items[i])}
              onJump={(name) => go(items.findIndex((i) => i.name === name))}
              direction={direction}
              reducedMotion={reducedMotion}
            />
          )}
        </AnimatePresence>
      </div>

      {!atSummary && (
        <div className="flex items-center justify-between gap-2">
          <Button size="sm" variant="ghost" icon={ArrowLeft} onClick={back} disabled={index === 0}>
            Back
          </Button>
          <p className="hidden text-meta text-ink-subtle sm:block">
            {coarse ? 'Swipe left to skip' : 'Drag left to skip · ← → keys work too'}
          </p>
          <Button size="sm" variant="ghost" icon={SkipForward} iconPosition="end" onClick={skip}>
            Skip
          </Button>
        </div>
      )}
      {!atSummary && (
        <p className="text-center text-meta text-ink-subtle sm:hidden">Swipe left to skip, right to go back</p>
      )}
    </div>
  )
}

function DeckProgress({ items, answers, index, onJump }: {
  items: ChecklistItem[]; answers: Record<string, string>; index: number; onJump: (i: number) => void
}) {
  return (
    <div className="flex gap-1" role="tablist" aria-label="Questions">
      {items.map((item, i) => (
        <button
          key={item.id}
          type="button"
          role="tab"
          aria-selected={i === index}
          aria-label={`${item.name}${answers[item.name] ? ', answered' : ''}`}
          onClick={() => onJump(i)}
          className={cn(
            'h-1.5 flex-1 rounded-full transition-colors',
            i === index ? 'bg-ink' : answers[item.name] ? 'bg-success/70' : 'bg-surface-raised hover:bg-line-strong',
          )}
        />
      ))}
    </div>
  )
}

const cardVariants = {
  enter: (dir: number) => ({ x: dir * 80, opacity: 0, scale: 0.98 }),
  center: { x: 0, opacity: 1, scale: 1 },
  // Exits are a quick ease, not the spring: a card that has been answered should
  // get out of the way, and a soft spring left it lingering for most of a second.
  exit: (dir: number) => ({ x: dir * -160, opacity: 0, scale: 0.98, transition: { duration: 0.2, ease: EASE } }),
}

function QuestionCard({ item, position, answer, onAnswer, onNext, onSwipe, direction, reducedMotion }: {
  item: ChecklistItem
  position: string
  answer: string | undefined
  onAnswer: (value: string) => void
  onNext: () => void
  onSwipe: (dir: 'left' | 'right') => void
  direction: number
  reducedMotion: boolean
}) {
  const x = useMotionValue(0)
  const rotate = useTransform(x, [-240, 240], [-6, 6])
  const skipHint = useTransform(x, [-SWIPE_DISTANCE, -20], [1, 0])
  const backHint = useTransform(x, [20, SWIPE_DISTANCE], [0, 1])
  const options = optionsFor(item)

  function onDragEnd(_: unknown, info: PanInfo) {
    if (info.offset.x < -SWIPE_DISTANCE || info.velocity.x < -SWIPE_VELOCITY) onSwipe('left')
    else if (info.offset.x > SWIPE_DISTANCE || info.velocity.x > SWIPE_VELOCITY) onSwipe('right')
  }

  return (
    <m.div
      custom={direction}
      variants={reducedMotion ? undefined : cardVariants}
      initial="enter"
      animate="center"
      exit="exit"
      transition={spring.soft}
      drag="x"
      dragSnapToOrigin
      dragElastic={0.6}
      onDragEnd={onDragEnd}
      style={{ x, rotate: reducedMotion ? 0 : rotate }}
      className="relative cursor-grab touch-pan-y select-none active:cursor-grabbing"
    >
      <Card bodyClassName="flex flex-col items-center gap-6 px-6 py-8 text-center">
        <m.span style={{ opacity: skipHint }} className="pointer-events-none absolute left-4 top-4 rounded-full border border-line-strong px-2.5 py-1 text-caption uppercase text-ink-muted">
          Skip
        </m.span>
        <m.span style={{ opacity: backHint }} className="pointer-events-none absolute right-4 top-4 rounded-full border border-line-strong px-2.5 py-1 text-caption uppercase text-ink-muted">
          Back
        </m.span>

        <p className="text-meta text-ink-subtle">{position}</p>
        <ItemIcon name={iconForItem(item.icon, item.name)} size={64} />
        <h2 className="text-section font-semibold text-ink text-balance">{item.name}</h2>

        {item.type === 'text' ? (
          <div className="flex w-full max-w-sm flex-col gap-3" onPointerDown={(e) => e.stopPropagation()}>
            <input
              type="text"
              value={answer ?? ''}
              onChange={(event) => onAnswer(event.target.value)}
              onKeyDown={(event) => { if (event.key === 'Enter') onNext() }}
              placeholder="Your answer"
              aria-label={item.name}
              className="w-full rounded-md border border-line bg-surface-base px-3 py-2.5 text-label text-ink outline-none transition-colors focus:border-brand"
            />
            <Button variant="primary" icon={ArrowRight} iconPosition="end" onClick={onNext}>Next</Button>
          </div>
        ) : (
          <div className={cn('grid w-full gap-2', item.type === 'yes-no' ? 'max-w-sm grid-cols-2' : item.type === 'rating' ? 'max-w-sm grid-cols-5' : 'max-w-md grid-cols-1 sm:grid-cols-2')}>
            {options.map((option) => {
              const selected = answer === option
              const positive = item.type === 'yes-no' && option === 'Yes'
              return (
                <m.button
                  key={option}
                  type="button"
                  onClick={() => onAnswer(option)}
                  whileTap={{ scale: 0.95 }}
                  transition={spring.snappy}
                  aria-pressed={selected}
                  className={cn(
                    'flex min-h-12 items-center justify-center gap-2 rounded-lg border px-4 py-3 text-label font-medium transition-colors',
                    selected
                      ? positive ? 'border-success bg-success/15 text-success' : 'border-brand bg-brand/15 text-ink'
                      : 'border-line bg-surface-base text-ink-muted hover:border-line-strong hover:text-ink',
                  )}
                >
                  {item.type === 'yes-no' && (option === 'Yes' ? <Check size={16} aria-hidden /> : <X size={16} aria-hidden />)}
                  {option}
                </m.button>
              )
            })}
          </div>
        )}
      </Card>
    </m.div>
  )
}

function SummaryCard({ completion, answered, scorable, logged, saving, onSave, onShowList, pending, onJump, direction, reducedMotion }:
  CheckInDeckProps & { pending: ChecklistItem[]; onJump: (name: string) => void; direction: number; reducedMotion: boolean }) {
  return (
    <m.div
      custom={direction}
      variants={reducedMotion ? undefined : cardVariants}
      initial="enter"
      animate="center"
      exit="exit"
      transition={spring.soft}
    >
      <Card bodyClassName="flex flex-col items-center gap-5 px-6 py-8 text-center">
        <ProgressRing
          value={completion}
          size={112}
          accent="lifestyle"
          ariaLabel={`${completion}% complete`}
          label={<AnimatedNumber value={completion} suffix="%" className="tabular text-section font-bold text-lifestyle" />}
        />
        <div>
          <h2 className="text-section font-semibold text-ink">
            {answered === scorable ? 'All answered' : `${answered} of ${scorable} answered`}
          </h2>
          <p className="text-meta text-ink-muted">
            {logged ? 'Saving again corrects this day.' : 'Save to log the day and update your streak.'}
          </p>
        </div>

        {pending.length > 0 && (
          <div className="flex w-full flex-col items-center gap-2">
            <p className="text-meta text-ink-subtle">Skipped — tap to answer</p>
            <div className="flex flex-wrap justify-center gap-2">
              {pending.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => onJump(item.name)}
                  className="inline-flex items-center gap-1.5 rounded-full border border-line px-3 py-1.5 text-meta text-ink-muted transition-colors hover:border-line-strong hover:text-ink"
                >
                  <CornerUpLeft size={13} aria-hidden /> {item.name}
                </button>
              ))}
            </div>
          </div>
        )}

        <div className="flex flex-wrap justify-center gap-2">
          <Button variant="primary" onClick={onSave} loading={saving} disabled={answered === 0}>
            {logged ? 'Update day' : 'Save day'}
          </Button>
          <Button variant="secondary" icon={List} onClick={onShowList}>Review as list</Button>
        </div>
      </Card>
    </m.div>
  )
}
