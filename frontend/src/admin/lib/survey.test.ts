import { describe, expect, it } from 'vitest'

import { emptyDraft, validateDraft } from './survey'

describe('core question validation', () => {
  it('mirrors the server: text, weight 0-5, two options for a time question', () => {
    expect(validateDraft({ ...emptyDraft(), name: '  ' }).errors.name).toBeTruthy()
    expect(validateDraft({ ...emptyDraft(), name: 'Walk?', weight: '6' }).errors.weight).toBeTruthy()
    expect(validateDraft({ ...emptyDraft(), name: 'Walk?', weight: '1.5' }).errors.weight).toBeTruthy()
    expect(validateDraft({ ...emptyDraft(), name: 'When?', type: 'time', options: 'Morning\n' }).errors.options).toBeTruthy()
  })

  it('builds the payload: ratings weigh 0, only time questions carry options', () => {
    expect(validateDraft({ ...emptyDraft(), name: ' Rate the day ', type: 'rating', weight: '4', options: 'x\ny' }).input)
      .toEqual({ name: 'Rate the day', type: 'rating', icon: 'default', weight: 0, options: null })
    expect(validateDraft({ name: 'Woke at', type: 'time', icon: 'sun', weight: '2', options: 'Before 6\n\n 6-7 \n' }).input)
      .toEqual({ name: 'Woke at', type: 'time', icon: 'sun', weight: 2, options: ['Before 6', '6-7'] })
  })
})
