import { lazy, Suspense, useCallback, useEffect, useRef, useState } from 'react'
import { useLocation, useNavigate } from 'react-router'
import { useQuery } from '@tanstack/react-query'

import { api } from '../../api/client'
import { queryKeys, useAssistantState } from '../../api/queries'
import { useTutorial, useTutorialEvent } from '../../api/tutorial'
import type { OnboardingState } from '../../api/types'
import { closeAssistant, openAssistant } from '../../lib/assistantBus'
import { TOUR_STEPS, type TourStep } from './steps'
import { onStartTour, tidyScreen } from './tourBus'

/*
  The overlay is its own chunk. Most visits never show it, so the shell carries
  only this host: the rules for when to start, and the progress it saves.
*/
const TourOverlay = lazy(() => import('./TourOverlay'))

/**
 * Owns the walkthrough: when it starts, where it is, and what is saved.
 *
 * It starts by itself once, on Home, when two things are true: onboarding is
 * over (finished or declined - the /welcome flow is outside the shell, so the
 * tour can never cover it), and the server says the tour has not been finished
 * or skipped. Both conditions must be an explicit answer from the server: a
 * failed request starts nothing. Help's "Replay the tour" starts it again.
 *
 * It also owns tidying up. Before every step - whichever button got there:
 * Next, Back, Skip step - and when the tour ends, it closes the Pulse panel,
 * puts away the phone's More sheet and any celebration (tourBus `tidyScreen`),
 * and closes a Settings zone by dropping `?zone=` from the address. A step that
 * needs something open opens it itself (its `route`, or Pulse on Send), so the
 * next step's tidy closes it again. The person never has to.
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

  const [index, setIndex] = useState<number | null>(null)
  const [autoStarted, setAutoStarted] = useState(false)

  // Read inside callbacks, so they need not change on every navigation.
  const here = useRef(location)
  useEffect(() => { here.current = location }, [location])

  /** Put the screen back to a clean state, then go where `step` wants to be. */
  const tidy = useCallback((step?: TourStep) => {
    closeAssistant()
    tidyScreen()
    const { pathname, search } = here.current
    let destination: string
    if (step?.route) {
      destination = step.route
    } else {
      const params = new URLSearchParams(search)
      params.delete('zone')
      const rest = params.toString()
      destination = pathname + (rest ? `?${rest}` : '')
    }
    if (destination !== pathname + search) navigate(destination, { replace: !step?.route })
  }, [navigate])

  /** Show step `index`: save it, tidy up, and go to its page if it has one. */
  const enter = useCallback((next: number) => {
    const step = TOUR_STEPS[next]
    record({ event: 'step', step: step.id })
    tidy(step)
    setIndex(next)
  }, [record, tidy])

  const shouldAutoStart = index === null && !autoStarted && onHome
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

  const end = useCallback((event: 'complete' | 'skip') => {
    record({ event })
    tidy()
    setIndex(null)
  }, [record, tidy])
  const skipTour = useCallback(() => end('skip'), [end])

  if (index === null) return null
  const step = TOUR_STEPS[index]

  return (
    <Suspense fallback={null}>
      <TourOverlay
        key={step.id}
        step={step}
        index={index}
        total={TOUR_STEPS.length}
        pathname={location.pathname}
        pulseAvailable={Boolean(assistant.data?.configured)}
        onBack={() => enter(Math.max(0, index - 1))}
        onNext={() => (index >= TOUR_STEPS.length - 1 ? end('complete') : enter(index + 1))}
        onSkipTour={skipTour}
        onPulseOpen={(draft) => openAssistant({ kind: 'general', draft })}
        onPracticeDone={() => {
          if (step.practice?.records) record({ event: step.practice.records })
        }}
      />
    </Suspense>
  )
}
