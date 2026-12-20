import { lazy, Suspense, useCallback, useEffect, useState } from 'react'
import { useLocation, useNavigate } from 'react-router'
import { useQuery } from '@tanstack/react-query'
import { Play, X } from 'lucide-react'

import { api } from '../../api/client'
import { queryKeys, useAssistantState } from '../../api/queries'
import { useTutorial, useTutorialEvent } from '../../api/tutorial'
import type { OnboardingState } from '../../api/types'
import { onAssistantClosed, openAssistant } from '../../lib/assistantBus'
import { TOUR_STEPS } from './steps'
import { onStartTour } from './tourBus'

/*
  The overlay is its own chunk. Most visits never show it, so the shell carries
  only this host: the rules for when to start, and the progress it saves.
*/
const TourOverlay = lazy(() => import('./TourOverlay'))

interface Run {
  index: number
  /** True while the person is talking to Pulse from the Pulse step. */
  paused: boolean
}

/**
 * Owns the walkthrough: when it starts, where it is, and what is saved.
 *
 * It starts by itself once, on Home, when two things are true: onboarding is
 * over (finished or declined - the /welcome flow is outside the shell, so the
 * tour can never cover it), and the server says the tour has not been finished
 * or skipped. Both conditions must be an explicit answer from the server: a
 * failed request starts nothing. Help's "Replay the tour" starts it again.
 */
export function TourHost() {
  const location = useLocation()
  const navigate = useNavigate()
  const onHome = location.pathname === '/'

  // Only asked on Home, which is the only place the tour starts by itself.
  const onboarding = useQuery({
    queryKey: queryKeys.onboarding,
    queryFn: () => api.get<OnboardingState>('/api/onboarding'),
    enabled: onHome,
  })
  const tutorial = useTutorial(onHome)
  const assistant = useAssistantState()
  const { mutate: record } = useTutorialEvent()

  const [run, setRun] = useState<Run | null>(null)
  const [autoStarted, setAutoStarted] = useState(false)
  const currentPath = location.pathname

  /** Show step `index`: save it, and go to its page if it has one. */
  const enter = useCallback((index: number) => {
    const step = TOUR_STEPS[index]
    record({ event: 'step', step: step.id })
    if (step.route && currentPath !== step.route) navigate(step.route)
    setRun({ index, paused: false })
  }, [currentPath, navigate, record])

  const shouldAutoStart = !run && !autoStarted && onHome
    && onboarding.data?.should_prompt === false
    && tutorial.data?.should_start === true
  const resumeAt = Math.max(0, TOUR_STEPS.findIndex((step) => step.id === tutorial.data?.last_step))

  useEffect(() => {
    if (!shouldAutoStart) return
    // Deferred a frame so Home has painted what the first steps point at.
    const frame = requestAnimationFrame(() => {
      setAutoStarted(true)
      enter(resumeAt)
    })
    return () => cancelAnimationFrame(frame)
  }, [shouldAutoStart, resumeAt, enter])

  useEffect(() => onStartTour(() => {
    setAutoStarted(true)
    record({ event: 'restart' })
    enter(0)
  }), [enter, record])

  // Back from Pulse: carry on where the tour paused.
  const paused = run?.paused ?? false
  const pausedAt = run?.index ?? 0
  useEffect(() => {
    if (!paused) return
    return onAssistantClosed(() => enter(pausedAt))
  }, [paused, pausedAt, enter])

  const skipTour = useCallback(() => {
    record({ event: 'skip' })
    setRun(null)
  }, [record])

  if (!run) return null

  const next = () => {
    if (run.index >= TOUR_STEPS.length - 1) {
      record({ event: 'complete' })
      setRun(null)
    } else {
      enter(run.index + 1)
    }
  }

  if (run.paused) {
    return (
      <div
        role="status"
        className="fixed bottom-6 left-6 z-[70] hidden items-center gap-2 rounded-pill border border-line-strong bg-surface-raised/95 py-1.5 pl-4 pr-1.5 text-meta text-ink-muted shadow-2xl backdrop-blur-md lg:flex"
      >
        <span>Tour paused while you talk to Pulse</span>
        <button
          type="button"
          onClick={() => enter(run.index)}
          className="inline-flex h-7 items-center gap-1.5 rounded-pill bg-brand px-3 font-medium text-white hover:bg-brand-hover"
        >
          <Play size={12} aria-hidden /> Resume tour
        </button>
        <button
          type="button"
          onClick={skipTour}
          aria-label="Skip tour"
          title="Skip tour"
          className="inline-flex size-7 items-center justify-center rounded-pill text-ink-muted hover:bg-surface-overlay hover:text-ink"
        >
          <X size={14} aria-hidden />
        </button>
      </div>
    )
  }

  return (
    <Suspense fallback={null}>
      <TourOverlay
        key={TOUR_STEPS[run.index].id}
        step={TOUR_STEPS[run.index]}
        index={run.index}
        total={TOUR_STEPS.length}
        pulseAvailable={Boolean(assistant.data?.configured)}
        onBack={() => enter(Math.max(0, run.index - 1))}
        onNext={next}
        onSkipTour={skipTour}
        onPulseSend={(message) => {
          record({ event: 'pulse_complete' })
          setRun({ index: Math.min(run.index + 1, TOUR_STEPS.length - 1), paused: true })
          openAssistant({ kind: 'general', message })
        }}
      />
    </Suspense>
  )
}
