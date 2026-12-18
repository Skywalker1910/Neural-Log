import { Fragment, useState } from 'react'
import {
  ArrowUpRight, BedDouble, Check, Droplets, Dumbbell, GraduationCap, Sparkles, Star, Target,
  UtensilsCrossed, type LucideIcon,
} from 'lucide-react'
import { m } from 'motion/react'

import {
  combinedMealMessage, type AssistantInputCard, type AssistantInputField, type WorkoutSubmission,
} from '../../api/assistant'
import { WorkoutRowsCard } from './WorkoutRowsCard'
import { QuizCard } from './QuizCard'
import { Button } from '../ui/Button'
import { cn } from '../../lib/cn'
import { accentText, type Accent } from '../../navigation'

/**
 * A card in the chat that answers a question by tapping instead of typing.
 *
 * Two sources. The model picks one with `present_card` (`source: 'model'`,
 * with a `mode`), and the older check-in heuristics still send their fixed
 * forms (no mode). Either way the answer goes back as an ordinary message,
 * so a card is a faster way to say something, never a second way to save.
 */

/** Topic → icon and accent. Both the model's topics and the heuristics' ones. */
const TOPICS: Record<string, { icon: LucideIcon; accent: Accent }> = {
  nutrition: { icon: UtensilsCrossed, accent: 'lifestyle' },
  food: { icon: UtensilsCrossed, accent: 'lifestyle' },
  training: { icon: Dumbbell, accent: 'fitness' },
  sleep: { icon: BedDouble, accent: 'recovery' },
  lifestyle: { icon: Droplets, accent: 'lifestyle' },
  steps: { icon: Droplets, accent: 'lifestyle' },
  learning: { icon: GraduationCap, accent: 'learning' },
  study: { icon: GraduationCap, accent: 'learning' },
  goals: { icon: Target, accent: 'goals' },
}

const inputClass =
  'rounded-md border border-line-strong bg-surface-base/80 px-2.5 py-2 text-label normal-case tracking-normal ' +
  'text-ink outline-none placeholder:text-ink-subtle focus:border-brand'

function RatingInput({ value, disabled, onChange, label, accent }: {
  value: string
  disabled: boolean
  onChange: (next: string) => void
  label: string
  accent: Accent
}) {
  return (
    <div role="radiogroup" aria-label={label} className="flex gap-1.5">
      {[1, 2, 3, 4, 5].map((score) => {
        const active = Number(value) >= score
        return (
          <button
            key={score}
            type="button"
            role="radio"
            aria-checked={value === String(score)}
            aria-label={`${score} of 5`}
            disabled={disabled}
            onClick={() => onChange(String(score))}
            className={cn(
              'flex size-9 items-center justify-center rounded-md border transition-colors',
              active ? cn('border-current', accentText[accent]) : 'border-line-strong text-ink-subtle hover:border-line-strong',
            )}
          >
            <Star size={16} fill={active ? 'currentColor' : 'none'} aria-hidden />
          </button>
        )
      })}
    </div>
  )
}

