import { Fragment, useMemo, useState, useSyncExternalStore } from 'react'
import { useLocation } from 'react-router'
import {
  ChevronDown, Ellipsis, Eye, EyeOff, Package, PenLine, Pencil, Plus, ScanLine, Search, Trash2,
} from 'lucide-react'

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
import { CATEGORY_ICONS, CATEGORY_LABELS, CUISINES, servingText } from './pantryOptions'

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
  // Edit and hide are occasional; tucked away so a list of 14 reads as a list.
  const [more, setMore] = useState(false)
  const { food } = item
  return (
    <li
      data-entity={`pantry_items:${item.id}`}
      className={cn('flex min-w-0 flex-col rounded-md px-2 py-1.5 hover:bg-surface-base', item.hidden && 'opacity-60')}
    >
      <div className="flex min-w-0 items-center gap-1">
        <span className="min-w-0 flex-1">
          <span className="flex min-w-0 items-center gap-1.5">
            <span className="truncate text-label text-ink">{food.name}</span>
            {item.cuisine && <Badge tone="neutral" className="shrink-0 capitalize">{item.cuisine}</Badge>}
          </span>
          <span className="block truncate text-caption text-ink-subtle">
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
            <Button size="sm" variant={more ? 'secondary' : 'ghost'} icon={Ellipsis} aria-label={`More for ${food.name}`}
                    aria-expanded={more} title="More" onClick={() => setMore((open) => !open)} />
          </>
        )}
      </div>
      {more && !item.hidden && (
        <div className="mt-1 flex flex-wrap justify-end gap-1.5">
          <Button size="sm" variant="ghost" icon={Pencil} aria-label={`Edit ${food.name}`}
                  onClick={() => { setMore(false); onEdit(item) }}>
            Cuisine and note
          </Button>
          {item.is_default ? (
            <Button
              size="sm" variant="ghost" icon={EyeOff} aria-label={`Hide ${food.name}`} title="Hide (you can restore it)"
              loading={update.isPending} onClick={() => update.mutate({ id: item.id, hidden: true })}
            >
              Hide
            </Button>
          ) : (
            <Button
              size="sm" variant="ghost" icon={Trash2} aria-label={`Remove ${food.name}`}
              loading={remove.isPending} onClick={() => remove.mutate(item.id)}
            >
              Remove
            </Button>
          )}
        </div>
      )}
    </li>
  )
}

/** How many category cards sit in a row - the same breakpoints the grid uses. */
const WIDE = '(min-width: 1024px)'
const NARROW = '(min-width: 380px)'

function subscribe(onChange: () => void) {
  const queries = [window.matchMedia(WIDE), window.matchMedia(NARROW)]
  queries.forEach((query) => query.addEventListener('change', onChange))
  return () => queries.forEach((query) => query.removeEventListener('change', onChange))
}

function useColumns() {
  return useSyncExternalStore(
    subscribe,
    () => (window.matchMedia(WIDE).matches ? 3 : window.matchMedia(NARROW).matches ? 2 : 1),
    () => 2,
  )
}

const panelId = (category: FoodCategory) => `inventory-${category}`

/** One category's tile. It never moves: opening it shows the items below its row, and closes any other. */
function CategoryTile({ category, items, open, onToggle }: {
  category: FoodCategory
  items: InventoryItem[]
  open: boolean
  onToggle: () => void
}) {
  const Icon = CATEGORY_ICONS[category] ?? Package
  const shown = items.filter((item) => !item.hidden)
  const preview = shown.slice(0, 3).map((item) => item.food.name).join(', ')
  const rest = shown.length - 3
  return (
    <button
      type="button"
      aria-expanded={open}
      aria-controls={panelId(category)}
      onClick={onToggle}
      className={cn(
        'flex min-h-11 w-full min-w-0 flex-col gap-2 rounded-lg border bg-surface-base p-3 text-left transition-colors',
        open ? 'border-lifestyle/60' : 'border-line hover:border-line-strong',
      )}
    >
      <span className="flex w-full items-center justify-between gap-3">
        <Icon size={20} className="shrink-0 text-lifestyle" aria-hidden />
        <span className="flex items-center gap-1 text-meta text-ink-subtle">
          <span className="tabular">{items.length}</span>
          <ChevronDown size={16} aria-hidden className={cn('transition-transform', open && 'rotate-180')} />
        </span>
      </span>
      <span className="min-w-0">
        <span className="block text-label font-semibold leading-snug text-ink">{CATEGORY_LABELS[category]}</span>
        <span className="mt-0.5 line-clamp-2 text-caption text-ink-subtle">
          {preview}{rest > 0 ? ` +${rest} more` : ''}
        </span>
      </span>
    </button>
  )
}

