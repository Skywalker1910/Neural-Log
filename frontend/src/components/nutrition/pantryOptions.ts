import {
  Apple, Bean, Candy, Carrot, CupSoda, Droplet, Drumstick, Flame, Milk, Nut, Package, Wheat, type LucideIcon,
} from 'lucide-react'

import type { FoodCategory } from '../../api/types'

/**
 * The words the inventory and dish screens use, kept out of the components so
 * the .tsx files export components only.
 */

/** Category headings, in the order the inventory lists them (the server's order). */
export const CATEGORY_LABELS: Record<FoodCategory, string> = {
  vegetable: 'Vegetables',
  fruit: 'Fruit',
  dairy: 'Dairy',
  grain: 'Grains',
  legume: 'Legumes and pulses',
  protein: 'Protein',
  'nut-seed': 'Nuts and seeds',
  fat: 'Oils and fats',
  condiment: 'Spices and condiments',
  beverage: 'Drinks',
  sweet: 'Sweet things',
  prepared: 'Packaged and prepared',
}

/** One icon per category, for the inventory's category cards. */
export const CATEGORY_ICONS: Record<FoodCategory, LucideIcon> = {
  vegetable: Carrot,
  fruit: Apple,
  dairy: Milk,
  grain: Wheat,
  legume: Bean,
  protein: Drumstick,
  'nut-seed': Nut,
  fat: Droplet,
  condiment: Flame,
  beverage: CupSoda,
  sweet: Candy,
  prepared: Package,
}

export const CATEGORY_ORDER = Object.keys(CATEGORY_LABELS) as FoodCategory[]

/**
 * Suggested cuisine tags. Free text is stored, so anything else typed is kept
 * as it was typed; these are just one tap away.
 */
export const CUISINES = [
  'Indian', 'Japanese', 'Italian', 'Chinese', 'Mexican', 'Thai', 'Korean',
  'Mediterranean', 'Middle Eastern', 'American',
]

/** "1 medium · 180 g" or "per 100 g" - how one portion of a food reads. */
export function servingText(food: { serving_name: string | null; serving_grams: number | null; unit?: 'g' | 'ml' }): string {
  if (!food.serving_grams) return `per 100 ${food.unit ?? 'g'}`
  const unit = food.unit ?? 'g'
  return food.serving_name
    ? `${food.serving_name} · ${Math.round(food.serving_grams)} ${unit}`
    : `${Math.round(food.serving_grams)} ${unit} serving`
}
