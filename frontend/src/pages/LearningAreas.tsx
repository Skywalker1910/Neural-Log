import { useState } from 'react'
import { Archive, FolderTree, Layers, Pencil, Plus, RotateCcw } from 'lucide-react'
import { Link } from 'react-router'

import type { LearningArea, LearningTopic } from '../api/types'
import {
  useArchivedAreas, useDeleteArea, useDeleteTopic, useLearningAreas, useLearningSummary,
  useLearningTopics, useSaveArea,
} from '../api/queries'
import { AreaEditor, TopicEditor } from '../components/learning/TopicEditor'
import { SessionLogger } from '../components/learning/SessionLogger'
import { BackToLearning, TopicDistribution, TopicRow } from '../components/learning/parts'
import { toAccent } from '../components/learning/format'
import { hoursMinutes } from '../lib/duration'
import { PageHeader } from '../components/layout/PageHeader'
import { Button } from '../components/ui/Button'
import { Card } from '../components/ui/Card'
import { EmptyState } from '../components/ui/EmptyState'
import { QueryBoundary } from '../components/ui/QueryBoundary'
import { Reveal, RevealGroup } from '../components/ui/Reveal'
import { SkeletonGrid } from '../components/ui/Skeleton'
import { cn } from '../lib/cn'
import { accentText } from '../navigation'

function areaSummary(area: LearningArea) {
  const parts = [
    `${area.topic_count ?? 0} topic${area.topic_count === 1 ? '' : 's'}`,
    `${hoursMinutes(area.total_minutes)} all time`,
    `${hoursMinutes(area.recent_minutes)} in 30 days`,
  ]
  if (area.weekly_target_minutes) parts.push(`${hoursMinutes(area.weekly_target_minutes)}/wk target`)
  return parts.join(' · ')
}

/**
 * Managing what you study: each area with its topics, the topics not filed
 * under one, and the areas you have archived, ready to restore. Archiving
 * keeps every session: the hours studied are history.
 */