/** The items of an open category, full width under the row its tile is in. */
function CategoryItems({ category, children }: { category: FoodCategory; children: React.ReactNode }) {
  const label = CATEGORY_LABELS[category]
  return (
    <section id={panelId(category)} aria-label={label} className="min-w-0 rounded-lg border border-line-strong bg-surface-base">
      <h3 className="flex items-center gap-2 border-b border-line px-3 py-2 text-label font-semibold text-ink">
        {label}
      </h3>
      <ul className="grid gap-x-3 gap-y-0.5 px-1 py-2 lg:grid-cols-2">{children}</ul>
    </section>
  )
}

/**
 * What you keep at home.
 *
 * Starts with the staples everyone has (onions, milk, rice, dal), plus whatever
 * you add: from the library, a scanned label, or typed in. Things are grouped
 * by category because that is how a kitchen is looked through - and shown as a
 * short card per category that opens to its items, because 60-odd staples
 * listed at once buried the few things anyone was looking for. A staple you
 * never buy is hidden rather than removed, so it can come back.
 */
export function InventoryPanel({ onLog, onScan, onAddManually, locked }: InventoryPanelProps) {
  const [search, setSearch] = useState('')
  // One category open at a time: opening another closes the last, so the page
  // never grows into a stack of lists. Undefined until the person picks one,
  // and again after a new search - then the defaults below decide.
  const [chosen, setChosen] = useState<FoodCategory | null | undefined>(undefined)
  const location = useLocation()
  const [showHidden, setShowHidden] = useState(false)
  const [adding, setAdding] = useState(false)
  const [editing, setEditing] = useState<InventoryItem | null>(null)
  const query = useInventory({ q: search.trim(), include_hidden: showHidden })
  const add = useAddToInventory()

  const groups = useMemo(() => {
    const byCategory = new Map<FoodCategory, InventoryItem[]>()
    for (const item of query.data?.items ?? []) {
      const list = byCategory.get(item.food.category) ?? []
      list.push(item)
      byCategory.set(item.food.category, list)
    }
    return [...byCategory.entries()]
  }, [query.data])

  // Pulse links here with ?highlight=pantry_items:N after adding something;
  // that item's category opens so the row it flashes is on screen.
  const highlighted = useMemo(() => {
    const ids = new Set((new URLSearchParams(location.search).get('highlight') ?? '')
      .split(',').filter((key) => key.startsWith('pantry_items:')).map((key) => Number(key.split(':')[1])))
    return (query.data?.items ?? []).find((item) => ids.has(item.id))?.food.category ?? null
  }, [location.search, query.data])

  const searching = search.trim() !== ''
  // By default: the category Pulse pointed at, or while searching the first
  // one with a match (the others with matches show as tiles).
  const present = (name: FoodCategory | null | undefined) => groups.some(([group]) => group === name)
  const openCategory = chosen !== undefined && (chosen === null || present(chosen))
    ? chosen
    : highlighted ?? (searching ? groups[0]?.[0] ?? null : null)
  const isOpen = (name: FoodCategory) => openCategory === name
  const columns = useColumns()
  // Tiles in fixed rows; an open tile's items go under its own row, so opening
  // one never moves another.
  const rows = useMemo(() => {
    const chunks: (typeof groups)[] = []
    for (let start = 0; start < groups.length; start += columns) chunks.push(groups.slice(start, start + columns))
    return chunks
  }, [groups, columns])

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
            type="search" value={search} onChange={(event) => { setSearch(event.target.value); setChosen(undefined) }}
            placeholder="Search your inventory or a cuisine" aria-label="Search your inventory"
            className="w-full rounded-md border border-line bg-surface-base py-2 pl-9 pr-3 text-label text-ink outline-none focus:border-brand"
          />
        </label>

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
            <div className="flex flex-col gap-2">
              {rows.map((row) => (
                <Fragment key={row.map(([name]) => name).join()}>
                  <div className="grid grid-cols-1 gap-2 min-[380px]:grid-cols-2 lg:grid-cols-3">
                    {row.map(([name, items]) => (
                      <CategoryTile
                        key={name}
                        category={name}
                        items={items}
                        open={isOpen(name)}
                        onToggle={() => setChosen(isOpen(name) ? null : name)}
                      />
                    ))}
                  </div>
                  {row.filter(([name]) => isOpen(name)).map(([name, items]) => (
                    <CategoryItems key={`items-${name}`} category={name}>
                      {items.map((item) => (
                        <ItemRow key={item.id} item={item} onLog={onLog} onEdit={setEditing} locked={locked} />
                      ))}
                    </CategoryItems>
                  ))}
                </Fragment>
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
