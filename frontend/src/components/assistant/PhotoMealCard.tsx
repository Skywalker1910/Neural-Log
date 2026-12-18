import { useState } from 'react'
import { createPortal } from 'react-dom'
import { Check, Layers, Plus, Search, Soup, X } from 'lucide-react'

import type { PhotoMealItem, PlateItem, ProposedAction } from '../../api/assistant'
import type { Food } from '../../api/types'
import { FoodPicker } from '../nutrition/FoodPicker'
import { Badge } from '../ui/Badge'
import { Button } from '../ui/Button'
import { cn } from '../../lib/cn'

const MEALS = ['breakfast', 'lunch', 'dinner', 'snack']

interface PhotoMealCardProps {
  action: ProposedAction
  /** Things on the plate that matched nothing, to pick a food for. */
  unmatched?: PlateItem[]
  saving: boolean
  error: string | null
  onSave: (actions: ProposedAction[]) => void
  onDiscard: () => void
  /** Told when the food search opens and closes, so a dialog around the card can ignore its own Escape. */
  onPickingChange?: (open: boolean) => void
  /** Placement from the host, e.g. the chat's indent under Pulse's avatar. */
  className?: string
}

/**
 * A meal read from a photo, to check before it is logged.
 *
 * ## Why it is not the ordinary Save card
 *
 * A plate is the one place where the list itself is a guess, not only the
 * numbers. The model can miss the dressing or name the beans wrong, so this
 * card lets the person take an ingredient out, add one it missed, and decide
 * whether the plate is one dish ("Shrimp rice bowl", one line in the meal and a
 * recipe behind it) or separate things (an apple and a coffee). Foods the app
 * did not know are marked as new, with estimated nutrition, because saving adds
 * them to the person's inventory.
 */
