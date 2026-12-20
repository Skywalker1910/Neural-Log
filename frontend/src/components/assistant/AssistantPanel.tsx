import { useEffect, useLayoutEffect, useRef, useState, type KeyboardEvent } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { Link, useNavigate } from 'react-router'
import {
  ArrowUp, ArrowUpRight, BedDouble, Camera, CalendarCheck, CheckCircle2, ChefHat, Dumbbell, GraduationCap, Loader2, Pencil,
  Sparkles, SquarePen, Target, TriangleAlert, Undo2, UtensilsCrossed, X, type LucideIcon,
} from 'lucide-react'
import { m } from 'motion/react'

import { api } from '../../api/client'
import { openAssistant, type OpenAssistantRequest } from '../../lib/assistantBus'
import {
  readMealPhoto, streamChat, type AppliedAction, type AssistantInputCard, type AssistantState, type PlateItem, type ProposedAction,
  type WorkoutSubmission,
  visibleText,
} from '../../api/assistant'
import { Button } from '../ui/Button'
import { cn } from '../../lib/cn'
import { reportPractice } from '../../lib/practiceBus'
import { todayISO, weekdayMonthDay } from '../../lib/date'
import { prepareImage } from '../../lib/imageCapture'
import { usePrefersReducedMotion } from '../../lib/usePrefersReducedMotion'
import { accentText, type Accent } from '../../navigation'
import './assistant.css'
import { PhotoMealCard } from './PhotoMealCard'
import { ProposalCard } from './ProposalCard'
import { RecipeBookOffer } from './RecipeBookOffer'
import { InputCard } from './InputCard'
import { ReplyFeedback } from './ReplyFeedback'
import { ChartCard } from './ChartCard'
import { PulseNotesInbox } from './PulseNotesInbox'
import {
  dividersBefore, fromStored, now, PLATE_PHOTO_TEXT, timeLabel, type StoredMessage, type ThreadPage, type Turn,
} from './chatThread'

/**
 * The assistant, as a panel over whatever page you are on.
 *
 * Not a route, because the point is to log something without leaving what you
 * were doing. Not a modal either - a modal that covers the page you are asking
 * about is the wrong shape for "what did I eat today".
 *
 * ## Why the whole thing disappears when there is no API key
 *
 * `/api/assistant/state` reports `configured`. When it is false this renders
 * nothing at all - no button, no empty panel, no "coming soon". An instance
 * without a key is not a broken instance; it is the app as it was last week,
 * and every workspace the assistant can reach is reachable by hand.
 */

/** What the status events look like to a person, rather than to a developer. */
const TOOL_LABELS: Record<string, string> = {
  get_day: 'checking what you logged',
  search_foods: 'looking up foods',
  get_survey_questions: 'reading your check-in',
  propose_meal: 'writing up the meal',
  propose_sleep: 'writing up your sleep',
  propose_lifestyle: 'noting that down',
  propose_study: 'writing up the session',
  get_checkin_plan: 'working out what is worth asking',
  propose_checkin: 'writing up your check-in',
  search_exercises: 'looking up exercises',
  propose_workout: 'writing up the session',
  get_open_work: 'checking your tasks and goals',
  propose_tasks_done: 'ticking off tasks',
  propose_goal_progress: 'updating the goal',
  get_recent_actions: 'finding what I changed',
  propose_edit_food_entry: 'correcting the entry',
  propose_edit_study_session: 'correcting the session',
  propose_delete: 'preparing the deletion',
  present_card: 'making you a card',
  present_meal_picker: 'looking at your usual meals',
  present_sleep_card: 'checking your usual sleep',
  present_workout_picker: 'looking at your training',
  start_recipe: 'thinking about recipes',
  start_study_plan: 'setting up your plan',
  start_goal: 'setting up your goal',
  present_goal: 'planning your milestones',
  propose_tasks: 'adding to your list',
  present_tasks: 'checking your list',
  propose_habit: 'adding the habit',
  present_habit_form: 'setting up a habit',
  start_routine: 'starting a routine',
  propose_routine: 'building your routine',
  present_targets: 'checking your targets',
  propose_targets: 'updating your targets',
  get_plan_frame: 'working out your weeks',
  present_study_plan: 'writing your study plan',
  get_study_plan: 'checking your study plan',
  present_quiz: 'writing your quiz',
  present_recipe_options: 'writing recipes',
  get_trend: 'working out the trend',
  compare_periods: 'comparing the two periods',
  correlate: 'checking how they line up',
  get_records: 'finding your bests',
}

