import { describe, expect, it } from 'vitest'

import type { ChecklistItem } from '../api/types'
import { completionOf, creditFor } from './checkin'

const item = (over: Partial<ChecklistItem>): ChecklistItem =>
  ({ id: over.name ?? 'x', name: 'x', type: 'yes-no', weight: 1, icon: '', ...over }) as ChecklistItem

describe('check-in scoring, shared by the card deck and the list', () => {
  it('credits yes-no only for Yes', () => {
    expect(creditFor(item({}), 'Yes')).toBe(1)
    expect(creditFor(item({}), 'No')).toBe(0)
    expect(creditFor(item({}), undefined)).toBe(0)
  })

  it('walks the time ladder and leaves ratings unscored', () => {
    const wake = item({ type: 'time', options: ['5', '6', '7', '8'] })
    expect([0, 1, 2, 3].map((i) => creditFor(wake, wake.options![i]))).toEqual([1, 0.8, 0.55, 0.3])
    expect(creditFor(item({ type: 'rating' }), '5')).toBe(0)
  })

  it('weights completion and ignores skipped and rating items', () => {
    const items = [
      item({ name: 'train', weight: 3 }),
      item({ name: 'water', weight: 1 }),
      item({ name: 'mood', type: 'rating' }),
    ]
    // Water skipped: 3 of 4 weight earned, one scorable question answered.
    expect(completionOf(items, { train: 'Yes', mood: '4' })).toEqual({ completion: 75, answered: 1 })
  })
})