export function PhotoMealCard({
  action, unmatched = [], saving, error, onSave, onDiscard, onPickingChange, className,
}: PhotoMealCardProps) {
  const [meal, setMeal] = useState(String(action.meal ?? 'snack'))
  const [items, setItems] = useState<PhotoMealItem[]>(() =>
    ((action.items ?? []) as PhotoMealItem[]).map((item) => ({ ...item })))
  const [name, setName] = useState(String(action.name ?? ''))
  // Offered when the model named a dish; the person can switch either way.
  const [asDish, setAsDish] = useState(Boolean(action.as_dish))
  // The ingredient being added: a fresh one, or what an unplaced item was.
  const [picking, setPickingState] = useState<PlateItem | 'new' | null>(null)
  const setPicking = (next: PlateItem | 'new' | null) => {
    setPickingState(next)
    onPickingChange?.(next !== null)
  }
  const [unplaced, setUnplaced] = useState<PlateItem[]>(unmatched)

  const dishable = items.length >= 2
  const oneDish = asDish && dishable
  const fresh = items.filter((item) => item.origin === 'new').length

  function setGrams(index: number, raw: string) {
    setItems((current) => current.map((item, spot) => (spot === index ? { ...item, grams: Number(raw) || 0 } : item)))
  }

  function addFood(food: { id: number; name: string; serving_grams?: number | null }, from: PlateItem | null) {
    setItems((current) => [...current, {
      food_id: food.id, name: food.name, grams: from?.estimated_grams ?? food.serving_grams ?? 50,
      origin: 'added', new_food: null,
    }])
    if (from) setUnplaced((current) => current.filter((entry) => entry !== from))
    setPicking(null)
  }

  function save() {
    // A new food has no id until it is saved, which the generic item type
    // does not allow; the server (meal_photo._apply_photo_meal) expects it.
    const lines = items as unknown as ProposedAction['items']
    onSave([{ ...action, meal, name: name.trim(), as_dish: oneDish && Boolean(name.trim()), items: lines }])
  }

  const label = oneDish
    ? `Log ${name.trim() || 'dish'}`
    : `Log ${items.length} item${items.length === 1 ? '' : 's'}`

  return (
    <div className={cn('assistant-proposal min-w-0 rounded-md border border-brand/40 bg-surface-raised p-3', className)} aria-label="Meal from your photo" role="group">
      <div className="flex flex-wrap gap-1.5" role="group" aria-label="Which meal">
        {MEALS.map((option) => (
          <button
            key={option}
            type="button"
            aria-pressed={meal === option}
            onClick={() => setMeal(option)}
            className={cn(
              'min-h-9 rounded-full border px-3 text-meta capitalize transition-colors',
              meal === option ? 'border-nutrition bg-nutrition/15 text-nutrition' : 'border-line text-ink-muted hover:text-ink',
            )}
          >
            {option}
          </button>
        ))}
      </div>

      {dishable && (
        <div className="mt-3 grid grid-cols-2 gap-1 rounded-md border border-line p-1" role="group" aria-label="Log it as">
          {[
            { value: true, text: 'One dish', icon: Soup },
            { value: false, text: 'Separate items', icon: Layers },
          ].map(({ value, text, icon: Icon }) => (
            <button
              key={text}
              type="button"
              aria-pressed={asDish === value}
              onClick={() => setAsDish(value)}
              className={cn(
                'inline-flex min-h-9 items-center justify-center gap-1.5 rounded-sm text-meta transition-colors',
                asDish === value ? 'bg-surface-base text-ink' : 'text-ink-subtle hover:text-ink',
              )}
            >
              <Icon size={14} aria-hidden /> {text}
            </button>
          ))}
        </div>
      )}

      {oneDish && (
        <label className="mt-3 flex flex-col gap-1">
          <span className="text-caption text-ink-subtle">Dish name</span>
          <input
            value={name}
            onChange={(event) => setName(event.target.value.slice(0, 80))}
            placeholder="e.g. Shrimp rice bowl"
            className="min-h-10 w-full min-w-0 rounded-md border border-line bg-surface-base px-3 text-section text-ink focus:border-brand focus:outline-none"
          />
        </label>
      )}

      <p className="mt-3 text-caption text-ink-subtle">{oneDish ? 'Ingredients' : 'Items'}</p>
      <ul className="mt-1 flex flex-col gap-1.5" aria-label={oneDish ? 'Ingredients' : 'Items'}>
        {items.map((item, index) => (
          <li key={`${item.food_id ?? item.name}-${index}`} className="flex min-w-0 items-center gap-2">
            <span className="min-w-0 flex-1">
              <span className="block truncate text-meta text-ink">{item.name}</span>
              {item.origin === 'new' && (
                <Badge tone="warning" className="mt-0.5">New · estimated</Badge>
              )}
            </span>
            <label className="flex shrink-0 items-center gap-1 text-caption text-ink-subtle">
              <input
                type="number" inputMode="decimal" min={1} max={3000}
                aria-label={`${item.name} grams`}
                value={String(item.grams ?? '')}
                onChange={(event) => setGrams(index, event.target.value)}
                className="h-9 w-16 rounded-md border border-line bg-surface-base px-2 text-right text-meta text-ink focus:border-brand focus:outline-none"
              />
              g
            </label>
            <button
              type="button"
              aria-label={`Remove ${item.name}`}
              title="Remove"
              onClick={() => setItems((current) => current.filter((_, spot) => spot !== index))}
              className="inline-flex size-9 shrink-0 items-center justify-center rounded-md text-ink-subtle hover:bg-surface-base hover:text-ink"
            >
              <X size={15} aria-hidden />
            </button>
          </li>
        ))}
      </ul>

      <Button className="mt-2" size="sm" variant="ghost" icon={Plus} onClick={() => setPicking('new')}>
        Add an ingredient
      </Button>

      {unplaced.length > 0 && (
        <section aria-label="Not matched" className="mt-2 flex flex-col gap-2">
          <p className="text-caption text-ink-subtle">Pick what these were</p>
          {unplaced.map((item, index) => (
            <div key={`${item.name}-${index}`} className="flex min-w-0 flex-col gap-1.5 rounded-md border border-line bg-surface-base p-2">
              <p className="text-meta text-ink">{item.name} <span className="text-ink-subtle">· about {item.estimated_grams} g</span></p>
              <div className="flex flex-wrap gap-1.5">
                {item.suggestions.map((suggestion) => (
                  <button
                    key={suggestion.food_id}
                    type="button"
                    onClick={() => addFood({ id: suggestion.food_id, name: suggestion.name }, item)}
                    className="inline-flex min-h-9 max-w-full items-center rounded-full border border-line px-3 text-meta text-ink-muted hover:border-line-strong hover:text-ink"
                  >
                    <span className="truncate">{suggestion.name}</span>
                  </button>
                ))}
                <Button size="sm" variant="ghost" icon={Search} onClick={() => setPicking(item)}>Search</Button>
                <Button size="sm" variant="ghost" onClick={() => setUnplaced((current) => current.filter((entry) => entry !== item))}>
                  Leave out
                </Button>
              </div>
            </div>
          ))}
        </section>
      )}

      {fresh > 0 && (
        <p className="mt-2 text-caption text-ink-subtle">
          {fresh === 1 ? 'The new item goes' : `The ${fresh} new items go`} into your inventory with estimated nutrition you can correct there.
        </p>
      )}
      {error && <p className="mt-3 text-label text-danger">{error}</p>}

      <div className="mt-4 flex flex-wrap items-center gap-2">
        <Button variant="primary" size="sm" icon={Check} loading={saving}
                disabled={!items.length || items.some((item) => !(item.grams > 0))} onClick={save}>
          {label}
        </Button>
        <Button variant="ghost" size="sm" icon={X} onClick={onDiscard} disabled={saving}>Discard</Button>
      </div>

      {/* In a portal: the Pulse panel slides in with a transform, which would
          pin a fixed overlay to the panel instead of the screen. */}
      {picking && createPortal(
        <FoodPicker
          open
          title={picking === 'new' ? 'Add an ingredient' : `What was "${picking.name}"?`}
          onClose={() => setPicking(null)}
          onSelect={(food: Food) => addFood(food, picking === 'new' ? null : picking)}
        />,
        document.body,
      )}
    </div>
  )
}
