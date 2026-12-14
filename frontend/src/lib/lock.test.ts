import { describe, expect, it } from 'vitest'

import { editableFrom, isLocked } from './lock'

describe('the 7-day edit window', () => {
  it('keeps the last seven days editable', () => {
    expect(editableFrom('2026-12-14')).toBe('2026-12-07')
    expect(isLocked('2026-12-07', '2026-12-14')).toBe(false)
    expect(isLocked('2026-12-14', '2026-12-14')).toBe(false)
  })

  it('locks anything older, across a month boundary too', () => {
    expect(isLocked('2026-12-06', '2026-12-14')).toBe(true)
    expect(isLocked('2026-11-25', '2026-12-03')).toBe(true)
    expect(isLocked('2026-11-26', '2026-12-03')).toBe(false)
  })
})