export function LearningAreas() {
  const summary = useLearningSummary()
  const areas = useLearningAreas()
  const archived = useArchivedAreas()
  const topics = useLearningTopics()

  const removeArea = useDeleteArea()
  const saveArea = useSaveArea()
  const removeTopic = useDeleteTopic()

  const [logging, setLogging] = useState<number | null | undefined>(undefined)
  /** undefined = closed, null = creating, a row = editing it. */
  const [editingArea, setEditingArea] = useState<LearningArea | null | undefined>(undefined)
  const [editingTopic, setEditingTopic] = useState<LearningTopic | null | undefined>(undefined)

  const allTopics = topics.data?.topics ?? []
  const row = (topic: LearningTopic) => (
    <TopicRow key={topic.id} topic={topic}
              onStudy={() => setLogging(topic.id)}
              onEdit={() => setEditingTopic(topic)}
              onRemove={() => removeTopic.mutate(topic.id)} />
  )

  return (
    <>
      <PageHeader
        title="Areas and topics"
        description="Areas are the subjects you study; topics are what you sit down and study. Archive an area when you are finished with it."
        icon={FolderTree}
        illustration="learning"
        accent="learning"
        actions={
          <div className="flex items-center gap-3">
            <BackToLearning />
            <Button size="sm" icon={Plus} onClick={() => setEditingTopic(null)}>Topic</Button>
            <Button size="sm" variant="primary" icon={FolderTree} onClick={() => setEditingArea(null)}>New area</Button>
          </div>
        }
      />

      <QueryBoundary query={areas} loading={<SkeletonGrid />}>
        {(data) => {
          const unfiled = allTopics.filter((topic) => !topic.area_id)
          return (
            <RevealGroup className="flex flex-col gap-4">
              {data.areas.length === 0 && unfiled.length === 0 && (
                <Reveal>
                  <EmptyState
                    icon={FolderTree}
                    title="Nothing organised yet"
                    description="Sessions without a topic still count, as Unfiled. Group them into areas and topics to see where the time goes."
                    action={<Button variant="primary" icon={Plus} onClick={() => setEditingArea(null)}>New area</Button>}
                  />
                </Reveal>
              )}

              {data.areas.map((area) => {
                const mine = allTopics.filter((topic) => topic.area_id === area.id)
                return (
                  <Reveal key={area.id}>
                    <div data-entity={`learning_areas:${area.id}`} className="min-w-0 rounded-xl">
                      <Card
                        title={
                          <span className="flex min-w-0 items-center gap-2">
                            <span className={cn('shrink-0', accentText[toAccent(area.accent)])} aria-hidden>●</span>
                            <span className="truncate">{area.name}</span>
                          </span>
                        }
                        subtitle={areaSummary(area)}
                        accent={toAccent(area.accent)}
                        action={
                          <div className="flex gap-1">
                            <Button size="sm" variant="ghost" icon={Pencil} aria-label={`Edit ${area.name}`}
                                    onClick={() => setEditingArea(area)} />
                            <Button size="sm" variant="ghost" icon={Archive} aria-label={`Archive ${area.name}`}
                                    onClick={() => removeArea.mutate(area.id)}>
                              Archive
                            </Button>
                          </div>
                        }
                      >
                        {area.active_plans ? (
                          <p className="mb-3 text-meta text-ink-muted">
                            <Link to="/learning/plans" className="text-learning hover:underline">
                              {area.active_plans} study plan{area.active_plans === 1 ? '' : 's'} on the go
                            </Link>
                          </p>
                        ) : null}
                        {mine.length === 0 ? (
                          <p className="text-label text-ink-subtle">No topics in this area yet.</p>
                        ) : (
                          <div className="grid gap-2 sm:grid-cols-2">{mine.map(row)}</div>
                        )}
                      </Card>
                    </div>
                  </Reveal>
                )
              })}

              {unfiled.length > 0 && (
                <Reveal>
                  <Card title="Unfiled" subtitle="Topics not under an area" icon={Layers} accent="learning">
                    <div className="grid gap-2 sm:grid-cols-2">{unfiled.map(row)}</div>
                  </Card>
                </Reveal>
              )}

              {(summary.data?.by_topic.length ?? 0) > 0 && (
                <Reveal>
                  <Card title="Where the time went" subtitle="By topic, last 30 days" icon={Layers} accent="learning">
                    <TopicDistribution rows={summary.data!.by_topic} />
                  </Card>
                </Reveal>
              )}

              {(archived.data?.areas.length ?? 0) > 0 && (
                <Reveal>
                  <Card title="Archived areas" subtitle="Finished with, kept with every hour studied" icon={Archive} accent="learning">
                    <ul className="divide-y divide-line">
                      {archived.data!.areas.map((area) => (
                        <li key={area.id} className="flex items-center gap-3 py-2.5">
                          <span className={cn('shrink-0', accentText[toAccent(area.accent)])} aria-hidden>●</span>
                          <span className="min-w-0 flex-1">
                            <span className="block truncate text-label text-ink">{area.name}</span>
                            <span className="block truncate text-meta text-ink-subtle">
                              {hoursMinutes(area.total_minutes)} studied
                              {area.last_studied ? ` · last ${area.last_studied}` : ''}
                            </span>
                          </span>
                          <Button size="sm" variant="ghost" icon={RotateCcw} aria-label={`Restore ${area.name}`}
                                  disabled={saveArea.isPending}
                                  onClick={() => saveArea.mutate({ id: area.id, archived: false })}>
                            Restore
                          </Button>
                        </li>
                      ))}
                    </ul>
                  </Card>
                </Reveal>
              )}
            </RevealGroup>
          )
        }}
      </QueryBoundary>

      {/* Keyed and conditionally mounted so each editor seeds from whichever row
          you opened - one long-lived instance would keep the first row's values. */}
      {logging !== undefined && (
        <SessionLogger key={logging ?? 'new'} open topicId={logging} topics={allTopics}
                       onClose={() => setLogging(undefined)} />
      )}
      {editingArea !== undefined && (
        <AreaEditor key={editingArea?.id ?? 'new'} open area={editingArea}
                    onClose={() => setEditingArea(undefined)} />
      )}
      {editingTopic !== undefined && (
        <TopicEditor key={editingTopic?.id ?? 'new'} open topic={editingTopic}
                     areas={areas.data?.areas ?? []} onClose={() => setEditingTopic(undefined)} />
      )}
    </>
  )
}