/**
 * Whether a save should move the page behind the panel.
 *
 * Yes for one change in free chat: you asked for one thing, and seeing it land
 * is the confirmation. No in a check-in or for several changes at once, where
 * the page jumping on every answer would be noise; those get Open links.
 */
function shouldFollow(kind: string, actions: AppliedAction[]) {
  // A saved recipe stays put: they are cooking from the card in the chat.
  return kind !== 'today' && actions.length === 1 && Boolean(actions[0].target) && actions[0].type !== 'recipe'
}

/** What opens a guided check-in. The person pressed a button that means this,
 *  so sending it as their first turn is honest rather than a puppet string. */
const CHECKIN_OPENER = "Let's run through today."

/**
 * Ways to start, on an empty chat. Each one sends straight away and asks for
 * the card that collects the details - the meal picker, the sleep form - so a
 * tap starts the flow rather than leaving half a sentence to finish.
 */
const STARTERS: { icon: LucideIcon; accent: Accent; label: string; text: string }[] = [
  { icon: UtensilsCrossed, accent: 'lifestyle', label: 'Log today’s meals', text: 'Help me log today’s meals.' },
  { icon: BedDouble, accent: 'recovery', label: 'Log last night’s sleep', text: 'I want to log last night’s sleep.' },
  { icon: Dumbbell, accent: 'fitness', label: 'Log a workout', text: 'I want to log a workout.' },
  { icon: GraduationCap, accent: 'learning', label: 'Log a study session', text: 'I want to log a study session.' },
  { icon: ChefHat, accent: 'lifestyle', label: 'Suggest a recipe', text: 'Suggest a recipe for me.' },
  { icon: Target, accent: 'goals', label: 'Set a goal', text: 'Help me set a goal.' },
  { icon: CalendarCheck, accent: 'discipline', label: 'What have I logged today?', text: 'What have I logged today?' },
]

/** The assistant's mark: the same sparkle the app uses for everything AI-written. */
/** A message: the bubble, its time, and any charts drawn under it. */
function Bubble({ message }: { message: Turn }) {
  const mine = message.role === 'user'
  return (
    <>
      {(message.text || !message.charts) && (
        <div className={cn('flex items-end gap-2', mine ? 'justify-end' : 'justify-start')}>
          {!mine && <AssistantMark />}
          <div
            className={cn(
              'max-w-[82%] whitespace-pre-wrap break-words rounded-2xl px-3.5 py-2.5 text-label leading-relaxed',
              mine
                ? 'assistant-bubble-user rounded-br-md text-ink'
                : 'rounded-bl-md border border-line bg-surface-card text-ink',
            )}
          >
            {message.image && (
              <img src={message.image} alt="Your plate" className="mb-2 max-h-40 w-full rounded-lg object-cover" />
            )}
            {mine && message.text === PLATE_PHOTO_TEXT ? (
              <span className="inline-flex items-center gap-1.5">
                <Camera size={14} aria-hidden />
                <span>{message.text}</span>
              </span>
            ) : (
              <span>{mine ? visibleText(message.text) : message.text}</span>
            )}
            {message.at && (
              <time dateTime={message.at} className="assistant-time mt-1 block text-right text-[11px] leading-none text-ink-subtle">
                {timeLabel(message.at)}
              </time>
            )}
          </div>
        </div>
      )}
      {message.charts?.map((chart) => <ChartCard key={chart.id} spec={chart} />)}
    </>
  )
}

/** The day chip and the "New chat" line that go above a message, if any. */
function Dividers({ previous, current, live }: {
  previous: Turn | undefined
  current: Turn
  live: { group: string; kind: 'general' | 'today' }
}) {
  const { day, chat } = dividersBefore(previous, current, live)
  if (!day && !chat) return null
  return (
    <div className="space-y-2 pt-1">
      {chat && (
        <div className="flex items-center gap-3 text-meta text-ink-subtle" role="separator" aria-label={chat}>
          <span className="h-px flex-1 bg-line" aria-hidden />
          <span>{chat}</span>
          <span className="h-px flex-1 bg-line" aria-hidden />
        </div>
      )}
      {day && (
        <div className="flex justify-center">
          <span className="assistant-day-chip rounded-pill border border-line bg-surface-card px-3 py-1 text-meta font-medium text-ink-muted">
            {day}
          </span>
        </div>
      )}
    </div>
  )
}

