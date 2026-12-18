import { BookOpen, ChefHat, Pencil, Plus, Trash2 } from 'lucide-react'
import { Link } from 'react-router'

import type { Dish, Food } from '../../api/types'
import { useDeleteRecipe, useDishes } from '../../api/queries'
import { Badge } from '../ui/Badge'
import { Button } from '../ui/Button'
import { Card } from '../ui/Card'
import { EmptyState } from '../ui/EmptyState'
import { QueryBoundary } from '../ui/QueryBoundary'
import { SkeletonGrid } from '../ui/Skeleton'

interface DishesPanelProps {
  onBuild: () => void
  onEdit: (dish: Dish) => void
  /** Log a portion of the dish: opens the picker on its servings step. */
  onLog: (food: Food) => void
  locked: boolean
}

function Figure({ label, value }: { label: string; value: string }) {
  return (
    <span className="min-w-0">
      <span className="block tabular text-label text-ink">{value}</span>
      <span className="block text-caption text-ink-subtle">{label}</span>
    </span>
  )
}

/**
 * Things you make. A dish is built from inventory items (and anything else in
 * the library), cooked into servings, and logged a serving at a time - so it is
 * kept apart from the inventory, where a food is something you have rather
 * than something you made.
 */
export function DishesPanel({ onBuild, onEdit, onLog, locked }: DishesPanelProps) {
  const dishes = useDishes()
  const remove = useDeleteRecipe()

  return (
    <Card
      title="Dishes"
      subtitle="Made from your inventory, logged by the serving"
      icon={ChefHat}
      accent="lifestyle"
      action={<Button size="sm" variant="ghost" icon={Plus} onClick={onBuild}>New</Button>}
    >
      <QueryBoundary
        query={dishes}
        loading={<SkeletonGrid />}
        isEmpty={(data) => data.dishes.length === 0}
        empty={
          <EmptyState
            icon={ChefHat}
            title="No dishes yet"
            description="Pick what went into the pan from your inventory, say how many servings it made, and it becomes one entry to log."
            action={<Button variant="primary" icon={Plus} onClick={onBuild}>Build a dish</Button>}
          />
        }
      >
        {(data) => (
          <div className="flex flex-col gap-3">
            <div className="grid gap-2 lg:grid-cols-2">
              {data.dishes.map((dish) => (
                <article
                  key={dish.id}
                  data-entity={`recipes:${dish.id}`}
                  aria-label={dish.name}
                  className="flex min-w-0 flex-col gap-2 rounded-md border border-line bg-surface-base p-3"
                >
                  <div className="flex min-w-0 items-start gap-2">
                    <span className="min-w-0 flex-1">
                      <span className="flex min-w-0 items-center gap-1.5">
                        <span className="truncate text-label text-ink">{dish.name}</span>
                        {dish.cuisine && <Badge tone="neutral" className="shrink-0 capitalize">{dish.cuisine}</Badge>}
                      </span>
                      <span className="block truncate text-meta text-ink-subtle">
                        {dish.servings} serving{dish.servings === 1 ? '' : 's'} · {dish.ingredients.length} ingredient
                        {dish.ingredients.length === 1 ? '' : 's'}
                      </span>
                    </span>
                    {!locked && dish.food && (
                      <Button size="sm" variant="ghost" icon={Plus} aria-label={`Log ${dish.name}`} title="Log a serving"
                              onClick={() => dish.food && onLog({ ...dish.food, origin: 'dish' })} />
                    )}
                    <Button size="sm" variant="ghost" icon={Pencil} aria-label={`Edit ${dish.name}`} title="Edit"
                            onClick={() => onEdit(dish)} />
                    <Button size="sm" variant="ghost" icon={Trash2} aria-label={`Delete ${dish.name}`} title="Delete"
                            onClick={() => remove.mutate(dish.id)} />
                  </div>
                  {dish.per_serving && (
                    <div className="grid grid-cols-4 gap-2 border-t border-line pt-2">
                      <Figure label="kcal / serving" value={String(Math.round(dish.per_serving.kcal))} />
                      <Figure label="protein" value={`${Math.round(dish.per_serving.protein_g)} g`} />
                      <Figure label="carbs" value={`${Math.round(dish.per_serving.carbs_g)} g`} />
                      <Figure label="fat" value={`${Math.round(dish.per_serving.fat_g)} g`} />
                    </div>
                  )}
                  {dish.per_100g && (
                    <p className="text-caption text-ink-subtle">
                      {Math.round(dish.per_serving?.grams ?? 0)} g a serving · per 100 g {Math.round(dish.per_100g.kcal)} kcal,
                      {' '}{Math.round(dish.per_100g.protein_g)} g protein
                    </p>
                  )}
                </article>
              ))}
            </div>
            <Link to="/nutrition/book" className="inline-flex items-center gap-1.5 self-start text-meta text-ink-muted hover:text-ink">
              <BookOpen size={14} aria-hidden /> Open the recipe book
            </Link>
          </div>
        )}
      </QueryBoundary>
    </Card>
  )
}
