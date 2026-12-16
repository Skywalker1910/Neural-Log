import { describe, expect, it } from 'vitest'

import { duration, hoursMinutes } from './duration'

describe('duration labels', () => {
  it('spells out both units with hoursMinutes', () => {
    expect(hoursMinutes(null)).toBe('0m')
    expect(hoursMinutes(45)).toBe('45m')
    expect(hoursMinutes(180)).toBe('3h 0m')
    expect(hoursMinutes(200)).toBe('3h 20m')
  })

  it('drops a zero remainder with duration', () => {
    expect(duration(undefined)).toBe('0m')
    expect(duration(45)).toBe('45m')
    expect(duration(180)).toBe('3h')
    expect(duration(470)).toBe('7h 50m')
    expect(duration(59.6)).toBe('60m')
  })
})