function AssistantMark({ size = 'sm' }: { size?: 'sm' | 'lg' }) {
  return (
    <span
      aria-hidden
      className={cn(
        'assistant-mark flex shrink-0 items-center justify-center rounded-full text-white',
        size === 'lg' ? 'size-14' : 'size-7',
      )}
    >
      <Sparkles size={size === 'lg' ? 24 : 14} />
    </span>
  )
}

export function AssistantPanel({
  onClose,
  request,
}: {
  onClose: () => void
  request: OpenAssistantRequest
}) {
  const queryClient = useQueryClient()
  const navigate = useNavigate()
  const [turns, setTurns] = useState<Turn[]>([])
  const [input, setInput] = useState(request.draft ?? '')
  const [status, setStatus] = useState<string | null>(null)
  // The reply as it streams in. A preview only: the `done` event replaces it
  // with the stored reply, and a tool running in between clears it.
  const [draft, setDraft] = useState<{ step: number; text: string } | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [proposal, setProposal] = useState<{ id: number; actions: ProposedAction[]; unmatched?: PlateItem[] } | null>(null)
  const [inputCard, setInputCard] = useState<AssistantInputCard | null>(null)
  const [applied, setApplied] = useState<
    { actions: AppliedAction[]; failed: string | null; warnings: string[] } | null
  >(null)
  const [undoing, setUndoing] = useState<number | null>(null)
  const [savingProposal, setSavingProposal] = useState(false)

  const [historyLoaded, setHistoryLoaded] = useState(false)
  // Earlier conversations, oldest first, shown above the live one. Read a page
  // at a time as the reader scrolls up; never sent to the model.
  const [earlier, setEarlier] = useState<Turn[]>([])
  // Where the next page starts: a message id, 'newest' when nothing is on
  // screen yet, null at the start of the thread, undefined until known.
  const [threadBefore, setThreadBefore] = useState<number | 'newest' | null | undefined>(undefined)
  const [loadingEarlier, setLoadingEarlier] = useState(false)
  // Mirrors of the paging state for the scroll observer, which outlives renders.
  const cursorRef = useRef<number | 'newest' | null | undefined>(undefined)
  const loadingRef = useRef(false)
  const atTopRef = useRef(false)
  const loadRef = useRef<() => void>(() => {})
  const [liveGroup, setLiveGroup] = useState(() => `new-${Date.now()}`)
  const topRef = useRef<HTMLDivElement>(null)
  const anchor = useRef<{ height: number; top: number; atBottom: boolean } | null>(null)
  const reduced = usePrefersReducedMotion()
  const subjectDate = request.date ?? todayISO()

  const scrollRef = useRef<HTMLDivElement>(null)
  const inputRef = useRef<HTMLTextAreaElement>(null)
  const photoRef = useRef<HTMLInputElement>(null)
  // Thumbnails of photos sent this session, released when the panel closes.
  const photoUrls = useRef<string[]>([])
  useEffect(() => () => photoUrls.current.forEach((url) => URL.revokeObjectURL(url)), [])

  /**
   * A photo of a plate, straight onto the usual Save card. The server matches
   * what it sees to their foods; anything it could not match is said here so
   * they can add it by name.
   */
  async function sendPhoto(file: File | undefined) {
    if (!file || busy) return
    setBusy(true)
    // A photo is a new turn like a typed message: the last turn's cards go,
    // and the photo shows as theirs before Pulse starts looking.
    setError(null)
    setInputCard(null)
    setApplied(null)
    setStatus('Looking at your plate')
    try {
      const prepared = await prepareImage(file)
      photoUrls.current.push(prepared.previewUrl)
      setTurns((current) => [...current, { at: now(), role: 'user', text: PLATE_PHOTO_TEXT, image: prepared.previewUrl }])
      const result = await readMealPhoto(prepared.blob, {
        date: subjectDate, fromChat: true, kind: request.kind === 'today' ? 'today' : 'general',
      })
      setProposal({ ...result.proposal, unmatched: result.unmatched })
      setTurns((current) => [...current, { at: now(), role: 'assistant',
        text: result.reply ?? 'Here is what I see on your plate. Check the portions, then save.' }])
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'That photo did not work.')
    } finally {
      setBusy(false)
      setStatus(null)
      if (photoRef.current) photoRef.current.value = ''
    }
  }

  // A proposal left over from a previous visit. Somebody who closed the tab
  // mid-conversation should find their Save button where they left it.
  useEffect(() => {
    void api
      .get<AssistantState>('/api/assistant/state')
      .then((state) => {
        if (state.pending_proposal) {
          setProposal({ id: state.pending_proposal.id, actions: state.pending_proposal.actions })
        }
      })
      .catch(() => {})
  }, [])

  useEffect(() => {
    inputRef.current?.focus()
  }, [])

  // The server resumes a recent chat (and a check-in by date), so show what it
  // remembers instead of an empty panel that is not really empty.
  useEffect(() => {
    const query = new URLSearchParams({ kind: request.kind, date: subjectDate })
    void api
      .get<{ messages: StoredMessage[]; conversation_id?: number | null }>(`/api/assistant/conversation?${query}`)
      .then((history) => {
        if (history.conversation_id) setLiveGroup(`c${history.conversation_id}`)
        setTurns((current) => (current.length ? current : history.messages.map(fromStored)))
        cursorRef.current = history.messages.length ? history.messages[0].id : 'newest'
        setThreadBefore(cursorRef.current)
        // The top is usually on screen when the panel opens; fill it now.
        if (atTopRef.current) loadRef.current()
      })
      .catch(() => { cursorRef.current = null; setThreadBefore(null) })
      .finally(() => setHistoryLoaded(true))
  }, [request.kind, subjectDate])

  /** One page of earlier messages, prepended without moving what is on screen. */
  async function loadEarlier() {
    const before = cursorRef.current
    if (before === null || before === undefined || loadingRef.current) return
    loadingRef.current = true
    setLoadingEarlier(true)
    const params = new URLSearchParams({ limit: '30' })
    if (before !== 'newest') params.set('before', String(before))
    try {
      const page = await api.get<ThreadPage>(`/api/assistant/thread?${params}`)
      const box = scrollRef.current
      anchor.current = box
        ? { height: box.scrollHeight, top: box.scrollTop, atBottom: box.scrollHeight - box.scrollTop - box.clientHeight < 80 }
        : null
      setEarlier((current) => [...page.messages.map(fromStored).reverse(), ...current])
      cursorRef.current = page.next
      setThreadBefore(page.next)
    } catch {
      cursorRef.current = null
      setThreadBefore(null)
    } finally {
      loadingRef.current = false
      setLoadingEarlier(false)
    }
    // A short thread keeps filling until the top is off screen or reached.
    if (atTopRef.current && cursorRef.current !== null) window.setTimeout(() => loadRef.current(), 60)
  }

  useEffect(() => {
    loadRef.current = () => void loadEarlier()
  })

  // Keep the reader where they were: older messages grow the list upward, so
  // the scroll offset moves by exactly what was added. Someone still at the
  // bottom (the panel just opened) stays at the bottom.
  useLayoutEffect(() => {
    const box = scrollRef.current
    const before = anchor.current
    if (!box || !before) return
    anchor.current = null
    box.scrollTop = before.atBottom ? box.scrollHeight : before.top + (box.scrollHeight - before.height)
  }, [earlier])

  useEffect(() => {
    const marker = topRef.current
    const root = scrollRef.current
    if (!marker || !root || typeof IntersectionObserver === 'undefined') return
    const observer = new IntersectionObserver(([entry]) => {
      atTopRef.current = entry.isIntersecting
      if (entry.isIntersecting) loadRef.current()
    }, { root, rootMargin: '240px 0px 0px 0px' })
    observer.observe(marker)
    return () => observer.disconnect()
  }, [])

  // A check-in starts itself. Somebody who pressed "check in by chat" has
  // already said what they want; making them type "hello" first is friction for
  // its own sake. Not when one is already under way: that picks up where it was.
  const started = useRef(false)
  useEffect(() => {
    if (request.kind !== 'today' || started.current || !historyLoaded || turns.length) return
    started.current = true
    void send(CHECKIN_OPENER)
    // Once, after the history is known. `send` is recreated every render and
    // depending on it would re-fire the opener on each keystroke.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [request.kind, historyLoaded])

  // Opened with a message (Learning's "Plan with Pulse"): send it once the
  // history is known, so it lands after whatever the chat already holds.
  const opened = useRef<OpenAssistantRequest | null>(null)
  useEffect(() => {
    if (!request.message || !historyLoaded || opened.current === request || busy) return
    opened.current = request
    void send(request.message)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [request, historyLoaded])

  // The composer grows with what is typed, up to a few lines.
  useEffect(() => {
    const box = inputRef.current
    if (!box) return
    box.style.height = 'auto'
    box.style.height = `${Math.min(box.scrollHeight, 144)}px`
  }, [input])

  async function newChat() {
    try {
      await api.post('/api/assistant/conversation/reset', { kind: request.kind, date: subjectDate })
    } catch {
      setError('Could not start a new chat. Try again.')
      return
    }
    // The finished conversation stays on screen, above a "New chat" line.
    setEarlier((current) => [...current, ...turns.map((turn) => ({ ...turn, group: turn.group ?? liveGroup }))])
    setTurns([])
    setLiveGroup(`new-${Date.now()}`)
    setInput('')
    setError(null)
    setInputCard(null)
    setApplied(null)
    if (request.kind === 'today') void send(CHECKIN_OPENER)
    else inputRef.current?.focus()
  }

  function startWith(starter: (typeof STARTERS)[number]) {
    void send(starter.text)
  }

  function composerKey(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault()
      void send()
    }
  }

  useEffect(() => {
    scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight, behavior: 'smooth' })
  }, [turns, status, draft, proposal, inputCard])

  async function send(
    override?: string,
    autoApply = true,
    structured?: WorkoutSubmission,
  ) {
    const message = (override ?? input).trim()
    if (!message || busy) return

    if (!override) setInput('')
    setError(null)
    setInputCard(null)
    setApplied(null)
    setTurns((current) => [...current, { at: now(), role: 'user', text: message }])
    setBusy(true)
    setStatus('thinking')
    // A turn that ends on another card is mid-flow (breakfast, then lunch):
    // the change gets an Open link instead of pulling the page away.
    let continues = /\[\[(?:skip )?meal=/.test(message)

    try {
      for await (const event of streamChat(message, {
        kind: request.kind,
        date: request.date,
        autoApply,
        structured,
      })) {
        if (event.type === 'status') {
          setDraft(null)
          setStatus(TOOL_LABELS[event.tool ?? ''] ?? 'working')
        } else if (event.type === 'text') {
          setDraft((current) => (current && current.step === event.step
            ? { step: current.step, text: current.text + event.delta }
            : { step: event.step, text: event.delta }))
        } else if (event.type === 'done') {
          setDraft(null)
          if (event.card) continues = true
          const charts = event.charts?.length ? event.charts : undefined
          if (autoApply && event.queued.length > 0 && !event.reply && !charts) continue
          // A card can be the whole reply; it is drawn below, not as a bubble.
          if (!event.reply.trim() && !charts) continue
          setTurns((current) => [...current, { at: now(), role: 'assistant', text: event.reply.trim(), traceId: event.trace_id, charts }])
        } else if (event.type === 'proposal') {
          setProposal({ id: event.id, actions: event.actions })
        } else if (event.type === 'input_card') {
          setInputCard(event.card)
        } else if (event.type === 'applied') {
          setApplied({ actions: event.actions, failed: event.failed, warnings: event.warnings ?? [] })
          if (event.actions.some((action) => action.status === 'applied')) reportPractice('pulse-applied')
          void queryClient.invalidateQueries()
          if (!continues && shouldFollow(request.kind, event.actions)) navigate(event.actions[0].target!.path)
        } else if (event.type === 'error') {
          setError(event.message)
        }
      }
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'Something went wrong.')
    } finally {
      setBusy(false)
      setStatus(null)
      setDraft(null)
    }
  }

  async function resolveProposal(accept: boolean, actions?: ProposedAction[]) {
    if (!proposal) return
    setSavingProposal(true)
    setError(null)
    try {
      const path = `/api/assistant/proposals/${proposal.id}/${accept ? 'apply' : 'discard'}`
      const result = await api.post<{
        success: boolean; failed?: string | null; actions?: AppliedAction[]; warnings?: string[]
      }>(
        path,
        accept ? { actions } : {},
      )
      if (accept && result.failed) {
        setError(`Partly saved. ${result.failed}`)
      }
      setProposal(null)
      if (accept) {
        // A saved meal moves macros, attribute scores, XP and the streak, so
        // everything cached is now potentially stale. Broad on purpose: this
        // happens once per conversation, not per keystroke.
        await queryClient.invalidateQueries()
        if (result.actions?.length) {
          setApplied({ actions: result.actions, failed: result.failed ?? null, warnings: result.warnings ?? [] })
          reportPractice('pulse-applied')
          if (shouldFollow(request.kind, result.actions)) navigate(result.actions[0].target!.path)
        } else {
          setTurns((current) => [...current, { at: now(), role: 'assistant', text: 'Done.' }])
        }
      }
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'Could not save that.')
    } finally {
      setSavingProposal(false)
    }
  }

  async function undo(action: AppliedAction) {
    setUndoing(action.id)
    setError(null)
    try {
      const result = await api.post<{ success: boolean; action: AppliedAction }>(
        `/api/assistant/actions/${action.id}/undo`, {},
      )
      setApplied((current) => current && {
        ...current,
        actions: current.actions.map((item) => (item.id === action.id ? result.action : item)),
      })
      await queryClient.invalidateQueries()
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'Could not undo that.')
    } finally {
      setUndoing(null)
    }
  }

  const checkIn = request.kind === 'today'
  const empty = turns.length === 0 && !proposal && !busy
  const live = { group: liveGroup, kind: request.kind === 'today' ? 'today' as const : 'general' as const }

  return (
    <m.aside
      initial={{ x: '100%' }}
      animate={{ x: 0 }}
      exit={{ x: '100%' }}
      transition={{ type: 'spring', stiffness: 380, damping: 38 }}
      role="dialog"
      aria-label="Pulse"
      data-tour="pulse-panel"
      onKeyDown={(event) => {
        // Not from a list, or from a dialog opened on top (the photo card's food search).
        if (event.key === 'Escape' && !(event.target as HTMLElement).closest('[role="listbox"], [aria-modal="true"]')) onClose()
      }}
      className={cn(
        'assistant-panel material-chrome fixed inset-y-0 right-0 z-50 flex w-full flex-col border-l border-line',
        'bg-surface-base sm:max-w-[420px]',
      )}
    >
      <header className="flex shrink-0 items-center gap-3 border-b border-line px-4 py-3">
        <AssistantMark />
        <div className="min-w-0 flex-1">
          <p className="truncate text-label font-semibold text-ink">{checkIn ? 'Daily check-in' : 'Pulse'}</p>
          <p className="truncate text-caption text-ink-subtle">
            {checkIn ? `For ${weekdayMonthDay(subjectDate)}` : 'Logs, ideas and feedback for your day'}
          </p>
        </div>
        {turns.length > 0 && (
          <Button variant="ghost" size="sm" icon={SquarePen} onClick={() => void newChat()}
                  disabled={busy} aria-label="New chat" title="New chat" />
        )}
        <Button variant="ghost" size="sm" icon={X} onClick={onClose} aria-label="Close Pulse" title="Close" />
      </header>

      <div ref={scrollRef} className="flex-1 overflow-y-auto px-4 py-5" aria-live="polite">
        {/* Earlier conversations. Not announced: they are history, not news. */}
        <div ref={topRef} aria-hidden className="h-px" />
        {(earlier.length > 0 || loadingEarlier) && (
          <section aria-live="off" aria-label="Earlier messages" className="mb-3 space-y-3">
            {loadingEarlier && (
              <p className="flex items-center justify-center gap-2 py-1 text-meta text-ink-subtle">
                <Loader2 size={14} className="animate-spin" aria-hidden /> Loading earlier messages
              </p>
            )}
            {threadBefore === null && earlier.length > 0 && (
              <p className="py-1 text-center text-meta text-ink-subtle">The start of your chats with Pulse</p>
            )}
            {earlier.map((message, index) => (
              <div key={message.id ?? `earlier-${index}`} className="space-y-2">
                <Dividers previous={earlier[index - 1]} current={message} live={live} />
                <Bubble message={message} />
              </div>
            ))}
          </section>
        )}
        {/* Notes Pulse left on its own. A note's action only starts a chat. */}
        {!checkIn && (
          <PulseNotesInbox
            onAction={(note) => {
              if (note.action?.mode === 'today') openAssistant({ kind: 'today' })
              else if (note.action?.message) void send(note.action.message)
            }}
          />
        )}
        {empty && !checkIn && historyLoaded && (
          <div className="assistant-welcome flex flex-col items-center pt-4 text-center">
            <AssistantMark size="lg" />
            <h2 className="mt-4 text-section font-semibold text-ink">How was your day?</h2>
            <p className="mt-1.5 max-w-[300px] text-meta leading-relaxed text-ink-muted">
              I&rsquo;m Pulse. Tell me what you did and I&rsquo;ll log it, or ask me for ideas and feedback.
            </p>
            <div className="mt-6 grid w-full gap-2 text-left">
              {STARTERS.map((starter) => (
                <button key={starter.label} type="button" onClick={() => startWith(starter)}
                        className="assistant-starter group flex w-full items-center gap-3 rounded-md border border-line bg-surface-card px-3 py-2.5 text-left">
                  <span className={cn('flex w-6 shrink-0 items-center justify-center', accentText[starter.accent])}>
                    <starter.icon size={16} aria-hidden />
                  </span>
                  <span className="min-w-0 flex-1">
                    <span className="block text-label text-ink">{starter.label}</span>
                  </span>
                </button>
              ))}
            </div>
          </div>
        )}

        <div className="space-y-3">
          {turns.map((message, index) => (
            <m.div
              key={index}
              initial={reduced ? false : { opacity: 0, y: 6 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ duration: 0.2 }}
              className="space-y-2"
            >
              <Dividers previous={index > 0 ? turns[index - 1] : earlier[earlier.length - 1]} current={message} live={live} />
              <Bubble message={message} />
            </m.div>
          )).flatMap((bubble, index) => {
            const traceId = turns[index].traceId
            return traceId ? [bubble, <ReplyFeedback key={`feedback-${traceId}`} traceId={traceId} />] : [bubble]
          })}

          {draft && draft.text.trim() && (
            <div className="flex items-end gap-2" aria-busy="true">
              <AssistantMark />
              <div className="assistant-draft max-w-[82%] whitespace-pre-wrap break-words rounded-2xl rounded-bl-md border border-line bg-surface-card px-3.5 py-2.5 text-label leading-relaxed text-ink">
                {draft.text}
              </div>
            </div>
          )}

          {status && !(draft && draft.text.trim()) && (
            <div className="flex items-end gap-2" role="status">
              <AssistantMark />
              <div className="flex items-center gap-2.5 rounded-2xl rounded-bl-md border border-line bg-surface-card px-3.5 py-2.5">
                <span className="assistant-typing" aria-hidden><i /><i /><i /></span>
                <span className="text-meta text-ink-subtle">{status}…</span>
              </div>
            </div>
          )}

          {proposal && proposal.actions[0]?.type === 'photo_meal' && (
            <PhotoMealCard
              key={proposal.id}
              action={proposal.actions[0]}
              unmatched={proposal.unmatched}
              className="ml-9 max-w-[88%]"
              saving={savingProposal}
              error={error}
              onSave={(actions) => void resolveProposal(true, actions)}
              onDiscard={() => void resolveProposal(false)}
            />
          )}

          {proposal && proposal.actions[0]?.type !== 'photo_meal' && (
            <ProposalCard
              /*
                Remounted whenever the queued set changes, which resets the
                editable draft inside.

                ProposalCard seeds that draft with `useState(() => ...)`, and an
                initialiser runs once - so without this, a check-in that queues
                sleep on one turn and training on the next kept rendering the
                first card forever while the server accumulated behind it. The
                person saves what looks right and loses the rest.

                The cost is that an edit in progress is discarded when a new turn
                queues something. That is the correct way round: the newest
                conversation is the better information, and a lost edit is visible
                where a missing action is not.
              */
              key={`${proposal.id}:${proposal.actions.length}`}
              actions={proposal.actions}
              saving={savingProposal}
              error={error}
              onSave={(actions) => void resolveProposal(true, actions)}
              onDiscard={() => void resolveProposal(false)}
            />
          )}

          {applied && (
            <section aria-label="Changes made" className="assistant-applied ml-9 max-w-[88%] rounded-md border border-success/35 bg-success/10 p-3">
              <div className="flex items-center justify-between gap-3">
                <span className="flex items-center gap-2 text-label font-semibold text-ink">
                  <CheckCircle2 size={16} className="text-success" aria-hidden />
                  {applied.actions.every((action) => action.status === 'undone') ? 'Undone' : 'Done'}
                </span>
                <Button size="sm" variant="ghost" icon={Pencil} onClick={() => {
                  setInput('Change ')
                  inputRef.current?.focus()
                }}>
                  Correct
                </Button>
              </div>
              <ul className="mt-2 space-y-2">
                {applied.actions.map((action) => (
                  <li key={action.id} className="flex items-start gap-2">
                    <span className={cn('min-w-0 flex-1 text-meta', action.status === 'undone' ? 'text-ink-subtle line-through' : 'text-ink-muted')}>
                      {/* What was read back from the rows, not what was proposed. */}
                      {action.stored_summary ?? action.summary}
                    </span>
                    {action.target && action.status === 'applied' && (
                      <Link
                        to={action.target.path}
                        onClick={() => { if (window.matchMedia('(max-width: 639px)').matches) onClose() }}
                        className="inline-flex shrink-0 items-center gap-0.5 text-caption font-medium text-brand-hover hover:underline"
                      >
                        {action.target.label} <ArrowUpRight size={12} aria-hidden />
                      </Link>
                    )}
                    {action.undoable && (
                      <button
                        type="button"
                        onClick={() => void undo(action)}
                        disabled={undoing !== null}
                        className="inline-flex shrink-0 items-center gap-1 text-caption font-medium text-ink-subtle hover:text-ink disabled:opacity-50"
                      >
                        {undoing === action.id ? <Loader2 size={12} className="animate-spin" aria-hidden /> : <Undo2 size={12} aria-hidden />}
                        Undo
                      </button>
                    )}
                  </li>
                ))}
              </ul>
              {applied.warnings.map((warning) => (
                <p key={warning} role="alert" className="mt-2 flex items-start gap-1.5 text-meta text-warning">
                  <TriangleAlert size={14} className="mt-0.5 shrink-0" aria-hidden />
                  <span>{warning} Check it on the page, or ask me to correct it.</span>
                </p>
              ))}
              {applied.failed && <p className="mt-2 text-meta text-danger">Partly added: {applied.failed}</p>}
              {applied.actions.map((action) => action.offer && action.status === 'applied' && (
                <RecipeBookOffer key={`offer-${action.id}`} offer={action.offer} />
              ))}
            </section>
          )}

          {inputCard && !proposal && (
            <InputCard key={inputCard.id} card={inputCard} disabled={busy} onSend={(message, autoApply, structured) => void send(message, autoApply, structured)} />
          )}

          {error && !proposal && (
            <p role="alert" className="rounded-lg border border-danger/30 bg-danger/10 px-3 py-2 text-meta text-danger">{error}</p>
          )}
        </div>
      </div>

      <form
        data-tour-keep-clear
        className="shrink-0 border-t border-line px-3 pb-3 pt-3"
        onSubmit={(event) => {
          event.preventDefault()
          void send()
        }}
      >
        <div className="assistant-composer flex items-end gap-2 rounded-2xl border border-line bg-surface-card py-1.5 pl-1.5 pr-1.5">
          <input ref={photoRef} type="file" accept="image/*" capture="environment" className="sr-only"
                 aria-hidden tabIndex={-1} onChange={(event) => void sendPhoto(event.target.files?.[0])} />
          <button
            type="button"
            aria-label="Photo of my plate"
            title="Photo of my plate"
            disabled={busy}
            onClick={() => photoRef.current?.click()}
            className="flex size-9 shrink-0 items-center justify-center rounded-full text-ink-subtle transition-colors duration-200 ease-apple hover:bg-surface-overlay hover:text-ink disabled:opacity-50"
          >
            <Camera size={17} aria-hidden />
          </button>
          <textarea
            ref={inputRef}
            rows={1}
            value={input}
            onChange={(event) => setInput(event.target.value)}
            onKeyDown={composerKey}
            placeholder={checkIn ? 'Answer, or tell me anything else about today' : 'Tell Pulse what you did, or ask for anything'}
            aria-label="Message Pulse"
            maxLength={2000}
            className="max-h-36 min-w-0 flex-1 resize-none bg-transparent py-2 text-label leading-relaxed text-ink outline-none placeholder:text-ink-subtle"
          />
          <button
            type="submit"
            aria-label="Send"
            title="Send"
            disabled={!input.trim() || busy}
            className={cn(
              'assistant-send flex size-9 shrink-0 items-center justify-center rounded-full',
              'transition-colors duration-200 ease-apple',
              input.trim() && !busy ? 'bg-brand text-white hover:bg-brand-hover' : 'bg-surface-overlay text-ink-subtle',
            )}
          >
            {busy ? <Loader2 size={17} className="animate-spin" aria-hidden /> : <ArrowUp size={18} strokeWidth={2.2} aria-hidden />}
          </button>
        </div>
        <p className="mt-1.5 hidden px-1 text-caption text-ink-subtle sm:block">Enter to send · Shift + Enter for a new line</p>
      </form>
    </m.aside>
  )
}
