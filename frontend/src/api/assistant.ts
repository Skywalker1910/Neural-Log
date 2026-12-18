import { ApiError, api } from './client'

/**
 * Talking to the assistant, which is the one endpoint that streams.
 *
 * `EventSource` is the obvious tool for server-sent events and it only does GET,
 * so it cannot carry a message body or the CSRF header. This reads the stream
 * off `fetch` instead - slightly more code, and it keeps the endpoint a POST
 * that goes through the same CSRF guard as every other write.
 */

export type AssistantEvent =
  | { type: 'status'; tool: string | null; writes: boolean; note?: string }
  /**
   * A piece of the reply as it is written. `step` is which model response it
   * belongs to: text from an earlier step (before a tool ran) is superseded, so
   * a new step starts a new draft. Only a preview - `done.reply` is the reply.
   */
  | { type: 'text'; delta: string; step: number }
  | {
      type: 'done'; reply: string; queued: ProposedAction[]; budget: Budget; card?: AssistantInputCard | null
      /** The turn's trace, which thumbs up/down are stored against. */
      trace_id?: number | null
      /** Drawn under the reply. Absent from servers that predate the analytics tools. */
      charts?: ChartSpec[]
    }
  | { type: 'proposal'; id: number; actions: ProposedAction[] }
  | {
      type: 'applied'; id: number; actions: AppliedAction[]; applied: string[]; failed: string | null
      /** Stored values that differ from what was proposed, one sentence each. */
      warnings?: string[]
    }
  | { type: 'input_card'; card: AssistantInputCard }
  | { type: 'error'; kind: string; message: string }
  | { type: 'end' }

/**
 * One queued change, as the server described it.
 *
 * Deliberately loose. The card renders `summary`, which the server wrote, and
 * only the editable numbers are reached into by name - so adding a new action
 * type on the server does not require a matching release of this file to avoid
 * rendering blank.
 */
export interface ProposedAction {
  type: string
  summary: string
  date?: string
  meal?: string
  items?: { food_id: number; name: string; grams: number }[]
  bedtime?: string | null
  wake_time?: string | null
  duration_minutes?: number | null
  quality?: number | null
  water_ml?: number | null
  steps?: number | null
  mood?: number | null
  topic?: string
  [key: string]: unknown
}

/**
 * A change the assistant has already made, as the action log describes it.
 *
 * `target` is the page it can be seen on, with the changed rows named in a
 * `highlight` parameter so that page can point at them.
 */
/** One line of a meal read from a photo (assistant/meal_photo.py). */
export interface PhotoMealItem {
  /** Null for a food the app does not know yet; saving creates it. */
  food_id: number | null
  name: string
  grams: number
  origin?: 'inventory' | 'dish' | 'library' | 'new' | 'added'
  confidence?: 'high' | 'medium' | 'low'
  new_food?: Record<string, unknown> | null
}

export interface AppliedAction {
  id: number
  type: string
  summary: string
  date?: string | null
  status: 'applied' | 'undone'
  undoable: boolean
  target: { path: string; label: string } | null
  entities: { table: string; id: number }[]
  /** What was read back from the rows after saving, shown instead of `summary`. */
  stored_summary?: string | null
  /** Set when what was stored differs from what was asked for. Never hidden. */
  warning?: string | null
  /** Something to ask once saved: keep a dish logged from a photo in the recipe book. */
  offer?: { kind: 'recipe_book'; recipe_id: number; name: string } | null
}

/**
 * A chart the analytics tools drew (assistant/insights.py), sent in `done`.
 *
 * The server computes everything, including the sentence in `summary` that
 * states the range and how many days were logged; the panel only draws it.
 * A point's `value` of null is a bucket with nothing logged, which is drawn as
 * a gap, never as zero.
 */
export interface ChartSpec {
  id: string
  type: 'line' | 'bar'
  title: string
  metric: string
  unit: string
  accent: string
  domain?: [number, number] | null
  bucket?: 'day' | 'week' | 'month' | null
  range: { from: string; to: string; days: number }
  observed_days: number
  missing_days: number
  summary: string
  series: { key: string; label: string; points: { x: string; label: string; value: number | null }[] }[]
}

