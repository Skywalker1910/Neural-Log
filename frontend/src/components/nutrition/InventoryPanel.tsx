import { useMemo, useState } from 'react'
import { Eye, EyeOff, Package, PenLine, Pencil, Plus, ScanLine, Search, Trash2 } from 'lucide-react'

import type { Food, FoodCategory, InventoryItem } from '../../api/types'
import {
  useAddToInventory, useInventory, useRemoveInventoryItem, useUpdateInventoryItem,
} from '../../api/queries'
import { Badge } from '../ui/Badge'
import { Button } from '../ui/Button'
import { Card } from '../ui/Card'
import { EmptyState } from '../ui/EmptyState'
import { Modal } from '../ui/Modal'
import { QueryBoundary } from '../ui/QueryBoundary'
import { SkeletonGrid } from '../ui/Skeleton'
import { cn } from '../../lib/cn'
import { FoodPicker } from './FoodPicker'
import { CATEGORY_LABELS, CUISINES, servingText } from './pantryOptions'

interface InventoryPanelProps {
  /** Log one portion of an item: opens the picker on its portion step. */
  onLog: (food: Food) => void
  onScan: () => void
  onAddManually: () => void
  locked: boolean
}

const INPUT = 'w-full min-w-0 rounded-md border border-line bg-surface-base px-3 py-2 text-label text-ink outline-none focus:border-brand'

function TagEditor({ item, onClose }: { item: InventoryItem; onClose: () => void }) {
  const update = useUpdateInventoryItem()
  const [cuisine, setCuisine] = useState(item.cuisine ?? '')
  const [note, setNote] = useState(item.note ?? '')
  return (
    <Modal open onClose={onClose} title={item.food.name} description="A cuisine tag and a note, for finding it when you cook." size="sm">
      <form
        className="flex flex-col gap-3"
        onSubmit={(event) => {
          event.preventDefault()
          update.mutate({ id: item.id, cuisine: cuisine.trim() || null, note: note.trim() || null }, { onSuccess: onClose })
        }}
      >
        <label className="flex flex-col gap-1">
          <span className="text-meta text-ink-muted">Cuisine</span>
          <input value={cuisine} onChange={(event) => setCuisine(event.target.value)} list="inventory-cuisines" maxLength={30} className={INPUT} />
          <datalist id="inventory-cuisines">
            {CUISINES.map((option) => <option key={option} value={option} />)}
          </datalist>
        </label>
        <label className="flex flex-col gap-1">
          <span className="text-meta text-ink-muted">Note</span>
          <input value={note} onChange={(event) => setNote(event.target.value)} maxLength={200} placeholder="Where you buy it, what it is for" className={INPUT} />
        </label>
        <div className="flex justify-end gap-2">
          <Button type="button" variant="ghost" onClick={onClose}>Cancel</Button>
          <Button type="submit" variant="primary" loading={update.isPending}>Save</Button>
        </div>
      </form>
    </Modal>
  )
}

function ItemRow({ item, onLog, onEdit, locked }: {
  item: InventoryItem
  onLog: (food: Food) => void
  onEdit: (item: InventoryItem) => void
  locked: boolean
}) {
  const update = useUpdateInventoryItem()
  const remove = useRemoveInventoryItem()
  const { food } = item
  return (
    <div
      data-entity={`pantry_items:${item.id}`}
      className={cn(
        'flex min-w-0 items-center gap-2 rounded-md border border-line bg-surface-base px-3 py-2',
        item.hidden && 'opacity-60',
      )}
    >
      <span className="min-w-0 flex-1">
        <span className="flex min-w-0 items-center gap-1.5">
          <span className="truncate text-label text-ink">{food.name}</span>
          {item.cuisine && <Badge tone="neutral" className="shrink-0 capitalize">{item.cuisine}</Badge>}
        </span>
        <span className="block truncate text-meta text-ink-subtle">
          {Math.round(food.kcal_per_100g)} kcal/100{food.unit} · {servingText(food)}
          {item.note ? ` · ${item.note}` : ''}
        </span>
      </span>
      {item.hidden ? (
        <Button
          size="sm" variant="ghost" icon={Eye} aria-label={`Restore ${food.name}`} title="Restore"
          loading={update.isPending} onClick={() => update.mutate({ id: item.id, hidden: false })}
        />
      ) : (
        <>
          {!locked && (
            <Button size="sm" variant="ghost" icon={Plus} aria-label={`Log ${food.name}`} title="Log it"
                    onClick={() => onLog(food)} />
          )}
          <Button size="sm" variant="ghost" icon={Pencil} aria-label={`Edit ${food.name}`} title="Cuisine and note"
                  onClick={() => onEdit(item)} />
          {item.is_default ? (
            <Button
              size="sm" variant="ghost" icon={EyeOff} aria-label={`Hide ${food.name}`} title="Hide (you can restore it)"
              loading={update.isPending} onClick={() => update.mutate({ id: item.id, hidden: true })}
            />
          ) : (
            <Button
              size="sm" variant="ghost" icon={Trash2} aria-label={`Remove ${food.name}`} title="Remove"
              loading={remove.isPending} onClick={() => remove.mutate(item.id)}
            />
          )}
        </>
      )}
    </div>
  )
}

