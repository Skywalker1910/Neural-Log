import { useState } from 'react'
import { ArrowLeft, Brain, Check, Pencil, Pin, PinOff, Plus, Sparkles, Trash2, X } from 'lucide-react'
import { Link } from 'react-router'

import {
  MEMORY_KINDS, useAddMemory, useDeleteMemory, useForgetEverything, useMemories, useUpdateMemory,
  type Memory, type MemoryKind,
} from '../api/memory'
import { ApiError } from '../api/client'
import { PageHeader } from '../components/layout/PageHeader'
import { Badge } from '../components/ui/Badge'
import { Button } from '../components/ui/Button'
import { Card } from '../components/ui/Card'
import { ConfirmationDialog } from '../components/ui/ConfirmationDialog'
import { EmptyState } from '../components/ui/EmptyState'
import { Field, Select, TextInput } from '../components/ui/Field'
import { Modal } from '../components/ui/Modal'
import { QueryBoundary } from '../components/ui/QueryBoundary'
import { SkeletonGrid } from '../components/ui/Skeleton'

const SOURCE_LABEL: Record<Memory['source'], string> = {
  said: 'You told Pulse',
  inferred: 'Pulse noticed',
  manual: 'Added by you',
}

function errorText(error: unknown, fallback: string) {
  return error instanceof ApiError ? error.message : fallback
}

function KindSelect({ id, value, onChange }: { id: string; value: MemoryKind; onChange: (kind: MemoryKind) => void }) {
  return (
    <Select id={id} value={value} onChange={(event) => onChange(event.target.value as MemoryKind)}>
      {MEMORY_KINDS.map((kind) => (
        <option key={kind.value} value={kind.value}>{kind.label}</option>
      ))}
    </Select>
  )
}

/** A line to type something in yourself: the "manual" source. */
function AddMemory() {
  const add = useAddMemory()
  const [text, setText] = useState('')
  const [kind, setKind] = useState<MemoryKind>('preference')

  const submit = () => {
    if (!text.trim()) return
    add.mutate({ text: text.trim(), kind }, { onSuccess: () => setText('') })
  }

  return (
    <Card title="Add a memory" subtitle="Something Pulse should always know" icon={Plus} accent="brand">
      <form
        className="flex flex-col gap-3 sm:flex-row sm:items-end"
        onSubmit={(event) => { event.preventDefault(); submit() }}
      >
        <Field label="Memory" className="min-w-0 flex-1">
          {(id) => (
            <TextInput id={id} maxLength={200} placeholder="Vegetarian, but eats eggs"
                       value={text} onChange={(event) => setText(event.target.value)} />
          )}
        </Field>
        <Field label="Kind" className="sm:w-48">
          {(id) => <KindSelect id={id} value={kind} onChange={setKind} />}
        </Field>
        <Button type="submit" variant="primary" icon={Plus} loading={add.isPending} disabled={!text.trim()}>
          Add
        </Button>
      </form>
      {add.isError && <p className="mt-3 text-label text-danger">{errorText(add.error, 'Could not add that.')}</p>}
    </Card>
  )
}

/** Suggestions: kept or dismissed, never used until kept. */
function Suggestions({ items }: { items: Memory[] }) {
  const update = useUpdateMemory()
  return (
    <Card title="Suggested by Pulse" subtitle="Not used until you keep them" icon={Sparkles} accent="brand">
      <ul className="flex flex-col divide-y divide-line">
        {items.map((item) => (
          <li key={item.id} className="flex flex-col gap-2 py-3 first:pt-0 last:pb-0 sm:flex-row sm:items-start">
            <div className="min-w-0 flex-1">
              <p className="break-words text-label text-ink">{item.text}</p>
              {item.evidence && (
                <p className="mt-0.5 break-words text-meta text-ink-subtle">{item.evidence}</p>
              )}
            </div>
            <div className="flex shrink-0 gap-2">
              <Button size="sm" variant="primary" icon={Check} aria-label={`Keep: ${item.text}`}
                      onClick={() => update.mutate({ id: item.id, status: 'confirmed' })}>
                Keep
              </Button>
              <Button size="sm" variant="ghost" icon={X} aria-label={`Dismiss: ${item.text}`}
                      onClick={() => update.mutate({ id: item.id, status: 'dismissed' })}>
                Dismiss
              </Button>
            </div>
          </li>
        ))}
      </ul>
    </Card>
  )
}

