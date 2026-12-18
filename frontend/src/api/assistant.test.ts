import { describe, expect, it } from 'vitest'

import { combinedMealMessage, visibleText, type AssistantCardOption } from './assistant'

const option = (label: string, items: [number, string, number][]): AssistantCardOption => ({
  label, value: label, items: items.map(([food_id, name, grams]) => ({ food_id, name, grams })),
})

const coffee = option('Black coffee', [[3, 'Black coffee', 250]])
const eggs = option('Boiled eggs', [[7, 'Boiled eggs', 100]])
const porridge = option('Oats, Banana', [[5, 'Oats', 60], [9, 'Banana', 120]])
const oats = option('Oats', [[5, 'Oats', 40.5]])

describe('a meal picked from several options', () => {
  it('is one message with every item in one tag', () => {
    expect(combinedMealMessage('breakfast', '2026-12-16', [coffee, eggs, porridge])).toBe(
      'Breakfast: Black coffee 250 g, Boiled eggs 100 g, Oats 60 g, Banana 120 g ' +
      '[[meal=breakfast date=2026-12-16 items=3:250,7:100,5:60,9:120]]',
    )
  })

  it('adds the grams when the same food is picked twice', () => {
    expect(combinedMealMessage('breakfast', '2026-12-16', [porridge, oats])).toBe(
      'Breakfast: Oats 100.5 g, Banana 120 g [[meal=breakfast date=2026-12-16 items=5:100.5,9:120]]',
    )
  })

  it('carries typed extras in the words, outside the tag', () => {
    const message = combinedMealMessage('lunch', '2026-12-16', [eggs], '  a black coffee ')
    expect(message).toBe('Lunch: Boiled eggs 100 g and also a black coffee [[meal=lunch date=2026-12-16 items=7:100]]')
    expect(visibleText(message)).toBe('Lunch: Boiled eggs 100 g and also a black coffee')
  })
})
