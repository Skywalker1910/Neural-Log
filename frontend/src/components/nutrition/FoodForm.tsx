import { useState } from 'react'

import type { FoodCategory } from '../../api/types'
import { useCreateFood } from '../../api/queries'
import { Button } from '../ui/Button'
import { Modal } from '../ui/Modal'
import { CATEGORY_LABELS, CATEGORY_ORDER, CUISINES } from './pantryOptions'

const INPUT = 'w-full min-w-0 rounded-md border border-line bg-surface-base px-3 py-2 text-label text-ink outline-none focus:border-brand'

/**
 * Type a food in by hand: something the library does not carry and the label
 * scanner could not read.
 *
 * It joins the inventory as it is saved, because typing in a pack of noodles is
 * how somebody says they have it. The serving is what makes it loggable as
 * "1 pack" rather than in grams worked out in their head.
 */
export function FoodForm({ open, onClose }: { open: boolean; onClose: () => void }) {
  const create = useCreateFood()
  const [form, setForm] = useState({
    name: '', category: 'prepared' as FoodCategory, cuisine: '',
    kcal_per_100g: '', protein_per_100g: '', carbs_per_100g: '', fat_per_100g: '', fibre_per_100g: '',
    serving_name: '', serving_grams: '', countable: false,
  })
  const [error, setError] = useState<string | null>(null)

  const set = (key: keyof typeof form) =>
    (event: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) =>
      setForm((current) => ({ ...current, [key]: event.target.value }))

  function submit(event: React.FormEvent) {
    event.preventDefault()
    if (!form.name.trim() || form.kcal_per_100g === '') return
    setError(null)
    const servingGrams = Number(form.serving_grams) || null
    create.mutate(
      {
        name: form.name.trim(),
        category: form.category,
        cuisine: form.cuisine.trim() || null,
        kcal_per_100g: Number(form.kcal_per_100g),
        protein_per_100g: Number(form.protein_per_100g) || 0,
        carbs_per_100g: Number(form.carbs_per_100g) || 0,
        fat_per_100g: Number(form.fat_per_100g) || 0,
        fibre_per_100g: Number(form.fibre_per_100g) || 0,
        serving_name: form.serving_name.trim() || null,
        serving_grams: servingGrams,
        is_countable: form.countable && servingGrams != null,
      },
      {
        onSuccess: onClose,
        onError: (failure) => setError(failure instanceof Error ? failure.message : 'Could not save that.'),
      },
    )
  }

  return (
    <Modal
      open={open}
      onClose={onClose}
      title="Custom food"
      description="For something the library does not carry. Values are per 100 g, the way packaging states them. It goes into your inventory."
    >
      <form onSubmit={submit} className="flex flex-col gap-3">
        <label className="flex flex-col gap-1">
          <span className="text-meta text-ink-muted">Name</span>
          <input value={form.name} required autoFocus onChange={set('name')} placeholder="Overnight oats" className={INPUT} />
        </label>

        <div className="grid grid-cols-2 gap-3">
          <label className="flex min-w-0 flex-col gap-1">
            <span className="text-meta text-ink-muted">Category</span>
            <select value={form.category} onChange={set('category')} className={INPUT}>
              {CATEGORY_ORDER.map((category) => (
                <option key={category} value={category}>{CATEGORY_LABELS[category]}</option>
              ))}
            </select>
          </label>
          <label className="flex min-w-0 flex-col gap-1">
            <span className="text-meta text-ink-muted">Cuisine (optional)</span>
            <input value={form.cuisine} onChange={set('cuisine')} list="food-form-cuisines" maxLength={30} className={INPUT} />
            <datalist id="food-form-cuisines">
              {CUISINES.map((cuisine) => <option key={cuisine} value={cuisine} />)}
            </datalist>
          </label>
        </div>

        <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
          {([
            ['kcal_per_100g', 'Calories'],
            ['protein_per_100g', 'Protein (g)'],
            ['carbs_per_100g', 'Carbs (g)'],
            ['fat_per_100g', 'Fat (g)'],
            ['fibre_per_100g', 'Fibre (g)'],
          ] as const).map(([key, label]) => (
            <label key={key} className="flex min-w-0 flex-col gap-1">
              <span className="text-meta text-ink-muted">{label}</span>
              <input
                type="number" min="0" step="0.1" inputMode="decimal"
                value={form[key]} onChange={set(key)}
                required={key === 'kcal_per_100g'}
                className={`${INPUT} tabular`}
              />
            </label>
          ))}
        </div>

        <div className="grid grid-cols-2 gap-3">
          <label className="flex min-w-0 flex-col gap-1">
            <span className="text-meta text-ink-muted">One serving is</span>
            <input value={form.serving_name} onChange={set('serving_name')} placeholder="1 pack" className={INPUT} />
          </label>
          <label className="flex min-w-0 flex-col gap-1">
            <span className="text-meta text-ink-muted">Which weighs (g)</span>
            <input type="number" min="0" step="1" inputMode="decimal" value={form.serving_grams}
                   onChange={set('serving_grams')} className={`${INPUT} tabular`} />
          </label>
        </div>
        <label className="flex items-center gap-2 text-label text-ink-muted">
          <input
            type="checkbox" checked={form.countable}
            onChange={(event) => setForm((current) => ({ ...current, countable: event.target.checked }))}
          />
          Log it by the count ("2 packs") rather than by weight
        </label>

        {error && <p className="text-label text-danger">{error}</p>}
        <div className="flex justify-end gap-2 pt-1">
          <Button type="button" variant="ghost" onClick={onClose}>Cancel</Button>
          <Button type="submit" variant="primary" loading={create.isPending}>Save</Button>
        </div>
      </form>
    </Modal>
  )
}
