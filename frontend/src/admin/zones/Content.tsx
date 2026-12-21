import { useState } from 'react'
import { Archive, FileQuestion, PenLine, Plus } from 'lucide-react'

import { Badge } from '../../components/ui/Badge'
import { Button } from '../../components/ui/Button'
import { Card } from '../../components/ui/Card'
import { ConfirmationDialog } from '../../components/ui/ConfirmationDialog'
import { DataTable } from '../../components/ui/DataTable'
import { Field, Select, TextInput } from '../../components/ui/Field'
import { Modal } from '../../components/ui/Modal'
import { QueryBoundary } from '../../components/ui/QueryBoundary'
import { SkeletonGrid } from '../../components/ui/Skeleton'
import { failure } from '../api/client'
import { questionKey, useArchiveCoreQuestion, useCoreQuestions, useSaveCoreQuestion } from '../api/queries'
import type { CoreQuestion } from '../api/types'
import { ICON_KEYS, QUESTION_TYPES, draftFrom, emptyDraft, validateDraft, type QuestionDraft } from '../lib/survey'

/**
 * Content: the shared core survey everyone answers each evening.
 *
 * A change here changes the question for every account at once, which is why
 * it moved out of the main app (where it hung off the old admin bit). Archiving
 * keeps the answers people already gave; it asks for a fresh one-time code.
 */

type Notice = { tone: 'success' | 'error'; text: string }

const typeLabel = (type: string) => QUESTION_TYPES.find((option) => option.value === type)?.label ?? type

function Editor({ question, onClose, onDone }: {
  question: CoreQuestion | null
  onClose: () => void
  onDone: (notice: Notice) => void
}) {
  const save = useSaveCoreQuestion()
  const [draft, setDraft] = useState<QuestionDraft>(() => (question ? draftFrom(question) : emptyDraft()))
  const [errors, setErrors] = useState<Partial<Record<keyof QuestionDraft, string>>>({})
  const [serverError, setServerError] = useState<string | null>(null)
  const set = <K extends keyof QuestionDraft>(key: K, value: QuestionDraft[K]) => setDraft((current) => ({ ...current, [key]: value }))

  const submit = () => {
    const { input, errors: found } = validateDraft(draft)
    setErrors(found)
    setServerError(null)
    if (!input) return
    save.mutate({ id: question ? questionKey(question) : null, input }, {
      onSuccess: () => {
        onDone({ tone: 'success', text: question ? `“${input.name}” is updated for everyone.` : `“${input.name}” is added to everyone's survey.` })
        onClose()
      },
      onError: (error) => setServerError(failure(error, 'The question could not be saved.')),
    })
  }

  return (
    <Modal
      open
      onClose={() => !save.isPending && onClose()}
      title={question ? 'Edit question' : 'New core question'}
      description="Core questions are asked of every account. A change applies to everyone at once."
      size="md"
      footer={
        <>
          <Button variant="ghost" disabled={save.isPending} onClick={onClose}>Cancel</Button>
          <Button variant="primary" loading={save.isPending} onClick={submit}>{question ? 'Save' : 'Add question'}</Button>
        </>
      }
    >
      <div className="flex flex-col gap-4">
        <Field label="Question" error={errors.name}>
          {(id) => <TextInput id={id} value={draft.name} maxLength={220} onChange={(event) => set('name', event.target.value)} />}
        </Field>
        <div className="grid gap-4 sm:grid-cols-3">
          <Field label="Type" hint={QUESTION_TYPES.find((option) => option.value === draft.type)?.hint}>
            {(id) => (
              <Select id={id} value={draft.type} onChange={(event) => set('type', event.target.value as QuestionDraft['type'])}>
                {QUESTION_TYPES.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}
              </Select>
            )}
          </Field>
          <Field label="Icon">
            {(id) => (
              <Select id={id} value={draft.icon} onChange={(event) => set('icon', event.target.value)}>
                {ICON_KEYS.map((key) => <option key={key} value={key}>{key}</option>)}
              </Select>
            )}
          </Field>
          <Field label="Weight" error={errors.weight} hint={draft.type === 'rating' ? 'Ratings are never scored' : '0 to 5'}>
            {(id) => (
              <TextInput id={id} type="number" min={0} max={5} step={1} inputMode="numeric"
                         disabled={draft.type === 'rating'} value={draft.type === 'rating' ? '0' : draft.weight}
                         onChange={(event) => set('weight', event.target.value)} />
            )}
          </Field>
        </div>
        {draft.type === 'time' && (
          <Field label="Options" hint="One per line, at least two" error={errors.options}>
            {(id) => (
              <textarea id={id} rows={4} value={draft.options} onChange={(event) => set('options', event.target.value)}
                        className="w-full resize-y rounded-md border border-line bg-surface-base px-3 py-2 text-label text-ink outline-none transition-colors duration-200 ease-apple hover:border-line-strong focus:border-brand" />
            )}
          </Field>
        )}
        {serverError && <p role="alert" className="text-label text-danger">{serverError}</p>}
      </div>
    </Modal>
  )
}

