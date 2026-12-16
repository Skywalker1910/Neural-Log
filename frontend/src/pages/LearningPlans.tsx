import { useEffect, useState } from 'react'
import { CalendarRange, Sparkles } from 'lucide-react'
import { useSearchParams } from 'react-router'

import { useAssistantState, useStudyPlans } from '../api/queries'
import type { StudyPlan } from '../api/types'
import { PlanCard } from '../components/learning/StudyPlanCard'
import { BackToLearning, Tabs } from '../components/learning/parts'
import { PageHeader } from '../components/layout/PageHeader'
import { Button } from '../components/ui/Button'
import { EmptyState } from '../components/ui/EmptyState'
import { QueryBoundary } from '../components/ui/QueryBoundary'
import { Reveal, RevealGroup } from '../components/ui/Reveal'
import { SkeletonGrid } from '../components/ui/Skeleton'
import { planWithPulse } from '../lib/assistantBus'

type Shelf = 'active' | 'done' | 'archived'

const EMPTY: Record<Shelf, string> = {
  active: 'Nothing on the go. Tell Pulse what you want to learn and by when.',
  done: 'Plans you mark done land here, with what you ticked off.',
  archived: 'Archived plans land here. Restore one to pick it back up.',
}

/**
 * Every study plan: the ones on the go, the finished ones and the archived
 * ones, a tab each. `?plan=ID` opens on that plan, scrolled to and expanded,
 * which is where the dashboard's plan rows and Pulse's links land.
 */
export function LearningPlans() {
  const plans = useStudyPlans(true)
  const assistant = useAssistantState()
  const [params] = useSearchParams()
  const wanted = Number(params.get('plan')) || null
  // Opening on a finished or archived plan starts on its tab.
  const target = plans.data?.plans.find((plan) => plan.id === wanted)
  const [picked, setShelf] = useState<Shelf | null>(null)
  const shelf: Shelf = picked ?? (target?.status as Shelf | undefined) ?? 'active'

  useEffect(() => {
    if (!target) return
    const frame = requestAnimationFrame(() =>
      document.getElementById(`plan-${target.id}`)?.scrollIntoView({ block: 'start' }))
    return () => cancelAnimationFrame(frame)
  }, [target])

  const canPlan = Boolean(assistant.data?.configured)

  return (
    <>
      <PageHeader
        title="Study plans"
        description="Week-by-week plans made with Pulse. Tick items off here; time logged on a plan's topics counts toward its week."
        icon={CalendarRange}
        illustration="learning"
        accent="learning"
        actions={
          <div className="flex items-center gap-3">
            <BackToLearning />
            {canPlan && (
              <Button size="sm" variant="primary" icon={Sparkles} onClick={planWithPulse}>
                New plan
              </Button>
            )}
          </div>
        }
      />

      <QueryBoundary query={plans} loading={<SkeletonGrid />}>
        {(data) => {
          const on = (status: Shelf) => data.plans.filter((plan: StudyPlan) => plan.status === status)
          const shown = on(shelf)
          return (
            <RevealGroup className="flex flex-col gap-4">
              <Reveal>
                <Tabs
                  label="Plans"
                  value={shelf}
                  onChange={setShelf}
                  options={[
                    { value: 'active', label: 'On the go', count: on('active').length },
                    { value: 'done', label: 'Finished', count: on('done').length },
                    { value: 'archived', label: 'Archived', count: on('archived').length },
                  ]}
                />
              </Reveal>
              {shown.length === 0 ? (
                <Reveal>
                  <EmptyState
                    icon={CalendarRange}
                    title={shelf === 'active' ? 'No plans on the go' : shelf === 'done' ? 'Nothing finished yet' : 'Nothing archived'}
                    description={EMPTY[shelf]}
                    action={shelf === 'active' && canPlan ? (
                      <Button variant="primary" icon={Sparkles} onClick={planWithPulse}>Plan with Pulse</Button>
                    ) : undefined}
                  />
                </Reveal>
              ) : (
                shown.map((plan) => (
                  <Reveal key={plan.id}>
                    <PlanCard plan={plan} defaultOpen={plan.id === wanted} />
                  </Reveal>
                ))
              )}
            </RevealGroup>
          )
        }}
      </QueryBoundary>
    </>
  )
}
