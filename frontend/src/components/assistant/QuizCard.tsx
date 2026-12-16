import { useState } from 'react'
import { ArrowRight, Check, GraduationCap, X } from 'lucide-react'
import { m } from 'motion/react'

import type { AssistantInputCard } from '../../api/assistant'
import { Button } from '../ui/Button'
import { cn } from '../../lib/cn'

/**
 * A quiz answered on the card, one question at a time.
 *
 * Each tap is marked at once, with the explanation, because the point of a
 * self-quiz is the moment you find out - not a score at the end. When the last
 * question is answered the score goes back as a message, and the server
 * records it without a model turn.
 */
export function QuizCard({
  card,
  disabled,
  onFinish,
}: {
  card: AssistantInputCard
  disabled: boolean
  onFinish: (message: string) => void
}) {
  const questions = card.questions ?? []
  const [index, setIndex] = useState(0)
  const [picked, setPicked] = useState<number | null>(null)
  const [score, setScore] = useState(0)
  const [finished, setFinished] = useState(false)

  if (!questions.length) return null
  const question = questions[index]
  const last = index === questions.length - 1
  const answered = picked !== null
  const topic = card.title.replace(/^Quiz:\s*/, '')

  function choose(option: number) {
    if (answered || disabled || finished) return
    setPicked(option)
    if (option === question.answer) setScore((current) => current + 1)
  }

  function next() {
    if (!last) {
      setIndex((current) => current + 1)
      setPicked(null)
      return
    }
    setFinished(true)
    onFinish(`Quiz on ${topic}: ${score} of ${questions.length} [[quiz_done=${card.quiz_id} score=${score}]]`)
  }

  return (
    <m.section
      initial={{ opacity: 0, y: 10, scale: 0.98 }}
      animate={{ opacity: 1, y: 0, scale: 1 }}
      transition={{ type: 'spring', stiffness: 360, damping: 28 }}
      aria-label={card.title}
      className={cn(
        'assistant-input-card relative mr-auto w-[94%] overflow-hidden rounded-xl border border-learning/35',
        'bg-gradient-to-br from-learning/15 via-surface-card to-surface-raised p-3 shadow-raised',
        finished && 'opacity-70',
      )}
    >
      <div className="mb-2 flex items-start gap-2.5">
        <GraduationCap size={20} className="mt-0.5 shrink-0 text-learning" aria-hidden />
        <span className="min-w-0 flex-1">
          <span className="block text-caption uppercase tracking-[0.14em] text-ink-subtle">
            {card.eyebrow} · {index + 1} of {questions.length}
          </span>
          <h3 className="mt-0.5 text-section text-ink">{card.title}</h3>
        </span>
        <span className="shrink-0 text-meta tabular-nums text-ink-muted" aria-label={`Score ${score}`}>
          {score}/{questions.length}
        </span>
      </div>

      <p className="text-label text-ink">{question.question}</p>

      <div className="mt-3 grid gap-2" role="radiogroup" aria-label={question.question}>
        {question.options.map((option, position) => {
          const right = answered && position === question.answer
          const wrong = answered && position === picked && position !== question.answer
          return (
            <button
              key={option}
              type="button"
              role="radio"
              aria-checked={picked === position}
              disabled={disabled || finished || (answered && !right && !wrong)}
              onClick={() => choose(position)}
              className={cn(
                'flex items-center gap-2 rounded-lg border px-3 py-2 text-left text-label transition-colors',
                right && 'border-success bg-success/15 text-ink',
                wrong && 'border-danger bg-danger/15 text-ink',
                !right && !wrong && 'border-line-strong bg-surface-base/70 text-ink-muted',
                !answered && 'hover:border-learning/70',
              )}
            >
              <span className="min-w-0 flex-1">{option}</span>
              {right && <Check size={16} className="shrink-0 text-success" aria-label="Right answer" />}
              {wrong && <X size={16} className="shrink-0 text-danger" aria-label="Your answer, wrong" />}
            </button>
          )
        })}
      </div>

      {answered && (
        <div className="mt-3 flex items-start gap-3">
          <p className="min-w-0 flex-1 text-meta text-ink-muted" aria-live="polite">
            <span className={picked === question.answer ? 'text-success' : 'text-danger'}>
              {picked === question.answer ? 'Right. ' : 'Not quite. '}
            </span>
            {question.explanation}
          </p>
          {!finished && (
            <Button size="sm" variant="primary" icon={ArrowRight} onClick={next} disabled={disabled}>
              {last ? 'Finish' : 'Next'}
            </Button>
          )}
        </div>
      )}
    </m.section>
  )
}