export interface AssistantInputField {
  id: string
  label: string
  type: 'time' | 'text' | 'number' | 'select' | 'date' | 'rating' | 'slider'
  placeholder?: string | null
  options?: string[]
  required?: boolean
  min?: number | null
  max?: number | null
  step?: number | null
  unit?: string | null
  /** A starting value, e.g. their usual bedtime. */
  value?: string | null
}

/** One exercise on a training card, with its own numbers. */
export interface WorkoutRow {
  exercise_id: number
  name: string
  detail?: string
  category?: string
  selected?: boolean
  sets?: number | null
  reps?: number | null
  weight?: number | null
}

/**
 * A filled-in training card, sent as data rather than as a sentence.
 *
 * The server queues it through the same tool the model would have called, so
 * this is not a second path into the database - it is the same path without
 * paying a model to re-read numbers the card already had.
 */
export interface WorkoutSubmission {
  type: 'workout'
  name: string
  weight_unit: 'kg' | 'lb'
  date?: string
  exercises: {
    exercise_id: number
    name: string
    sets: number | null
    reps: number | null
    weight: number | null
  }[]
}

export interface AssistantInputCard {
  id: string
  topic: string
  eyebrow: string
  title: string
  prompt: string
  reason?: string
  /** Absent for the plain forms; 'workout_rows' renders per-exercise inputs. */
  kind?: string
  /**
   * Set on cards the model chose (`source: 'model'`). `choice` sends on the
   * first tap, `multi` collects a selection, `form` composes its fields into
   * one message.
   */
  mode?: 'choice' | 'multi' | 'form'
  /** 'server' cards are built from the person's history (meal picker, sleep). */
  source?: 'model' | 'server'
  allow_other?: boolean
  fields?: AssistantInputField[]
  choices?: { label: string; message: string }[]
  /**
   * `group` heads a run of options, e.g. "Recent" and "Your usual". On a
   * `multi` card, `items` are what an option adds to the combined meal, and
   * `single` marks one that still sends on its own tap ("Skip for now").
   */
  options?: AssistantCardOption[]
  /**
   * The meal picker: options toggle and one button logs them all as a single
   * meal, built from `meal`, `date` and each option's `items`. Set by the
   * server, never guessed from the card's shape.
   */
  multi?: boolean
  meal?: string
  date?: string
  rows?: WorkoutRow[]
  weight_unit?: 'kg' | 'lb'
  allow_add?: boolean
  submit_label: string
  message?: string
  /** Appended to what a form sends, e.g. a hidden [[sleep date=...]] tag. */
  message_suffix?: string
  /** 'list' stacks options one per row, for long labels such as recipes. */
  layout?: 'list'
  /** Placeholder for the "Something else" box, e.g. "Change something". */
  other_placeholder?: string
  /** A quiz card (kind 'quiz'): answered on the card, the score sent back. */
  quiz_id?: number
  questions?: QuizQuestion[]
  /** Read-only lists under the prompt: a recipe's ingredients and method. */
  sections?: { heading: string; items: string[]; ordered?: boolean }[]
}

export interface AssistantCardOption {
  label: string
  value: string
  detail?: string | null
  group?: string | null
  items?: { food_id: number; name: string; grams: number }[]
  single?: boolean
}

/**
 * What a meal picker sends for the options ticked: every item in one
 * `[[meal=...]]` tag, the same food twice added into one amount, and any typed
 * extra in the words so the assistant adds it to the same meal.
 *
 * "Breakfast: Oats 60 g, Banana 120 g and also a black coffee [[meal=breakfast
 * date=2026-12-16 items=5:60,9:120]]". With nothing typed, the words match
 * what the server would write for those ids, which lets it log the meal
 * without a model turn.
 */