function EditMemory({ memory, onClose }: { memory: Memory; onClose: () => void }) {
  const update = useUpdateMemory()
  const [text, setText] = useState(memory.text)
  const [kind, setKind] = useState<MemoryKind>(memory.kind)

  return (
    <Modal
      open
      onClose={onClose}
      title="Edit memory"
      size="sm"
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>Cancel</Button>
          <Button
            variant="primary"
            loading={update.isPending}
            disabled={!text.trim()}
            onClick={() => update.mutate({ id: memory.id, text: text.trim(), kind }, { onSuccess: onClose })}
          >
            Save
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-4">
        <Field label="Memory">
          {(id) => <TextInput id={id} maxLength={200} value={text} onChange={(event) => setText(event.target.value)} />}
        </Field>
        <Field label="Kind">
          {(id) => <KindSelect id={id} value={kind} onChange={setKind} />}
        </Field>
        {update.isError && <p className="text-label text-danger">{errorText(update.error, 'Could not save that.')}</p>}
      </div>
    </Modal>
  )
}

function MemoryRow({ item, onEdit }: { item: Memory; onEdit: () => void }) {
  const update = useUpdateMemory()
  const remove = useDeleteMemory()
  return (
    <li className="flex items-start gap-2 py-3 first:pt-0 last:pb-0">
      <div className="min-w-0 flex-1">
        <p className="break-words text-label text-ink">{item.text}</p>
        <p className="mt-1 flex flex-wrap items-center gap-1.5 text-meta text-ink-subtle">
          {item.pinned && <Badge tone="brand">Pinned</Badge>}
          <span>{SOURCE_LABEL[item.source]}</span>
        </p>
      </div>
      <Button size="sm" variant="ghost" icon={item.pinned ? PinOff : Pin} className="shrink-0"
              aria-label={`${item.pinned ? 'Unpin' : 'Pin'}: ${item.text}`} aria-pressed={item.pinned}
              onClick={() => update.mutate({ id: item.id, pinned: !item.pinned })} />
      <Button size="sm" variant="ghost" icon={Pencil} className="shrink-0"
              aria-label={`Edit: ${item.text}`} onClick={onEdit} />
      <Button size="sm" variant="ghost" icon={Trash2} className="shrink-0"
              aria-label={`Delete: ${item.text}`} loading={remove.isPending}
              onClick={() => remove.mutate(item.id)} />
    </li>
  )
}

function MemoryList({ memories }: { memories: Memory[] }) {
  const [editing, setEditing] = useState<Memory | null>(null)
  const [confirming, setConfirming] = useState(false)
  const forget = useForgetEverything()

  const suggested = memories.filter((item) => item.status === 'suggested')
  const confirmed = memories.filter((item) => item.status === 'confirmed')

  return (
    <div className="flex flex-col gap-4">
      {suggested.length > 0 && <Suggestions items={suggested} />}

      {confirmed.length === 0 ? (
        <Card>
          <EmptyState
            icon={Brain}
            title="Nothing remembered yet"
            description={'Tell Pulse something like "remember I\'m vegetarian", or add one below. '
              + 'Pulse uses these quietly so you do not have to repeat yourself.'}
          />
        </Card>
      ) : (
        MEMORY_KINDS.map((kind) => {
          const items = confirmed.filter((item) => item.kind === kind.value)
          if (!items.length) return null
          return (
            <Card key={kind.value} title={kind.label} subtitle={`${items.length} remembered`}>
              <ul className="flex flex-col divide-y divide-line">
                {items.map((item) => <MemoryRow key={item.id} item={item} onEdit={() => setEditing(item)} />)}
              </ul>
            </Card>
          )
        })
      )}

      <AddMemory />

      {memories.length > 0 && (
        <div className="flex flex-col items-start gap-2">
          <Button variant="danger" icon={Trash2} onClick={() => setConfirming(true)}>
            Forget everything
          </Button>
          {forget.isError && <p className="text-label text-danger">Could not clear your memories. Try again.</p>}
        </div>
      )}

      {editing && <EditMemory key={editing.id} memory={editing} onClose={() => setEditing(null)} />}
      <ConfirmationDialog
        open={confirming}
        title="Forget everything?"
        description={`Pulse will forget all ${memories.length} memories and suggestions. This cannot be undone.`}
        confirmLabel="Forget everything"
        destructive
        busy={forget.isPending}
        onCancel={() => setConfirming(false)}
        onConfirm={() => forget.mutate(undefined, { onSuccess: () => setConfirming(false) })}
      />
    </div>
  )
}

/**
 * Everything Pulse remembers about you, and every way to change it.
 *
 * Memories are only ever used if they are confirmed, and every one is here to
 * edit, pin or delete - an assistant that knows things about you should show
 * you what it knows.
 */
export function PulseMemory() {
  const query = useMemories()

  return (
    <>
      <PageHeader
        title="What Pulse remembers"
        description="Things Pulse uses so you do not have to repeat yourself. Only you can see them."
        icon={Brain}
        accent="brand"
        actions={
          <Link to="/settings?zone=pulse" className="flex items-center gap-2 text-meta text-ink-muted hover:text-ink">
            <ArrowLeft size={16} aria-hidden /> Settings
          </Link>
        }
      />

      <QueryBoundary query={query} loading={<SkeletonGrid />}>
        {(data) => <MemoryList memories={data.memories} />}
      </QueryBoundary>
    </>
  )
}