function FieldInput({ field, value, disabled, onChange, accent }: {
  field: AssistantInputField
  value: string
  disabled: boolean
  onChange: (next: string) => void
  accent: Accent
}) {
  if (field.type === 'select') {
    return (
      <select value={value} disabled={disabled} onChange={(event) => onChange(event.target.value)} className={inputClass}>
        <option value="">Choose one</option>
        {field.options?.map((option) => <option key={option} value={option.toLowerCase()}>{option}</option>)}
      </select>
    )
  }
  if (field.type === 'rating') {
    return <RatingInput value={value} disabled={disabled} onChange={onChange} label={field.label} accent={accent} />
  }
  if (field.type === 'slider') {
    const min = field.min ?? 0
    const max = field.max ?? 10
    const current = value || String(min)
    return (
      <span className="flex items-center gap-3">
        <input
          type="range"
          min={min}
          max={max}
          step={field.step ?? 1}
          value={current}
          disabled={disabled}
          aria-label={field.label}
          onChange={(event) => onChange(event.target.value)}
          style={{ accentColor: `var(--color-${accent})` }}
          className="assistant-range min-w-0 flex-1"
        />
        <span className="w-20 shrink-0 text-right text-label normal-case tracking-normal text-ink tabular-nums">
          {current}{field.unit ? ` ${field.unit}` : ''}
        </span>
      </span>
    )
  }
  return (
    <span className="flex items-center gap-2">
      <input
        type={field.type}
        inputMode={field.type === 'number' ? 'decimal' : undefined}
        placeholder={field.placeholder ?? undefined}
        min={field.min ?? undefined}
        max={field.max ?? undefined}
        step={field.step ?? undefined}
        value={value}
        disabled={disabled}
        onChange={(event) => onChange(event.target.value)}
        className={cn(inputClass, 'min-w-0 flex-1')}
      />
      {field.unit && <span className="shrink-0 text-meta normal-case tracking-normal text-ink-subtle">{field.unit}</span>}
    </span>
  )
}