export function combinedMealMessage(
  meal: string, date: string, picked: AssistantCardOption[], extra = '',
): string {
  const items = new Map<number, { name: string; grams: number }>()
  for (const option of picked) {
    for (const item of option.items ?? []) {
      const seen = items.get(item.food_id)
      items.set(item.food_id, {
        name: item.name,
        grams: Math.round(((seen?.grams ?? 0) + item.grams) * 10) / 10,
      })
    }
  }
  const title = meal.charAt(0).toUpperCase() + meal.slice(1)
  const shown = [...items.values()].map((item) => `${item.name} ${item.grams} g`).join(', ')
  const tag = [...items.entries()].map(([id, item]) => `${id}:${item.grams}`).join(',')
  const typed = extra.trim()
  const words = typed ? `${title}: ${shown} and also ${typed}` : `${title}: ${shown}`
  return `${words} [[meal=${meal} date=${date} items=${tag}]]`
}

/**
 * Cards append a [[...]] tag carrying ids and dates for the model. It is for
 * the model, not the person, so it is never shown in a bubble.
 */
export function visibleText(text: string): string {
  return text.replace(/\s*\[\[[^\]]*\]\]/g, '').trim()
}

export interface QuizQuestion {
  question: string
  options: string[]
  /** Index of the right option. Sent to the client: a self-quiz has nothing to cheat. */
  answer: number
  explanation: string
}

export interface Budget {
  month_spent_usd: number
  month_budget_usd: number
  month_calls: number
  day_spent_usd: number
  day_budget_usd: number
  remaining_usd: number
}

export interface AssistantState {
  configured: boolean
  model: string
  budget: Budget
  pending_proposal: { id: number; actions: ProposedAction[]; created_at: string } | null
  /** Unread Pulse notes, for the dot on the launcher. */
  pulse_unread?: number
}

function csrfToken(): string {
  const match = document.cookie.match(/(?:^|;\s*)csrf_token=([^;]*)/)
  return match ? decodeURIComponent(match[1]) : ''
}

/**
 * Send a message and yield each event as the server emits it.
 *
 * An async generator rather than a callback because the caller wants to react
 * differently to each kind - a status event moves a label, a proposal opens a
 * card - and a `for await` loop reads as the sequence it is.
 */
export async function* streamChat(
  message: string,
  options: {
    kind?: 'general' | 'today'
    date?: string
    autoApply?: boolean
    /** A filled-in card, queued server-side without a model round-trip. */
    structured?: WorkoutSubmission
    signal?: AbortSignal
  } = {},
): AsyncGenerator<AssistantEvent> {
  let response: Response
  try {
    response = await fetch('/api/assistant/chat', {
      method: 'POST',
      credentials: 'same-origin',
      signal: options.signal,
      headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrfToken() },
      body: JSON.stringify({
        message, kind: options.kind ?? 'general', date: options.date,
        auto_apply: options.autoApply === true,
        structured: options.structured,
      }),
    })
  } catch {
    throw new ApiError(0, 'Could not reach the server.')
  }

  if (!response.ok || !response.body) {
    // A refusal arrives as ordinary JSON: the stream only starts once the
    // request is accepted.
    const body = await response.json().catch(() => null)
    throw new ApiError(response.status, body?.error ?? body?.message ?? 'The assistant could not start.')
  }

  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''

  while (true) {
    const { done, value } = await reader.read()
    if (done) break

    buffer += decoder.decode(value, { stream: true })

    // Events are separated by a blank line, and a chunk boundary can land
    // anywhere - including mid-event. Whatever is after the last separator is
    // incomplete and waits for the next read.
    const parts = buffer.split('\n\n')
    buffer = parts.pop() ?? ''

    for (const part of parts) {
      const line = part.split('\n').find((candidate) => candidate.startsWith('data: '))
      if (!line) continue
      try {
        yield JSON.parse(line.slice(6)) as AssistantEvent
      } catch {
        // A malformed frame is not worth failing the conversation over.
      }
    }
  }
}

/**
 * What a scanned nutrition panel came back as.
 *
 * `conversion_note` and `unreadable` exist so the confirmation card can show its
 * working rather than a confident number - a per-serving panel scaled to per-100g
 * has been multiplied by something, and the person should be able to see what.
 */