/**
 * What you keep at home.
 *
 * Starts with the staples everyone has (onions, milk, rice, dal), plus whatever
 * you add: from the library, a scanned label, or typed in. Things are grouped
 * by category because that is how a kitchen is looked through. A staple you
 * never buy is hidden rather than removed, so it can come back.
 */
export function InventoryPanel({ onLog, onScan, onAddManually, locked }: InventoryPanelProps) {
  const [search, setSearch] = useState('')
  const [category, setCategory] = useState<'' | FoodCategory>('')
  const [showHidden, setShowHidden] = useState(false)
  const [adding, setAdding] = useState(false)
  const [editing, setEditing] = useState<InventoryItem | null>(null)
  const query = useInventory({ q: search.trim(), include_hidden: showHidden })
  const add = useAddToInventory()

  const groups = useMemo(() => {
    const byCategory = new Map<FoodCategory, InventoryItem[]>()
    for (const item of query.data?.items ?? []) {
      if (category && item.food.category !== category) continue
      const list = byCategory.get(item.food.category) ?? []
      list.push(item)
      byCategory.set(item.food.category, list)
    }
    return [...byCategory.entries()]
  }, [query.data, category])

  return (
    <Card
      title="Inventory"
      subtitle="What you keep at home - eat it as it is, or cook with it"
      icon={Package}
      accent="lifestyle"
    >
      <div className="flex flex-col gap-3">
        <div className="flex flex-wrap gap-2">
          <Button size="sm" variant="primary" icon={Plus} onClick={() => setAdding(true)}>From the library</Button>
          <Button size="sm" variant="secondary" icon={ScanLine} onClick={onScan}>Scan a label</Button>
          <Button size="sm" variant="secondary" icon={PenLine} onClick={onAddManually}>Type it in</Button>
        </div>

        <label className="relative block">
          <Search size={16} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-ink-subtle" aria-hidden />
          <input
            type="search" value={search} onChange={(event) => setSearch(event.target.value)}
            placeholder="Search your inventory or a cuisine" aria-label="Search your inventory"
            className="w-full rounded-md border border-line bg-surface-base py-2 pl-9 pr-3 text-label text-ink outline-none focus:border-brand"
          />
        </label>

        {(query.data?.categories.length ?? 0) > 0 && (
          <div className="flex flex-wrap gap-1.5" role="group" aria-label="Category">
            {[{ category: '' as const, count: query.data?.items.filter((item) => !item.hidden).length ?? 0 },
              ...(query.data?.categories ?? [])].map((entry) => (
              <button
                key={entry.category || 'all'}
                type="button"
                aria-pressed={category === entry.category}
                onClick={() => setCategory(entry.category)}
                className={cn(
                  'rounded-full border px-3 py-1 text-meta transition-colors',
                  category === entry.category
                    ? 'border-lifestyle bg-lifestyle/15 text-lifestyle'
                    : 'border-line text-ink-muted hover:border-line-strong hover:text-ink',
                )}
              >
                {entry.category ? CATEGORY_LABELS[entry.category] : 'All'} {entry.count}
              </button>
            ))}
          </div>
        )}

        <QueryBoundary
          query={query}
          loading={<SkeletonGrid />}
          isEmpty={(data) => data.items.length === 0}
          empty={
            <EmptyState
              icon={Package}
              title={search ? 'Nothing in your inventory matches that' : 'Your inventory is empty'}
              description="Add what you keep at home from the library, scan a pack's label, or type it in."
            />
          }
        >
          {() => (
            <div className="flex flex-col gap-4">
              {groups.map(([name, items]) => (
                <section key={name} aria-label={CATEGORY_LABELS[name]}>
                  <h3 className="mb-2 text-meta uppercase tracking-wide text-ink-subtle">
                    {CATEGORY_LABELS[name]} <span className="tabular">{items.length}</span>
                  </h3>
                  <div className="grid gap-1.5 lg:grid-cols-2">
                    {items.map((item) => (
                      <ItemRow key={item.id} item={item} onLog={onLog} onEdit={setEditing} locked={locked} />
                    ))}
                  </div>
                </section>
              ))}
            </div>
          )}
        </QueryBoundary>

        {((query.data?.hidden_count ?? 0) > 0 || showHidden) && (
          <Button size="sm" variant="ghost" icon={showHidden ? EyeOff : Eye} className="self-start"
                  onClick={() => setShowHidden((value) => !value)}>
            {showHidden ? 'Hide hidden items' : `Show hidden items (${query.data?.hidden_count ?? 0})`}
          </Button>
        )}
      </div>

      {adding && (
        <FoodPicker
          open
          title="Add to your inventory"
          hideOrigins={['inventory', 'dish']}
          onClose={() => setAdding(false)}
          onSelect={(food) => add.mutate({ food_id: food.id }, { onSuccess: () => setAdding(false) })}
          onCreateFood={() => { setAdding(false); onAddManually() }}
        />
      )}
      {editing && <TagEditor key={editing.id} item={editing} onClose={() => setEditing(null)} />}
    </Card>
  )
}