export function InputCard({
  card,
  disabled,
  onSend,
}: {
  card: AssistantInputCard
  disabled: boolean
  onSend: (message: string, autoApply: boolean, structured?: WorkoutSubmission) => void
}) {
  // Prefilled fields (their usual bedtime) start with the value already in.
  const [values, setValues] = useState<Record<string, string>>(() => Object.fromEntries(
    (card.fields ?? []).filter((field) => field.value).map((field) => [field.id, field.value as string]),
  ))
  const [selected, setSelected] = useState<string[]>([])
  const [other, setOther] = useState('')
  const [sent, setSent] = useState(false)

  // A training card carries per-exercise rows rather than three shared fields,
  // so it has its own component. Delegated rather than branched inline, because
  // the two forms share almost nothing beyond the border around them.
  if (card.kind === 'workout_rows') {
    return (
      <WorkoutRowsCard
        card={card}
        disabled={disabled}
        onSubmit={(message, structured) => onSend(message, true, structured)}
      />
    )
  }

  if (card.kind === 'quiz') {
    return <QuizCard card={card} disabled={disabled} onFinish={(message) => onSend(message, true)} />
  }

  const locked = disabled || sent
  const topic = TOPICS[card.topic] ?? { icon: Sparkles, accent: 'brand' as Accent }
  const TopicIcon = topic.icon
  const setValue = (id: string, next: string) => setValues((current) => ({ ...current, [id]: next }))

  function finish(message: string) {
    if (!message.trim() || locked) return
    setSent(true)
    onSend(message.trim(), true)
  }

  // --- what each mode sends ---------------------------------------------------

  const fields = card.fields ?? []
  const sliderValue = (field: AssistantInputField) => values[field.id] || (field.type === 'slider' ? String(field.min ?? 0) : '')

  const formComplete = fields.every((field) => !field.required || sliderValue(field).trim())
  const formHasAny = fields.some((field) => sliderValue(field).trim())

  function sendForm() {
    const parts = fields
      .map((field) => {
        const value = sliderValue(field).trim()
        if (!value) return null
        const shown = field.type === 'rating' ? `${value} out of 5` : `${value}${field.unit ? ` ${field.unit}` : ''}`
        return `${field.label}: ${shown}`
      })
      .filter(Boolean)
    finish([parts.join('; '), card.message_suffix].filter(Boolean).join(' '))
  }

  // The meal picker: ticked options become one meal, sent with one button.
  // A typed extra rides along in the same message so it joins that meal.
  const meals = Boolean(card.multi && card.meal && card.date)
  const picked = (card.options ?? []).filter((option) => !option.single && selected.includes(option.value))

  function sendMeal() {
    if (picked.length === 0) {
      finish(other)
      return
    }
    finish(combinedMealMessage(card.meal!, card.date!, picked, other))
  }

  const mealLabel = picked.length > 1 ? `Log ${picked.length} items` : 'Log it'

  function sendMulti() {
    const picks = [...selected, other.trim()].filter(Boolean)
    finish(picks.join(', '))
  }

  // The heuristic forms, unchanged: a message template filled from the fields.
  const legacyComplete = fields.every((field) => {
    // Lifestyle fields are intentionally optional: somebody may know their
    // steps but not their water, and the assistant will only log what they say.
    if (card.id === 'lifestyle-entry') return true
    if (field.id === 'weight') return true
    return values[field.id]?.trim()
  }) && (!card.options || selected.length > 0)

  function sendLegacy() {
    if (!legacyComplete) return
    const lifestyleParts = [
      values.water?.trim() && `${values.water.trim()} ml of water`,
      values.steps?.trim() && `${values.steps.trim()} steps`,
      values.mood?.trim() && `a mood of ${values.mood.trim()} out of 5`,
    ].filter(Boolean)
    if (card.id === 'lifestyle-entry' && lifestyleParts.length === 0) return
    finish(card.id === 'lifestyle-entry'
      ? `Today I had ${lifestyleParts.join(', ')}.`
      : (card.message ?? '').replace(/\{(\w+)\}/g, (_, key: string) =>
        key === 'selection' ? selected.join(', ') : values[key]?.trim() ?? ''))
  }

  const mode = card.mode
  const optionTiles = card.options && (mode === 'choice' || mode === 'multi' || !mode)

  return (
    <m.section
      initial={{ opacity: 0, y: 10, scale: 0.98 }}
      animate={{ opacity: 1, y: 0, scale: 1 }}
      transition={{ type: 'spring', stiffness: 360, damping: 28 }}
      aria-label={card.title}
      className={cn(
        'assistant-input-card relative mr-auto max-w-[94%] overflow-hidden rounded-xl border border-brand/30',
        'bg-gradient-to-br from-brand-muted via-surface-card to-surface-raised p-3 shadow-raised',
        sent && 'opacity-60',
      )}
    >
      <div className="pointer-events-none absolute -right-8 -top-8 size-28 rounded-full bg-brand/20 blur-2xl" />
      <div className="relative">
        <div className="mb-2 flex items-start gap-2.5">
          <TopicIcon size={20} className={cn('mt-0.5 shrink-0', accentText[topic.accent])} aria-hidden />
          <span className="min-w-0">
            <span className="block text-caption uppercase tracking-[0.14em] text-ink-subtle">{card.eyebrow}</span>
            <h3 className="mt-0.5 text-section text-ink">{card.title}</h3>
          </span>
        </div>

        {card.prompt && <p className="text-meta text-ink-muted">{card.prompt}</p>}
        {card.reason && <p className="mt-1 text-caption text-ink-subtle">Why now: {card.reason}</p>}

        {card.sections?.map((section) => {
          const List = section.ordered ? 'ol' : 'ul'
          return (
            <div key={section.heading} className="mt-3">
              <h4 className="text-caption uppercase tracking-[0.14em] text-ink-subtle">{section.heading}</h4>
              <List className={cn('mt-1.5 space-y-1 pl-5 text-meta text-ink', section.ordered ? 'list-decimal' : 'list-disc')}>
                {section.items.map((item, index) => <li key={index}>{item}</li>)}
              </List>
            </div>
          )
        })}

        {fields.length > 0 && (
          <div className="mt-3 grid gap-2.5">
            {fields.map((field) => (
              <label key={field.id} className="grid gap-1 text-caption uppercase tracking-wide text-ink-subtle">
                <span>
                  {field.label}
                  {mode === 'form' && !field.required && <span className="normal-case tracking-normal"> · optional</span>}
                </span>
                <FieldInput field={field} value={values[field.id] ?? ''} disabled={locked} accent={topic.accent}
                            onChange={(next) => setValue(field.id, next)} />
              </label>
            ))}
          </div>
        )}

        {optionTiles && (
          <div className={cn('mt-3 grid gap-2', card.layout === 'list' ? 'grid-cols-1' : 'grid-cols-2')}>
            {card.options!.map((option, index) => {
              const active = selected.includes(option.value)
              const heading = option.group && option.group !== card.options![index - 1]?.group ? option.group : null
              return (
                <Fragment key={option.value}>
                {heading && (
                  <span className="col-span-2 mt-1 text-caption uppercase tracking-[0.14em] text-ink-subtle first:mt-0">
                    {heading}
                  </span>
                )}
                <button
                  type="button"
                  disabled={locked}
                  aria-pressed={(mode === 'choice' && !meals) || (meals && option.single) ? undefined : active}
                  onClick={() => {
                    if ((mode === 'choice' && !meals) || (meals && option.single)) {
                      finish(option.value)
                      return
                    }
                    setSelected((current) => active
                      ? current.filter((value) => value !== option.value)
                      : [...current, option.value])
                  }}
                  className={cn(
                    'rounded-lg border px-3 py-2 text-left transition-colors',
                    meals && 'flex min-h-11 min-w-0 items-start gap-2',
                    active ? 'border-brand bg-brand/20 text-ink' : 'border-line-strong bg-surface-base/70 text-ink-muted hover:border-brand/60',
                  )}
                >
                  {meals && !option.single && (
                    <span
                      aria-hidden
                      className={cn(
                        'mt-0.5 flex size-4 shrink-0 items-center justify-center rounded-full border transition-colors',
                        active ? 'border-brand bg-brand text-surface-base' : 'border-line-strong',
                      )}
                    >
                      {active && <Check size={12} strokeWidth={3} />}
                    </span>
                  )}
                  <span className="min-w-0 break-words">
                    <span className="block text-label">{option.label}</span>
                    {option.detail && <span className="mt-0.5 block text-caption text-ink-subtle">{option.detail}</span>}
                  </span>
                </button>
                </Fragment>
              )
            })}
          </div>
        )}

        {card.allow_other && (
          <div className="mt-2 flex gap-2">
            <input
              value={other}
              disabled={locked}
              onChange={(event) => setOther(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === 'Enter' && meals) {
                  event.preventDefault()
                  sendMeal()
                } else if (event.key === 'Enter' && mode === 'choice') {
                  event.preventDefault()
                  finish(other)
                }
              }}
              placeholder={card.other_placeholder ? `${card.other_placeholder}…` : 'Something else…'}
              aria-label="Something else"
              className={cn(inputClass, 'min-w-0 flex-1')}
            />
            {mode === 'choice' && !meals && (
              <Button size="sm" variant="secondary" disabled={locked || !other.trim()} onClick={() => finish(other)}>
                Send
              </Button>
            )}
          </div>
        )}

        <div className="mt-3 flex flex-wrap gap-2">
          {mode === 'form' && (
            <Button size="sm" variant="primary" icon={ArrowUpRight} disabled={locked || !formComplete || !formHasAny}
                    onClick={sendForm}>
              {sent ? 'Sent' : card.submit_label}
            </Button>
          )}
          {meals && (
            <Button size="md" variant="primary" icon={Check} className="min-h-11"
                    disabled={locked || (picked.length === 0 && !other.trim())} onClick={sendMeal}>
              {sent ? 'Sent' : mealLabel}
            </Button>
          )}
          {mode === 'multi' && (
            <Button size="sm" variant="primary" icon={ArrowUpRight}
                    disabled={locked || (selected.length === 0 && !other.trim())} onClick={sendMulti}>
              {sent ? 'Sent' : card.submit_label}
            </Button>
          )}
          {!mode && card.message && (
            <Button size="sm" variant="primary" icon={ArrowUpRight} disabled={
              !legacyComplete || locked || (card.id === 'lifestyle-entry' && !Object.values(values).some(Boolean))
            } onClick={sendLegacy}>
              {sent ? 'Added to chat' : card.submit_label}
            </Button>
          )}
          {card.choices?.map((choice) => (
            <Button key={choice.label} size="sm" variant="secondary" disabled={locked}
                    onClick={() => finish(choice.message)}>
              {choice.label}
            </Button>
          ))}
        </div>
      </div>
    </m.section>
  )
}