export interface ScannedFood {
  name: string
  category: string
  unit: 'g' | 'ml'
  kcal_per_100g: number
  protein_per_100g: number
  carbs_per_100g: number
  fat_per_100g: number
  fibre_per_100g: number
  serving_name: string | null
  serving_grams: number | null
  /**
   * Whether a serving is a thing you can count.
   *
   * A scoop can be; 100 g of chicken cannot. This is what makes the food picker
   * offer "2 scoops" instead of making you do the 30 g multiplication yourself.
   */
  is_countable: boolean
  serving_label: string | null
  conversion_note: string
  unreadable: string[]
  basis: string
}

/**
 * Send a photo of a nutrition panel and get back a food to confirm.
 *
 * Deliberately not through `api.post`: that sets `Content-Type: application/json`,
 * and a multipart body needs the browser to set it *with the boundary it
 * generated*. Setting it by hand produces a request the server cannot parse.
 */
export async function scanLabel(image: Blob): Promise<ScannedFood> {
  const body = new FormData()
  body.append('image', image, 'label.jpg')

  let response: Response
  try {
    response = await fetch('/api/assistant/label', {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'X-CSRF-Token': csrfToken() },
      body,
    })
  } catch {
    throw new ApiError(0, 'Could not reach the server.')
  }

  const payload = await response.json().catch(() => null)
  if (!response.ok) {
    // 422 carries a refusal the person can act on - "retake with the column
    // headings visible" - rather than a generic failure.
    throw new ApiError(response.status, payload?.error ?? 'That scan did not work.')
  }
  return payload as ScannedFood
}

/**
 * Thumbs on one of Pulse's replies. 0 takes the vote back.
 *
 * Stored on the turn's trace, next to the model and route it ran on, so a
 * thumbs-down can be read against what actually happened.
 */
export async function rateReply(traceId: number, value: 1 | -1 | 0): Promise<void> {
  await api.post(`/api/assistant/traces/${traceId}/feedback`, { value })
}

/** One thing the photo reader saw on the plate, and what it was matched to. */
export interface PlateItem {
  name: string
  estimated_grams: number
  confidence: 'high' | 'medium' | 'low'
  /** The food it was matched to in code, or null when nothing matched. */
  food: { id: number; name: string; origin: 'inventory' | 'dish' | 'library' } | null
  /** For an unmatched item: a few foods to tap instead of searching. */
  suggestions: { food_id: number; name: string; origin: 'inventory' | 'dish' | 'library' }[]
  /** Not known to the app: saving adds it to the inventory with estimated nutrition. */
  new?: boolean
}

export interface MealPhotoResult {
  /** A pending proposal holding one meal action - the card Pulse shows. */
  proposal: { id: number; actions: ProposedAction[] }
  items: PlateItem[]
  unmatched: PlateItem[]
  /** The dish the plate looks like, when it is one composed thing. */
  dish_name?: string | null
  meal: string
  date: string
  /** What Pulse says about the photo; saved to the chat when sent from Pulse. */
  reply?: string
}

/**
 * Send a photo of a plate and get back a meal to check.
 *
 * The server names nothing it could not match and never takes calories from
 * the model; the result is a proposal, so nothing is logged until Save.
 */
export async function readMealPhoto(
  image: Blob,
  options: { meal?: string; date?: string; fromChat?: boolean; kind?: 'general' | 'today' } = {},
): Promise<MealPhotoResult> {
  const body = new FormData()
  body.append('image', image, 'plate.jpg')
  if (options.meal) body.append('meal', options.meal)
  if (options.date) body.append('date', options.date)
  // From Pulse, the photo and the reply join the conversation (the image does not).
  if (options.fromChat) body.append('from_chat', '1')
  if (options.kind) body.append('kind', options.kind)

  let response: Response
  try {
    response = await fetch('/api/assistant/meal-photo', {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'X-CSRF-Token': csrfToken() },
      body,
    })
  } catch {
    throw new ApiError(0, 'Could not reach the server.')
  }

  const payload = await response.json().catch(() => null)
  if (!response.ok) {
    throw new ApiError(response.status, payload?.error ?? 'That photo did not work.')
  }
  return payload as MealPhotoResult
}