export function Content() {
  const query = useCoreQuestions()
  const archive = useArchiveCoreQuestion()
  const [editing, setEditing] = useState<CoreQuestion | 'new' | null>(null)
  const [archiving, setArchiving] = useState<CoreQuestion | null>(null)
  const [notice, setNotice] = useState<Notice | null>(null)

  const confirmArchive = () => {
    if (!archiving) return
    const question = archiving
    archive.mutate(questionKey(question), {
      onSuccess: () => { setArchiving(null); setNotice({ tone: 'success', text: `“${question.name}” is archived. Past answers are kept.` }) },
      onError: (error) => { setArchiving(null); setNotice({ tone: 'error', text: failure(error, 'The question could not be archived.') }) },
    })
  }

  const weightTotal = (query.data?.questions ?? []).filter((q) => q.type !== 'rating').reduce((sum, q) => sum + (q.weight || 0), 0)

  return (
    <Card
      title="Core survey"
      subtitle={query.data ? `${query.data.questions.length} questions · ${weightTotal} weight points in a perfect day` : 'Loading…'}
      icon={FileQuestion}
      accent="fitness"
      action={<Button size="sm" variant="primary" icon={Plus} onClick={() => setEditing('new')}>New question</Button>}
      bodyClassName="px-3 py-2 sm:px-4"
    >
      {notice && (
        <p role="status" className={notice.tone === 'success' ? 'mb-2 px-2 text-label text-success' : 'mb-2 px-2 text-label text-danger'}>
          {notice.text}
        </p>
      )}
      <QueryBoundary query={query} loading={<SkeletonGrid />}>
        {(data) => (
          <DataTable<CoreQuestion>
            caption="Core survey questions"
            rowKey={(row) => String(questionKey(row))}
            rows={data.questions}
            empty={<p className="px-2 py-4 text-label text-ink-subtle">No core questions. Add one to start the shared survey.</p>}
            columns={[
              { key: 'name', header: 'Question', render: (row) => (
                <div className="min-w-[10rem]">
                  <p className="text-label text-ink">{row.name}</p>
                  {row.options && row.options.length > 0 && (
                    <p className="mt-0.5 text-meta text-ink-subtle">{row.options.join(' · ')}</p>
                  )}
                </div>
              ) },
              { key: 'type', header: 'Type', hideBelow: 'sm', render: (row) => <Badge tone="neutral">{typeLabel(row.type)}</Badge> },
              { key: 'icon', header: 'Icon', hideBelow: 'md', render: (row) => <code className="text-meta text-ink-muted">{row.icon}</code> },
              { key: 'weight', header: 'Weight', align: 'right', render: (row) => row.weight },
              { key: 'actions', header: <span className="sr-only">Actions</span>, align: 'right', render: (row) => (
                <div className="flex justify-end gap-1.5">
                  <Button size="sm" variant="ghost" icon={PenLine} aria-label={`Edit ${row.name}`} onClick={() => setEditing(row)} />
                  <Button size="sm" variant="ghost" icon={Archive} aria-label={`Archive ${row.name}`} onClick={() => setArchiving(row)} />
                </div>
              ) },
            ]}
          />
        )}
      </QueryBoundary>

      {editing !== null && (
        <Editor key={editing === 'new' ? 'new' : String(questionKey(editing))} question={editing === 'new' ? null : editing}
                onClose={() => setEditing(null)} onDone={setNotice} />
      )}

      <ConfirmationDialog
        open={archiving !== null}
        onCancel={() => !archive.isPending && setArchiving(null)}
        onConfirm={confirmArchive}
        busy={archive.isPending}
        destructive
        title={archiving ? `Archive “${archiving.name}”?` : 'Archive?'}
        description="It leaves everyone's survey from today. Answers already given stay in their history."
        confirmLabel="Archive question"
      />
    </Card>
  )
}
